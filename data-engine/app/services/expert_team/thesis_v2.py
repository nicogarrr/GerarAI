"""Tesis v2 de nivel comité de inversión: secciones de las tesis de referencia y más (8-nov-2026).

Nico (8-nov-2026, 14:13–14:16): «Que hagamos tesis así», «que lleguemos a un nivel de tesis mucho mejor
que estas dos» y «añade las secciones que hagan falta para explicar mejor la acción». La referencia son las
tesis de Numantia sobre Eurofins y Brookfield. Aquí:

* TODAS las cifras salen del código: la valoración por TIR (:mod:`app.services.shareholder_irr_service`),
  los hechos anuales citados y los comparables calculados. Al modelo le llegan como MARCADORES
  (``{{esc.base.tir10}}``) con su valor, y las tablas las pinta el código.
* El modelo escribe la prosa larga en español, con tono institucional, y solo ELIGE entre opciones dadas: el
  juego de probabilidades de ``PROBABILITY_SETS``, con su razón. El validador de #4745 rechaza los números
  libres: un reintento y, si vuelve a fallar, se quitan.
* Mismos datos → misma huella → mismo texto (caché en ``declared_input_values``, clave ``thesis_v2``, sin
  migración). Las cifras se sustituyen al mostrar con las del cálculo guardado junto al texto.

Secciones: las 9 de las tesis de referencia, más «Historial», «Comparables», «Por qué este método», «Qué
descuenta el precio», «Qué vigilar» (kill switches como umbrales de métricas) y, si aplica, «Balance y deuda».
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import re
import statistics
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.models import Company
from app.services.expert_team.experts import Reasoner
from app.services.expert_team.sotp_narrative import MARKER, free_numbers, strip_free_numbers, unknown_markers
from app.services.expert_team.thesis_figure_evidence import FIGURE, ISO_DATE, FigureSources
from app.services.expert_team.thesis_v2_experts import (
    block_fingerprint,
    expert_markers,
    expert_payload,
    experts_table,
)

logger = logging.getLogger(__name__)

THESIS_V2_VERSION = "thesis-v2-1"
INPUT_KEY = "thesis_v2"
MAX_ATTEMPTS = 2
#: Plazo por petición y total de cada llamada al modelo de la tesis v2 (respuesta de hasta 24.000 tokens).
CALL_TIMEOUT_SECONDS = 600.0
CALL_TOTAL_TIMEOUT_SECONDS = 900.0
#: Plazo TOTAL de la redacción: las dos partes, sus reintentos y los del control de salida, todo junto. El
#: plazo por llamada del adaptador corre dentro de su event loop y no ve lo que se acumula fuera de él
#: (reintento del validador + reintento por idioma + segunda parte: hasta 8 llamadas de 900 s) ni un loop
#: congelado (tesis-3: CPT y AMZN, una llamada de 1.901 s con el loop parado por E/S del disco).
TOTAL_DEADLINE_SECONDS = 1500.0
TIMEOUT_REASON = "tiempo agotado"
PASSAGES_PER_GROUP = 6
MAX_CHUNKS_PER_DOC = 1500
#: Fallback estatutario del ROIC cuando el ejercicio no trae tipo efectivo
#: coherente: el MISMO del terminal (``statutory_fallback`` en
#: metric_calculation_service._tax_rate_for_period), para que tesis y
#: terminal no pinten dos ROIC distintos del mismo ejercicio.
ROIC_TAX_FALLBACK = 0.21

#: (clave, título, parte de la llamada, tablas que pinta el código debajo del texto)
SECTIONS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("introduccion", "1. Introducción: qué estamos comprando realmente", "a", ("partida",)),
    ("sector_estrategia", "2. Sector y estrategia", "a", ()),
    ("ventaja_competitiva", "3. Ventaja competitiva: por qué podría perdurar", "a", ()),
    ("directivos_capital", "4. Directivos, cultura y asignación de capital", "a", ("capital", "insiders")),
    ("contabilidad", "5. Cómo leer la contabilidad", "a", ("ajustes",)),
    ("historial", "6. Historial: diez años en cifras", "a", ("historial",)),
    ("comparables", "7. Comparables calculados", "a", ("comparables",)),
    ("deuda_balance", "8. Balance y deuda", "a", ()),
    ("consenso_guia", "8 bis. Guía de la empresa y consenso", "a", ("guia", "analistas")),
    ("metodo", "9. Por qué este método", "b", ("metodos",)),
    ("valoracion", "10. Valoración: qué rentabilidad esperamos y de dónde sale", "b",
     ("escenarios", "supuestos", "descomposicion", "sensibilidad")),
    ("que_descuenta", "11. Qué descuenta el precio", "b", ("descuenta",)),
    ("riesgos", "12. Riesgos y kill switches", "b", ("expertos",)),
    ("que_vigilar", "13. Qué vigilar", "b", ("vigilar", "catalizadores")),
    ("pre_mortem", "14. Pre-mortem: la inversión mirada desde dentro de cinco años", "b", ()),
    ("conclusion", "15. Conclusión: ¿empresa excelente? ¿oportunidad al precio?", "b", ()),
)
OPTIONAL = {"deuda_balance", "consenso_guia"}

PROMPT = (
    "Eres el equipo de analistas de GerarAI escribiendo una TESIS DE INVERSIÓN para un comité de inversión, "
    "al nivel de las mejores gestoras value europeas. Escribe en español, con tono institucional y prosa "
    "natural, larga y bien explicada: párrafos completos que razonan (qué es el negocio y cómo gana dinero, "
    "por qué esa cifra importa, qué tendría que pasar para que cambie), nunca listas de viñetas sueltas. "
    "Cada sección tiene la extensión que necesite (varios párrafos) y sigue su «guia_analitica». "
    "En las secciones 8 bis y 11 desarrolla de forma explícita la tríada de PERCEPCIÓN DIFERENCIADA "
    "(Variant Perception): (1) qué descuenta hoy el consenso o el precio, (2) qué vemos distinto y con qué "
    "evidencia, y (3) qué dato o hito futuro lo confirmará o refutará. "
    "Sé honesto: di lo que falta, lo que no está probado y lo que juega en contra. Te damos: las cifras ya "
    "calculadas por el código como MARCADORES con su valor, las tablas que el código pinta debajo de cada "
    "sección (no las repitas enteras: coméntalas), los avisos de datos y pasajes de los informes de la "
    "empresa con su documento. Lo cualitativo (negocio, sector, ventaja, directivos) apóyalo en esos pasajes; "
    "si no hay pasaje, dilo como lectura general del sector, sin inventar hechos concretos de la empresa; "
    "cuando uses un pasaje, nombra el documento («según el informe anual»). Los marcadores de múltiplo ya "
    "llevan la «x»: no añadas «veces» detrás. CITAS: lo que pongas entre comillas como palabras de un "
    "documento se copia TAL CUAL del pasaje, en su idioma original (normalmente inglés), y la traducción va al "
    "lado así: «original» (traducción: «…»). Nunca pongas entre comillas una traducción ni un resumen tuyo; "
    "si no copias literal, escríbelo en estilo indirecto.\n\n"
    "EJEMPLO DE FORMATO VÁLIDO (3 líneas):\n"
    "Al cierre, la acción cotiza a {{punto.precio}} ({{punto.multiplo}}) frente a una mediana sectorial de {{comparables.mediana}}.\n"
    "Según el informe anual (10-K), la dirección destaca: «net dollar retention remained above 115%» "
    "(traducción: «la retención neta en dólares se mantuvo por encima del 115 %»).\n"
    "Si el margen cede por debajo de {{vigilar.2.umbral}}, el escenario bajista sitúa la TIR a diez años en {{esc.bear.tir10}}."
)

SECTION_GUIDES: dict[str, str] = {
    "introduccion": "Qué vende, a quién, en qué geografías, economía unitaria y qué compra realmente el inversor al múltiplo actual.",
    "sector_estrategia": "Estructura de mercado declarada (monopolio/oligopolio/competitivo), ciclo sectorial, impulsores del recopilador y palancas de crecimiento.",
    "ventaja_competitiva": "Mecanismos de foso (red, costes de cambio, escala, marca, regulación), tendencia/persistencia y contraste entre evidencia de apoyo y riesgos.",
    "directivos_capital": "Alineación, asignación de capital a 5 años (FCF frente a dividendos, recompras y M&A), compras/ventas de insiders y flujo institucional 13F/fondos.",
    "contabilidad": "Calidad contable, conversión de caja, partidas no recurrentes oficiales, arrendamientos operativos, SBC y avisos de datos.",
    "historial": "Evolución plurianual de ingresos, márgenes bruto/operativo/FCF, ROIC y dilución; explica inflexiones reales con los documentos.",
    "comparables": "Prima o descuento frente a comparables ajustando por crecimiento, margen, calidad y apalancamiento.",
    "deuda_balance": "Estructura de deuda neta con y sin arrendamientos operativos, cobertura y vencimientos; en REITs, FFO y apalancamiento; en financieras, solvencia y capital.",
    "consenso_guia": "Tríada de Percepción Diferenciada: (1) qué esperan consenso propio, guía y analistas (y racha 4T EPS), (2) dónde diverge nuestra lectura, (3) qué dato cierra la brecha.",
    "metodo": "Por qué este método es el adecuado para este arquetipo frente a los descartados, y contraste con el desglose SOTP si existe.",
    "valoracion": "Descomposición de la TIR a 5 y 10 años, sensibilidad crecimiento × múltiplo y justificación razonada de las probabilidades elegidas.",
    "que_descuenta": "Tríada de Percepción Diferenciada sobre el precio: crecimiento implícito frente a tasas base, histórico y guía, dónde yerra o acierta el mercado y qué lo confirma.",
    "riesgos": "Ataque cuantitativo por impulsor usando los juicios del escéptico (postura, kill switch y dato que lo cierra), fragilidades del foso y objeciones de analistas en Q&A.",
    "que_vigilar": "Umbrales falsables (kill switches), tesis activas a vigilar (ThesisArgumentCheck) y catalizadores oficiales fechados.",
    "pre_mortem": "Cadena causal concreta suponiendo que dentro de cinco años la inversión fracasa (impulsor que falla, compresión de margen o múltiplo, dilución).",
    "conclusion": "Veredicto sintético en dos preguntas: ¿es negocio excelente y duradero?, ¿ofrece oportunidad y margen de seguridad al precio actual?",
}

ARCHETYPE_ADDENDA: dict[str, str] = {
    "real_estate": "Arquetipo inmobiliario (REIT): analiza FFO/AFFO por acción, ocupación, vencimientos de contratos, deuda neta y sensibilidad a tipos/cap rates; no uses EBITDA como caja del accionista.",
    "bank": "Arquetipo banco: analiza ROE frente al coste de capital, solvencia/CET1, coste del riesgo crediticio, margen de intereses y reparto sostenible.",
    "insurer": "Arquetipo aseguradora: analiza ratio combinado, disciplina de suscripción, rentabilidad de la cartera (float) y composición del valor contable por acción.",
    "holding": "Arquetipo holding/gestora: analiza prima o descuento sobre el NAV, calidad y liquidez de las participadas, deuda matriz y catalizadores de cierre.",
    "pre_revenue": "Arquetipo preingresos/quema caja: analiza meses de margen (runway), dilución esperada hasta break-even, hitos contractuales o regulatorios y respaldo SOTP.",
    "cyclical": "Arquetipo cíclico: sitúa márgenes y retornos dentro del ciclo (pico, valle y mediana normalizada de 7–10 años), intensidad de capex de mantenimiento y punto de equilibrio.",
    "operating": "Arquetipo operativo: analiza economía unitaria, ROIC incremental sobre el capital reinvertido y poder de fijación de precios.",
}
CONTRACT = (
    "Responde SOLO con JSON: {{\"sections\": {{{keys}}}{extra}}}. REGLA ABSOLUTA: toda cifra (precios, %, "
    "millones, acciones, múltiplos, veces, probabilidades, años de recuperación…) se escribe SOLO con un "
    "marcador de la lista, tal cual ({{{{nombre}}}}); nunca escribas un número tú, ni en letra. Puedes "
    "escribir años (2031) y citar formularios (10-K, 40-F). No calcules nada nuevo."
)
PROB_FIELD = (", \"probabilidades\": una de {choices}, \"probabilidades_razon\": str (por qué ese juego "
              "de probabilidades, en una frase y sin números)")


def _es(value: float, decimals: int = 1) -> str:
    text = f"{value:,.{decimals}f}"
    return text.replace(",", "X").replace(".", ",").replace("X", ".")


def convert_targets_to_dominant(
    targets: list[dict[str, Any]], rate_for
) -> tuple[list[dict[str, Any]], int]:
    """(copia para el resumen, nº de convertidos). Los objetivos en OTRA divisa
    se pasan a la dominante (la más repetida) con el tipo point-in-time que da
    ``rate_for(src, dst)``; sin tipo válido quedan aparte, como antes. Las
    subunidades (GBX) se normalizan a su divisa principal antes del tipo. La
    lista original no se toca: las fichas por firma siguen mostrando la cifra
    citada en su divisa; solo el resumen estadístico mezcla con tipo declarado.
    """
    counts: dict[str, int] = {}
    for p in targets:
        if p.get("currency"):
            counts[p["currency"]] = counts.get(p["currency"], 0) + 1
    dominant = max(sorted(counts), key=lambda c: counts[c]) if counts else ""
    if not dominant:
        return list(targets), 0
    from app.valuation.currency import normalize_currency

    dom_major, dom_factor = normalize_currency(dominant)
    out: list[dict[str, Any]] = []
    converted = 0
    for p in targets:
        ccy = str(p.get("currency") or "").strip()
        if not ccy or ccy == dominant:
            out.append(p)
            continue
        major, factor = normalize_currency(ccy)
        rate = rate_for(major, dom_major) if major and major != dom_major else (1.0 if major == dom_major else None)
        if rate is None or rate <= 0:
            out.append(p)
            continue
        out.append({
            **p,
            "target": float(p["target"]) / factor * rate * dom_factor,
            "currency": dominant,
            "converted_from": f"{p['target']} {ccy}",
        })
        converted += 1
    return out, converted


def price_target_stats(targets: list[dict[str, Any]]) -> tuple[str, list[float], str]:
    """(divisa, objetivos en esa divisa, lo apartado). Los objetivos se resumen en UNA divisa, la más
    repetida; los de otra divisa o sin divisa no se mezclan ni se cuentan como dólares: se dicen aparte."""
    counts: dict[str, int] = {}
    for p in targets:
        if p.get("currency"):
            counts[p["currency"]] = counts.get(p["currency"], 0) + 1
    ccy = max(sorted(counts), key=lambda c: counts[c]) if counts else ""
    vals = [float(p["target"]) for p in targets if ccy and p.get("currency") == ccy]
    other = sum(1 for p in targets if p.get("currency") and p.get("currency") != ccy)
    missing = sum(1 for p in targets if not p.get("currency"))
    bits = ([f"{other} en otra divisa"] if other else []) + ([f"{missing} sin divisa en la fuente"] if missing else [])
    return ccy, vals, ", ".join(bits)


def money(value: float | None, ccy: str, decimals: int = 2) -> str:
    if value is None:
        return "N/D"
    sign = "−" if value < 0 else ""
    sym = {"USD": "$", "EUR": "€", "GBP": "£"}.get(ccy, ccy)
    return f"{sign}{_es(abs(value), decimals)} {sym}"


def millions(value: float | None, ccy: str) -> str:
    if value is None:
        return "N/D"
    sym = {"USD": "M$", "EUR": "M€", "GBP": "M£"}.get(ccy, f"M {ccy}")
    sign = "−" if value < 0 else ""
    return f"{sign}{_es(abs(value), 0)} {sym}"


def pct(value: float | None, decimals: int = 1, signed: bool = False) -> str:
    if value is None:
        return "N/D"
    text = _es(value * 100, decimals)
    if signed and value > 0:
        text = "+" + text
    return text.replace("-", "−") + " %"


def pp(value: float | None) -> str:
    if value is None:
        return "N/D"
    return (_es(value * 100, 1) + " pp").replace("-", "−")


def times(value: float | None) -> str:
    return "N/D" if value is None else _es(value, 1) + "x"


def shares(value: float | None) -> str:
    return "N/D" if value is None else _es(value, 1) + " M"


# ----------------------------------------------------------------------------------------------- contexto

KIND_LABELS = {"operating": "empresa operativa", "insurer": "aseguradora", "bank": "banco",
               "holding": "holding o gestora", "real_estate": "inmobiliaria (REIT)",
               "pre_revenue": "empresa sin beneficio (preingresos o quema caja)"}


def basis_labels(sp: Mapping[str, Any]) -> dict[str, str]:
    """Cómo se llama cada pieza según la base de la valoración (lo usan tablas, umbrales y marcadores)."""
    basis = sp.get("basis")
    if basis == "pb":
        return {"earnings": "Valor contable atribuible", "earnings_formula": "patrimonio de la matriz − preferentes",
                "multiple": "P/VC", "margin": "ROE", "conversion": "Reparto (dividendos + recompras) / beneficio",
                "growth": "Crecimiento del valor contable"}
    if basis == "pe" and sp.get("earnings_label") == "FFO":
        return {"earnings": "FFO de partida", "earnings_formula": "beneficio neto + amortizaciones − plusvalías por ventas",
                "multiple": "P/FFO", "margin": "Margen FFO", "conversion": "Conversión de caja (flujo libre / FFO)",
                "growth": "Crecimiento de ingresos"}
    if basis == "pe":
        return {"earnings": "Beneficio de partida", "earnings_formula": "beneficio neto atribuible", "multiple": "PER",
                "margin": "Margen neto", "conversion": "Conversión de caja (flujo libre / beneficio)",
                "growth": "Crecimiento de ingresos"}
    return {"earnings": "EBITDA de partida", "earnings_formula": "resultado operativo + amortizaciones del último ejercicio",
            "multiple": "EV / EBITDA", "margin": "Margen EBITDA", "conversion": "Conversión de caja (flujo libre / EBITDA)",
            "growth": "Crecimiento de ingresos"}


def _point_by_year(db: Session, company: Company, metrics: Sequence[str]) -> dict[str, dict[int, float]]:
    """Datos de balance al cierre de cada ejercicio (millones), mejor fuente por cierre."""
    from app.models import FinancialFact
    from app.services.ttm_service import _is_segment

    out: dict[str, dict[int, float]] = {}
    rows = db.scalars(select(FinancialFact).where(FinancialFact.company_id == company.id,
                                                   FinancialFact.metric.in_(tuple(metrics)))
                      .order_by(desc(FinancialFact.id))).all()
    for f in rows:
        if f.value is None or _is_segment(f):
            continue
        end = str(f.period or "").split(":")[0]
        try:
            year = int(end[:4])
        except ValueError:
            continue
        out.setdefault(f.metric, {}).setdefault(year, float(f.value) / 1e6)
    return out


def implied_growth(sp: Any, drivers: Any, rate: float, years: int = 10) -> float | None:
    """Crecimiento orgánico constante que hace que la TIR a ``years`` del escenario base sea ``rate``."""
    from dataclasses import replace

    from app.valuation import shareholder_irr as engine

    def f(g: float) -> float:
        d = replace(drivers, organic_growth=g, organic_growth_late=g)
        r = engine.evaluate(sp, d, (years,))[years].irr
        return (r if r is not None else -1.0) - rate

    lo, hi = -0.3, 0.6
    if f(lo) > 0 or f(hi) < 0:
        return None
    for _ in range(80):
        mid = (lo + hi) / 2
        if f(mid) > 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


LEVERAGE_FLOOR = 2.5  # deuda neta / EBITDA a partir de la que el balance deja de ser palanca
LEVERAGE_JUMP = 1.0  # o un salto de una vuelta de EBITDA sobre el ejercicio anterior


def leverage_limit(prev_row: Mapping[str, Any]) -> float:
    """Umbral del kill switch de apalancamiento, fijado con el ejercicio ANTERIOR (no con el dato de hoy,
    que es el que se compara: «máx(2,5; hoy + 1)» nunca podía saltar): máx(2,5×; anterior + 1×)."""
    prev = prev_row.get("net_debt_to_ebitda") if prev_row else None
    return max(LEVERAGE_FLOOR, prev + LEVERAGE_JUMP) if prev is not None else LEVERAGE_FLOOR


def _abs_or_none(x: float | None) -> float | None:
    return abs(x) if x is not None else None


def roic_text(row: Mapping[str, Any]) -> str:
    """ROIC, o N/D con la pieza del capital invertido que falta."""
    if row.get("roic") is not None:
        return pct(row["roic"])
    missing = row.get("roic_missing") or []
    return "N/D" + (f" (falta {', '.join(missing)})" if missing else "")


_PAYOUT_PARTS = (("dividends", "dividendos"), ("buybacks", "recompras"))


def payout_ratio(row: Mapping[str, Any]) -> tuple[float | None, list[str]]:
    """(dividendos + recompras) / beneficio, sin inventar ceros: lo que falta se nombra y no se suma.

    Sin beneficio positivo o sin ninguna de las dos partes, ``None``. Con una sola parte, el cociente es una
    cota inferior (el reparto es AL MENOS eso) y la parte que falta va en la lista."""
    ni = row.get("net_income")
    known = [row[k] for k, _ in _PAYOUT_PARTS if row.get(k) is not None]
    missing = [label for k, label in _PAYOUT_PARTS if row.get(k) is None]
    if not ni or ni <= 0 or not known:
        return None, missing
    return sum(known) / ni, missing


def payout_text(ratio: float | None, missing: Sequence[str]) -> str:
    if ratio is None:
        return "N/D" + (f" (sin {' ni '.join(missing)} en los filings)" if len(missing) == len(_PAYOUT_PARTS) else "")
    if missing:
        return f"≥ {pct(ratio, 0)} (sin {' ni '.join(missing)})"
    return pct(ratio, 0)


def _runway_inputs(val: Mapping[str, Any]) -> dict[str, Any]:
    """Vista de lectura común a prosa, tabla y umbrales. Nunca corrige el cálculo guardado."""
    rw = dict(val.get("runway") or {})
    if not rw:
        return rw
    from app.services.shareholder_irr_service import _fiscal_year
    from app.valuation.balance_bridge import same_close

    def dated(cite: Mapping[str, Any]) -> bool:
        try:
            date.fromisoformat(str(cite.get("period") or "").split(":")[0])
        except ValueError:
            return False
        return cite.get("value") is not None and any(
            cite.get(k) for k in ("document", "accession", "url", "inputs")
        )

    sources = rw.get("sources") or {}
    ocf, capex = sources.get("ocf") or {}, sources.get("capex") or {}
    period = str(ocf.get("period") or "")
    if (rw.get("missing") or rw.get("operating_cash_flow") is None or rw.get("capex") is None
            or not dated(ocf) or not dated(capex) or not period.endswith(":FY")
            or period != capex.get("period") or str(_fiscal_year(period)) != str(rw.get("year") or "")):
        rw["burn"] = None
    cites = val.get("citations") or {}
    cash, debt = cites.get("cash_and_equivalents") or {}, cites.get("total_debt") or {}
    has_cash = rw.get("cash") is not None and dated(cash)
    rw["cash_dated"] = has_cash
    rw["same_balance"] = has_cash and rw.get("debt") is not None and dated(debt) and same_close(cites, "total_debt")
    if not rw["same_balance"]:
        rw["ev_to_cash"] = rw["ev_to_revenue"] = None
    if (not has_cash or str(cash.get("period"))[:10] < period[:10]
            or rw.get("burn") is None or rw["burn"] == 0):
        rw["months"] = None
    rw["quarters"] = (((val.get("pre_revenue") or {}).get("runway") or {}).get("quarters")
                      if rw.get("months") is not None else None)
    return rw


def _runway_text(rw: Mapping[str, Any], key: str, *, unit: bool = True) -> str:
    value = rw.get(key)
    if value is None:
        return "sin consumo" if rw.get("burn") == 0 else "N/D"
    months = key == "months"
    text = _es(value, 0 if months else 1)
    if 0 < value < 0.05:
        text = "< 0,1"
    elif months and value < 12 and text == "12":
        text = "< 12"  # el umbral se compara sin redondear
    elif months and 0 < value < 1:
        text = _es(value, 1)
    return text + ((" meses" if months else " trimestres") if unit else "")


def kill_switches(val: Mapping[str, Any], hist_rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Umbrales falsables sobre métricas que GerarAI vuelve a leer con cada informe. Derivados del propio
    escenario bajista: si la realidad cae por debajo de lo que ya suponía el bajista, la tesis está rota."""
    sp = val["starting_point"]
    ccy = sp["currency"]
    scen = val.get("scenarios") or {}
    bear = (scen.get("bear") or {}).get("drivers") or {}
    base = (scen.get("base") or {}).get("drivers") or {}
    last = hist_rows[-1] if hist_rows else {}
    prev = hist_rows[-2] if len(hist_rows) > 1 else {}
    # A13 H-2 + coherencia de cifra: StartingPoint.net_debt solo suma los
    # arrendamientos bajo IFRS 16 (el EBITDA ya excluye el alquiler); en
    # US GAAP el alquiler resta en el EBITDA y la deuda neta va SIN ellos.
    # El rótulo dice la definición que de verdad se calculó (citations.
    # ifrs16_leases_in_debt, el mismo flag que usa history_rows para el
    # umbral del ejercicio anterior: numerador y umbral, misma definición)
    # y lleva el ejercicio que mide; sin año no se inventa fecha. Sin flag
    # (payload antiguo) no se afirma ninguna de las dos definiciones.
    lev_year = last.get("year") if isinstance(last, Mapping) else None
    leases_in = (val.get("citations") or {}).get("ifrs16_leases_in_debt")
    lev_label = ("Deuda neta (con arrendamientos)" if leases_in is True
                 else "Deuda neta (sin arrendamientos operativos)" if leases_in is False
                 else "Deuda neta")
    lev_metric = lev_label + " / EBITDA" + (
        f" (ejercicio {lev_year})" if lev_year else "")
    out: list[dict[str, Any]] = []

    def add(key, metric, threshold_text, current, broken, action, why, *, applies=True, missing=None):
        status = "saltado" if broken else "ok"
        if not applies:
            status, action, why = "No aplica", "—", "—"
        elif broken is None:
            status, action, why = "No evaluable", "Aportar evidencia", missing or "Pendiente: falta evidencia"
        out.append({"key": key, "metric": metric, "threshold": threshold_text, "current": current,
                    "status": status, "action": action, "why": why})

    labels = basis_labels(sp)
    pb = sp.get("basis") == "pb"
    g_now = last.get("growth")
    consecutive = isinstance(lev_year, int) and prev.get("year") == lev_year - 1
    g_prev = prev.get("growth") if consecutive else None
    sh_now, sh_prev = last.get("shares"), prev.get("shares")
    growth_sh = (sh_now / sh_prev - 1) if consecutive and sh_now and sh_prev else None
    if pb:  # el «crecimiento» del escenario es el del valor contable por acción
        bv = [r.get("book_per_share") for r in hist_rows[-3:]]
        g_now = (bv[-1] / bv[-2] - 1) if consecutive and bv[-1] and bv[-2] else None
        prior_year = prev.get("year")
        complete = (consecutive and len(bv) >= 3 and isinstance(prior_year, int)
                    and hist_rows[-3].get("year") == prior_year - 1)
        g_prev = (bv[-2] / bv[-3] - 1) if complete and bv[-2] and bv[-3] else None
    thr = bear.get("organic_growth")
    rw = _runway_inputs(val)
    if rw:
        months = rw.get("months")
        add("runway", "Meses de caja al consumo del último ejercicio", "< 12 meses", _runway_text(rw, "months"),
            None if months is None else months < 12, "revisar: ampliación de capital o deuda a la vista",
            "sin caja para llegar a los hitos, la financiación la pone el precio de la acción",
            applies=rw.get("burn") != 0, missing=rw.get("missing"))
        dil = rw.get("dilution_cagr")
        add("dilucion_anual", "Dilución anual (TCAC de acciones diluidas, 3 años)", "> +10 % al año", pct(dil, signed=True),
            None if dil is None else dil > 0.10, "revisar", "cada ampliación reparte el valor futuro entre más acciones")
        ev_cash = rw.get("ev_to_cash")
        cash = rw.get("cash")
        # Con la caja acreditada en cero o negativa, EV/caja es indefinido
        # (runway deja ev_to_cash=None): no falta evidencia, no aplica.
        applies = not (rw.get("cash_dated") and cash is not None and cash <= 0)
        add("ev_caja", "Valor de empresa / caja", "≤ 1,0x (el mercado no paga nada por el negocio)", times(ev_cash),
            None if ev_cash is None else ev_cash <= 1.0, "ampliar", "a ese precio se compra la caja y el resto sale gratis",
            applies=applies)
    if thr is None:  # sin escenarios (valoración no proyectable): solo los umbrales que no dependen de ellos
        comparable = (sp.get("ebitda") or 0) > 0 and sp.get("net_debt") is not None and rw.get("same_balance", True)
        lev = sp["net_debt"] / sp["ebitda"] if comparable else None
        add("dilucion", "Variación anual de acciones diluidas", "> +2 % en un ejercicio", pct(growth_sh, signed=True),
            None if growth_sh is None else growth_sh > 0.02, "revisar", "la emisión de acciones diluye al accionista")
        g_now, g_prev = last.get("growth"), prev.get("growth") if consecutive else None
        add("crecimiento", "Crecimiento anual de ingresos", "< 0 % dos ejercicios seguidos", pct(g_now),
            None if g_now is None or g_prev is None else g_prev < 0 and g_now < 0, "revisar", "el negocio encoge")
        if sp.get("ebitda") is not None:
            lim = leverage_limit(prev)
            add("apalancamiento", lev_metric, f"> {times(lim)}", times(lev), None if lev is None else lev > lim,
                "reducir", "el balance pasa a ser un riesgo")
        return out
    add("crecimiento", f"{labels['growth']} anual" + (" por acción" if pb else ""), f"< {pct(thr)} dos ejercicios seguidos",
        pct(g_now), None if g_now is None or g_prev is None else g_now < thr and g_prev < thr,
        "revisar y, si se confirma, vender", "falla la palanca de crecimiento del escenario base")
    m_now = last.get("margin")
    add("margen", labels["margin"], f"< {pct(bear['margin_target'])}",
        pct(m_now), None if m_now is None else m_now < bear["margin_target"], "revisar el foso",
        "pérdida de poder de precio o de eficiencia por debajo del peor de los tres últimos ejercicios")
    c_now = last.get("conversion")
    if pb:
        d_now, d_missing = payout_ratio(last)
        add("reparto", labels["conversion"], f"> {pct(1.0, 0)}", payout_text(d_now, d_missing),
            None if d_now is None or (d_missing and d_now <= 1.0) else d_now > 1.0,
            "revisar", "repartir más de lo que se gana consume el valor contable que compone")
        add("valor_contable", "Valor contable por acción", "cae en un ejercicio", pct(g_now, signed=True),
            None if g_now is None else g_now < 0, "revisar y, si se repite, vender",
            "la tesis es que el valor contable compone; si encoge, falla la suscripción o la inversión")
    else:
        add("conversion", labels["conversion"], f"< {pct(bear['cash_conversion'])}",
            pct(c_now), None if c_now is None else c_now < bear["cash_conversion"], "revisar capex y circulante",
            "menos caja para dividendo, recompras y deuda")
    # Como sin escenarios: deuda y caja del mismo cierre acreditado
    # (same_balance) o el cociente mezcla balances y no se evalúa; la fila
    # queda como «No evaluable», no desaparece.
    comparable_lev = (sp.get("basis") == "ev_ebitda" and (sp.get("ebitda") or 0) > 0
                      and sp.get("net_debt") is not None and rw.get("same_balance", True))
    lev = sp["net_debt"] / sp["ebitda"] if comparable_lev else None
    lim = leverage_limit(prev)
    if sp.get("basis") == "ev_ebitda" and sp.get("ebitda") is not None:
        add("apalancamiento", lev_metric, f"> {times(lim)}", times(lev), None if lev is None else lev > lim,
            "reducir", "el balance deja de ser una palanca y pasa a ser un riesgo")
    add("dilucion", "Variación anual de acciones diluidas", "> +2 % en un ejercicio", pct(growth_sh, signed=True),
        None if growth_sh is None else growth_sh > 0.02, "revisar", "la remuneración en acciones se come la recompra")
    values = val.get("value_per_share") or {}
    price = sp["price"]
    # Cruce precio↔valor SOLO con la valoración completa y la unidad declarada:
    # el motor normaliza el precio a sp.currency, así que ambos lados comparten
    # unidad por construcción; bloqueada o incompleta, no hay margen que afirmar.
    comparable = val.get("status") == "ok" and bool(sp.get("currency"))
    if comparable and values.get("base"):
        add("precio_alto", "Precio frente al valor base a la tasa exigida",
            f"≥ {money(values['base'], ccy)}", money(price, ccy), price >= values["base"],
            "recortar o vender", "a ese precio la TIR esperada del escenario base ya no supera el coste del capital")
    if comparable and values.get("bear"):
        add("precio_bajo", "Precio frente al valor del escenario bajista",
            f"≤ {money(values['bear'], ccy)}", money(price, ccy), price <= values["bear"], "ampliar",
            "a ese precio incluso el escenario bajista rinde el coste del capital")
    if base.get("exit_multiple"):
        add("multiplo", f"Múltiplo de la propia empresa ({labels['multiple']})", f"> {times(val['scenarios']['bull']['drivers']['exit_multiple'])}",
            times(sp.get("multiple")), None if sp.get("multiple") is None else sp["multiple"] > val["scenarios"]["bull"]["drivers"]["exit_multiple"],
            "recortar", "el mercado ya paga el múltiplo del escenario alcista")
    return out


def history_rows(cites: Mapping[str, Any], basis: str, points: Mapping[str, Mapping[int, float]],
                 earnings_label: str = "") -> list[dict]:
    """Historial por ejercicio. «margin» sigue la base: EBITDA, neto, FFO (REIT) o ROE (valor contable)."""
    annual = cites.get("annual") or {}

    def v(metric: str, year: int) -> float | None:
        c = (annual.get(metric) or {}).get(str(year))
        return None if not c or c.get("value") is None else float(c["value"]) / 1e6

    years = sorted(int(y) for y in (annual.get("revenue") or {}))
    if not years and basis == "pb":
        # holding sin ingresos operativos valorada por NAV: los ejercicios son los de su beneficio y su NAV
        years = sorted(int(y) for y in (annual.get("net_income") or {}))
    rows: list[dict] = []
    prev_rev = None
    prev_invested = None
    prev_year = None
    for y in years:
        rev = v("revenue", y)
        oi, da = v("operating_income", y), v("depreciation_amortization", y)
        ebitda = (oi + abs(da)) if oi is not None and da is not None else v("ebitda", y)
        ni = v("net_income_attributable", y)
        ni = ni if ni is not None else v("net_income", y)
        ocf, capex = v("operating_cash_flow", y), v("capital_expenditure", y)
        fcf = (ocf - abs(capex)) if ocf is not None and capex is not None else None  # sin capex: N/D, no 0
        sh_raw = v("shares_diluted", y)
        if basis == "pe" and earnings_label == "FFO" and ni is not None:
            ni_ffo = ni + abs(da or 0.0) - (v("gain_on_sale_real_estate", y) or 0.0)
        else:
            ni_ffo = ni
        earnings = ni_ffo if basis == "pe" else ebitda
        eq = (points.get("total_equity") or {}).get(y)
        debt = (points.get("total_debt") or {}).get(y)
        cash = (points.get("cash_and_equivalents") or {}).get(y)
        sti = (points.get("short_term_investments") or {}).get(y)
        leases = (points.get("operating_lease_liabilities") or {}).get(y)
        # Deuda neta canónica, la MISMA definición del punto de partida
        # (StartingPoint.net_debt = deuda + arrendamientos − (caja +
        # inversiones a corto), con arrendamientos SOLO bajo IFRS 16): el
        # kill switch compara el ejercicio actual con el umbral del
        # anterior y ambas cifras deben ser la misma definición. Antes el
        # histórico sumaba los arrendamientos operativos siempre, así que
        # en US GAAP el umbral (con) y el numerador (sin) eran dos deudas
        # netas distintas bajo un solo rótulo. Sin flag en las citas
        # (payload antiguo) se conserva el comportamiento anterior.
        # Sin alguna pieza exigida en ese ejercicio: N/D (no se supone cero).
        leases_in = cites.get("ifrs16_leases_in_debt")
        if leases_in is False:
            net_debt = ((debt - (cash + sti)) if (debt is not None and cash is not None
                                                  and sti is not None) else None)
        else:
            net_debt = ((debt + leases - (cash + sti)) if (debt is not None and leases is not None
                                                           and cash is not None and sti is not None) else None)
        # ROIC canónico (lib/research/canonical-metrics.ts: NOPAT / capital
        # invertido medio): la misma definición que el terminal
        # (ROIC_STANDARD_V2 en metric_calculation_service): media del capital
        # invertido del ejercicio y del anterior; sin ejercicio anterior
        # coherente, el capital del ejercicio (mismo fallback del terminal).
        # Antes la tesis usaba solo el capital de cierre y daba un ROIC
        # distinto al del terminal para el mismo ejercicio.
        # El impuesto también es el canónico: tipo efectivo del ejercicio
        # (gasto por impuestos / resultado antes de impuestos, la pareja que
        # ya viaja en las citas) y, sin pareja coherente, el mismo fallback
        # estatutario declarado del terminal (21 %). Antes era un 25 % fijo
        # silencioso: con OI 200 y capital 700 la tesis pintaba 21,4 % donde
        # el terminal, con tipo efectivo del 10 %, pinta 25,7 %.
        # Si falta una pieza del ejercicio, el ROIC es N/D con el motivo
        # (nada de deuda o caja 0 inventadas).
        pretax, tax_expense = v("income_before_tax", y), v("income_tax_expense", y)
        tax, tax_source = ROIC_TAX_FALLBACK, "statutory_fallback"
        if pretax is not None and pretax > 0 and tax_expense is not None:
            effective = tax_expense / pretax
            if 0.0 <= effective <= 1.0:
                tax, tax_source = effective, "reported_income_statement"
        roic_missing = [label for label, x in (("patrimonio", eq), ("deuda", debt), ("caja", cash), ("resultado operativo", oi))
                        if x is None]
        invested_now = (eq + debt - cash) if (eq is not None and debt is not None and cash is not None) else None
        invested = invested_now
        # Solo el ejercicio INMEDIATAMENTE anterior promedia: con un hueco
        # (2020 y 2025 en las citas) promediar con el capital de hace cinco
        # años no es el capital medio del ejercicio, y el «crecimiento» de
        # ingresos entre esos años no es anual. Sin año consecutivo, el
        # fallback canónico es el capital de cierre y crecimiento N/D.
        consecutive = prev_year is not None and y == prev_year + 1
        if invested is not None and prev_invested is not None and consecutive:
            invested = (invested + prev_invested) / 2
        roic = (oi * (1 - tax) / invested) if (oi is not None and invested and invested > 0) else None
        rows.append({
            "year": y, "revenue": rev,
            "growth": (rev / prev_rev - 1) if (rev and prev_rev and consecutive) else None,
            "ebitda": ebitda, "net_income": ni,
            "margin": ((ni / eq) if (ni is not None and eq) else None) if basis == "pb" else
                      ((earnings / rev) if earnings is not None and rev else None),
            "book": eq, "book_per_share": (eq / sh_raw) if (eq and sh_raw) else None,
            "fcf": fcf, "conversion": (fcf / ebitda) if fcf is not None and ebitda else None,
            "shares": sh_raw, "fcf_per_share": (fcf / sh_raw) if fcf is not None and sh_raw else None,
            # Un 0 declarado es un dato (no repartió); un hueco es None. Antes los dos acababan en None.
            "dividends": _abs_or_none(v("dividends_paid", y)),
            "buybacks": _abs_or_none(v("common_stock_repurchased", y)),
            "acquisitions": _abs_or_none(v("acquisitions", y)), "roic": roic,
            "roic_missing": roic_missing,
            # Tipo aplicado al NOPAT y su procedencia, como la traza del
            # terminal: efectivo del ejercicio o fallback declarado.
            "roic_tax_rate": tax, "roic_tax_source": tax_source,
            # Sin alguna pieza no hay deuda neta: N/D (no deuda − 0).
            "net_debt_to_ebitda": (net_debt / ebitda) if (net_debt is not None and ebitda
                                                       and ebitda > 0) else None,
        })
        prev_rev = rev
        prev_invested = invested_now
        prev_year = y
    return rows


def evidence_passages(db: Session, company: Company, tenant_id: int | None) -> list[dict[str, Any]]:
    """Pasajes de los documentos ingeridos (informe anual, 10-K/10-Q, notas de resultados), con su documento."""
    from app.models.entities import Document, DocumentChunk

    groups = {
        "negocio": ("segment", "segmento", "customers", "clientes", "business", "negocio", "strategy", "estrategia"),
        "ventaja": ("competit", "market share", "cuota", "network", "red ", "scale", "escala", "brand", "marca"),
        "directivos": ("chief executive", "consejero delegado", "founder", "fundador", "repurchase", "recompra",
                       "dividend", "acquisition", "adquisici", "capital allocation"),
        "riesgos": ("risk", "riesgo", "litigation", "regulat", "uncertain"),
        "guia": ("outlook", "guidance", "expects", "perspectivas", "objetivo", "target"),
    }
    query = select(Document).where(Document.company_id == company.id, Document.retention_tombstoned_at.is_(None))
    if tenant_id is not None:
        query = query.where(Document.tenant_id == tenant_id)
    docs = db.scalars(query.order_by(Document.published_at.desc().nullslast(), Document.id.desc()).limit(8)).all()
    chunks: list[tuple[Any, str]] = []
    prose_docs = [doc for doc in docs if not (doc.title or "").startswith("SEC XBRL facts")]
    # Lote único de chunks para todos los documentos (anti N+1): una consulta
    # con IN + agrupación en memoria conserva el orden por documento y
    # chunk_index del bucle anterior (1 query por doc). El tope por documento
    # se queda EN SQL (row_number por documento), como el LIMIT anterior: no
    # se hidrata más texto del que hidrataba el bucle.
    chunks_by_doc: dict[int, list[DocumentChunk]] = {}
    if prose_docs:
        from sqlalchemy import func
        from sqlalchemy.orm import aliased

        rn = func.row_number().over(
            partition_by=DocumentChunk.document_id, order_by=DocumentChunk.chunk_index
        ).label("_rn")
        numbered = (
            select(DocumentChunk, rn)
            .where(DocumentChunk.document_id.in_([doc.id for doc in prose_docs]))
            .subquery()
        )
        chunk_alias = aliased(DocumentChunk, numbered)
        for chunk in db.scalars(
            select(chunk_alias)
            .where(numbered.c._rn <= MAX_CHUNKS_PER_DOC)
            .order_by(chunk_alias.document_id, chunk_alias.chunk_index)
        ).all():
            chunks_by_doc.setdefault(chunk.document_id, []).append(chunk)
    for doc in prose_docs:
        for ch in chunks_by_doc.get(doc.id, []):
            text = " ".join((ch.text or "").split())
            if len(text) >= 200 and text.count(".") >= 3:  # prosa, no índices ni tablas
                chunks.append((doc, text))
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for group, words in groups.items():
        scored = []
        for i, (doc, text) in enumerate(chunks):
            low = text.casefold()
            score = sum(low.count(w) for w in words)
            if score:
                scored.append((-score, i, doc, text))
        for _s, _i, doc, text in sorted(scored)[:PASSAGES_PER_GROUP]:
            key = text[:200]
            if key in seen:
                continue
            seen.add(key)
            out.append({"group": group, "document": doc.title, "url": doc.source_url,
                        "date": doc.published_at.date().isoformat() if doc.published_at else None,
                        "text": text[:1200]})
    return out


def peer_rows(db: Session, company: Company, val: Mapping[str, Any], today: date) -> list[dict[str, Any]]:
    from app.services.shareholder_irr_service import starting_point

    peers_input = val.get("peers") or []
    # Lote único de empresas por ticker (anti N+1): una consulta con IN en vez
    # de una por comparable. Empate de ticker duplicado: gana el id menor,
    # como el .first() por orden de inserción del bucle anterior.
    peer_by_ticker: dict[str, Company] = {}
    tickers = [p["ticker"] for p in peers_input]
    if tickers:
        for peer in db.scalars(select(Company).where(Company.ticker.in_(tickers)).order_by(Company.id)).all():
            peer_by_ticker.setdefault(peer.ticker, peer)
    rows = []
    for p in peers_input:
        peer = peer_by_ticker.get(p["ticker"])
        row = {"ticker": p["ticker"], "name": p.get("name"), "multiple": p.get("multiple"), "margin": None,
               "growth": None, "leverage": None, "note": None}
        if peer is not None:
            try:
                sp, hist, _w, _c = starting_point(db, peer, today=today, basis=val["starting_point"]["basis"])
                row["margin"] = sp.margin
                revs = [r for r in hist.revenue if r]
                # CAGR de extremos positivos: con un extremo <= 0 el cociente es
                # negativo o cero y la potencia fraccionaria devuelve un complejo;
                # el crecimiento se declara desconocido (None).
                if len(revs) >= 4 and revs[-1] > 0 and revs[-4] > 0:
                    row["growth"] = (revs[-1] / revs[-4]) ** (1 / 3) - 1
                row["leverage"] = (sp.net_debt / sp.ebitda) if sp.ebitda else None
            except ValueError as exc:
                row["note"] = f"sin datos suficientes: {exc}"
        rows.append(row)
    return rows


@dataclass
class ThesisContext:
    ticker: str
    company: str
    valuation: dict[str, Any]
    history: list[dict[str, Any]]
    peers: list[dict[str, Any]]
    switches: list[dict[str, Any]]
    implied_growth: float | None
    passages: list[dict[str, Any]]
    optional: dict[str, str] = field(default_factory=dict)  # sección opcional → por qué entra
    guidance: list[dict[str, Any]] = field(default_factory=list)
    cik: str | None = None
    insiders: dict[str, Any] | None = None  # insider_summary (#4751): Form 4 de la SEC, deterministas
    analysts: list[dict[str, Any]] = field(default_factory=list)  # estimaciones citadas de prensa (#4753)
    price_targets: list[dict[str, Any]] = field(default_factory=list)
    experts: dict[str, Any] | None = None  # trabajo del equipo de expertos (thesis_v2_experts.expert_block)
    # Catalizadores oficiales (8-K/6-K y notas de prensa propias o de la contraparte; official_catalysts). No entran
    # en la huella: solo pintan una tabla, y una tesis guardada la enseña sin regenerarse.
    catalysts: list[dict[str, Any]] = field(default_factory=list)
    moat: dict[str, Any] | None = None
    non_recurring: dict[str, Any] | None = None
    margin_trend: dict[str, Any] | None = None
    debt_leases: dict[str, Any] | None = None
    own_consensus: dict[str, Any] | None = None
    institutional: dict[str, Any] | None = None
    company_events: dict[str, Any] | None = None
    transcripts: dict[str, Any] | None = None
    arguments: list[dict[str, Any]] = field(default_factory=list)
    # Copia de price_targets ya convertida a la divisa dominante (build_context,
    # con tipo PIT del día). Solo la usa el resumen estadístico; las fichas por
    # firma muestran siempre la cifra citada en su divisa. None = sin conversión.
    price_targets_converted: list[dict[str, Any]] | None = None
    sotp: dict[str, Any] | None = None
    profile: str | None = None


def _load_moat(db: Session, company: Company) -> tuple[dict[str, Any] | None, str | None]:
    """Foso competitivo, durabilidad, estructura de mercado y perfil (fail-safe)."""
    if db is None or not hasattr(db, "scalars"):
        return None, None
    out: dict[str, Any] = {}
    profile_key: str | None = None
    try:
        from app.services.moat_profile import MARKET_STRUCTURE_LABELS, market_structure, moat_evidence_context

        profile_ctx = moat_evidence_context(company)
        profile_key = str(profile_ctx.get("profile") or "") or None
        structure, basis = market_structure(company)
        out["profile_context"] = profile_ctx
        out["market_structure"] = {
            "structure": structure,
            "label": MARKET_STRUCTURE_LABELS.get(structure, structure),
            "basis": basis,
        }
    except Exception:  # noqa: BLE001
        pass
    try:
        from app.services.moat_service import MoatService

        read = MoatService().read(db, company)
        moats = [
            {
                "type": m.get("type"),
                "strength": m.get("strength"),
                "trend": m.get("trend"),
                "persistence": m.get("persistence"),
                "status": m.get("status"),
            }
            for m in (read.get("moats") or [])
            if m.get("evaluable")
        ]
        if moats:
            out["evaluated_moats"] = moats
    except Exception:  # noqa: BLE001
        pass
    try:
        from app.services.moat_durability_service import MoatDurabilityService

        dur = MoatDurabilityService().durability(db, company)
        cats = []
        for cat in dur.get("categories") or []:
            supports = []
            risks = []
            for cl in cat.get("claims") or []:
                for card in (cl.get("why_it_holds") or [])[:2]:
                    supports.append({
                        "summary": str(card.get("summary") or "")[:240],
                        "source_tier": card.get("source_tier"),
                        "as_of": card.get("as_of"),
                    })
                for card in (cl.get("risks") or [])[:2]:
                    risks.append({
                        "summary": str(card.get("summary") or "")[:240],
                        "source_tier": card.get("source_tier"),
                        "as_of": card.get("as_of"),
                    })
            if supports or risks or cat.get("trend") or cat.get("persistence"):
                cats.append({
                    "moat_type": cat.get("moat_type"),
                    "trend": cat.get("trend"),
                    "persistence": cat.get("persistence"),
                    "status": cat.get("status"),
                    "supporting": supports[:4],
                    "contradicting": risks[:4],
                })
        if cats:
            out["durability"] = cats
    except Exception:  # noqa: BLE001
        pass
    return (out or None), profile_key


def _load_non_recurring(db: Session, company: Company, today: date) -> dict[str, Any] | None:
    if db is None or not hasattr(db, "scalars"):
        return None
    try:
        from app.services.non_recurring_service import build_non_recurring

        res = build_non_recurring(db, company, today=today)
    except Exception:  # noqa: BLE001
        return None
    if res.get("status") != "OFICIAL" or not res.get("items"):
        return None
    return {"coverage_note": res.get("coverage_note"), "items": list(res["items"])[:12]}


def _load_margin_trend(db: Session, company: Company, today: date) -> dict[str, Any] | None:
    if db is None or not hasattr(db, "scalars"):
        return None
    try:
        from app.services.margin_trend_service import build_margin_trend

        res = build_margin_trend(db, company, today=today)
    except Exception:  # noqa: BLE001
        return None
    return res if res.get("status") == "DERIVADO" and res.get("series") else None


def _load_debt_leases(db: Session, company: Company, today: date) -> dict[str, Any] | None:
    if db is None or not hasattr(db, "scalars"):
        return None
    try:
        from app.services.debt_leases_service import build_debt_leases

        res = build_debt_leases(db, company, today=today)
    except Exception:  # noqa: BLE001
        return None
    return res if res.get("status") == "OFICIAL" else None


def _load_own_consensus(
    db: Session, company: Company, tenant_id: int | None, today: date
) -> dict[str, Any] | None:
    if db is None or not hasattr(db, "scalars") or type(tenant_id) is not int or tenant_id <= 0:
        return None
    try:
        from app.services.estimate_accuracy import company_accuracy
        from app.services.own_consensus import build_company_consensus

        cons = build_company_consensus(db, company, tenant_id, today=today)
        cells = cons.get("cells") or []
        if not cells:
            return None
        by_source = {}
        try:
            acc = company_accuracy(db, company, tenant_id)
            by_source = acc.get("by_source") or {}
        except Exception:  # noqa: BLE001
            by_source = {}
        compact_cells = []
        for c in cells:
            if c.get("status") != "estimado":
                continue
            compact_cells.append({
                "metric": c.get("metric"),
                "period": c.get("period"),
                "source": c.get("source"),
                "low": c.get("low"),
                "mid": c.get("mid"),
                "high": c.get("high"),
                "confidence": c.get("confidence"),
                "flags": c.get("flags") or [],
            })
        if not compact_cells and not by_source:
            return None
        return {
            "version": cons.get("version"),
            "cells": compact_cells[:12],
            "accuracy_by_source": by_source,
            "base_rate": cons.get("base_rate"),
        }
    except Exception:  # noqa: BLE001
        return None


def _load_institutional(db: Session, company: Company) -> dict[str, Any] | None:
    if db is None or not hasattr(db, "scalars"):
        return None
    out: dict[str, Any] = {}
    try:
        from app.services.institutional_holders import institutional_holders

        inst = institutional_holders(db, company.ticker)
        if isinstance(inst, Mapping) and inst.get("status") == "ok":
            out["13f"] = {
                "period": inst.get("period"),
                "holders_count": (inst.get("totals") or {}).get("holders"),
                "top_holders": [
                    {"name": h.get("name"), "status": h.get("status"), "pct_out": h.get("pct_out")}
                    for h in (inst.get("top_holders") or [])[:5]
                ],
                "buyers": [
                    {"name": h.get("name"), "status": h.get("status")}
                    for h in (inst.get("buyers") or [])[:4]
                ],
                "sellers": [
                    {"name": h.get("name"), "status": h.get("status")}
                    for h in (inst.get("sellers") or [])[:4]
                ],
                "new_positions_count": (inst.get("new_positions") or {}).get("count"),
            }
    except Exception:  # noqa: BLE001
        pass
    try:
        from app.services.fund_holders import fund_holders

        funds = fund_holders(db, company.ticker)
        if isinstance(funds, Mapping) and funds.get("status") == "ok":
            out["nport"] = {
                "funds_count": funds.get("funds"),
                "top_by_weight": [
                    {"name": f.get("name"), "weight_pct": f.get("weight_pct")}
                    for f in (funds.get("by_weight") or [])[:4]
                ],
            }
    except Exception:  # noqa: BLE001
        pass
    return out or None


def _load_company_events(db: Session, company: Company) -> dict[str, Any] | None:
    if db is None or not hasattr(db, "scalars"):
        return None
    try:
        from app.services.async_bridge import run_from_any_context
        from app.services.company_events_service import CompanyEventsService

        svc = CompanyEventsService(db)
        if not getattr(svc._finnhub, "configured", lambda: False)():
            return None
        ev = run_from_any_context(asyncio.wait_for(svc.get_events(company), timeout=5.0), timeout=6.0)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(ev, Mapping):
        return None
    hist = [
        h for h in (ev.get("history") or [])
        if h.get("eps_actual") is not None and h.get("eps_estimate") is not None
    ][:4]
    beats = sum(1 for h in hist if h["eps_actual"] > h["eps_estimate"])
    misses = sum(1 for h in hist if h["eps_actual"] < h["eps_estimate"])
    next_ev = ev.get("next_event")
    if not hist and not next_ev:
        return None
    return {
        "quarters_4": len(hist),
        "beats": beats,
        "misses": misses,
        "next_event": {"date": next_ev.get("date"), "quarter": next_ev.get("quarter")} if next_ev else None,
    }


_EXEC_ROLE_RE = re.compile(r"\b(ceo|cfo|coo|chief|president|chairman|founder|executive|consejero|director)\b", re.I)
_ANALYST_ROLE_RE = re.compile(r"\b(analyst|analista)\b", re.I)
_PUSHBACK_RE = re.compile(
    r"\b(risk|concern|pressure|slow|deceler|margin|compet|capex|why|challenge|headwind|churn|"
    r"question|riesgo|presion|margen|competencia|desacelera)\b",
    re.I,
)


def _load_transcripts(db: Session, company: Company, tenant_id: int | None) -> dict[str, Any] | None:
    if db is None or not hasattr(db, "scalars"):
        return None
    try:
        from app.core.tenancy import tenant_filters
        from app.models.entities import Transcript
        from app.services.transcript_turns import parse_speaker_turns

        q = select(Transcript).where(Transcript.company_id == company.id, *tenant_filters(db, Transcript))
        if type(tenant_id) is int and tenant_id > 0:
            q = q.where(Transcript.tenant_id == tenant_id)
        rows = db.scalars(q.order_by(Transcript.id.desc()).limit(2)).all()
    except Exception:  # noqa: BLE001
        return None
    if not rows:
        return None
    prepared: list[dict[str, str]] = []
    qa_pushback: list[dict[str, str]] = []
    title = rows[0].title or f"Conferencia {rows[0].period}"
    period = rows[0].period or ""
    for row in rows:
        turns = parse_speaker_turns(row.transcript_text or "")
        for idx, turn in enumerate(turns):
            speaker = str(turn.get("speaker") or "").strip()
            role = str(turn.get("role") or "").strip()
            text = " ".join(str(turn.get("text") or "").split())
            if len(text) < 60:
                continue
            if _ANALYST_ROLE_RE.search(role) or (_PUSHBACK_RE.search(text) and idx > 0 and role != "Operator"):
                if len(qa_pushback) < 4:
                    qa_pushback.append({
                        "document": row.title or title,
                        "speaker": speaker or "Analista",
                        "role": role,
                        "text": text[:600],
                    })
            elif _EXEC_ROLE_RE.search(role) and len(prepared) < 4:
                prepared.append({
                    "document": row.title or title,
                    "speaker": speaker or "Directivo",
                    "role": role,
                    "text": text[:600],
                })
    if not prepared and not qa_pushback:
        return None
    return {"title": title, "period": period, "prepared_remarks": prepared, "qa_pushback": qa_pushback}


def _load_arguments(db: Session, company: Company, today: date) -> list[dict[str, Any]]:
    if db is None or not hasattr(db, "scalars"):
        return []
    try:
        from app.services.thesis_argument_service import list_arguments

        return list_arguments(db, company.id, today)[:15]
    except Exception:  # noqa: BLE001
        return []


def _load_sotp(db: Session, company: Company, tenant_id: int | None) -> dict[str, Any] | None:
    if db is None or not hasattr(db, "scalars") or type(tenant_id) is not int or tenant_id <= 0:
        return None
    try:
        from app.services.user_sotp_service import UserSotpService

        read = UserSotpService().read(db, company, tenant_id, variant="agents")
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(read, Mapping) or not read.get("available") or read.get("variant") != "agents":
        return None
    res = read.get("result") or {}
    if not res:
        return None
    parts = [
        {"name": p.get("name"), "method": p.get("method"), "status": p.get("status")}
        for p in (res.get("parts") or [])[:10]
    ]
    narrative = (read.get("agents") or {}).get("narrative") or {}
    summary = (narrative.get("sections") or {}).get("resumen") if isinstance(narrative, Mapping) else None
    return {
        "value_per_share": res.get("value_per_share"),
        "currency": res.get("currency"),
        "parts": parts,
        "summary": str(summary)[:500] if summary else None,
    }


def insider_block(db: Session, company: Company, today: date) -> dict[str, Any] | None:
    """Resumen determinista de insiders (Form 4/5 de la SEC, #4751), o None si no hay datos."""
    try:
        from app.services.insider_summary import insider_summary

        s = insider_summary(db, company.ticker, as_of=today)
    except Exception as exc:  # noqa: BLE001 - sin insiders la tesis sigue y lo dice
        logger.info("thesis v2 insiders: %s", type(exc).__name__)
        return None
    return s if s.get("status") != "sin_datos" and s.get("windows") else None


def analyst_estimates(db: Session, company: Company, today: date) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(estimaciones por firma, métrica y año; precios objetivo) citadas de la prensa gratuita (#4753).
    Solo las vigentes; los precios objetivo de los últimos 12 meses, el último de cada firma."""
    from datetime import timedelta

    from app.models.declared_input_value import DeclaredInputValue

    out: list[dict[str, Any]] = []
    try:
        rows = db.scalars(select(DeclaredInputValue).where(
            DeclaredInputValue.company_id == company.id, DeclaredInputValue.method == "analyst",
            DeclaredInputValue.input_key.like("analyst.%"), DeclaredInputValue.superseded_at.is_(None))
            .order_by(DeclaredInputValue.input_key)).all()
    except Exception:  # noqa: BLE001
        rows = []
    for r in rows:
        meta = r.metadata_ or {}
        if r.base is None or meta.get("consensus"):
            continue
        est_ccy = (r.unit or meta.get("currency") or "").strip().upper()
        out.append({"firm": r.analyst_firm or meta.get("firm") or "", "metric": meta.get("metric") or r.input_key.split(".")[1],
                    "year": meta.get("year"), "value": float(r.base) / 1e6, "currency": est_ccy,
                    "as_of": r.as_of.isoformat() if r.as_of else "",
                    "url": r.source_url, "quote": r.source_quote})
    targets: dict[str, dict[str, Any]] = {}
    try:
        from app.models import AnalystNote

        notes = db.scalars(select(AnalystNote).where(
            AnalystNote.ticker == company.ticker, AnalystNote.pt_new.is_not(None),
            AnalystNote.note_date >= today - timedelta(days=365)).order_by(AnalystNote.note_date)).all()
    except Exception:  # noqa: BLE001
        notes = []
    for n in notes:
        targets[n.firm] = {"firm": n.firm, "target": float(n.pt_new), "currency": n.currency or "",
                           "date": n.note_date.isoformat(), "url": n.source_url}
    return out, sorted(targets.values(), key=lambda x: x["target"])


def build_context(db: Session, company: Company, *, today: date, tenant_id: int | None = None,
                  probability_choice: str | None = None) -> ThesisContext:
    from app.services.shareholder_irr_service import value_company

    val = value_company(db, company, today=today, probability_choice=probability_choice)
    val.setdefault("as_of", today.isoformat())
    name = display_name(company.name or company.ticker)
    if val.get("status") not in ("ok", "not_meaningful"):
        return ThesisContext(company.ticker, name, val, [], [], [], None, [])
    points = _point_by_year(db, company, ("total_equity", "total_debt", "cash_and_equivalents",
                                        "short_term_investments", "operating_lease_liabilities"))
    hist = history_rows(val["citations"], val["starting_point"]["basis"], points,
                        val["starting_point"].get("earnings_label") or "")
    peers = peer_rows(db, company, val, today)
    switches = kill_switches(val, hist)
    ig = None
    if val.get("discount_rate") and val.get("scenarios"):
        from app.valuation import shareholder_irr as engine

        sp = engine.StartingPoint(**{k: val["starting_point"][k] for k in engine.StartingPoint.__dataclass_fields__})
        d = engine.Drivers(**val["scenarios"]["base"]["drivers"])
        ig = implied_growth(sp, d, float(val["discount_rate"]))
    sp = val["starting_point"]
    kind = str((val.get("method") or {}).get("kind") or "operating")
    tid = tenant_id if tenant_id is not None else (db.info.get("tenant_id") if hasattr(db, "info") else None)
    tid_int = tid if type(tid) is int else None
    debt_leases = _load_debt_leases(db, company, today)
    margin_trend = _load_margin_trend(db, company, today)
    if margin_trend:
        by_year: dict[int, Mapping[str, Any]] = {}
        for item in margin_trend.get("series") or []:
            try:
                y = int(str(item.get("date") or "")[:4])
            except ValueError:
                continue
            by_year[y] = item.get("margins") or {}
        for row in hist:
            ms = by_year.get(int(row["year"])) or {}
            gm = (ms.get("gross_margin") or {}).get("pct")
            gm_pp = (ms.get("gross_margin") or {}).get("change_pp")
            om_pp = (ms.get("operating_margin") or {}).get("change_pp")
            row["gross_margin"] = (gm / 100.0) if gm is not None else None
            row["gross_margin_change_pp"] = (gm_pp / 100.0) if gm_pp is not None else None
            row["op_margin_change_pp"] = (om_pp / 100.0) if om_pp is not None else None
    non_recurring = _load_non_recurring(db, company, today)
    moat, profile = _load_moat(db, company)
    institutional = _load_institutional(db, company)
    own_cons = _load_own_consensus(db, company, tid_int, today)
    company_events = _load_company_events(db, company)
    transcripts = _load_transcripts(db, company, tid_int)
    arguments = _load_arguments(db, company, today)
    sotp = _load_sotp(db, company, tid_int)

    optional = {}
    has_high_leverage = (
        sp.get("ebitda")
        and sp.get("net_debt", 0) > 0
        and sp["net_debt"] / sp["ebitda"] > 1.0
    )
    has_leases = (sp.get("leases") or 0) > 0 or bool((debt_leases or {}).get("operating_lease_liabilities"))
    if kind == "real_estate":
        optional["deuda_balance"] = "inmobiliaria (REIT): apalancamiento, vencimientos y cobertura sobre FFO"
    elif kind in ("bank", "insurer"):
        optional["deuda_balance"] = "entidad financiera: solvencia, capital regulatorio y estructura del balance"
    elif sp.get("basis") == "ev_ebitda" and has_high_leverage:
        optional["deuda_balance"] = "deuda neta (con arrendamientos) superior a una vez el EBITDA"
    elif has_high_leverage or has_leases:
        optional["deuda_balance"] = (
            "deuda neta (con arrendamientos) superior a una vez el EBITDA"
            if has_high_leverage
            else "arrendamientos operativos en el balance"
        )
    passages = evidence_passages(db, company, tenant_id)
    guidance = company_guidance_rows(db, company)
    if guidance:
        optional["consenso_guia"] = "la empresa da previsiones citadas en sus notas de resultados"
    switches += estimate_switches(guidance, sp.get("currency") or "", (val.get("citations") or {}).get("annual"))
    insiders = insider_block(db, company, today)
    analysts, targets = analyst_estimates(db, company, today)
    targets_converted: list[dict[str, Any]] | None = None
    if targets:
        from app.valuation.currency import resolve_fx

        def _rate(src: str, dst: str) -> float | None:
            quote = resolve_fx(db, src, dst, today)
            return quote.rate if quote is not None else None

        converted_list, n_converted = convert_targets_to_dominant(targets, _rate)
        if n_converted:
            targets_converted = converted_list
    if (analysts or targets or own_cons or company_events) and "consenso_guia" not in optional:
        optional["consenso_guia"] = "hay estimaciones de analistas citadas de la prensa"
    experts = None
    try:
        from app.services.expert_team.thesis_v2_experts import expert_block

        experts = expert_block(db, company, tid_int)
    except Exception as exc:  # noqa: BLE001 - sin el equipo la tesis sigue, pero se registra
        logger.warning("tesis v2 %s: no se pudo leer el trabajo del equipo de expertos (%s)", company.ticker,
                       type(exc).__name__)
    try:
        from app.services.official_catalysts import catalysts_for

        catalysts = catalysts_for(db, company, today=today)
    except Exception as exc:  # noqa: BLE001 - sin catalizadores la tesis sigue
        logger.info("tesis v2 %s catalizadores: %s", company.ticker, type(exc).__name__)
        catalysts = []
    return ThesisContext(
        company.ticker, name, val, hist, peers, switches, ig, passages, optional, guidance,
        getattr(company, "cik", None), insiders, analysts, targets, experts, catalysts,
        price_targets_converted=targets_converted,
        moat=moat, non_recurring=non_recurring, margin_trend=margin_trend,
        debt_leases=debt_leases, own_consensus=own_cons, institutional=institutional,
        company_events=company_events, transcripts=transcripts, arguments=arguments,
        sotp=sotp, profile=profile,
    )


def display_name(name: str) -> str:
    """Nombre legible: sin el sufijo de estado de EDGAR («BROOKFIELD Corp /ON/» → «BROOKFIELD Corp»)."""
    return re.sub(r"\s*/[A-Z]{2,3}/\s*$", "", name or "").strip() or name


def company_guidance_rows(db: Session, company: Company) -> list[dict[str, Any]]:
    """La guía que la empresa da en sus notas de resultados (``company_guidance``), con su frase y su URL."""
    from app.services.company_guidance import read_company_guidance_rows

    rows = sorted(read_company_guidance_rows(db, company.id, current_only=True), key=lambda r: r.input_key)
    out = []
    for r in rows:
        meta = r.metadata_ or {}
        out.append({"key": r.input_key, "metric": meta.get("metric") or r.input_key.split(".")[1],
                    "period": meta.get("period") or r.input_key.split(".")[-1], "unit": r.unit,
                    "low": float(r.low) if r.low is not None else None, "base": float(r.base),
                    "high": float(r.high) if r.high is not None else None, "url": r.source_url,
                    "quote": (r.source_quote or "")[:400], "as_of": r.as_of.isoformat() if r.as_of else None,
                    "document": meta.get("document_title")})
    return out


def guidance_currency(g: Mapping[str, Any]) -> str:
    """Divisa de una guía según su unidad («EUR», «USD/share»); «» si la fuente no la da."""
    return str(g.get("unit") or "").split("/")[0].strip().upper()


def _guidance_value(g: Mapping[str, Any], value: float | None) -> str:
    if value is None:
        return "N/D"
    unit = str(g.get("unit") or "")
    ccy = guidance_currency(g)
    if not ccy:  # sin divisa en la fuente: la cifra, sin inventarle una (antes salía en USD)
        per_share = unit.endswith("/share")
        return f"{_es(value if per_share else value / 1e6, 2 if per_share else 0)}{'' if per_share else ' M'} (sin divisa en la fuente)"
    if unit.endswith("/share"):
        return money(value, ccy)
    return millions(value / 1e6, ccy)


# --------------------------------------------------------------------------------------------- marcadores

def thesis_markers(ctx: ThesisContext) -> dict[str, str]:
    val = ctx.valuation
    sp = val["starting_point"]
    ccy = sp["currency"]
    m: dict[str, str] = {
        "empresa": ctx.company, "ticker": ctx.ticker, "fecha": str(val.get("as_of") or ""),
        "punto.precio": money(sp["price"], ccy), "punto.acciones": shares(sp["shares_diluted"]),
        "punto.capitalizacion": millions(sp["market_cap"], ccy), "punto.deuda_neta": millions(sp["net_debt"], ccy),
        "punto.caja": millions(sp["cash"], ccy), "punto.deuda": millions(sp["debt"], ccy),
        "punto.arrendamientos": millions(sp["leases"], ccy), "punto.hibridos": millions(sp["hybrids"], ccy),
        "punto.minoritarios": millions(sp["minorities"], ccy), "punto.ev": millions(sp["enterprise_value"], ccy),
        "punto.multiplo": times(sp["multiple"]), "punto.ingresos": millions(sp["revenue"], ccy),
        "punto.ebitda": millions(sp["ebitda"], ccy), "punto.beneficio": millions(sp["net_income"], ccy),
        "punto.margen": pct(sp["margin"]),
        "tasa.coste_capital": pct(val.get("discount_rate")),
    }
    meth = val.get("method") or {}
    lab = basis_labels(sp)
    m |= {"metodo.tipo": KIND_LABELS.get(str(meth.get("kind") or "operating"), "empresa operativa"),
          "metodo.regla": str(meth.get("kind_method") or ""), "metodo.motivo_tipo": str(meth.get("kind_reason") or ""),
          "metodo.multiplo": lab["multiple"]}
    if sp.get("basis") == "pb":
        m["punto.valor_contable"] = millions(sp["revenue"], ccy)
        m["punto.roe"] = pct(sp.get("margin"))
        m["punto.vc_accion"] = money(sp["revenue"] / sp["shares_diluted"] if sp.get("shares_diluted") else None, ccy)
        nav = (val.get("citations") or {}).get("nav") or {}
        if nav:  # holding sin ingresos valorada por su NAV (shareholder_irr_service.nav_from_filing)
            m["punto.nav_accion"] = money(nav.get("nav_per_share"), ccy)
            m["punto.nav_descuento"] = pct(nav.get("discount"), signed=True)
            if nav.get("listing_currency") and nav.get("listing_currency") != ccy:
                m["punto.nav_accion_cotizacion"] = money(nav.get("nav_per_share_listing"), nav["listing_currency"])
    if sp.get("earnings_label") == "FFO":
        m["punto.ffo"] = millions(sp["net_income"], ccy)
        m["punto.ffo_accion"] = money(sp["net_income"] / sp["shares_diluted"] if sp.get("shares_diluted") else None, ccy)
    rw = _runway_inputs(val)
    if rw:
        m |= {"caja.caja": millions(rw.get("cash"), ccy), "caja.consumo": millions(rw.get("burn"), ccy),
              "caja.meses": _runway_text(rw, "months"),
              "caja.dilucion": pct(rw.get("dilution_cagr"), signed=True), "caja.ev_caja": times(rw.get("ev_to_cash")),
              "caja.ev_ingresos": times(rw.get("ev_to_revenue")), "caja.ejercicio": str(rw.get("year") or "")}
    pre = val.get("pre_revenue") or {}
    if pre and not pre.get("error"):
        m["caja.trimestres"] = _runway_text(rw, "quarters")
        stats = pre.get("peer_stats") or {}
        m["preing.ev_ventas_mediana"] = times(stats.get("median")) if stats else "N/D"
        m["preing.ano_salida"] = str(((pre.get("scenarios") or {}).get("base") or {}).get("year")
                                     or (pre.get("revenue_anchor") or {}).get("year") or "N/D")
        for k, row in (pre.get("scenarios") or {}).items():
            m[f"preing.{k}.tir"] = _scenario_text(row)
            m[f"preing.{k}.dilucion"] = pct(row.get("dilution"), signed=True) if row.get("dilution") is not None else "N/D"
            m[f"preing.{k}.ingresos"] = millions(row.get("revenue"), ccy) if row.get("revenue") is not None else "N/D"
    _insider_markers(m, ctx)
    if val.get("status") == "not_meaningful":
        m["valoracion.motivo"] = str(val.get("reason") or "")
        _history_markers(m, ctx, ccy)
        return m
    m |= {
        "pond.tir5": pct(val["weighted"].get("5")), "pond.tir10": pct(val["weighted"].get("10")),
        "pond.valor": money(val.get("weighted_value_per_share"), ccy),
        "base.tir10_multiplo_congelado": pct(val.get("base_frozen_multiple_irr_10")),
        "descuenta.crecimiento": pct(ctx.implied_growth),
        "descuenta.percentil": implied_percentile(
            ctx.implied_growth, ((val.get("trace") or {}).get("crecimiento") or {}).get("tasa_base")) or "N/D",
    }
    tr = val["trace"]
    mult = tr["multiplo"]
    m["comparables.mediana"] = times(mult.get("mediana_comparables"))
    m["comparables.n"] = str(mult.get("n_comparables"))
    if mult.get("mediana_comparables") and sp.get("multiple"):
        m["comparables.descuento"] = pct(sp["multiple"] / mult["mediana_comparables"] - 1, signed=True)
    cr = tr["crecimiento"]
    m["historico.crecimiento"] = pct(cr.get("historico_total"))
    m["historico.crecimiento_organico"] = pct(cr.get("historico_organico"))
    m["historico.crecimiento_comprado"] = pct(cr.get("comprado"))
    br = cr.get("tasa_base") or {}
    m["tasa_base.tramo"] = str(cr.get("tramo_tasa_base") or "N/D")
    for q in ("p25", "p50", "p75"):
        m[f"tasa_base.{q}"] = pct(br.get(q))
    m["tasa_base.n"] = str(br.get("n", "N/D"))
    rep = tr["reparto"]
    m["reparto.dividendo"] = pct(rep["dividendo"], 0)
    m["reparto.recompras"] = pct(rep["recompras"], 0)
    m["reparto.deuda"] = pct(rep["deuda"], 0)
    m["mna.gasto"] = pct(tr["mna"]["gasto_pct_ingresos"])
    for k, label in (("bear", "bajista"), ("base", "base"), ("bull", "alcista")):
        s = val["scenarios"][k]
        d = s["drivers"]
        p = f"esc.{k}"
        m[f"{p}.nombre"] = label
        m[f"{p}.probabilidad"] = pct(val["probabilities"]["values"][k], 0)
        m[f"{p}.crecimiento"] = pct(d["organic_growth"])
        m[f"{p}.crecimiento_tardio"] = pct(d["organic_growth_late"])
        m[f"{p}.margen"] = pct(d["margin_target"])
        m[f"{p}.conversion"] = pct(d["cash_conversion"], 0)
        m[f"{p}.mna"] = pct(d["mna_spend_pct_revenue"])
        m[f"{p}.multiplo"] = times(d["exit_multiple"])
        for n in ("5", "10"):
            h = s["horizons"][n]
            m[f"{p}.tir{n}"] = pct(h["irr"])
            m[f"{p}.precio{n}"] = money(h["exit_price"], ccy)
            for comp, v in h["components"].items():
                m[f"{p}.d{n}.{comp}"] = pp(v)
        m[f"{p}.valor"] = money((val.get("value_per_share") or {}).get(k), ccy)
    _history_markers(m, ctx, ccy)
    for i, p in enumerate(ctx.peers, start=1):
        m[f"peer.{i}.nombre"] = f"{p.get('name') or p['ticker']} ({p['ticker']})"
        m[f"peer.{i}.multiplo"] = times(p.get("multiple"))
        m[f"peer.{i}.margen"] = pct(p.get("margin"))
    for i, s in enumerate(ctx.switches, start=1):
        # En la prosa el operador sobra («por debajo del −1,7 %»); la tabla lo conserva.
        m[f"vigilar.{i}.umbral"] = re.sub(r"^[<>≤≥]=?\s*", "", s["threshold"])
        m[f"vigilar.{i}.actual"] = s["current"]
    for i, g in enumerate(ctx.guidance, start=1):
        m[f"guia.{i}.metrica"] = f"{g['metric']} {g['period']}"
        m[f"guia.{i}.base"] = _guidance_value(g, g["base"])
        m[f"guia.{i}.bajo"] = _guidance_value(g, g["low"])
        m[f"guia.{i}.alto"] = _guidance_value(g, g["high"])
    m |= expert_markers(ctx.experts)
    _extra_markers(m, ctx, ccy)
    return m


def _extra_markers(m: dict[str, str], ctx: ThesisContext, ccy: str) -> None:
    """Marcadores de deuda/arrendamientos, margen bruto/pp, eventos 4T, no recurrentes, consenso propio, 13F y SOTP."""
    dl = ctx.debt_leases or {}
    if dl.get("status") == "OFICIAL":
        dl_ccy = str(dl.get("unit") or ccy)
        # Un hueco no es un cero: sin cifra oficial no hay marcador (antes
        # ``or 0.0`` convertía la ausencia en «0 M» dentro de la tesis).
        if dl.get("net_debt_ex_operating_leases") is not None:
            m["deuda.neta_sin_alquileres"] = millions(float(dl["net_debt_ex_operating_leases"]) / 1e6, dl_ccy)
        if dl.get("operating_lease_liabilities") is not None:
            m["deuda.arrendamientos_op"] = millions(float(dl["operating_lease_liabilities"]) / 1e6, dl_ccy)
        if dl.get("net_debt_with_operating_leases") is not None:
            m["deuda.neta_con_alquileres"] = millions(float(dl["net_debt_with_operating_leases"]) / 1e6, dl_ccy)

    mt = ctx.margin_trend or {}
    series = mt.get("series") or []
    if series:
        latest_m = (series[0].get("margins") or {})
        gm = latest_m.get("gross_margin") or {}
        om = latest_m.get("operating_margin") or {}
        if gm.get("pct") is not None:
            m["margen_bruto.ultimo"] = pct(float(gm["pct"]) / 100.0)
        if gm.get("change_pp") is not None:
            m["margen_bruto.cambio_pp"] = pp(float(gm["change_pp"]) / 100.0)
        if om.get("change_pp") is not None:
            m["margen_op.cambio_pp"] = pp(float(om["change_pp"]) / 100.0)

    nr = ctx.non_recurring or {}
    for i, item in enumerate(nr.get("items") or [], start=1):
        it_ccy = str(item.get("unit") or ccy)
        m[f"no_recurrente.{i}.importe"] = millions(float(item["amount"]) / 1e6, it_ccy)
        if item.get("pct_of_net_income") is not None:
            m[f"no_recurrente.{i}.pct_beneficio"] = pct(float(item["pct_of_net_income"]) / 100.0)

    oc = ctx.own_consensus or {}
    for i, cell in enumerate(oc.get("cells") or [], start=1):
        metric = str(cell.get("metric") or "")
        period = str(cell.get("period") or "")
        k = f"consenso.{metric}.{period}"
        if cell.get("mid") is not None:
            if metric == "eps":
                m[f"{k}.medio"] = money(float(cell["mid"]), ccy)
            else:
                m[f"{k}.medio"] = millions(float(cell["mid"]) / 1e6, ccy)
        conf = cell.get("confidence") or {}
        if conf.get("level"):
            m[f"{k}.confianza"] = str(conf["level"])

    ev = ctx.company_events or {}
    if ev.get("quarters_4"):
        m["eventos.racha_bpa"] = f"{ev.get('beats', 0)} superaciones y {ev.get('misses', 0)} por debajo en {ev['quarters_4']} trimestres"
    if (ev.get("next_event") or {}).get("date"):
        m["eventos.proximo_resultado"] = str(ev["next_event"]["date"])

    inst = (ctx.institutional or {}).get("13f") or {}
    if inst.get("holders_count") is not None:
        m["institucionales.n"] = str(inst["holders_count"])
    if inst.get("new_positions_count") is not None:
        m["institucionales.nuevas"] = str(inst["new_positions_count"])
    nport = (ctx.institutional or {}).get("nport") or {}
    if nport.get("funds_count") is not None:
        m["fondos_etf.n"] = str(nport["funds_count"])

    sotp = ctx.sotp or {}
    if sotp.get("value_per_share") is not None:
        m["sotp.valor_accion"] = money(float(sotp["value_per_share"]), str(sotp.get("currency") or ccy))


def _usd_millions(v: float | None) -> str:
    """Importe de insiders (dólares) en millones con un decimal: 2.700.000 → «2,7 M$»."""
    return "N/D" if v is None else f"{_es(v / 1e6, 1)} M$"


def _insider_markers(m: dict[str, str], ctx: ThesisContext) -> None:
    """Insiders (Form 4, #4751) y estimaciones citadas de analistas (#4753) como marcadores."""
    # Sin divisa declarada por la valoración no se inventa una: las estimaciones
    # sin divisa propia quedan agrupadas como «sin divisa», nunca como USD.
    default_ccy = str((ctx.valuation.get("starting_point") or {}).get("currency") or "")
    s = ctx.insiders or {}
    for w in s.get("windows") or []:
        n = {90: "3m", 180: "6m", 365: "12m"}.get(int(w.get("days") or 0))
        if not n:
            continue
        m[f"insiders.{n}.compras"] = str(w["buys"]["trades"])
        m[f"insiders.{n}.compras_valor"] = _usd_millions(w["buys"]["value"])
        m[f"insiders.{n}.ventas"] = str(w["sells"]["trades"])
        m[f"insiders.{n}.ventas_valor"] = _usd_millions(w["sells"]["value"])
        m[f"insiders.{n}.ventas_plan"] = str(w["sells"]["planned_10b5_1"])
        m[f"insiders.{n}.neto"] = _usd_millions(w["net_value"])
    if s:
        m["insiders.compras_grupo"] = str(len(s.get("clusters") or []))
        late = s.get("late") or {}
        m["insiders.form4"] = str(late.get("filings", 0))
        m["insiders.tarde"] = str(late.get("late", 0))
    stats_targets = ctx.price_targets_converted or ctx.price_targets
    if stats_targets:
        ccy, vals, apart = price_target_stats(stats_targets)
        n_conv = sum(1 for p in stats_targets if p.get("converted_from"))
        notes = ([apart] if apart else []) + (
            [f"{n_conv} convertidos a {ccy} con el tipo del día"] if n_conv else []
        )
        m["analistas.firmas_precio"] = str(len(vals)) + (f" (sin mezclar divisas a ciegas: {', '.join(notes)})" if notes else "")
        m["analistas.precio_min"] = money(min(vals), ccy) if vals else "N/D"
        m["analistas.precio_mediana"] = money(statistics.median(vals), ccy) if vals else "N/D"
        m["analistas.precio_max"] = money(max(vals), ccy) if vals else "N/D"
    by: dict[tuple[str, int], list[tuple[float, str]]] = {}
    for a in ctx.analysts:
        if a.get("year"):
            est_ccy = str(a.get("currency") or "").strip().upper() or default_ccy
            by.setdefault((str(a["metric"]), int(a["year"])), []).append((float(a["value"]), est_ccy))
    for (metric, year), pairs in sorted(by.items()):
        ccy_counts: dict[str, int] = {}
        for _val, est_ccy in pairs:
            ccy_counts[est_ccy] = ccy_counts.get(est_ccy, 0) + 1
        dominant_ccy = max(sorted(ccy_counts), key=lambda c: ccy_counts[c])
        vals = [val for val, est_ccy in pairs if est_ccy == dominant_ccy]
        k = f"analistas.{metric}.{year}"
        m[f"{k}.n"] = str(len(vals))
        if dominant_ccy:
            m[f"{k}.mediana"] = millions(statistics.median(vals), dominant_ccy)
            if len(vals) > 1:
                m[f"{k}.min"], m[f"{k}.max"] = millions(min(vals), dominant_ccy), millions(max(vals), dominant_ccy)
        else:
            m[f"{k}.mediana"] = f"{_es(statistics.median(vals), 0)} (sin divisa en la fuente)"


def _history_markers(m: dict[str, str], ctx: ThesisContext, ccy: str) -> None:
    for i, row in enumerate(ctx.history[-10:]):
        y = row["year"]
        m[f"hist.{y}.ingresos"] = millions(row["revenue"], ccy)
        m[f"hist.{y}.crecimiento"] = pct(row["growth"], signed=True)
        m[f"hist.{y}.margen"] = pct(row["margin"])
        if row.get("gross_margin") is not None:
            m[f"hist.{y}.margen_bruto"] = pct(row["gross_margin"])
        if row.get("op_margin_change_pp") is not None:
            m[f"hist.{y}.margen_op_pp"] = pp(row["op_margin_change_pp"])
        m[f"hist.{y}.fcf"] = millions(row["fcf"], ccy)
        m[f"hist.{y}.conversion"] = pct(row["conversion"], 0)
        m[f"hist.{y}.roic"] = pct(row["roic"])
        _ = i
    if ctx.history:
        first, last = ctx.history[0], ctx.history[-1]
        m["hist.primer_ano"], m["hist.ultimo_ano"] = str(first["year"]), str(last["year"])
        if first.get("revenue") and last.get("revenue") and last["year"] > first["year"]:
            m["hist.tcac_ingresos"] = pct((last["revenue"] / first["revenue"]) ** (1 / (last["year"] - first["year"])) - 1)
        if first.get("shares") and last.get("shares") and last["year"] > first["year"]:
            m["hist.tcac_acciones"] = pct((last["shares"] / first["shares"]) ** (1 / (last["year"] - first["year"])) - 1, signed=True)
        fps = [r for r in ctx.history if r.get("fcf_per_share")]
        if len(fps) >= 2 and fps[0]["fcf_per_share"] > 0 and fps[-1]["fcf_per_share"] > 0:
            m["hist.tcac_fcf_accion"] = pct((fps[-1]["fcf_per_share"] / fps[0]["fcf_per_share"]) ** (1 / (fps[-1]["year"] - fps[0]["year"])) - 1)
        tot = {k: sum(r.get(k) or 0.0 for r in ctx.history[-5:]) for k in ("dividends", "buybacks", "acquisitions", "fcf")}
        for k, name in (("dividends", "dividendos"), ("buybacks", "recompras"), ("acquisitions", "adquisiciones"), ("fcf", "fcf")):
            m[f"capital.5a.{name}"] = millions(tot[k], ccy)


def marker_catalog(ctx: ThesisContext) -> list[dict[str, str]]:
    return [{"marker": "{{" + k + "}}", "value": v} for k, v in thesis_markers(ctx).items()]


def source_link(cite: Any, cik: str | None) -> str | None:
    """Enlace de un clic al documento de donde sale la cifra: el filing de EDGAR por su accession (el ancla
    al hecho etiquetado llegará con fuentes-1, P4) o la URL https que trae la cita (ESEF, NSM, web)."""
    if not isinstance(cite, Mapping):
        return None
    acc = str(cite.get("accession") or "")
    if cite.get("source_type") == "SEC" and acc and cik and str(cik).strip().isdigit():
        return f"https://www.sec.gov/Archives/edgar/data/{int(str(cik).strip())}/{acc.replace('-', '')}/"
    url = str(cite.get("url") or "")
    return url if url.startswith("https://") and "browse-edgar" not in url else None


def plausible_guidance(g: Mapping[str, Any], annual: Mapping[str, Any] | None) -> bool:
    """Guía anual frente al último dato anual de la misma métrica: entre la mitad y el doble."""
    if not str(g.get("period") or "").startswith("fy") or not annual:
        return True
    metric = "eps_diluted" if g.get("metric") == "eps" else str(g.get("metric"))
    years = annual.get(metric) or {}
    if not years:
        return True
    last = years[max(years, key=lambda y: int(y))]
    actual = last.get("value") if isinstance(last, Mapping) else None
    if not actual or not g.get("base"):
        return True
    ratio = float(g["base"]) / float(actual)
    return 0.5 <= ratio <= 2.0


def implied_percentile(value: float | None, rate: Mapping[str, Any] | None) -> str | None:
    """Dónde cae el crecimiento implícito dentro de la distribución medida de su tramo (p25/p50/p75)."""
    if value is None or not rate or any(rate.get(q) is None for q in ("p25", "p50", "p75")):
        return None
    p25, p50, p75 = float(rate["p25"]), float(rate["p50"]), float(rate["p75"])
    if value < p25:
        return "por debajo del percentil 25"
    if value <= p50:
        return "entre los percentiles 25 y 50"
    if value <= p75:
        return "entre los percentiles 50 y 75"
    return "por encima del percentil 75"


def assumption_rows(val: Mapping[str, Any]) -> list[list[str]]:
    """Cada supuesto con su fuente y su confianza (alta: dato de la empresa; media: regla con historia
    suficiente; baja: regla sin historia o sin comparables)."""
    tr = val.get("trace") or {}
    sc = val.get("scenarios") or {}
    cr, mult, mna = tr.get("crecimiento") or {}, tr.get("multiplo") or {}, tr.get("mna") or {}

    def vals(key: str, fmt) -> list[str]:
        return [fmt((sc.get(k) or {}).get("drivers", {}).get(key)) for k in ("bear", "base", "bull")]

    rate = cr.get("tasa_base") or {}
    guide = cr.get("guia")
    years = int(cr.get("anos_historico") or 0)
    if guide:
        g_src, g_conf = f"guía de ingresos de la empresa ({guide.get('as_of') or 's/f'}) el año 1; luego la regla", "alta"
    elif years >= 3:
        g_src = (f"½ crecimiento orgánico histórico ({pct(cr.get('historico_organico'))}, {years} años) + ½ mediana "
                 f"de la tasa base del tramo {cr.get('tramo_tasa_base')} (n = {rate.get('n', 'N/D')}); bajista = "
                 "percentil 25 de la tasa base")
        g_conf = "media"
    else:
        g_src, g_conf = f"tasa base del tramo {cr.get('tramo_tasa_base')} (historia insuficiente)", "baja"
    n_peers = int(mult.get("n_comparables") or 0)
    rows = [
        ["Crecimiento orgánico años 1–5", *vals("organic_growth", pct), g_src, g_conf],
        ["Crecimiento orgánico años 6–10", *vals("organic_growth_late", pct),
         "se desvanece hacia la tasa base del tramo", "media" if years >= 3 else "baja"],
        ["Margen objetivo", *vals("margin_target", pct),
         (f"mínimo / mediana / máximo del ciclo ({len((tr.get('margen') or {}).get('ultimos') or [])} ejercicios)"
          if (tr.get("margen") or {}).get("ciclico")
          else "mínimo / mediana / máximo de los 3 últimos ejercicios"),
         "alta" if len((tr.get("margen") or {}).get("ultimos") or []) >= 3 else "baja"],
        ["Conversión de caja", *vals("cash_conversion", lambda x: pct(x, 0)),
         "mínimo / mediana / máximo de los 3 últimos ejercicios",
         "alta" if len((tr.get("conversion") or {}).get("ultimos") or []) >= 3 else "baja"],
        ["Gasto en M&A (% de ingresos)", *vals("mna_spend_pct_revenue", pct), "media histórica de adquisiciones",
         "media" if mna.get("gasto_pct_ingresos") else "baja"],
        ["Múltiplo de salida", *vals("exit_multiple", times),
         (f"media del propio y la mediana de {n_peers} comparables" if n_peers >= 3
          else f"propio × 0,8 / 1 / 1,2 ({mult.get('por_que') or 'menos de 3 comparables'})"),
         "media" if n_peers >= 3 else "baja"],
    ]
    return rows


def estimate_switches(guidance: Sequence[Mapping[str, Any]], ccy: str,
                      annual: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """Kill switches sobre estimaciones: el dato real por debajo del bajo de la guía de la empresa (o un 5 %
    por debajo del punto medio si no da rango). Se comprueban cuando se publica el resultado del periodo.
    Una guía anual a más de la mitad o el doble del último dato anual de la misma métrica no se usa: lo más
    probable es que la frase hable de otra cosa (un segmento, un trimestre)."""
    out = []
    for g in guidance:
        if g.get("metric") in ("capex",):
            continue  # más capex no es una mala noticia por sí mismo
        if not plausible_guidance(g, annual):
            continue
        low = g.get("low") if g.get("low") is not None else (g["base"] * 0.95 if g.get("base") else None)
        if low is None:
            continue
        g_ccy = guidance_currency(g)
        comparable = bool(g_ccy) and (not ccy or g_ccy == ccy.upper())
        out.append({"key": f"guia.{g['metric']}.{g['period']}", "metric": f"{g['metric']} {g['period']} frente a la guía",
                    "threshold": f"< {_guidance_value(g, low)}",
                    "current": "pendiente de publicar" if comparable else
                               (f"no comparable: guía en {g_ccy}, informes en {ccy}" if g_ccy
                                else f"no comparable: la guía no dice su divisa (informes en {ccy})"),
                    "status": "pendiente" if comparable else "no_comparable",
                    "action": "revisar la credibilidad de la dirección",
                    "why": "la empresa no cumple lo que ella misma anunció" + ("" if g.get("low") is not None
                                                                              else " (sin rango: 5 % bajo el punto medio)")})
    return out



def _scenario_text(row: Mapping[str, Any]) -> str:
    return pct(row.get("irr"), signed=True) if row.get("irr") is not None else f"N/D ({row.get('missing') or 'sin dato'})"


def _anchor_trio(anchor: Mapping[str, Any], ccy: str) -> str:
    """Ingresos del ancla por escenario (sin rango en la fuente, ±50 %), antes de prolongar hasta la salida."""
    from app.valuation.pre_revenue_irr import REVENUE_SPREAD

    base = float(anchor.get("base") or 0)
    low = anchor.get("low") if anchor.get("low") is not None else base * (1 - REVENUE_SPREAD)
    high = anchor.get("high") if anchor.get("high") is not None else base * (1 + REVENUE_SPREAD)
    return " / ".join(millions(v, ccy) for v in (low, base, high))


def pre_revenue_rows(note: dict[str, Any], val: Mapping[str, Any], ccy: str) -> None:
    """Filas de la ruta de preingresos (runway en trimestres, dilución proyectada y TIR por escenario) en el
    bloque de caja de la ficha. Cada fila con su fórmula o su fuente; un escenario sin input es N/D con su motivo."""
    pre = val.get("pre_revenue") or {}
    if not pre or pre.get("error") or not note.get("rows") or len(note.get("head") or []) != 3:
        return
    f = pre.get("formulas") or {}
    rw = _runway_inputs(val)
    scen = pre.get("scenarios") or {}
    keys = ("bear", "base", "bull")
    anchor = pre.get("revenue_anchor") or {}
    stats = pre.get("peer_stats") or {}

    def trio(field: str, fmt: Any) -> str:
        vals = [(scen.get(k) or {}).get(field) for k in keys]
        return " / ".join(fmt(v) if v is not None else "N/D" for v in vals)

    anchor_src = anchor.get("label") or ""
    cite = anchor.get("cite") or {}
    if cite.get("as_of"):
        anchor_src += f" ({cite['as_of']})"
    rows: list[tuple[list[str], Any]] = [
        (["Runway (trimestres)", _runway_text(rw, "quarters", unit=False), f.get("runway", "")], None),
        (["Dilución proyectada hasta el break-even (bajista / base / alcista)",
          trio("dilution", lambda v: pct(v, signed=True)), f.get("dilucion_proyectada", "")], None),
        ([f"Ingresos {anchor.get('year') or ''} (bajista / base / alcista)".replace("  ", " "),
          (_anchor_trio(anchor, ccy) if anchor.get("base") else trio("revenue", lambda v: millions(v, ccy)))
          if anchor else f"N/D ({pre.get('revenue_anchor_missing') or ''})",
          anchor_src or f.get("ingresos", "")], cite.get("url")),
    ]
    exits = [(scen.get(k) or {}) for k in keys]
    if anchor and any(r.get("year") and r.get("year") != anchor.get("year") for r in exits):
        fade = ((scen.get("base") or {}).get("exit") or {}).get("fade") or ""
        rows.append(([f"Ingresos al año de salida {'/'.join(str(r.get('year') or 'N/D') for r in exits)} (bajista / base / alcista)",
                      trio("revenue", lambda v: millions(v, ccy)), f"{fade}; {f.get('salida', '')}".strip("; ")], None))
    rows += [

        (["EV/ventas de comparables maduros (p25 / mediana / p75)",
          " / ".join(times(stats.get(k)) for k in ("p25", "median", "p75")) if stats else
          f"N/D ({pre.get('peers_missing') or ''})",
          f"{int(stats.get('n') or 0)} comparables; capa: {pre.get('peer_layer') or 'ninguna'}; {f.get('multiplo', '')}"
          + "".join(f"; {x.get('name') or x.get('ticker')}: {x.get('motivo')}" for x in pre.get("peers_excluded") or [])],
         None),
    ]
    for k in keys:
        row = scen.get(k) or {}
        rows.append(([f"TIR anual {str(row.get('label') or k).lower()} hasta {row.get('year') or anchor.get('year') or 'T'}",
                      _scenario_text(row), f.get("tir", "")], None))
    note["title"] = str(note.get("title") or "").replace("Caja, consumo y dilución", "Caja, consumo, dilución y TIR por escenarios")
    note["rows"] = list(note["rows"]) + [r for r, _ in rows]
    if note.get("links") is not None:
        note["links"] = list(note["links"]) + [source_link({"url": u}, None) if u else None for _, u in rows]


def _pre_revenue_partida(t: dict[str, Any], val: Mapping[str, Any]) -> None:
    """En una empresa preingresos la mediana de comparables del punto de partida es la de EV/ventas de los
    comparables maduros (la del EV/EBITDA no existe: no hay EBITDA positivo que dividir)."""
    pre = val.get("pre_revenue") or {}
    stats = pre.get("peer_stats") or {}
    if not pre or pre.get("error"):
        return
    for row in t["partida"]["rows"]:
        if row and row[0] == "Mediana de comparables":
            if stats:
                row[1] = times(stats.get("median")) + " EV/ventas"
                row[2] = (f"{int(stats.get('n') or 0)} comparables maduros con la misma fórmula (EV / ingresos); "
                          f"capa: {pre.get('peer_layer')}")
            else:
                row[2] = f"N/D: {pre.get('peers_missing') or 'sin comparables maduros'}"


def catalyst_table(catalysts: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Catalizadores oficiales: fecha, tipo, fuente, resumen literal, importes citados y el atribuible a la empresa."""
    return {"title": "Catalizadores oficiales (8-K/6-K y notas de prensa de la empresa o su contraparte; cada fila con su fuente)",
            "head": ["Fecha", "Tipo", "Fuente", "Resumen literal", "Importes citados", "Importe para la empresa"],
            "rows": [[c.get("date") or "N/D (sin fecha en la fuente)", str(c.get("kind_label") or c.get("kind") or ""),
                      str(c.get("publisher") or ""), str(c.get("summary") or ""),
                      ", ".join(c.get("amounts") or []) or "—",
                      (str(c["amount_for_company"]) if c.get("amount_for_company")
                       else f"importe para la empresa {c.get('amount_reason') or 'N/D (no publicado)'}")]
                     for c in catalysts],
            "links": [source_link({"url": c.get("url")}, None) for c in catalysts]}


def tables(ctx: ThesisContext) -> dict[str, dict[str, Any]]:
    """Las tablas que pinta el código (cabecera + filas de texto ya formateado)."""
    val = ctx.valuation
    sp = val["starting_point"]
    ccy = sp["currency"]
    cites = val.get("citations") or {}
    pc = cites.get("price") or {}
    t: dict[str, dict[str, Any]] = {}
    lab = basis_labels(sp)
    t["partida"] = {"title": "Punto de partida normalizado", "head": ["Concepto", "Valor", "Fuente / fórmula"], "rows": [
        ["Precio", money(sp["price"], ccy), f"{pc.get('document', '')} {pc.get('as_of') or ''} {pc.get('fx') or ''}".strip()],
        # El recuento que entró puede ser en circulación de portada, no
        # la media diluida: se rotula lo que es (shares_label del punto
        # de partida) y la capitalización declara ese mismo recuento.
        [sp.get("shares_label") or "Acciones diluidas (media del ejercicio)",
         shares(sp["shares_diluted"]), _cite_text(cites.get("shares"))],
        ["Capitalización", millions(sp["market_cap"], ccy),
         "precio × " + ("acciones en circulación"
                        if "en circulación" in (sp.get("shares_label") or "")
                        else "acciones diluidas")],
        ["Caja e inversiones a corto", millions(sp["cash"], ccy), _cite_text(cites.get("cash_and_equivalents"))],
        ["Deuda financiera", millions(sp["debt"], ccy), _cite_text(cites.get("total_debt"))],
        ["Arrendamientos en deuda", millions(sp["leases"], ccy),
         "IFRS 16: el EBITDA ya excluye los alquileres" if cites.get("ifrs16_leases_in_debt") else "US GAAP: alquiler operativo en gastos"],
        ["Híbridos", millions(sp["hybrids"], ccy), "como deuda económica"],
        ["Minoritarios", millions(sp["minorities"], ccy), "por delante del accionista"],
        ["Valor de empresa (EV)", millions(sp["enterprise_value"], ccy),
         "capitalización + deuda neta (" + ("con arrendamientos, IFRS 16" if cites.get("ifrs16_leases_in_debt") is True
                                            else "sin arrendamientos operativos, US GAAP" if cites.get("ifrs16_leases_in_debt") is False
                                            else "arrendamientos según régimen contable") + ") + híbridos + minoritarios"],
        [lab["earnings"],
         millions({"pe": sp["net_income"], "pb": sp["revenue"]}.get(sp["basis"], sp["ebitda"]), ccy),
         lab["earnings_formula"]],
        ["Múltiplo de partida", times(sp["multiple"]), lab["multiple"]],
        *([["NAV por acción", money((cites.get("nav") or {}).get("nav_per_share"), ccy),
            f"{(cites.get('nav') or {}).get('formula')}; NAV: {_cite_text((cites.get('nav') or {}).get('source'))}"],
           ["Prima (+) o descuento (−) sobre el NAV", pct((cites.get("nav") or {}).get("discount"), signed=True),
            "precio / NAV por acción − 1"]] if cites.get("nav") else []),
        ["Mediana de comparables", times(((val.get("trace") or {}).get("multiplo") or {}).get("mediana_comparables")),
         f"{((val.get('trace') or {}).get('multiplo') or {}).get('n_comparables', 0)} comparables calculados con la misma fórmula"],
    ]}
    annual = cites.get("annual") or {}
    last_year = str(ctx.history[-1]["year"]) if ctx.history else ""

    def link(c: Any) -> str | None:
        return source_link(c, ctx.cik)

    t["partida"]["links"] = [
        None, link(cites.get("shares")), None, link(cites.get("cash_and_equivalents")), link(cites.get("total_debt")),
        None, None, None, None, link((annual.get("operating_income") or {}).get(last_year)
                                     or (annual.get("net_income") or {}).get(last_year)), None, None]
    _pre_revenue_partida(t, val)
    has_gm = any(r.get("gross_margin") is not None for r in ctx.history[-10:])
    has_om_pp = any(r.get("op_margin_change_pp") is not None for r in ctx.history[-10:])
    hist_head = ["Año", "Ingresos", "Crec."] + (["Margen bruto"] if has_gm else []) + [
        lab["margin"], *(["Δ Margen op."] if has_om_pp else []), "FCF", "Conv.", "FCF/acción", "Acciones", "ROIC (realizado)"]
    t["historial"] = {"title": "Historial (millones, ejercicio fiscal)", "head": hist_head, "rows": [
        [str(r["year"]), millions(r["revenue"], ccy), pct(r["growth"], signed=True),
         *([pct(r.get("gross_margin"))] if has_gm else []),
         pct(r["margin"]),
         *([pp(r.get("op_margin_change_pp"))] if has_om_pp else []),
         millions(r["fcf"], ccy), pct(r["conversion"], 0), money(r["fcf_per_share"], ccy), shares(r["shares"]),
         roic_text(r)] for r in ctx.history[-10:]]}
    if sp["basis"] == "pb":
        t["historial"] = {"title": "Historial del valor contable (millones, ejercicio fiscal)", "head": [
            "Año", "Ingresos", "Beneficio", "ROE", "Valor contable", "VC/acción", "Crec. VC/acción", "Acciones", "Reparto"],
            "rows": []}
        prev_bv = None
        for r in ctx.history[-10:]:
            bvps = r.get("book_per_share")
            ratio, missing = payout_ratio(r)
            t["historial"]["rows"].append([
                str(r["year"]), millions(r["revenue"], ccy), millions(r.get("net_income"), ccy), pct(r["margin"]),
                millions(r.get("book"), ccy), money(bvps, ccy), pct((bvps / prev_bv - 1) if bvps and prev_bv else None, signed=True),
                shares(r["shares"]), payout_text(ratio, missing)])
            prev_bv = bvps
    t["historial"]["links"] = [link((annual.get("revenue") or {}).get(str(r["year"]))) for r in ctx.history[-10:]]
    t["capital"] = {"title": "Asignación de capital (millones)", "head": ["Año", "FCF", "Dividendos", "Recompras", "Adquisiciones"],
                    "rows": [[str(r["year"]), millions(r["fcf"], ccy), millions(r["dividends"], ccy),
                              millions(r["buybacks"], ccy), millions(r["acquisitions"], ccy)] for r in ctx.history[-6:]]}
    t["ajustes"] = {"title": "Ajustes y huecos de datos que señala el código", "head": ["Ajuste o hueco", "Efecto"], "rows": [
        [w.split(":", 1)[0].strip(), (w.split(":", 1)[1].strip() if ":" in w else "")] for w in val.get("warnings") or []]}
    # A13 H-2 + coherencia: el apalancamiento de cada comparable es
    # sp.net_debt / EBITDA, con arrendamientos solo si ese comparable
    # reporta bajo IFRS 16 (en US GAAP van fuera, como en su EBITDA): el
    # rótulo no puede afirmar «con arrendamientos» para todos.
    t["comparables"] = {"title": "Comparables (calculados con la misma fórmula)", "head": [
        "Empresa", "Múltiplo", "Margen", "Crec. 3 años",
        "Deuda neta / EBITDA (arrendamientos según régimen contable)", "Nota"], "rows": [
        [f"{p.get('name') or p['ticker']} ({p['ticker']})", times(p.get("multiple")), pct(p.get("margin")),
         pct(p.get("growth")), times(p.get("leverage")), p.get("note") or ""] for p in ctx.peers]}
    if (val.get("pre_revenue") or {}).get("peers"):
        t["comparables"]["title"] = "Comparables maduros (EV/ventas con la misma fórmula)"
        t["comparables"]["head"][1] = "EV/ventas"
    ins = ctx.insiders or {}
    t["insiders"] = {"title": "Insiders: Form 4 de la SEC (compras y ventas en mercado; sin ejercicios, concesiones, retenciones ni regalos)",
                     "head": ["Ventana", "Compras", "Importe compras", "Ventas", "Importe ventas", "Con plan 10b5-1", "Neto"],
                     "rows": [[f"{w['days']} días", str(w["buys"]["trades"]), _usd_millions(w["buys"]["value"]),
                               str(w["sells"]["trades"]), _usd_millions(w["sells"]["value"]), str(w["sells"]["planned_10b5_1"]),
                               _usd_millions(w["net_value"])] for w in ins.get("windows") or []]}
    if ins:
        late = ins.get("late") or {}
        t["insiders"]["rows"].append(["Compras en grupo (3 años)", str(len(ins.get("clusters") or [])), "", "Form 4 tarde",
                                      f"{late.get('late', 0)} de {late.get('filings', 0)}", "", ""])
    t["analistas"] = {"title": "Estimaciones de analistas citadas (prensa gratuita; cada fila con su artículo)",
                      "head": ["Firma", "Métrica", "Año", "Estimación", "Fecha"],
                      "rows": [[a["firm"], str(a["metric"]), str(a.get("year") or ""),
                                millions(a["value"], str(a.get("currency") or ccy)), a["as_of"]]
                               for a in ctx.analysts]
                      + [[p["firm"], "precio objetivo", "", (money(p["target"], p["currency"]) if p.get("currency") else f"{_es(p['target'], 2)} (sin divisa en la fuente)"), p["date"]]
                         for p in ctx.price_targets],
                      "links": [source_link({"url": a.get("url")}, None) for a in ctx.analysts]
                      + [source_link({"url": p.get("url")}, None) for p in ctx.price_targets]}
    t["guia"] = {"title": "Guía de la propia empresa (notas de resultados)", "head": [
        "Métrica", "Periodo", "Bajo", "Punto medio", "Alto", "Fuente"], "rows": [
        [g["metric"], g["period"], _guidance_value(g, g["low"]), _guidance_value(g, g["base"]), _guidance_value(g, g["high"]),
         (f"{g.get('document') or ''}" + ("" if (g.get("as_of") or "") in (g.get("document") or "")
                                             else f" ({g.get('as_of')})")
          + ("" if plausible_guidance(g, (val.get("citations") or {}).get("annual"))
             else " · no cuadra con el último dato anual: no se usa"))] for g in ctx.guidance],
        "links": [source_link({"url": g.get("url")}, None) for g in ctx.guidance]}
    meth = val.get("method") or {}
    labels = {"tir_ev_ebitda": "TIR para el accionista sobre EV/EBITDA", "tir_per": "TIR para el accionista sobre PER",
              "tir_pb": "TIR sobre el valor contable (ROE y P/VC)", "tir_ffo": "TIR sobre el FFO (P/FFO)",
              "caja_runway": "Caja, consumo y dilución (runway)", "dcf": "DCF con WACC", "sotp": "Suma de partes"}
    chosen = str(meth.get("chosen") or "")
    kind = str(meth.get("kind") or "")
    why_chosen = "cumple las condiciones de datos"
    if kind:
        why_chosen = f"{KIND_LABELS.get(kind, kind)}: {meth.get('kind_method') or ''}" + (
            f" ({meth['kind_reason']})" if meth.get("kind_reason") else "")
    rows = [[labels.get(chosen, chosen), "elegido", why_chosen]]
    rows += [[labels.get(k, k), "descartado", why] for k, why in (meth.get("discarded") or {}).items()]
    t["metodos"] = {"title": "Métodos y por qué", "head": ["Método", "Uso", "Razón (la da el código)"], "rows": rows}
    if not val.get("scenarios"):
        note = {"title": "Valoración por TIR no proyectable", "head": ["Motivo (lo da el código)"],
                "rows": [[str(val.get("reason") or "")]]}
        rw = _runway_inputs(val)
        if rw:
            f = rw.get("formulas") or {}
            note = {"title": f"Caja, consumo y dilución (ejercicio {rw.get('year') or ''})", "head": ["Concepto", "Valor", "Fórmula / fuente"], "rows": [
                ["Caja e inversiones a corto", millions(rw.get("cash"), ccy), _cite_text(cites.get("cash_and_equivalents"))],
                ["Deuda financiera", millions(rw.get("debt"), ccy), _cite_text(cites.get("total_debt"))],
                ["Flujo de caja operativo", millions(rw.get("operating_cash_flow"), ccy), _cite_text((rw.get("sources") or {}).get("ocf"))],
                ["Capex", millions(rw.get("capex"), ccy), _cite_text((rw.get("sources") or {}).get("capex"))],
                ["Consumo anual de caja", millions(rw.get("burn"), ccy), f.get("consumo", "")],
                ["Meses de margen (runway)", _runway_text(rw, "months", unit=False), f.get("meses", "")],
                ["Dilución anual", pct(rw.get("dilution_cagr"), signed=True), f.get("dilucion", "")],
                ["Valor de empresa / caja", times(rw.get("ev_to_cash")), "EV / (caja + inversiones a corto)"],
                ["Valor de empresa / ingresos", times(rw.get("ev_to_revenue")), "EV / ingresos del último ejercicio"],
            ], "links": [link(cites.get("cash_and_equivalents")), link(cites.get("total_debt")),
                         link((rw.get("sources") or {}).get("ocf")), link((rw.get("sources") or {}).get("capex")),
                         None, None, None, None, None]}
        pre_revenue_rows(note, val, ccy)
        t["escenarios"] = note
        t["descomposicion"] = {"title": "", "head": [], "rows": []}
        t["sensibilidad"] = {"title": "", "head": [], "rows": []}
        t["supuestos"] = {"title": "", "head": [], "rows": []}
        t["descuenta"] = {"title": "", "head": [], "rows": []}
        t["vigilar"] = {"title": "Qué vigilar: kill switches", "head": ["Métrica", "Umbral", "Hoy", "Estado", "Acción", "Por qué"],
                        "rows": [[s["metric"], s["threshold"], s["current"], s["status"], s["action"], s["why"]] for s in ctx.switches]}
        t["expertos"] = experts_table(ctx.experts)
        t["catalizadores"] = catalyst_table(ctx.catalysts)
        return t
    t["escenarios"] = {"title": "Escenarios", "head": [
        "Escenario", "Prob.", "Crec. 1–5", "Margen año 5", "Conversión", "Múltiplo salida", "TIR 5 a", "TIR 10 a",
        "Valor a la tasa exigida"], "rows": [
        [val["scenarios"][k]["label"], pct(val["probabilities"]["values"][k], 0),
         pct(val["scenarios"][k]["drivers"]["organic_growth"]), pct(val["scenarios"][k]["drivers"]["margin_target"]),
         pct(val["scenarios"][k]["drivers"]["cash_conversion"], 0), times(val["scenarios"][k]["drivers"]["exit_multiple"]),
         pct(val["scenarios"][k]["horizons"]["5"]["irr"]), pct(val["scenarios"][k]["horizons"]["10"]["irr"]),
         money((val.get("value_per_share") or {}).get(k), ccy)] for k in ("bear", "base", "bull")]
        + [["Ponderada", "—", "", "", "", "", pct(val["weighted"]["5"]), pct(val["weighted"]["10"]),
            money(val.get("weighted_value_per_share"), ccy)]]}
    t["supuestos"] = {"title": "De dónde sale cada supuesto (fuente y confianza)", "head": [
        "Supuesto", "Bajista", "Base", "Alcista", "Fuente (la regla del código)", "Confianza"], "rows": assumption_rows(val)}
    cr = (val.get("trace") or {}).get("crecimiento") or {}
    rate = cr.get("tasa_base") or {}
    t["descuenta"] = {"title": "Qué descuenta el precio frente a las referencias", "head": ["Referencia", "Crecimiento anual", "Nota"], "rows": [
        ["Implícito en el precio (TIR base a 10 años = coste del capital)", pct(ctx.implied_growth),
         implied_percentile(ctx.implied_growth, rate) and f"{implied_percentile(ctx.implied_growth, rate)} de su tramo" or ""],
        ["Escenario base (años 1–5)", pct(((val.get("scenarios") or {}).get("base") or {}).get("drivers", {}).get("organic_growth")), "regla pre-registrada"],
        ["Orgánico histórico", pct(cr.get("historico_organico")), f"{cr.get('anos_historico') or 0} años"],
        ["Tasa base del tramo: p25 / p50 / p75", f"{pct(rate.get('p25'))} / {pct(rate.get('p50'))} / {pct(rate.get('p75'))}",
         f"tramo {cr.get('tramo_tasa_base') or 'N/D'}, n = {rate.get('n', 'N/D')}, crecimiento a 5 años"],
    ] + [[f"Guía de la empresa: {g['metric']} {g['period']}", _guidance_value(g, g["base"]), g.get("document") or ""]
         for g in ctx.guidance if g.get("metric") == "revenue"]}
    from app.valuation.shareholder_irr import COMPONENT_LABELS, COMPONENTS

    t["descomposicion"] = {"title": "De dónde sale la TIR (puntos porcentuales al año)", "head": [
        "Componente", "Bajista 10 a", "Base 5 a", "Base 10 a", "Alcista 10 a"], "rows": [
        [COMPONENT_LABELS[c], pp(val["scenarios"]["bear"]["horizons"]["10"]["components"][c]),
         pp(val["scenarios"]["base"]["horizons"]["5"]["components"][c]),
         pp(val["scenarios"]["base"]["horizons"]["10"]["components"][c]),
         pp(val["scenarios"]["bull"]["horizons"]["10"]["components"][c])] for c in COMPONENTS]
        + [["TIR total", pct(val["scenarios"]["bear"]["horizons"]["10"]["irr"]), pct(val["scenarios"]["base"]["horizons"]["5"]["irr"]),
            pct(val["scenarios"]["base"]["horizons"]["10"]["irr"]), pct(val["scenarios"]["bull"]["horizons"]["10"]["irr"])]]}
    sens = val["sensitivity"]
    t["sensibilidad"] = {"title": "TIR a 5 años: crecimiento orgánico (filas) × múltiplo de salida (columnas)",
                         "head": ["Crecimiento \\ Múltiplo"] + [times(x) for x in sens["multiples"]],
                         "rows": [[pct(g)] + [pct(c) for c in row] for g, row in zip(sens["growths"], sens["irr"], strict=True)]}
    t["vigilar"] = {"title": "Qué vigilar: kill switches", "head": ["Métrica", "Umbral", "Hoy", "Estado", "Acción", "Por qué"],
                    "rows": [[s["metric"], s["threshold"], s["current"], s["status"], s["action"], s["why"]] for s in ctx.switches]}
    t["expertos"] = experts_table(ctx.experts)
    t["catalizadores"] = catalyst_table(ctx.catalysts)
    return t


def _cite_text(c: Any) -> str:
    if not isinstance(c, Mapping):
        return ""
    if c.get("formula"):
        return str(c["formula"])
    bits = [str(c.get("document") or ""), str(c.get("period") or ""), f"presentado {c['filed']}" if c.get("filed") else ""]
    return " · ".join(b for b in bits if b)


# ---------------------------------------------------------------------------------------------- redacción

@dataclass
class ThesisResult:
    status: str  # ok | cached | stripped | rejected | error | insufficient | partial | timeout | provider_stopped
    sections: dict[str, str] = field(default_factory=dict)
    #: Secciones sin texto y por qué («tiempo agotado», «proveedor del modelo: HTTP 402 (sin saldo)»): se pintan
    #: como N/D con su motivo y la próxima generación con la misma huella solo pide estas.
    missing: dict[str, str] = field(default_factory=dict)
    #: Motivo por el que el proveedor paró la tesis (402/429): visible en el job y en los avisos, sin reintento.
    stopped: str | None = None
    problems: list[str] = field(default_factory=list)
    llm_calls: int = 0
    fingerprint: str | None = None
    probability_choice: str | None = None
    probability_reason: str | None = None
    figure_markers: dict[str, str] = field(default_factory=dict)  # fuente.N: cifra literal de un documento
    guard: dict[str, Any] = field(default_factory=dict)  # FigureGuard.as_dict() de las secciones finales


def thesis_fingerprint(ctx: ThesisContext) -> str:
    parts: dict[str, Any] = {"v": THESIS_V2_VERSION, "val": ctx.valuation.get("fingerprint"),
                             "markers": sorted(thesis_markers(ctx)), "optional": sorted(ctx.optional),
                             # Una rectificación de la fuente también invalida la caché, aunque no cambie la cita.
                             "passages": [{k: p.get(k) for k in ("group", "document", "url", "date", "text")}
                                          for p in ctx.passages],
                             "discount_rate": ctx.valuation.get("discount_rate")}
    if ctx.experts:  # el trabajo nuevo del equipo rehace la tesis (sin equipo, la huella no cambia)
        parts["experts"] = block_fingerprint(ctx.experts)
    for key, val in (
        ("moat", ctx.moat),
        ("non_recurring", ctx.non_recurring),
        ("margin_trend", ctx.margin_trend),
        ("debt_leases", ctx.debt_leases),
        ("own_consensus", ctx.own_consensus),
        ("institutional", ctx.institutional),
        ("company_events", ctx.company_events),
        ("transcripts", ctx.transcripts),
        ("arguments", ctx.arguments),
        ("sotp", ctx.sotp),
        ("profile", ctx.profile),
    ):
        if val:
            parts[key] = hashlib.sha256(
                json.dumps(val, sort_keys=True, ensure_ascii=False, default=str).encode()
            ).hexdigest()[:16]
    blob = json.dumps(parts, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()


def active_sections(ctx: ThesisContext) -> list[tuple[str, str, str, tuple[str, ...]]]:
    return [s for s in SECTIONS if s[0] not in OPTIONAL or s[0] in ctx.optional]


# Nombres de normas, formularios y anexos SEC: no son cifras («IFRS 16», «NIC 36», «ASC 842», «Form 20-F», «Pilar 2», «EX-99.1»).
_NAMES = re.compile(r"\b(?:IFRS|NIIF|IAS|NIC|ASC|ASU|US\s?GAAP\s?ASC|Pilar|Pillar|Basilea|Basel|Solvencia|Solvency|"
                    r"Form|formulario|Regla|Rule|Item|Nivel|Level|Tier)\s?\d+(?:b\d?-\d+)?(?:[-–]\d+)?[A-Z]?\b"
                    r"|\b\d{1,2}\s+de\s+(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)\b"
                    r"|\b\d{1,2}-[KFQ]\b|\b(?:20|40|10|6|8)-[A-Z]\b|\bS&P\s?500\b|\bQ[1-4]\b|\bH[12]\b|\b[1-4]T\b"
                    # Reglas, anexos y apartados de la SEC: «plan 10b5-1», «Rule 10b-5», «EX-99.1», «Exhibit 10.2»,
                    # «Section 16», «Schedule 13D», «DEF 14A», «S-3», «Form 144»: son nombres, no cifras.
                    r"|\b10b5-1\b|\b10b-5\b|\bEX-\d+(?:\.\d+)?\b|\b13[DFG](?:/A)?\b|\bDEF\s?14A\b|\b[SF]-[1-4]\b"
                    r"|\b(?:Exhibit|Anexo|Section|Secci[oó]n|Schedule|Art[ií]culo|Article|Part|Parte)\s?\d+[A-Z]?(?:\.\d+)?\b", re.I)


def _masked(text: str) -> tuple[str, list[str]]:
    kept: list[str] = []

    def keep(match: re.Match[str]) -> str:
        kept.append(match.group(0))
        return "\x01" + chr(0xE100 + len(kept) - 1) + "\x01"

    return _NAMES.sub(keep, text or ""), kept


def _unmasked(text: str, kept: Sequence[str]) -> str:
    return re.sub("\x01(.)\x01", lambda m: kept[ord(m.group(1)) - 0xE100], text)


def loose_numbers(text: str) -> list[str]:
    """Números libres del texto, sin contar nombres de normas ni de formularios."""
    return free_numbers(_masked(text)[0].replace("\x01", " "))


def strip_loose(text: str) -> str:
    work, kept = _masked(text)
    return _unmasked(strip_free_numbers(work), kept)


# ------------------------------------------------------------------ que no se pierda ningún dato

_FIG = re.compile(r"[-−+]?[$€£]?\d[\d.,]*(?:\s*(?:%|pp\b|M\$|M€|M£|M\b|\$|€|£|x\b|veces\b))?")
_PROTECT = re.compile("|".join((_NAMES.pattern, MARKER.pattern, ISO_DATE.pattern)), re.I)
_FALLBACK = re.compile(
    _PROTECT.pattern + r"|^\s*#*\s*\d+[.)]\s|" + FIGURE.pattern, re.I | re.M,
)


def _unverified_figures(text: str) -> str:
    """Solo tras agotar el reintento: retirar también escala y unidad sin perder puntuación ni citas."""
    def replace(m: re.Match[str]) -> str:
        raw = m.group()
        return "[cifra no verificada]" if m["number"] and free_numbers(raw) else raw

    return strip_loose(_FALLBACK.sub(replace, text))


def _fig_key(text: str) -> str:
    """Forma comparable de una cifra tal como se escribe: «−12,7 %» y «-12,7%» son la misma."""
    t = (text or "").strip().replace("−", "-").replace("\u00a0", " ").replace(" ", "")
    return t.rstrip(".,;:")


@dataclass
class FigureGuard:
    """Qué hizo la guardia con las cifras libres de una sección: enlazadas o quitadas (nunca en silencio)."""

    to_markers: list[dict[str, str]] = field(default_factory=list)  # cifra = valor de un marcador del código
    to_sources: list[dict[str, Any]] = field(default_factory=list)  # cifra literal de un documento citado
    removed: list[str] = field(default_factory=list)  # sin fuente: quitadas
    unquoted: list[str] = field(default_factory=list)  # citas no literales que dejan de ir entre comillas

    def as_dict(self) -> dict[str, Any]:
        return {"a_marcador": len(self.to_markers), "a_documento": len(self.to_sources),
                "quitadas": len(self.removed), "detalle_documento": self.to_sources[:20],
                "detalle_quitadas": self.removed[:40], "citas_no_literales": len(self.unquoted),
                "detalle_citas": [q[:160] for q in self.unquoted[:10]]}


def recover_figures(text: str, markers: Mapping[str, str], passages: Sequence[Mapping[str, Any]],
                    extra: dict[str, str], guard: FigureGuard, *, sources: FigureSources | None = None) -> str:
    """Convierte en marcador cada cifra libre que ya tiene fuente, en vez de borrarla.

    - Si la cifra es exactamente el valor de un marcador del código, se escribe ese marcador.
    - Si aparece literal en un pasaje citado, se crea un marcador ``fuente.N`` con la cifra tal cual y su
      documento (``extra`` y ``guard.to_sources``).
    Lo demás no se toca aquí: lo verá la guardia como cifra sin marcador.
    """
    by_value: dict[str, str] = {}
    for key, value in markers.items():
        if value and any(ch.isdigit() for ch in str(value)) and _FIG.fullmatch(str(value).strip()):
            by_value.setdefault(_fig_key(str(value)), key)
    evidence = sources or FigureSources(passages)
    matches = evidence.matches(text)

    def swap(m: re.Match[str]) -> str:
        raw = m.group(0)
        if not any(ch.isdigit() for ch in raw):
            return raw
        trail = raw[len(raw.rstrip()):]
        fig = raw.strip()
        key = by_value.get(_fig_key(fig))
        if key is not None:
            guard.to_markers.append({"cifra": fig, "marcador": key})
            return "{{" + key + "}}" + trail
        if free_numbers(fig) == []:  # año, fecha o formulario: no es cifra
            return raw
        index = matches.get(last + m.start("number"))
        if index is None:
            return raw
        p = passages[index]
        nkey = evidence.markers.get((index, fig))
        if nkey is None:
            number = len(extra) + 1
            while f"fuente.{number}" in extra:  # al reanudar puede haber huecos
                number += 1
            nkey = f"fuente.{number}"
            extra[nkey] = fig
            evidence.markers[index, fig] = nkey
        guard.to_sources.append({"cifra": fig, "marcador": nkey, "documento": p.get("document"),
                                 "url": p.get("url"), "fecha": p.get("date")})
        return "{{" + nkey + "}}" + trail

    pieces, last = [], 0
    for prot in _PROTECT.finditer(text):
        pieces.append(FIGURE.sub(swap, text[last:prot.start()]))
        pieces.append(prot.group(0))
        last = prot.end()
    pieces.append(FIGURE.sub(swap, text[last:]))
    return "".join(pieces)


def _parse(text: str, keys: Sequence[str]) -> tuple[dict[str, str] | None, dict[str, Any]]:
    from app.llm.json import parse_json_response

    parsed: Any = None
    start, end = (text or "").find("{"), (text or "").rfind("}")
    if 0 <= start < end:
        try:  # saltos de línea literales dentro de las cadenas (párrafos): JSON no estricto
            parsed = json.loads(text[start:end + 1], strict=False)
        except ValueError:
            parsed = None
    if parsed is None:
        try:
            parsed = parse_json_response(text)
        except Exception:  # noqa: BLE001
            return None, {}
    raw = parsed.get("sections") if isinstance(parsed, dict) else None
    if not isinstance(raw, dict):
        return None, {}
    out = {k: str(raw.get(k) or "").strip() for k in keys}
    return (out if any(out.values()) else None), parsed


class _Clock:
    """Tiempo transcurrido que nunca se queda corto: el mayor entre el reloj monotónico y el de pared (un
    proceso congelado por E/S o una VM en pausa adelantan el de pared aunque el loop no haya corrido)."""

    def __init__(self) -> None:
        self._mono, self._wall = time.monotonic(), time.time()

    def elapsed(self) -> float:
        return max(time.monotonic() - self._mono, time.time() - self._wall)


#: Respuestas del proveedor que paran la tesis en seco: reintentar no las arregla y cada intento cuesta.
STOP_HTTP = {402: "proveedor del modelo: HTTP 402 (sin saldo)",
             429: "proveedor del modelo: HTTP 429 (límite de peticiones)"}


def provider_stop_reason(exc: BaseException) -> str | None:
    """Motivo legible si ``exc`` (o su causa) es un 402/429 del proveedor; None en otro caso."""
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        code = getattr(cur, "status_code", None)
        if type(code) is int and code in STOP_HTTP:
            return STOP_HTTP[code]
        cur = cur.__cause__ or cur.__context__
    return None


def _is_timeout(exc: BaseException) -> bool:
    from app.llm.errors import ProviderTransportError

    return isinstance(exc, TimeoutError) or (
        isinstance(exc, ProviderTransportError) and exc.reason.endswith("timeout"))


_COMMON_PREFIXES = ("empresa", "ticker", "fecha", "punto.", "metodo.", "tasa.coste_capital", "comparables.", "guia.", "valoracion.")
_PART_A_PREFIXES = (
    "hist.", "capital.", "insiders.", "analistas.", "deuda.", "margen_bruto.", "margen_op.",
    "eventos.", "institucionales.", "fondos_etf.", "no_recurrente.", "consenso.", "expertos.analista.", "peer.",
)
_PART_B_PREFIXES = (
    "esc.", "pond.", "base.", "descuenta.", "tasa_base.", "historico.", "reparto.", "mna.",
    "vigilar.", "caja.", "preing.", "sotp.", "expertos.analista.", "hist.primer_ano", "hist.ultimo_ano", "hist.tcac_",
)
_PART_A_GROUPS = frozenset({"negocio", "ventaja", "directivos", "guia"})
_PART_B_GROUPS = frozenset({"riesgos", "guia"})


def archetype_addendum(ctx: ThesisContext) -> str:
    """Instrucción específica para el arquetipo de la empresa (REIT, banco, aseguradora, cíclica…)."""
    kind = str(((ctx.valuation.get("method") or {}).get("kind")) or "operating")
    if ctx.profile == "cyclical" and kind == "operating":
        return ARCHETYPE_ADDENDA["cyclical"]
    return ARCHETYPE_ADDENDA.get(kind, ARCHETYPE_ADDENDA["operating"])


def _markers_for_part(markers: Mapping[str, str], part: str) -> list[dict[str, str]]:
    prefixes = _COMMON_PREFIXES + (_PART_A_PREFIXES if part == "a" else _PART_B_PREFIXES)
    return [
        {"marker": "{{" + k + "}}", "value": v}
        for k, v in markers.items()
        if k in prefixes or any(k.startswith(p) for p in prefixes if p.endswith(".") or p.endswith("_"))
    ]


def _distill_part_a(sections: Mapping[str, str]) -> dict[str, str]:
    """Resumen compacto de las afirmaciones de la Parte A para dar continuidad a la Parte B sin duplicar tokens."""
    distilled: dict[str, str] = {}
    for key, body in sections.items():
        clean = " ".join((body or "").split())
        if not clean:
            continue
        sentences = re.split(r"(?<=[.!?])\s+", clean)
        snippet = " ".join(sentences[:2])[:260]
        if len(clean) > len(snippet):
            snippet = snippet.rstrip(" ,;:") + "…"
        distilled[key] = snippet
    return distilled


def _consensus_payload_part_a(ctx: ThesisContext) -> Any:
    """Resumen de consenso para la Parte A: prioriza consenso propio (confianza y sesgo) sobre listados crudos."""
    oc = ctx.own_consensus or {}
    if oc:
        # La divisa de referencia del resumen es la de los propios objetivos
        # (su dominante), no una supuesta.
        ccy = price_target_stats(ctx.price_targets)[0] if ctx.price_targets else ""
        cells = []
        for c in oc.get("cells") or []:
            metric = str(c.get("metric") or "")
            period = str(c.get("period") or "")
            k = f"consenso.{metric}.{period}"
            cells.append({
                "metrica": metric,
                "periodo": period,
                "fuente": c.get("source"),
                "valor": "{{" + f"{k}.medio" + "}}" if c.get("mid") is not None else "N/D",
                "confianza": (c.get("confidence") or {}).get("level") or "bajo",
                "motivo_confianza": (c.get("confidence") or {}).get("reason") or "",
                "banderas": c.get("flags") or [],
            })
        return {
            "consenso_propio": {
                "celdas": cells,
                "precision_historica_por_fuente": oc.get("accuracy_by_source") or {},
                "nota": "Usa los marcadores consenso.* y analistas.*; no promedies cifras sueltas.",
            },
            "precios_objetivo_resumen": (
                {
                    "firmas": "{{analistas.firmas_precio}}",
                    "rango": "{{analistas.precio_min}}–{{analistas.precio_max}}",
                    "mediana": "{{analistas.precio_mediana}}",
                    "divisa_referencia": ccy,
                }
                if ctx.price_targets
                else None
            ),
        }
    if ctx.analysts or ctx.price_targets:
        return {
            "estimaciones_marcadores": sorted({
                f"analistas.{a['metric']}.{a['year']}.*"
                for a in ctx.analysts
                if a.get("year") and a.get("metric")
            }),
            "precios_objetivo_firmas": [
                {"firma": p.get("firm"), "fecha": p.get("date"), "url": p.get("url")}
                for p in ctx.price_targets
            ],
            "nota": "cita cada cifra con su marcador analistas.*; no promedies tú",
        }
    return "no hay todavía rangos de analistas guardados para esta empresa: dilo así"


def _payload_for_part(
    ctx: ThesisContext,
    markers: Mapping[str, str],
    tabs: Mapping[str, Any],
    part: str,
    part_a_summary: Mapping[str, str],
) -> dict[str, Any]:
    """Construye el payload específico de la Parte A o la Parte B (reduce tokens redundantes)."""
    exp = expert_payload(ctx.experts)
    if part == "a":
        passages = [p for p in ctx.passages if p.get("group") in _PART_A_GROUPS] or list(ctx.passages)
        payload: dict[str, Any] = {
            "empresa": ctx.company,
            "ticker": ctx.ticker,
            "arquetipo_guia": archetype_addendum(ctx),
            "marcadores": _markers_for_part(markers, "a"),
            "avisos_de_datos": ctx.valuation.get("warnings") or [],
            "pasajes": passages,
            "secciones_opcionales": ctx.optional,
            "guia": ctx.guidance,
            "consenso_de_analistas": _consensus_payload_part_a(ctx),
            "insiders": ctx.insiders and {"ventanas": ctx.insiders.get("windows"), "nota": "cita con los marcadores insiders.*"},
        }
        if ctx.moat:
            payload["moat"] = ctx.moat
        if ctx.non_recurring:
            payload["no_recurrentes"] = {
                "nota_cobertura": ctx.non_recurring.get("coverage_note"),
                "partidas": [
                    {
                        "fecha": it.get("date"),
                        "concepto": it.get("label"),
                        "direccion": it.get("direction"),
                        "importe": "{{" + f"no_recurrente.{i}.importe" + "}}",
                        "fuente": it.get("source"),
                    }
                    for i, it in enumerate(ctx.non_recurring.get("items") or [], start=1)
                ],
            }
        if ctx.debt_leases:
            payload["deuda_arrendamientos"] = {
                "fecha": ctx.debt_leases.get("date"),
                # Tipo de cierre (FY/Q1-Q4, A17): la cifra puede ser del
                # ultimo trimestre publicado, no solo del ejercicio anual.
                "periodo": ctx.debt_leases.get("period_kind"),
                "deuda_neta_sin_alquileres": "{{deuda.neta_sin_alquileres}}" if ctx.debt_leases.get("net_debt_ex_operating_leases") is not None else None,
                "arrendamientos_operativos": "{{deuda.arrendamientos_op}}" if ctx.debt_leases.get("operating_lease_liabilities") is not None else None,
                "deuda_neta_con_alquileres": "{{deuda.neta_con_alquileres}}" if ctx.debt_leases.get("net_debt_with_operating_leases") is not None else None,
                # A13 H-2: si las inversiones a corto no están declaradas en
                # este cierre, la cifra sin arrendamientos no las resta (no se
                # suma 0 en silencio): el dato viaja para que la tesis lo diga.
                "inversiones_corto_plazo_incluidas": ctx.debt_leases.get("short_term_investments_included"),
                "nota": ctx.debt_leases.get("note"),
            }
        if ctx.institutional:
            payload["institucionales"] = ctx.institutional
        if ctx.company_events:
            payload["eventos_resultados"] = {
                "racha_bpa_4t": "{{eventos.racha_bpa}}" if ctx.company_events.get("quarters_4") else None,
                "proximo_resultado": "{{eventos.proximo_resultado}}" if (ctx.company_events.get("next_event") or {}).get("date") else None,
            }
        if ctx.transcripts and ctx.transcripts.get("prepared_remarks"):
            payload["conferencia_preparada"] = ctx.transcripts["prepared_remarks"]
        if isinstance(exp, Mapping):
            payload["equipo_de_expertos"] = {
                "impulsores_del_recopilador": exp.get("impulsores_del_recopilador") or [],
                "supuestos_de_analistas": exp.get("supuestos_de_analistas") or [],
            }
        else:
            payload["equipo_de_expertos"] = exp
        return payload

    passages = [p for p in ctx.passages if p.get("group") in _PART_B_GROUPS] or list(ctx.passages[:6])
    payload = {
        "empresa": ctx.company,
        "ticker": ctx.ticker,
        "arquetipo_guia": archetype_addendum(ctx),
        "marcadores": _markers_for_part(markers, "b"),
        "avisos_de_datos": ctx.valuation.get("warnings") or [],
        "metodo": ctx.valuation.get("method"),
        "pasajes": passages,
        "kill_switches": ctx.switches,
        "secciones_opcionales": ctx.optional,
    }
    if part_a_summary:
        payload["resumen_parte_a"] = dict(part_a_summary)
    if ctx.sotp:
        payload["sotp_agentes"] = {
            "valor_accion": "{{sotp.valor_accion}}" if ctx.sotp.get("value_per_share") is not None else None,
            "partes": ctx.sotp.get("parts") or [],
            "resumen": ctx.sotp.get("summary"),
        }
    if ctx.arguments:
        payload["argumentos_vigilar"] = ctx.arguments
    if ctx.moat and ctx.moat.get("durability"):
        payload["moat_riesgos"] = [
            {
                "moat_type": c.get("moat_type"),
                "trend": c.get("trend"),
                "persistence": c.get("persistence"),
                "contradicting": c.get("contradicting") or [],
            }
            for c in ctx.moat["durability"]
        ]
    if ctx.transcripts and ctx.transcripts.get("qa_pushback"):
        payload["conferencia_preguntas_qa"] = ctx.transcripts["qa_pushback"]
    if isinstance(exp, Mapping):
        payload["equipo_de_expertos"] = {
            "impulsores_del_recopilador": [
                {"clave": d.get("clave"), "nombre": d.get("nombre"), "estado": d.get("estado"), "fuente": d.get("fuente")}
                for d in (exp.get("impulsores_del_recopilador") or [])
            ],
            "juicios_del_escéptico": exp.get("juicios_del_escéptico") or [],
            "nota": exp.get("nota"),
        }
    else:
        payload["equipo_de_expertos"] = exp
    return payload


async def write_thesis(*, reasoner: Reasoner, ctx: ThesisContext, cached: Mapping[str, Any] | None = None,
                       max_tokens: int = 24000) -> ThesisResult:
    """Dos llamadas (secciones 1–8 y 9–15), validadas; nunca lanza."""
    from app.valuation.shareholder_irr_rules import PROBABILITY_SETS

    fp = thesis_fingerprint(ctx)
    can_weight = (ctx.valuation.get("status") == "ok" and bool(ctx.valuation.get("scenarios"))
                  and bool(ctx.valuation.get("probabilities")))
    resume: dict[str, str] = {}
    if cached and cached.get("fingerprint") == fp and cached.get("sections") and \
            cached.get("status") in ("error", "partial", "timeout", "provider_stopped"):
        # Una tesis que se cortó a medias (fallo del modelo en la 2.ª llamada) NO se sirve como hecha:
        # se reanuda con lo ya aceptado y solo se piden las secciones que faltan (también las que quedaron N/D
        # por tiempo agotado o porque el proveedor paró).
        resume = {k: v for k, v in dict(cached["sections"]).items() if v}
    elif cached and cached.get("fingerprint") == fp and cached.get("sections") and not (
            cached.get("status") == "stripped" and "guard" not in cached):
        # Una tesis «stripped» de la guardia anterior (borraba cifras con fuente sin decirlo) se rehace.
        return ThesisResult(status="cached", sections=dict(cached["sections"]), fingerprint=fp,
                            probability_choice=cached.get("probability_choice") if can_weight else None,
                            probability_reason=cached.get("probability_reason") if can_weight else None,
                            figure_markers=dict(cached.get("figure_markers") or {}),
                            guard=dict(cached.get("guard") or {}))
    markers = thesis_markers(ctx)
    out = ThesisResult(status="ok", fingerprint=fp)
    guards: dict[str, FigureGuard] = {}
    figure_sources = FigureSources(ctx.passages)
    if resume and cached:
        if can_weight:
            out.probability_choice = cached.get("probability_choice")
            out.probability_reason = cached.get("probability_reason")
        out.figure_markers.update(dict(cached.get("figure_markers") or {}))
    tabs = tables(ctx)
    arch_note = archetype_addendum(ctx)
    guides = SECTION_GUIDES if can_weight else {
        **SECTION_GUIDES,
        "valoracion": "Explica por qué no hay TIR ponderada, qué se puede valorar y qué dato permitiría revisarlo. "
                      "Distingue hipótesis y hechos; no asignes pesos a los escenarios.",
    }
    if ctx.valuation.get("status") == "not_meaningful":
        system_note = (
            f"{arch_note}\n\n"
            "La valoración por TIR NO se puede proyectar con los datos contables ({{valoracion.motivo}}): "
            "en «Valoración» y «Qué descuenta el precio» explica por qué, qué dato falta para hacerla y qué "
            "dice mientras tanto el punto de partida; no inventes escenarios ni rentabilidades."
        )
    else:
        system_note = arch_note
    from app.services.expert_team.quote_check import evidence_sources, literal_problems, unquote_non_literal

    transcript_passages = [
        {"document": t.get("document") or "Conferencia de resultados", "url": "", "text": t.get("text") or ""}
        for t in (
            list((ctx.transcripts or {}).get("prepared_remarks") or [])
            + list((ctx.transcripts or {}).get("qa_pushback") or [])
        )
        if t.get("text")
    ]
    # Por documento, no aplanada: cada cita se busca en el documento al que la prosa la atribuye.
    evidence = evidence_sources([*ctx.passages, *transcript_passages], guidance=ctx.guidance, analysts=ctx.analysts,
                                price_targets=ctx.price_targets, insiders=ctx.insiders, experts=ctx.experts)

    def rendered(text: str) -> str:
        return render({"x": text}, {**markers, **out.figure_markers})["x"]

    stripped = False
    clock = _Clock()
    plan = {part: [s for s in active_sections(ctx) if s[2] == part and s[0] not in resume] for part in ("a", "b")}
    part_a_summary: dict[str, str] = {}
    for s in active_sections(ctx):
        if s[2] == "a" and s[0] in resume:
            part_a_summary[s[0]] = resume[s[0]]
    for index, part in enumerate(plan):
        secs = plan[part]
        out.sections.update({s[0]: resume[s[0]] for s in active_sections(ctx) if s[2] == part and s[0] in resume})
        if not secs:
            continue
        keys = [s[0] for s in secs]
        if out.stopped:
            # El proveedor ya dijo 402/429: la otra parte no se pide (sería otra llamada al mismo muro).
            out.missing.update(dict.fromkeys(keys, out.stopped))
            continue
        # Plazo de esta parte: lo que queda del total, repartido entre las partes que aún tienen secciones,
        # para que una parte lenta no deje a la otra sin tiempo.
        parts_left = sum(1 for p in list(plan)[index:] if plan[p])
        part_end = clock.elapsed() + max(0.0, TOTAL_DEADLINE_SECONDS - clock.elapsed()) / parts_left
        timed_out = stopped_here = False
        base_payload = _payload_for_part(
            ctx, markers, tabs, part, _distill_part_a(part_a_summary) if part == "b" else {}
        )
        payload = {**base_payload, "secciones": [{"clave": k, "titulo": title,
                                                    "guia_analitica": guides.get(k, ""),
                                                    "tablas_debajo": {n: tabs[n] for n in tn}} for k, title, _, tn in secs]}
        extra = PROB_FIELD.format(choices=list(PROBABILITY_SETS)) if part == "b" and can_weight else ""
        system = PROMPT + ("\n\n" + system_note if system_note else "") + "\n\n" + CONTRACT.format(keys=", ".join(f'"{k}": str' for k in keys), extra=extra)
        accepted: dict[str, str] = {}
        pending: dict[str, str] = {}  # texto con problemas: si no se arregla, se limpia al final
        todo = list(keys)
        for _ in range(MAX_ATTEMPTS):
            left = part_end - clock.elapsed()
            if left <= 0:
                # También si la respuesta anterior llegó tarde (loop congelado): no se empieza otra llamada.
                timed_out = True
                break
            out.llm_calls += 1
            try:
                text = await asyncio.wait_for(
                    reasoner(system, json.dumps(payload, ensure_ascii=False, default=str), max_tokens,
                             f"expert_team.tesis_v2_{part}"),
                    timeout=left)
            except Exception as exc:  # noqa: BLE001
                if _is_timeout(exc):
                    timed_out = True
                    out.problems.append(f"llm:{TIMEOUT_REASON} (parte {part})")
                    break
                stop = provider_stop_reason(exc)
                if stop:
                    out.stopped, stopped_here = stop, True
                    out.problems.append(f"llm:{stop}")
                    break
                out.sections.update(accepted)  # lo ya validado en un intento anterior no se pierde
                out.status, out.problems = "error", [f"llm:{type(exc).__name__}"]
                return out
            sections, parsed = _parse(text, todo)
            if sections is None:
                payload["problemas_respuesta_anterior"] = ["la respuesta no trae las secciones en JSON"]
                continue
            if part == "b" and can_weight and out.probability_choice is None:
                # El modelo a veces anida la elección dentro de «sections»: se acepta en los dos sitios.
                raw = parsed.get("sections") if isinstance(parsed.get("sections"), dict) else {}
                choice = parsed.get("probabilidades") or raw.get("probabilidades")
                reason = parsed.get("probabilidades_razon") or raw.get("probabilidades_razon")
                if choice in PROBABILITY_SETS:
                    out.probability_choice = str(choice)
                    out.probability_reason = strip_loose(str(reason or ""))[:400]
            problems = []
            for k, body in sections.items():
                if not body:
                    continue  # una sección vacía no sustituye a lo ya escrito
                issues = []
                # Antes de juzgar: cada cifra que ya tiene fuente (marcador del código o pasaje citado) se
                # convierte en marcador; solo cuenta como «sin marcador» lo que no tiene fuente.
                guards[k] = FigureGuard()
                body = recover_figures(body, markers, ctx.passages, out.figure_markers, guards[k], sources=figure_sources)
                loose = loose_numbers(body)
                if loose:
                    issues.append(f"{k}: números sin marcador: {', '.join(loose[:6])}")
                not_literal = literal_problems(body, evidence, rendered)
                if not_literal:
                    issues.append(f"{k}: citas que no están literales en los pasajes (cópialas tal cual, en su idioma "
                                  f"original, de UN documento y en su orden, nombrándolo, con la traducción al lado; "
                                  f"o escríbelas sin comillas): "
                                  + "; ".join(f"«{q[:90]}» ({why})" for q, why in not_literal[:3]))
                bad = unknown_markers(body, {**markers, **out.figure_markers})
                if bad:
                    issues.append(f"{k}: marcadores que no existen: {', '.join(bad[:6])}")
                if issues:
                    pending[k] = body
                    problems.extend(issues)
                else:
                    accepted[k] = body
                    pending.pop(k, None)
            todo = [k for k in keys if k not in accepted]
            if not todo:
                break
            out.problems.extend(problems)
            # El reintento solo pide las secciones pendientes, con su texto anterior y sus problemas.
            payload["secciones"] = [s for s in payload["secciones"] if s["clave"] in todo]
            payload["problemas_respuesta_anterior"] = problems[:20] or ["faltan estas secciones"]
            payload["texto_anterior"] = {k: pending[k] for k in todo if k in pending}
            system = PROMPT + ("\n\n" + system_note if system_note else "") + "\n\n" + CONTRACT.format(
                keys=", ".join(f'"{k}": str' for k in todo), extra=extra)
        out.sections.update(accepted)
        why = out.stopped if stopped_here else (TIMEOUT_REASON if timed_out else None)
        if why:
            out.missing.update({k: why for k in keys if k not in accepted and k not in pending})
        if pending:
            stripped = True
            known = {**markers, **out.figure_markers}
            for k, v in pending.items():
                if k in accepted:
                    continue
                gone = loose_numbers(v)
                g = guards.setdefault(k, FigureGuard())
                g.removed.extend(f"{k}: {n}" for n in gone)
                v, touched = unquote_non_literal(v, evidence, rendered)
                g.unquoted.extend(touched)
                out.sections[k] = MARKER.sub(lambda mm: mm.group(0) if mm.group(1) in known else "", _unverified_figures(v))
        if part == "a":
            for k in keys:
                if k in out.sections:
                    part_a_summary[k] = out.sections[k]
    _finish_guard(out, guards, ctx.ticker)
    if out.missing:
        out.status = "partial" if out.sections else ("provider_stopped" if out.stopped else "timeout")
    elif not out.sections:
        out.status = "rejected"
    elif stripped:
        out.status = "stripped"
    return out


def _finish_guard(out: ThesisResult, guards: Mapping[str, FigureGuard], ticker: str) -> None:
    """Resumen de la guardia de las secciones finales; los marcadores fuente.N que no se usan, fuera."""
    used = {m.group(1) for v in out.sections.values() for m in MARKER.finditer(v or "")}
    out.figure_markers = {k: v for k, v in out.figure_markers.items() if k in used}
    total = FigureGuard()
    for k in out.sections:
        g = guards.get(k)
        if g is None:
            continue
        total.to_markers.extend(g.to_markers)
        total.to_sources.extend(s for s in g.to_sources if s["marcador"] in out.figure_markers)
        total.removed.extend(g.removed)
        total.unquoted.extend(g.unquoted)
    seen: set[str] = set()
    total.to_sources = [s for s in total.to_sources if not (s["marcador"] in seen or seen.add(s["marcador"]))]
    out.guard = total.as_dict()
    if total.unquoted:
        logger.info("tesis v2 %s: %d citas no literales sin comillas", ticker, len(total.unquoted))
    if total.removed:
        logger.info("tesis v2 %s: %d cifras sin fuente quitadas: %s", ticker, len(total.removed),
                    "; ".join(total.removed[:20]))


def guard_warning(guard: Mapping[str, Any] | None) -> str | None:
    """Línea visible de la guardia de cifras: cuántas se enlazaron a su fuente y cuáles se quitaron."""
    if not guard:
        return None
    linked = int(guard.get("a_marcador") or 0) + int(guard.get("a_documento") or 0)
    removed = list(guard.get("detalle_quitadas") or [])
    n_removed = int(guard.get("quitadas") or 0)
    n_quotes = int(guard.get("citas_no_literales") or 0)
    if not linked and not n_removed and not n_quotes:
        return None
    text = f"Guardia de cifras: {linked} cifras del texto enlazadas a su dato o documento"
    if n_removed:
        sample = ", ".join(r.split(": ", 1)[-1] for r in removed[:6])
        text += f"; {n_removed} quitadas por no tener fuente ({sample})"
    else:
        text += "; ninguna quitada"
    if n_quotes:
        text += f"; {n_quotes} citas que no estaban literales en el documento pasan a estilo indirecto"
    return text + "."


_DOUBLE_TIMES = re.compile(r"(\d)x\s+veces\b")


def render(sections: Mapping[str, str], markers: Mapping[str, str]) -> dict[str, str]:
    """Sustituye los marcadores; «15,8x veces» (el marcador ya lleva la x) queda «15,8x»."""
    return {k: _DOUBLE_TIMES.sub(r"\1x", MARKER.sub(lambda m: markers.get(m.group(1), ""), v or ""))
            for k, v in sections.items()}


# --------------------------------------------------------------------------------------- guardar / leer

def _latest_row(db: Session, company: Company):
    from app.models.declared_input_value import DeclaredInputValue

    return db.scalars(select(DeclaredInputValue).where(
        DeclaredInputValue.company_id == company.id, DeclaredInputValue.input_key == INPUT_KEY,
        DeclaredInputValue.superseded_at.is_(None)).order_by(desc(DeclaredInputValue.id))).first()


def qualitative_brief(
    db: Session,
    company: Company,
    valuation: Mapping[str, Any],
    *,
    today: date | None = None,
    tenant_id: int | None = None,
) -> dict[str, Any]:
    """Informe cualitativo estructurado cuando no hay valoración cuantitativa (``SIN_VALORACION``).

    Garantiza cero cifras de valor razonable, cero precios objetivo y cero calificación (rating ``None``).
    """
    today = today or date.today()
    tid = tenant_id if tenant_id is not None else (db.info.get("tenant_id") if hasattr(db, "info") else None)
    tid_int = tid if type(tid) is int else None
    moat, profile = _load_moat(db, company)
    passages: list[dict[str, Any]] = []
    if db is not None and hasattr(db, "scalars"):
        try:
            passages = [
                {
                    "group": p.get("group"),
                    "document": p.get("document"),
                    "date": p.get("date"),
                    "text": str(p.get("text") or "")[:400],
                }
                for p in evidence_passages(db, company, tid_int)[:6]
            ]
        except Exception:  # noqa: BLE001
            passages = []
    drivers: list[dict[str, Any]] = []
    if db is not None and hasattr(db, "scalars") and tid_int is not None and tid_int > 0:
        try:
            from app.services.expert_team.thesis_v2_experts import _drivers

            drivers = _drivers(db, company.id, tid_int)[:10]
        except Exception:  # noqa: BLE001
            drivers = []
    arguments = _load_arguments(db, company, today)
    return {
        "status": "SIN_VALORACION",
        "ticker": company.ticker,
        "company": display_name(getattr(company, "name", None) or company.ticker),
        "as_of": today.isoformat(),
        "valuation_status": str(valuation.get("status") or "insufficient_data"),
        "reason": str(valuation.get("reason") or "datos insuficientes para valorar"),
        "rating": None,
        "fair_value": None,
        "bear_value": None,
        "base_value": None,
        "bull_value": None,
        "weighted_value_per_share": None,
        "profile": profile,
        "moat": moat,
        "passages": passages,
        "value_drivers": drivers,
        "arguments": arguments,
        "data_gaps": list(valuation.get("warnings") or []),
        "note": (
            "Informe cualitativo sin valoración cuantitativa (SIN_VALORACION): sin valor razonable, "
            "sin escenarios numéricos ni calificación por insuficiencia de datos."
        ),
    }


def generate_thesis_v2(db: Session, company: Company, *, reasoner: Reasoner | None = None, today: date | None = None,
                       tenant_id: int | None = None, timeout: float | None = None) -> dict[str, Any]:
    """Calcula, redacta (o reutiliza por huella) y guarda. Devuelve la tesis lista para mostrar."""
    from datetime import UTC, datetime

    from app.models.declared_input_value import DeclaredInputValue
    from app.services.async_bridge import run_from_any_context

    today = today or date.today()
    if tenant_id is None:
        tid = db.info.get("tenant_id")
        tenant_id = tid if type(tid) is int else None
    ctx = build_context(db, company, today=today, tenant_id=tenant_id)
    if reasoner is None:
        from app.core.config import get_settings
        from app.llm.factory import create_llm_provider
        from app.services.expert_team.service import provider_reasoner

        # Cada parte pide hasta 24.000 tokens: con el plazo general (120 s por petición) el proveedor la corta
        # a mitad y la tesis sale en error (POOL: 120,1 s y fuera). Plazo propio de esta llamada larga, y gasto
        # anotado con commit: sin él la sesión queda «idle in transaction» durante la llamada y Postgres la corta.
        # El tope de salida también es propio: el general (16.000) recortaba en
        # el adaptador los 24.000 pedidos por parte, así que la parte larga
        # llegaba truncada aunque el plazo diera de sobra. Sin cadena de
        # respaldo a propósito (ver STOP_HTTP): ante 402/429 la tesis para y
        # lo dice, no la escribe otro modelo sin dejar constancia de quién fue.
        base_settings = get_settings()
        settings = base_settings.model_copy(
            update={"llm_max_output_tokens": max(base_settings.llm_max_output_tokens, 24000)}
        )
        llm = create_llm_provider(
            settings,
            timeout_seconds=CALL_TIMEOUT_SECONDS,
            total_timeout_seconds=CALL_TOTAL_TIMEOUT_SECONDS,
        )
        with contextlib.suppress(AttributeError):
            llm.retry_rate_limited = False  # un 429 para la tesis en el primer intento (ver STOP_HTTP)
        reasoner = provider_reasoner(llm, db=db, commit_usage=True, temperature=0.0)
    if ctx.valuation.get("status") not in ("ok", "not_meaningful"):
        brief = qualitative_brief(db, company, ctx.valuation, today=today, tenant_id=tenant_id)
        return {"status": ctx.valuation.get("status"), "reason": ctx.valuation.get("reason"),
                "ticker": company.ticker, "valuation": ctx.valuation, "qualitative_brief": brief}
    row = _latest_row(db, company)
    cached = (row.metadata_ or {}).get("thesis") if row is not None else None
    # Desde un hilo con loop activo el puente espera con tope: el plazo total de la redacción más un margen
    # para guardar (antes 900 s fijos, por debajo de lo que la redacción podía tardar de verdad).
    wait = TOTAL_DEADLINE_SECONDS + 60 if timeout is None else timeout
    res = run_from_any_context(write_thesis(reasoner=reasoner, ctx=ctx, cached=cached), timeout=wait)
    if res.probability_choice and ctx.valuation.get("probabilities") and \
            res.probability_choice != ctx.valuation["probabilities"]["choice"]:
        from app.services.shareholder_irr_service import value_company

        ctx.valuation = value_company(db, company, today=today, probability_choice=res.probability_choice)
        ctx.switches = kill_switches(ctx.valuation, ctx.history)
    markers = thesis_markers(ctx)
    doc = {
        "status": res.status, "version": THESIS_V2_VERSION, "fingerprint": res.fingerprint,
        "sections": res.sections, "problems": res.problems[:20], "llm_calls": res.llm_calls,
        "probability_choice": res.probability_choice, "probability_reason": res.probability_reason,
        "figure_markers": res.figure_markers, "guard": res.guard,
        "missing": res.missing, "stopped": res.stopped,
    }
    markers = {**res.figure_markers, **markers}
    if res.status == "cached" and row is not None:
        # Reutilizar el cálculo original también al devolver un acierto de caché.
        return present(ctx, doc, markers, saved=row.metadata_ or {}, stale=False)
    if res.sections:
        if row is not None:
            row.superseded_at = datetime.now(UTC)
        weighted = (ctx.valuation.get("weighted") or {}).get("10")
        db.add(DeclaredInputValue(
            company_id=company.id, input_key=INPUT_KEY, segment_key="", base=Decimal(str(round(weighted or 0.0, 6))),
            unit="ratio", status="derivado", method="derive", as_of=today, model_family=THESIS_V2_VERSION,
            fingerprint=res.fingerprint, source_quote="Tesis v2 de los agentes expertos sobre la TIR determinista",
            metadata_={"thesis": doc, "markers": markers, "valuation_fingerprint": ctx.valuation.get("fingerprint"),
                       # lo que se pinta junto al texto, congelado con él: si la valoración cambia, la tesis
                       # guardada se sirve entera con sus cifras, no texto viejo con tablas de hoy
                       "tables": tables(ctx), "valuation_as_of": ctx.valuation.get("as_of"),
                       "sources": _source_titles(ctx), "section_layout": _section_layout(ctx),
                       "warnings": list(ctx.valuation.get("warnings") or [])},
        ))
        db.commit()
    return present(ctx, doc, markers)


def _source_titles(ctx: ThesisContext) -> list[str]:
    return sorted({p["document"] for p in ctx.passages if p.get("document")})


def _section_layout(ctx: ThesisContext) -> list[tuple[str, str, tuple[str, ...]]]:
    return [(k, _title(k, title, ctx), tn) for k, title, _, tn in active_sections(ctx)]


def present(ctx: ThesisContext, doc: Mapping[str, Any], markers: Mapping[str, str], *,
            saved: Mapping[str, Any] | None = None, stale: bool = True) -> dict[str, Any]:
    """La vigencia y la procedencia son independientes. Una instantánea vigente
    también conserva las cifras del reparto elegido, no las del reparto por defecto."""
    snapshot = saved or {}
    markers = {**dict(doc.get("figure_markers") or {}), **(snapshot.get("markers") or markers)}
    # El estado se deduce de los marcadores originales, nunca del método que se usaría hoy.
    qualitative = "valoracion.motivo" in markers
    choice = None if qualitative or "pond.tir10" not in markers else doc.get("probability_choice")
    rendered = render(doc.get("sections") or {}, markers)
    layout = snapshot.get("section_layout") or _section_layout(ctx)
    if snapshot.get("tables"):
        tabs = dict(snapshot["tables"])
        if not stale:  # Único anexo vivo, no forma parte del cálculo ni de la huella.
            tabs["catalizadores"] = catalyst_table(ctx.catalysts)
        as_of = snapshot.get("valuation_as_of")
        warnings = list(snapshot.get("warnings") or [])
    else:
        tabs = tables(ctx)
        if saved is not None and stale:  # legado sin tablas: no atribuirle los escenarios actuales
            for name in ("escenarios", "descomposicion", "supuestos", "sensibilidad", "descuenta"):
                tabs.pop(name, None)
        as_of = ctx.valuation.get("as_of")
        warnings = list(ctx.valuation.get("warnings") or [])
    if saved is not None and stale:
        warnings.insert(0, "tesis desactualizada: el texto" + (" y las tablas son" if saved.get("tables") else " es")
                        + " del cálculo guardado" + (f" a {saved['valuation_as_of']}" if saved.get("valuation_as_of") else "")
                        + ("" if saved.get("tables") else "; las tablas son las de hoy y pueden no cuadrar con el texto")
                        + "; hay que regenerarla")
    if saved is not None and "sources" not in saved:
        warnings.append("Esta versión no guardó el listado de fuentes documentales. No se le atribuyen las de hoy.")
    line = guard_warning(doc.get("guard"))
    if line and line not in warnings:
        warnings.append(line)
    missing = {k: str(v) for k, v in dict(doc.get("missing") or {}).items() if not rendered.get(k)}
    for line in missing_warnings(missing, len(layout), doc.get("stopped")):
        if line not in warnings:
            warnings.append(line)
    return {
        "status": doc.get("status"), "ticker": ctx.ticker, "company": ctx.company, "version": doc.get("version") or THESIS_V2_VERSION,
        "as_of": as_of, "fingerprint": doc.get("fingerprint"),
        "probability_status": "not_applicable" if qualitative else ("selected" if choice else "absent"),
        "valuation_reason": markers.get("valoracion.motivo") or None,
        "probability_choice": choice, "probability_reason": doc.get("probability_reason") if choice else None,
        "sections": [{"key": k, "title": title,
                      "text": rendered.get(k) or (f"N/D ({missing[k]})" if k in missing else ""),
                      "tables": [tabs[n] for n in tn if n in tabs and (n not in ("expertos", "catalizadores") or tabs[n]["rows"])]}
                     for k, title, tn in layout],
        "headline": {"price": markers.get("punto.precio"), "tir5": markers.get("pond.tir5"),
                     "tir10": markers.get("pond.tir10"), "base_tir10": markers.get("esc.base.tir10"),
                     "multiple": markers.get("punto.multiplo"), "peers_median": markers.get("comparables.mediana"),
                     "cost_of_equity": markers.get("tasa.coste_capital")},
        "warnings": warnings,
        "sources": _source_titles(ctx) if saved is None else list(saved.get("sources") or []),
        "llm_calls": doc.get("llm_calls"),
        **({"stopped": doc["stopped"]} if doc.get("stopped") else {}),
    }


def missing_warnings(missing: Mapping[str, str], total: int, stopped: str | None) -> list[str]:
    """Avisos visibles de una tesis incompleta: cuántas secciones quedaron N/D y por qué."""
    out: list[str] = []
    if stopped:
        out.append(f"tesis v2 parada sin reintentar: {stopped}")
    if missing:
        reasons = ", ".join(sorted(set(missing.values())))
        out.append(f"tesis incompleta: {len(missing)} de {total} secciones N/D ({reasons}); "
                   "al regenerarla solo se piden esas")
    return out


def _title(key: str, title: str, ctx: ThesisContext) -> str:
    """El título del historial dice cuántos ejercicios hay de verdad (ESEF trae cinco, no diez)."""
    if key == "historial" and ctx.history:
        n = min(len(ctx.history), 10)
        return title.replace("diez años", f"{n} ejercicios" if n != 10 else "diez años")
    return title


def read_thesis_v2(db: Session, company: Company, *, today: date | None = None) -> dict[str, Any] | None:
    """Reabrir no recalcula el documento. El contexto actual sirve para detectar cambios."""
    row = _latest_row(db, company)
    if row is None:
        return None
    meta = row.metadata_ or {}
    doc = meta.get("thesis") or {}
    # Compatibilidad con versiones anteriores a guardar tablas: reconstruirlas
    # con el reparto de la tesis, que la huella de valoración no distingue.
    can_rebuild = not meta.get("tables") and "valoracion.motivo" not in (meta.get("markers") or {})
    choice = doc.get("probability_choice") if can_rebuild else None
    ctx = build_context(db, company, today=today or date.today(),
                        probability_choice=choice if isinstance(choice, str) else None)
    if ctx.valuation.get("status") not in ("ok", "not_meaningful"):
        return None
    same = meta.get("valuation_fingerprint") == ctx.valuation.get("fingerprint")
    if same and "sources" in meta:
        same = doc.get("fingerprint") == thesis_fingerprint(ctx)
    markers = meta.get("markers") or (thesis_markers(ctx) if same else {})
    out = present(ctx, doc, markers, saved=meta, stale=not same)
    out["stale"] = not same
    return out


def attach_to_thesis_run(db: Session, run_id: int, ticker: str) -> dict[str, Any]:
    """Tras confirmar la tesis: genera (o reutiliza por huella) la tesis v2 y lo anota en el run. Nunca lanza."""
    from app.core.config import get_settings
    from app.models.entities import WorkflowRun
    from app.services.company_resolver import resolve_company

    if not getattr(get_settings(), "thesis_v2_enabled", True):
        return {"status": "disabled"}
    tenant_id = db.info.get("tenant_id")
    if type(tenant_id) is not int or tenant_id <= 0:
        return {"status": "no_tenant"}
    try:
        company = resolve_company(db, ticker)
        if company is None:
            outcome: dict[str, Any] = {"status": "no_company"}
        else:
            out = generate_thesis_v2(db, company, tenant_id=tenant_id)
            outcome = {"status": out.get("status"), "llm_calls": out.get("llm_calls"),
                       "fingerprint": out.get("fingerprint")}
            nd = [sec["key"] for sec in out.get("sections") or [] if str(sec.get("text") or "").startswith("N/D (")]
            if nd:
                outcome["missing"] = nd
            if out.get("stopped"):
                outcome["stopped"] = out["stopped"]
    except Exception as exc:  # noqa: BLE001 - la tesis ya está publicada
        db.rollback()
        outcome = {"status": "error", "problems": [type(exc).__name__]}
    try:
        run = db.get(WorkflowRun, run_id)
        if run is not None:
            payload: dict[str, Any] = {**(run.result_payload or {}), "thesis_v2": outcome}
            if outcome.get("stopped"):
                # Visible en el job (no solo en el log): el run termina, pero degradado y con el motivo.
                payload["degraded"] = {"step": "thesis_v2", "reason": outcome["stopped"]}
                logger.warning("tesis v2 degradada run=%s ticker=%s: %s", run_id, ticker, outcome["stopped"])
            run.result_payload = payload
            db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
    return outcome


__all__ = [
    "ARCHETYPE_ADDENDA",
    "INPUT_KEY",
    "SECTION_GUIDES",
    "attach_to_thesis_run",
    "SECTIONS",
    "THESIS_V2_VERSION",
    "ThesisContext",
    "archetype_addendum",
    "build_context",
    "generate_thesis_v2",
    "implied_growth",
    "kill_switches",
    "qualitative_brief",
    "read_thesis_v2",
    "render",
    "tables",
    "thesis_markers",
    "write_thesis",
]
