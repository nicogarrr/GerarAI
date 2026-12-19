"""Narrativa extensa de la tesis REDACTADA por el modelo configurado (OpenCode Go).

A diferencia del selector de plantillas de `thesis_narrative_llm.py` (el modelo
solo elegia ids, 200 tokens), aqui el modelo SI escribe la explicacion larga
que pide el dueno: que significa cada cifra, que supuestos la sostienen, de que
fuente sale y que no sabemos. El anclaje es por construccion:

- El paquete de hechos lo monta el codigo con las relaciones cifra-campo-
  unidad-periodo ya verificadas (mismas plantillas deterministicas de base).
- La salida se valida fail-closed: ninguna cifra ni URL que no este en el
  paquete; cada cifra de un título o párrafo requiere un hecho citado en la
  misma sección, con secciones obligatorias y gaps explicitos, sin veredictos de
  compra/venta (tesis provisional explicativa, no recomendacion publicable).
- El RAG NO se vuelca: el paquete solo expone titulo y localizador de cada
  documento (nunca el texto del chunk), asi el modelo no puede transcribir
  prosa de terceros ni filtrar contenido interno como si fuera analisis.
- Toda llamada registra consumo y el modelo ejecutado (traza real vs fallback)
  para que el despliegue pueda verificar que la tesis usa el modelo Go
  configurado y no otro.

Cualquier fallo (flag, proveedor, presupuesto, red, JSON o validacion) degrada
a una sintesis DETERMINISTA estructurada desde el mismo paquete de hechos
(fundamentales, valoracion de esta corrida, noticias/filings con cita y
fecha): sin modelo, sin cifras nuevas y etiquetada como factual. Solo sin
un minimo de hechos anclados se devuelve None.
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.i18n import current_language
from app.core.sql_chunks import sql_in_chunks
from app.llm import (
    LLMRequest,
    Message,
    ResponseFormat,
    parse_json_response,
)
from app.llm.thesis_go import create_thesis_narrative_provider
from app.models.entities import Company, Document, FinancialFact
from app.services.async_bridge import run_from_any_context
from app.services.budget import BudgetController
from app.services.framework_terms_es import framework_term_es
from app.services.library_context import evidence_role_label
from app.services.llm_output_guard import inspect_text
from app.services.llm_proposal_runner import paid_model_risk
from app.services.memo_text_es import date_es, percent_es
from app.services.number_format import format_compact_es
from app.services.prompt_registry import get_prompt
from app.services.text_clip import clip_words
from app.services.thesis_discovery_sweep import (
    discovery_sweep_enabled,
    discovery_sweep_prompt_block,
    run_discovery_sweep,
)
from app.services.thesis_narrative_common import narrative_reasoning_effort as _effort
from app.services.thesis_narrative_llm import _source_locator
from app.services.thesis_professional_standard import (
    professional_standard_enabled,
    professional_standard_prompt_block,
)
from app.valuation.currency import is_currency_code
from app.valuation.engines.base import margin_of_safety_reference

logger = logging.getLogger(__name__)

# Secciones cerradas: el modelo elige contenido, no estructura nueva.
SECTION_IDS = (
    "que_sabemos",
    "como_se_construye",
    "fuentes_y_anclaje",
    "lo_que_no_sabemos",
)
_MANDATORY_IDS = frozenset({"que_sabemos", "fuentes_y_anclaje", "lo_que_no_sabemos"})

# Nota de reintento por regla rechazada: acota la correccion pedida al
# modelo SIN relajar ninguna validacion. Nunca incluye salidas del modelo,
# hechos del paquete ni datos del tenant.
_RETRY_NOTES = {
    "sin_secciones": "Devuelve un objeto JSON con la clave secciones.",
    "seccion_invalida": (
        "Usa solo ids de seccion del contrato, sin repetir, con titulo breve "
        "y entre 1 y 6 parrafos por seccion."
    ),
    "fact_ids_invalidos": (
        "Cada seccion debe declarar fact_ids no vacios que existan en el "
        "paquete de hechos."
    ),
    "parrafo_invalido": "Cada parrafo debe tener entre 40 y 2000 caracteres.",
    "url_detectada": "No escribas ninguna URL ni dominio.",
    "lenguaje_veredicto": (
        "No uses lenguaje de veredicto (comprar, vender, recomendar): la "
        "tesis es explicativa y provisional."
    ),
    "markup_detectado": "Responde en texto plano, sin markdown ni HTML.",
    "cifra_no_anclada": (
        "No escribas ninguna cifra que no aparezca exactamente en un hecho "
        "del paquete: ni redondeos, ni derivadas, ni ordinales."
    ),
    "cifra_no_citada_en_seccion": (
        "Cada cifra del título o párrafo debe aparecer en alguno de los "
        "hechos citados por esa misma sección: añade la cita correcta o retira la cifra."
    ),
    "escenario_importe_no_anclado": "Conserva el importe del hecho de valoración del mismo escenario.",
    "escenario_divisa_no_anclada": "No cambies ni supongas la divisa de un escenario.",
    "escenario_no_citado": "Cita el hecho de valoración del mismo escenario o retira la cifra.",
    "obligatorias_ausentes": (
        "Incluye todas las secciones obligatorias del contrato."
    ),
    "orden_indebido": (
        "Respeta el orden del contrato: que_sabemos primero y "
        "lo_que_no_sabemos la ultima."
    ),
    "longitud_total": (
        "La explicacion completa debe tener entre 800 y 20000 caracteres: "
        "desarrolla cada seccion con mas detalle anclado."
    ),
    "anclaje_insuficiente": (
        "Cita en conjunto al menos 3 hechos distintos del paquete."
    ),
    "json_no_parseable": "Responde solo con JSON valido, sin texto adicional.",
    "respuesta_degradada": "Responde completo, sin cortar la salida.",
}


_OUTPUT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "secciones": {
            "type": "array",
            "minItems": 3,
            "maxItems": 4,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "titulo", "parrafos", "fact_ids"],
                "properties": {
                    "id": {"type": "string", "enum": list(SECTION_IDS)},
                    "titulo": {"type": "string"},
                    "parrafos": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 6,
                        "items": {"type": "string"},
                    },
                    "fact_ids": {
                        "type": "array",
                        "minItems": 1,
                        "items": {"type": "string"},
                    },
                },
            },
        }
    },
    "required": ["secciones"],
}

_DISCLAIMER_SECTION = {
    "titulo": "Salvedad",
    "parrafos": [
        "Esto no es recomendación de inversión. Es una explicación provisional "
        "de las cifras, supuestos y fuentes registradas en esta tesis, con los "
        "huecos de datos indicados: contrasta las fuentes y haz tu propio "
        "análisis antes de decidir."
    ],
}

_URL_RE = re.compile(
    r"(?:[a-z][a-z0-9+.-]*://|www\.)[^\s<>\"'\[\]()]+|"
    r"\b(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/[^\s<>\"'\[\]()]*)?",
    re.IGNORECASE,
)
_NUMBER_RE = re.compile(r"-?\d[\d.,]*%?")
_MARKUP_RE = re.compile(r"<[a-zA-Z/][^>]*>|^#{1,6}\s|\*\*[^*]+\*\*", re.MULTILINE)
# Enteros triviales (conteos, ordinales, secciones): no son cifras de mercado.
_TRIVIAL_INTS = {str(n) for n in range(0, 13)}
# El modelo no decide recomendaciones: la tesis es explicativa y provisional.
_VERDICT_RE = re.compile(
    r"\b(comprar|vender|sobreponderar|infraponderar|recomendamos|recomendacion de (compra|venta))\b",
    re.IGNORECASE,
)

# Equivalencias demostradas de presentacion (no cambian el contenido):
# **negrita**, __negrita__, `codigo`, encabezados ATX y etiquetas HTML.
_MD_EM_RE = re.compile(r"\*\*([^*]+)\*\*|__([^_]+)__|`([^`]+)`")
_MD_HEADER_RE = re.compile(r"^#{1,6}\s+", re.MULTILINE)
_HTML_TAG_RE = re.compile(r"<[a-zA-Z/][^>]*>")


def _strip_markup(text: str) -> str:
    """Quita marcadores de presentacion dejando el texto interior intacto.

    Equivalencia demostrada: «**cifra**» y «cifra» son el mismo contenido; la
    capa de render ya la posee el codigo. Las comprobaciones de URL y
    veredicto se hacen SIEMPRE sobre el texto original, asi que un enlace o
    un veredicto escondido en una etiqueta sigue rechazando el parrafo.
    """
    out = _MD_HEADER_RE.sub("", text)
    out = _MD_EM_RE.sub(lambda m: next(g for g in m.groups() if g is not None), out)
    out = _HTML_TAG_RE.sub("", out)
    return re.sub(r"[ \t]{2,}", " ", out).strip()


def _norm_number(token: str) -> str | None:
    """Normaliza una cifra a forma canonica para comparar pack vs salida.

    Acepta formato es-ES (1.234,56) y en-US (1234.56): el modelo copia la
    cifra tal cual aparece en el hecho y ambas superficies deben casar.
    """
    t = _surface_key(token)
    if not t:
        return None
    neg = t.startswith("-")
    t = t.lstrip("+-")
    # Miles es-ES: 1.234 o 1.234.567 con decimales tras coma opcionales.
    if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", t):
        t = t.replace(".", "")
    t = t.replace(",", ".")
    try:
        d = Decimal(t).normalize()
    except InvalidOperation:
        return None
    return ("-" if neg else "") + format(d, "f")


def _surface_key(token: str) -> str | None:
    """Superficie limpia de un token: sin % ni UNA puntuación de cierre.

    El % cierra el token: la puntuación natural de la prosa queda fuera
    («22,9%.» tokeniza «22,9%»). Un separador antes del % («22,9.%») es token
    malformado, no puntuación de cierre: no se arregla el interior. Fuera del
    %, una única puntuación de cierre («642.62,» al final de una enumeración)
    nunca es parte de la cifra; «642.62,,» o «642.62.,» son basura tipográfica
    y se conservan para que el normalizador las rechace.
    """
    t = token.strip()
    if t.endswith("%"):
        t = t[:-1].strip()
    elif len(t) >= 2 and t[-1] in ".," and t[-2].isdigit():
        t = t[:-1]
    return t or None


# Un solo punto seguido de exactamente 3 dígitos, sin coma: «0.021», «1.250».
# Es la única superficie con doble lectura (miles es-ES vs decimal de 3
# cifras); «1.234.567» o «1.234,56» no la tienen.
_AMBIGUOUS_SURFACE_RE = re.compile(r"^-?\d{1,3}\.\d{3}$")


def _allowed_numbers(facts: list[dict]) -> tuple[set[str], set[str]]:
    """(canónicas no ambiguas, superficies ambiguas literales del pack).

    Una superficie ambigua nunca aporta su canónica: «0.021» en el pack no
    ancla «21» en la prosa ni al revés. Solo ancla por igualdad literal de
    superficie, que prueba COPIA de la superficie, no equivalencia de
    magnitud. Las formas explícitas («21») siguen aportando su canónica aun
    cuando coexistan con una ambigua.
    """
    allowed = set(_TRIVIAL_INTS)
    surfaces: set[str] = set()
    for fact in facts:
        # Texto y fuente: el modelo ve ambos en el paquete y puede citar los
        # dos («sección 13 del memo»), asi que ambos anclan cifras permitidas.
        for field in (fact["texto"], fact["fuente"]):
            for match in _NUMBER_RE.findall(field):
                surface = _surface_key(match)
                if surface and _AMBIGUOUS_SURFACE_RE.match(surface):
                    surfaces.add(surface)
                    continue
                norm = _norm_number(match)
                if norm is not None:
                    allowed.add(norm)
    return allowed, surfaces


def _fact_id(n: int) -> str:
    """Identificador de hecho SIN dígitos: fA, fB, ..., fZ, fAA, ...

    El id viaja al prompt y el modelo lo copia a veces en la prosa; con
    dígitos («f15») esa copia caía en cifra_no_anclada. Con letras no hay
    token numérico que copiar y la validación no cambia.
    """
    letters = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters = chr(ord("A") + rem) + letters
    return "f" + letters


def _visible_fuente(fuente: str) -> str:
    """Localizador visible para el modelo: NUNCA con URL/host.

    El localizador real (con URL) lo conserva el código para las citas que
    inserta; el modelo no necesita ver dominios y, si los ve, los copia a la
    prosa (rechazo url_detectada medido 2026-10-26, host del paquete).
    """
    if _URL_RE.search(fuente):
        # Un titular o una URL acreditan publicación/registro, NO veracidad:
        # la palabra "verificada" aquí se coló a la narrativa como claim falso.
        return (
            "Fuente registrada por el código (el localizador completo lo "
            "inserta la capa de citas); acredita publicación, no veracidad."
        )
    return fuente


#: Conjunto cerrado de métricas de fundamentales que entran en el paquete,
#: con su etiqueta (misma tabla que thesis_service._METRIC_LABELS_ES; se
#: duplica aquí para no crear un ciclo de importación tesis<->narrativa).
_FUNDAMENTAL_LABELS: dict[str, str] = {
    "revenue": "Ingresos",
    "free_cash_flow": "Flujo de caja libre",
    "fcf_margin": "Margen de FCF",
    "revenue_growth": "Crecimiento de ingresos",
    "operating_cash_flow": "Flujo de caja operativo",
    "capital_expenditure": "Gasto de capital (CapEx)",
    "net_debt": "Deuda neta",
    "shares_diluted": "Acciones diluidas",
    "cash_and_equivalents": "Efectivo y equivalentes",
    "total_debt": "Deuda total",
}

#: Etiquetas de drivers del marco con dato (claves conocidas; el resto se
#: muestra como clave entre comillas, nunca traducida a una frase inventada).
_DRIVER_LABELS_ES: dict[str, str] = {
    "ad_impressions": "impresiones publicitarias",
    "price_per_ad": "precio por anuncio",
    "daily_active_people": "personas activas al día",
    "family_arpu": "ingreso medio por usuario de la familia de apps",
    "operating_margin": "margen operativo",
    "capex": "gasto de capital",
}


def _fact_source_locator(fact: FinancialFact) -> str:
    """Localizador real del hecho financiero: URL del documento fuente si el
    registro la tiene (un id de fact NO sustituye la URL), si no, etiqueta."""
    # nosemgrep: gerarai-broad-except-pass -- localizador opcional de la sesion; nunca rompe el paquete
    try:
        from sqlalchemy.orm import object_session

        session = object_session(fact)
        if session is not None and fact.source_id is not None:
            document = session.get(Document, fact.source_id)
            if document is not None and document.source_url:
                return document.source_url
    except Exception:  # noqa: BLE001 - el localizador nunca rompe el paquete
        pass
    return f"Registro interno de datos financieros ({fact.source_type})."


_METRIC_RECORD_RE = re.compile(r"^[A-Za-z_]*Metric #\d+:\s*")
_DEFINITION_SUFFIX_RE = re.compile(r";\s*definition=\S+\s*$")


def _assumption_basis_text(entry: dict) -> str:
    """Base legible del supuesto: la fórmula registrada SIN identificadores
    técnicos internos (clase del cálculo, nº de registro), y la marca
    explícita «sin base documentada externa» cuando el supuesto es política
    del modelo (distinto de «no existe el parámetro»: el valor sí existe)."""
    basis = str((entry or {}).get("basis") or "").strip()
    basis = _METRIC_RECORD_RE.sub("", basis)
    basis = _DEFINITION_SUFFIX_RE.sub("", basis).strip()
    if (entry or {}).get("source_type") == "model_policy":
        suffix = "política del modelo, sin base documentada externa"
        return f"{basis} ({suffix})" if basis else suffix
    return basis or "política del motor"


def _visible_medio(source: str) -> str:
    """Nombre del medio sin forma de localizador, solo para el prompt.

    Representación legible y reversible: se retira el esquema y el
    prefijo "www." y cada punto se separa con un espacio, conservando
    TODOS los componentes del nombre en orden (sin inferir marca ni
    recortar sufijos): "waterford-news.ie" -> "waterford-news ie",
    "finance.yahoo.com" -> "finance yahoo com". La prohibición de
    host/URL en prosa se mantiene absoluta y la fuente real no cambia:
    las citas del resultado las inserta el código desde fact["fuente"].
    """
    visible = source.strip()
    visible = re.sub(r"^[a-z][a-z0-9+.-]*://", "", visible, flags=re.IGNORECASE)
    visible = re.sub(r"^www\.", "", visible, flags=re.IGNORECASE)
    return visible.replace(".", " ")


def fact_pack(
    company: Company,
    valuation: dict,
    long_term_model: dict,
    hypothesis: str | None,
    news_items: list[dict],
    filing_items: list[dict] | None = None,
    rag_context: list[dict] | None = None,
    financial_facts: list[FinancialFact] | None = None,
    fact_locators: dict[int, str] | None = None,
    ownership_facts: list[tuple[str, str]] | None = None,
) -> list[dict]:
    """Paquete deterministico de hechos citables: la unica materia del modelo.

    Cada entrada es {"id", "texto", "fuente"}; el texto lleva la cifra con su
    campo, unidad y periodo, y la fuente es un localizador verificable. El RAG
    aporta SOLO titulo + localizador: su prosa nunca entra en el prompt.
    """
    facts: list[dict] = []

    def add(texto: str, fuente: str) -> None:
        facts.append({"id": _fact_id(len(facts) + 1), "texto": texto, "fuente": fuente})

    # El importe intrínseco y la cotización tienen procedencias separadas.
    # Los resultados guardados antiguos sin una comparación certificada no
    # prueban que el precio y el escenario se expresen en la misma unidad.
    currency_meta = valuation.get("currency") or {}
    currency = valuation.get("value_currency")
    comparable = (
        isinstance(currency_meta, dict)
        and currency_meta.get("price_comparable") is True
        and currency_meta.get("price_origin") == "declared"
        and bool(currency)
        and currency_meta.get("price_currency") == currency
        and valuation.get("status") != "insufficient_data"
        and valuation.get("current_price") is not None
    )

    def money(amount: float) -> str:
        if currency:
            return f"{amount:.2f} {currency}"
        return f"{amount:.2f} (divisa no declarada por la valoracion)"
    status = valuation.get("status")
    price = valuation.get("current_price") if comparable else None
    reverse = (valuation.get("reverse_dcf") or {}) if comparable else {}
    base = valuation.get("base_value")
    mos = valuation.get("margin_of_safety")
    internal = _VALUATION_LOCATOR
    # Referencia honesta del precio: con fecha de cierre si el paquete la
    # trae; sin ella no se afirma actualidad («precio actual» sería falso).
    raw_as_of = str(((long_term_model or {}).get("trace") or {}).get("market_as_of") or "")[:10]
    # Solo una fecha ISO valida referencia el cierre; una malformada equivale
    # a ausente (nunca se inventa ni se asume el dia de hoy).
    try:
        _parsed_as_of = datetime.fromisoformat(raw_as_of).date() if raw_as_of else None
    except ValueError:
        _parsed_as_of = None
    if _parsed_as_of is not None:
        price_ref = (
            f"último precio registrado de {company.ticker} al {date_es(raw_as_of)}"
        )
    else:
        price_ref = (
            f"último precio registrado de {company.ticker} "
            "(fecha de cierre no disponible en este paquete)"
        )

    if status:
        add(
            f"Estado de la valoración de {company.ticker}: {status} "
            "(provisional-explicativa; no es un veredicto publicable).",
            internal,
        )
    if price is not None:
        add(f"{price_ref[0].upper() + price_ref[1:]}: {money(price)}.", internal)
    else:
        add("Comparación con la cotización N/D: no hay un precio en la misma unidad verificable.", internal)
    if base is not None:
        add(f"Escenario base del modelo: {money(base)} por acción.", internal)
    bear = valuation.get("bear_value")
    bull = valuation.get("bull_value")
    expected = valuation.get("expected_value")
    if bear is not None:
        add(f"Escenario pesimista (bear): {money(bear)} por acción.", internal)
    else:
        # A negative raw bear can be withheld from the displayed range while
        # still contributing to the expected value. Preserve the engine's
        # explanation, not a guessed zero or an inferred weighting policy.
        scenario_notes = valuation.get("scenario_notes")
        bear_note = scenario_notes.get("bear") if isinstance(scenario_notes, dict) else None
        if isinstance(bear_note, str) and bear_note.strip():
            add(f"Escenario pesimista (bear) N/D. {bear_note.strip()}", internal)
    if bull is not None:
        add(f"Escenario optimista (bull): {money(bull)} por acción.", internal)
    if expected is not None:
        add(f"Valor esperado del modelo: {money(expected)} por acción.", internal)
    if mos is not None and price is not None and base is not None and base > 0:
        ref_label, ref_value = margin_of_safety_reference(valuation) or ("escenario base", base)
        add(
            f"Margen de seguridad: {percent_es(mos)} "
            f"({ref_label} de {money(ref_value)} frente al precio).",
            internal,
        )
    growth = reverse.get("required_revenue_growth")
    if growth is not None:
        add(
            "Con los supuestos de este DCF inverso, ese precio registrado exigiría "
            f"un crecimiento de ingresos del {percent_es(growth)} anual.",
            internal,
        )
    missing = list(valuation.get("missing_inputs") or [])
    if missing:
        add(
            "Inputs de valoración ausentes: " + ", ".join(missing) + ".",
            "Sección 21 del memo (datos pendientes).",
        )
    framework = (long_term_model or {}).get("framework") or {}
    if framework.get("label"):
        add(
            f"Marco de análisis de la empresa: {framework.get('label')}. "
            f"Pregunta primaria: {framework.get('primary_question')}.",
            "Clasificador interno de marcos (company_framework).",
        )
    mandatory_missing = list((long_term_model or {}).get("missing_mandatory_drivers") or [])
    if mandatory_missing:
        # Etiquetas en español (nunca la clave interna, que el LLM repetiría
        # tal cual) y aclaración de que no bloquean la valoración.
        labels = [
            _DRIVER_LABELS_ES.get(key) or framework_term_es(key) or key.replace("_", " ")
            for key in mandatory_missing
        ]
        add(
            "Datos operativos del marco sin dato (no figuran en el XBRL; no bloquean "
            "la valoración, que proyecta con el crecimiento histórico): "
            + ", ".join(labels)
            + ".",
            "Motor fundamental de largo plazo.",
        )

    # Fundamentales reportados (snapshot): existen en el punto de llamada y
    # sin ellos la narrativa declara huecos FALSOS (medido 2026-10-26: la
    # tesis dijo "no se detallan flujos, tasa, terminal" existiendo).
    present = [
        fact
        for metric in _FUNDAMENTAL_LABELS
        for fact in (financial_facts or [])
        if fact.metric == metric
    ]
    if present:
        add(
            "Bloque de fundamentales: cada cifra declara su métrica, unidad, "
            "periodo y si es dato reportado o cifra derivada; cifras de "
            "periodos distintos NO son comparables entre sí.",
            "Registro interno de datos financieros.",
        )
        for fact in present:
            label = _FUNDAMENTAL_LABELS[fact.metric]
            if fact.metric in {"fcf_margin", "revenue_growth"} and fact.unit in {
                "decimal",
                "ratio",
            }:
                valor = percent_es(float(fact.value))
            else:
                compact = format_compact_es(fact.value) or str(fact.value)
                valor = (
                    f"{compact} {fact.unit}"
                    if fact.unit and len(fact.unit) == 3 and fact.unit.isupper()
                    else compact
                )
            reported = getattr(fact, "is_reported", None)
            if reported is True:
                # Reportado != contenido verificado: la fuente acredita
                # publicacion/registro, nunca veracidad.
                origen = (
                    f"dato reportado (fuente {fact.source_type}; "
                    "la fuente acredita publicación, no veracidad)"
                )
            elif reported is False:
                # Derivada por ingesta de partidas reportadas: no es un dato
                # reportado y no se presenta con la misma etiqueta de fuente.
                origen = (
                    f"cifra derivada de partidas {fact.source_type}; "
                    "no es un dato reportado"
                )
            else:
                # Estado desconocido: no se convierte ni en reportado ni en
                # derivado.
                origen = (
                    f"estado de reporte no disponible "
                    f"(fuente registrada: {fact.source_type})"
                )
            add(
                f"{label} de {company.ticker}: {valor} "
                f"(periodo {fact.period}; {origen}).",
                _fact_source_locator(fact),
            )



    # Supuestos del motor (bloque "assumptions" del modelo fundamental): NO
    # son datos realizados ni fuentes externas; el texto lo dice explícito.
    # Forma real verificada contra el objeto persistido (2026-10-26):
    # long_term_model["assumptions"][key] = {value, unit, source_type, basis,
    # source_fact_ids, confidence}; horizon_years y as_of_period al mismo nivel.
    assumptions = (long_term_model or {}).get("assumptions") or {}
    if assumptions:
        parts = []
        if (assumptions.get("revenue_growth") or {}).get("value") is not None:
            parts.append(
                "crecimiento de ingresos del "
                + percent_es(assumptions["revenue_growth"]["value"])
                + " anual (base: "
                + _assumption_basis_text(assumptions["revenue_growth"])
                + ")"
            )
        if (assumptions.get("fcf_margin") or {}).get("value") is not None:
            parts.append(
                "margen FCF del "
                + percent_es(assumptions["fcf_margin"]["value"])
                + " (base: "
                + _assumption_basis_text(assumptions["fcf_margin"])
                + "; otra base y otro periodo que el margen FCF registrado de "
                "un año concreto: no son la misma cifra)"
            )
        if (assumptions.get("wacc") or {}).get("value") is not None:
            parts.append(
                "tasa de descuento (WACC) del "
                + percent_es(assumptions["wacc"]["value"])
                + " (base: "
                + _assumption_basis_text(assumptions["wacc"])
                + ")"
            )
        if (assumptions.get("terminal_growth") or {}).get("value") is not None:
            parts.append(
                "crecimiento terminal del "
                + percent_es(assumptions["terminal_growth"]["value"])
                + " ("
                + _assumption_basis_text(assumptions["terminal_growth"])
                + ")"
            )
        horizon = (long_term_model or {}).get("horizon_years")
        if horizon:
            parts.append(f"horizonte de proyección de {int(horizon)} años")
        as_of = (long_term_model or {}).get("as_of_period")
        if as_of:
            parts.append(f"datos de corte {as_of}")
        if parts:
            add(
                "Supuestos del motor de valoración (supuestos del modelo, no "
                "datos realizados ni fuentes externas): " + ", ".join(parts) + ".",
                "Motor fundamental de largo plazo.",
            )
        # URLs reales de los supuestos (wacc/terminal) van SOLO al localizador
        # (cita del código): nunca al texto que ve el modelo.
        for key in ("wacc", "terminal_growth"):
            urls = (assumptions.get(key) or {}).get("source_urls") or []
            if urls:
                add(
                    f"El motor registró una fuente externa para el supuesto "
                    f"«{key}»; su registro no implica verificación de su contenido.",
                    urls[0],
                )

    # Reverse DCF: valor resuelto y estado (supuestos del motor). Forma real:
    # {required_revenue_growth, market_price, solved_value_per_share,
    # out_of_bounds, status, trace} — sin fcf_margin a primer nivel.
    solved = reverse.get("solved_value_per_share")
    if solved is not None:
        add(
            f"A ese precio registrado, el DCF inverso resuelve un valor de {money(solved)} "
            "por acción (salida del motor con sus supuestos).",
            internal,
        )
    if reverse.get("out_of_bounds"):
        add(
            "El DCF inverso quedó fuera de rango con los supuestos actuales: "
            "el crecimiento exigido no es resoluble dentro de los límites del motor.",
            internal,
        )

    # Drivers del marco CON dato (los sin dato ya se declaran como huecos).
    sourced = [
        driver
        for driver in (long_term_model or {}).get("driver_model") or []
        if driver.get("status") == "sourced" and driver.get("value") is not None
    ][:4]
    for driver in sourced:
        label = _DRIVER_LABELS_ES.get(driver.get("key") or "", f'driver "{driver.get("key")}"')
        ids = driver.get("source_fact_ids") or []
        locator = (fact_locators or {}).get(ids[0]) if ids else None
        valor = format_compact_es(driver["value"]) or str(driver["value"])
        unit = driver.get("unit") or ""
        period = driver.get("period") or "periodo no disponible"
        add(
            f"Driver del marco con dato registrado — {label}: {valor}"
            + (f" {unit}" if unit and unit != "unknown" else "")
            + f" (periodo {period}).",
            locator or "Registro interno de datos financieros.",
        )
    if hypothesis:
        add(
            f"Hipótesis de trabajo registrada (interpretación, no hecho): {hypothesis}",
            "Registro interno de la tesis.",
        )
    for item in list(news_items or [])[:5]:
        headline = str(item.get("source_headline") or "").strip()
        source = _visible_medio(str(item.get("source") or "").strip())
        if not headline or not source:
            continue
        day = date_es(str(item.get("date") or "")[:10])
        date_source = item.get("date_source")
        if day and date_source == "source":
            texto = f'{source} publicó el {day} "{clip_words(headline, 160)}".'
        elif day and date_source == "gdelt_first_seen":
            texto = f'{source} publicó "{clip_words(headline, 160)}", visto en GDELT el {day}.'
        elif day:
            texto = f'{source} publicó "{clip_words(headline, 160)}" (fecha de ingesta: {day}).'
        else:
            texto = f'{source} publicó "{clip_words(headline, 160)}".'
        add(texto, _source_locator(item))
    # Conexion 10b: resumen de insiders (Form 4) y fondos 13F ya persistidos,
    # con cifras deterministas y su fuente SEC (texto propio, no de terceros).
    for texto, fuente in list(ownership_facts or [])[:2]:
        add(texto, fuente)
    for item in list(filing_items or [])[:3]:
        add(
            f"Filing {item.get('form') or 'formulario no disponible'}, "
            f"fecha {item.get('filing_date') or 'no disponible'}. "
            "Su disponibilidad no implica verificación de su contenido.",
            _source_locator(item),
        )
    for item in list(rag_context or [])[:5]:
        # Solo titulo + localizador: el texto del chunk NO entra en el prompt,
        # para que el modelo no pueda volcar prosa de terceros como analisis.
        title = str(item.get("title") or "Sin título").strip()
        if item.get("type") == "knowledge_chunk":
            locator = f"Biblioteca {item.get('knowledge_document_id')}"
            texto = f"{evidence_role_label(item)} disponible: «{title}»."
        else:
            locator = f"Documento {item.get('document_id')}"
            texto = f"Documento disponible: «{title}» (contenido no verificado)."
        url_locator = _source_locator(item)
        add(texto, url_locator if url_locator != "URL no disponible" else locator)
    return facts



_VALUATION_LOCATOR = "Motor de valoración interno (sección 13 del memo)."
_SCENARIO_LABELS = {
    "base": ("Escenario base del modelo", r"(?:escenario base|base case)\b"),
    "bear": ("Escenario pesimista (bear)", r"escenario pesimista\b(?: \(bear\))?|bear case\b"),
    "bull": ("Escenario optimista (bull)", r"escenario optimista\b(?: \(bull\))?|bull case\b"),
    "expected": ("Valor esperado del modelo", r"(?:valor esperado|expected value)\b"),
}
_SCENARIO_FACT = re.compile(
    r"(?P<amount>-?[0-9]+\.[0-9]{2}) (?:(?P<currency>[A-Za-z]{3})|"
    r"\(divisa no declarada por la valoracion\)) por acción\."
)
_SCENARIO_STATEMENT = re.compile(
    r"\b(?:" + "|".join(f"(?P<{key}>{label})" for key, (_, label) in _SCENARIO_LABELS.items())
    + r")(?: del modelo(?: interno)?| of the model)?"
    r"(?:\s*:\s*|\s+(?:es(?: de)?|de|se sit[úu]a en|is(?: at)?|was(?: at)?|at)\s+)"
    r"(?P<amount>-?[0-9]+(?:[.,][0-9]+)*)(?![\w]|[.,][0-9])"
    r"(?!\s*[%‰$€£])(?:\s+(?P<currency>(?-i:[A-Z]{3}|GBp))\b)?",
    re.IGNORECASE,
)


def _scenario_support(texts: list[str], visible_facts: list[dict], facts: list[dict]) -> str | None:
    """Check direct, recognizable model-scenario statements only; not an entailment guard."""
    anchors: dict[str, list[tuple[str, str | None, str | None]]] = {}
    prefixes = {label + ": ": key for key, (label, _) in _SCENARIO_LABELS.items()}
    for fact in facts:
        if fact["fuente"] != _VALUATION_LOCATOR:
            continue
        for prefix, key in prefixes.items():
            if fact["texto"].startswith(prefix) and (match := _SCENARIO_FACT.fullmatch(fact["texto"][len(prefix):])):
                anchors.setdefault(key, []).append((fact["id"], _norm_number(match["amount"]), match["currency"]))
                break
    visible_ids = {fact["id"] for fact in visible_facts}
    for text in texts:
        for statement in _SCENARIO_STATEMENT.finditer(text):
            key = next(key for key in _SCENARIO_LABELS if statement[key] is not None)
            number = statement["amount"]
            if _AMBIGUOUS_SURFACE_RE.fullmatch(number):
                continue  # do not choose a magnitude for ambiguous punctuation
            if key not in anchors:
                continue  # no unequivocal model anchor for this narrowly scoped check
            cited = [(amount, currency) for fact_id, amount, currency in anchors[key] if fact_id in visible_ids]
            if not cited:
                return "escenario_no_citado"
            norm = _norm_number(number)
            matching_currencies = {currency for amount, currency in cited if norm is not None and amount == norm}
            if not matching_currencies:
                return "escenario_importe_no_anclado"
            currency = statement["currency"]
            if is_currency_code(currency) and currency not in matching_currencies:
                return "escenario_divisa_no_anclada"
    return None


def _validate_sections(
    parsed, facts: list[dict]
) -> tuple[list[dict] | None, str | None]:
    """Fail-closed: (secciones con citas del codigo, None) o (None, regla).

    La regla devuelta es un codigo corto sin contenido del modelo ni del
    paquete de hechos: sirve para log y para la nota de reintento.
    """
    if not isinstance(parsed, dict):
        return None, "sin_secciones"
    raw = parsed.get("secciones")
    if not isinstance(raw, list) or not raw:
        return None, "sin_secciones"
    facts_by_id = {fact["id"]: fact for fact in facts}
    allowed, ambiguas = _allowed_numbers(facts)
    seen: set[str] = set()
    validated: list[dict] = []
    total_chars = 0
    for item in raw:
        if not isinstance(item, dict):
            return None, "seccion_invalida"
        sid = item.get("id")
        titulo = item.get("titulo")
        parrafos = item.get("parrafos")
        cited = item.get("fact_ids")
        if sid not in SECTION_IDS or sid in seen:
            return None, "seccion_invalida"
        seen.add(sid)
        if not isinstance(titulo, str) or not titulo.strip() or len(titulo) > 120:
            return None, "seccion_invalida"
        if inspect_text(titulo.strip(), expected_language=current_language()):
            return None, "idioma_o_corrupcion"
        if not isinstance(parrafos, list) or not 1 <= len(parrafos) <= 6:
            return None, "seccion_invalida"
        if not isinstance(cited, list) or not cited or any(not isinstance(c, str) or c not in facts_by_id for c in cited):
            return None, "fact_ids_invalidos"
        clean: list[str] = []
        for parrafo in parrafos:
            if not isinstance(parrafo, str):
                return None, "parrafo_invalido"
            original = parrafo.strip()
            # URL y veredicto sobre el ORIGINAL: la normalizacion de markup
            # nunca puede esconder un enlace ni un veredicto.
            if _URL_RE.search(original):
                return None, "url_detectada"
            if _VERDICT_RE.search(original):
                return None, "lenguaje_veredicto"
            text = _strip_markup(original)
            if not 40 <= len(text) <= 2000:
                return None, "parrafo_invalido"
            if _MARKUP_RE.search(text):
                return None, "markup_detectado"
            if inspect_text(text, expected_language=current_language()):
                return None, "idioma_o_corrupcion"
            clean.append(text)
            total_chars += len(text)
        texts = [titulo.strip(), *clean]
        if any(_has_unanchored_figure(text, allowed, ambiguas) for text in texts):
            return None, "cifra_no_anclada"
        visible_locators = list(dict.fromkeys(facts_by_id[c]["fuente"] for c in cited))[:6]
        visible_facts = [facts_by_id[c] for c in cited if facts_by_id[c]["fuente"] in visible_locators]
        local_numbers, local_surfaces = _allowed_numbers(visible_facts)
        if any(_has_unanchored_figure(text, local_numbers, local_surfaces) for text in texts):
            return None, "cifra_no_citada_en_seccion"
        if scenario_reason := _scenario_support(texts, visible_facts, facts):
            return None, scenario_reason
        validated.append({"id": sid, "titulo": titulo.strip(), "parrafos": clean, "fact_ids": cited})
    if not _MANDATORY_IDS.issubset(seen):
        return None, "obligatorias_ausentes"
    ids_order = [s["id"] for s in validated]
    if ids_order[0] != "que_sabemos" or ids_order[-1] != "lo_que_no_sabemos":
        return None, "orden_indebido"
    # Narrativa extensa de verdad: un selector de plantillas no llega a esto.
    if not 800 <= total_chars <= 20000:
        return None, "longitud_total"
    # Al menos 3 hechos distintos citados en total: explicacion anclada, no prosa libre.
    cited_all = {c for s in validated for c in s["fact_ids"]}
    if len(cited_all) < 3:
        return None, "anclaje_insuficiente"
    # Las citas las pone el codigo (localizadores verificables), nunca el modelo.
    locators = {fact["id"]: fact["fuente"] for fact in facts}
    for section in validated:
        seen_locators = list(dict.fromkeys(locators[c] for c in section["fact_ids"]))
        section["parrafos"].append("Fuentes citadas: " + " · ".join(seen_locators[:6]))
        del section["id"]
        del section["fact_ids"]
    return [*validated, dict(_DISCLAIMER_SECTION)], None


def _has_unanchored_figure(text: str, allowed: set[str], ambiguas: set[str]) -> bool:
    for match in _NUMBER_RE.findall(text):
        surface = _surface_key(match)
        if surface and _AMBIGUOUS_SURFACE_RE.match(surface):
            # An ambiguous quantity may only be copied literally.
            if surface not in ambiguas:
                return True
        elif _norm_number(match) not in allowed:
            return True
    return False


def sections_with_uncited_figures(parsed, facts: list[dict]) -> list[str]:
    """Ids de secciones con cifras no respaldadas por sus propios hechos."""
    by_id = {fact["id"]: fact for fact in facts}
    loose: list[str] = []
    for item in parsed["secciones"]:
        allowed, ambiguas = _allowed_numbers([by_id[c] for c in item["fact_ids"]])
        texts = [item.get("titulo", "").strip(), *(_strip_markup(p.strip()) for p in item["parrafos"])]
        if any(_has_unanchored_figure(text, allowed, ambiguas) for text in texts):
            loose.append(item["id"])
    return loose


# Cifra seguida de % o de moneda/millones. Un entero de 1-2 digitos asi es una cifra
# de datos, no un conteo ni un ordinal: «12,5 %», un ano («2026») o «8 de octubre»
# no son enteros pequenos con unidad.
_FIGURE_UNIT_RE = re.compile(
    r"(\d[\d.,]*\d|\d)\s?(%|€|(?:puntos porcentuales|por ciento|mil millones|millones|"
    r"d[óo]lar(?:es)?|euros?|USD|EUR)(?![A-Za-záéíóúñ]))"
)


def _unit_class(unit: str) -> str:
    """Clase de unidad: porcentaje, escala (mil millones != millones) o moneda."""
    if unit in {"%", "por ciento", "puntos porcentuales"}:
        return "pct"
    if unit in {"millones", "mil millones"}:
        return unit
    return "moneda"


def _figure_unit_pairs(text: str) -> set[tuple[str, str]]:
    """(cifra canonica, clase de unidad) de cada cifra con unidad del texto."""
    pairs: set[tuple[str, str]] = set()
    for number, unit in _FIGURE_UNIT_RE.findall(text):
        norm = _norm_number(number)
        if norm is not None:
            pairs.add((norm, _unit_class(unit)))
    return pairs


def _scaled_unit_pairs(text: str) -> set[tuple[str, str]]:
    """(valor comparable, clase) de cada cifra con unidad, escala en absoluto.

    «4.000 millones» y «4 mil millones» son el mismo dato: la escala se
    convierte a valor absoluto para que una conversion legitima no cuente
    como desajuste. pct y moneda se comparan por (valor, clase). Las
    limitaciones de ``_FIGURE_UNIT_RE`` (sin signo, sin divisa cruzada)
    aplican igual aqui.
    """
    pairs: set[tuple[str, str]] = set()
    for number, unit in _FIGURE_UNIT_RE.findall(text):
        norm = _norm_number(number)
        if norm is None:
            continue
        cls = _unit_class(unit)
        if cls in {"millones", "mil millones"}:
            # norm ya salio de _norm_number: siempre es un Decimal valido.
            factor = Decimal(10) ** (6 if cls == "millones" else 9)
            norm = format((Decimal(norm) * factor).normalize(), "f")
            cls = "escala"
        pairs.add((norm, cls))
    return pairs


def sections_with_unit_mismatched_figures(parsed, facts: list[dict]) -> list[str]:
    """Ids de seccion con una cifra con unidad que el pack no trae con esa unidad.

    La guarda dura ancla por valor: «4.000 %» pasaria con un pack que dice
    «4.000 millones». Aqui TODA cifra con % / moneda / escala de la salida
    debe encontrar en el pack el mismo valor con la misma clase de unidad
    (la escala compara en absoluto: «4.000 millones» ancla «4 mil millones»).
    Los enteros 0-12 con unidad tambien entran: solapan a proposito con la
    serie «entero_pequeno_no_anclado», que sigue midiendo su subconjunto.
    Solo MIDE: devuelve ids, nunca contenido. Ancla contra todo el paquete.
    """
    pack: set[tuple[str, str]] = set()
    for fact in facts:
        pack |= _scaled_unit_pairs(fact["texto"]) | _scaled_unit_pairs(fact["fuente"])
    loose: list[str] = []
    for item in parsed["secciones"]:
        for parrafo in item["parrafos"]:
            pairs = _scaled_unit_pairs(_strip_markup(parrafo.strip()))
            if any(pair not in pack for pair in pairs):
                loose.append(item["id"])
                break
    return loose


# Atribucion campo-cifra: la guarda dura ancla cada cifra contra el paquete
# ENTERO, no contra su campo: «el escenario base del modelo es 600.00 USD»
# pasa con un paquete donde 600.00 es el escenario pesimista y el base es
# 800.00. El paquete imprime cada etiqueta con su cifra (plantillas
# deterministas), asi que la relacion campo-cifra es medible.
# «ultimo precio registrado» queda fuera a proposito: la fecha del cierre
# se interpone entre la etiqueta y el precio y la cifra mas cercana no es
# el precio. Estrecho a proposito: solo las etiquetas exactas del paquete.
_FIELD_LABELS = (
    # Valoracion (plantillas de fact_pack).
    "escenario base",
    "escenario pesimista",
    "escenario optimista",
    "valor esperado",
    "margen de seguridad",
    "crecimiento de ingresos",
    # Fundamentales reportados (_FUNDAMENTAL_LABELS). El paquete las imprime
    # como «Ingresos de META: 100 mil M USD (periodo ...)».
    "flujo de caja libre",
    "margen de fcf",
    "flujo de caja operativo",
    "gasto de capital",
    "deuda neta",
    "acciones diluidas",
    "efectivo y equivalentes",
    "deuda total",
    "ingresos",
)
# Alternacion de mas larga a mas corta: «crecimiento de ingresos» gana a
# «ingresos» en su propio span, asi la etiqueta corta no roba la larga.
_FIELD_LABEL_RE = re.compile(
    r"\b(" + "|".join(sorted(_FIELD_LABELS, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)
# Corte de frase para «la cifra mas cercana tras la etiqueta»: punto seguido
# de espacio o salto de linea (los decimales en-US «800.00» no llevan espacio).
_SENTENCE_CUT_RE = re.compile(r"\.\s|\n")


def _nearest_figure(text: str, start: int) -> tuple[str, bool] | None:
    """(canonica, es_porcentaje) de la 1.ª cifra no ambigua de la frase.

    El % puede ir pegado o separado por un espacio («12,5 %»); solo se mira
    la cola inmediata del token. La clase pct/moneda evita falsos avisos de
    familia distinta («los ingresos crecen un 12,5 %» no se juzga contra el
    nivel de ingresos, una cifra monetaria).
    """
    cut = _SENTENCE_CUT_RE.search(text, start)
    segment = text[start: cut.start() if cut else len(text)]
    for match in _NUMBER_RE.finditer(segment):
        surface = _surface_key(match.group(0))
        if surface and _AMBIGUOUS_SURFACE_RE.match(surface):
            continue  # superficie ambigua: nunca decide (regla del modulo)
        norm = _norm_number(match.group(0))
        if norm is not None:
            is_pct = match.group(0).endswith("%") or bool(re.match(r"\s*%", segment[match.end():]))
            return norm, is_pct
    return None


def sections_with_field_mismatched_figures(parsed, facts: list[dict]) -> list[str]:
    """Ids de seccion con una etiqueta del paquete seguida de una cifra ajena.

    Mismo hueco de atribucion que las sondas del cerebro personal pero
    campo-cifra: «el escenario base del modelo es 600.00 USD» pasa con un
    paquete donde 600.00 es el pesimista y el base es 800.00 (la guarda dura
    ancla la cifra contra el paquete entero). Cada etiqueta conocida de la
    salida se contrasta con la cifra de ESA etiqueta en el paquete: solo se
    juzga cuando la etiqueta tiene cifra en el paquete y la cifra mas
    cercana en la frase de la salida difiere (misma normalizacion
    ``_norm_number``; superficies ambiguas nunca deciden). COTA SUPERIOR:
    patron estrecho (solo las etiquetas exactas del paquete: parafraisis
    como «precio base» no se miden, se mide de menos), una etiqueta sin
    cifra en el paquete (p.ej. «Escenario pesimista (bear) N/D») no ancla,
    «ultimo precio registrado» no se mide (la fecha se interpone), la frase
    corta en punto-espacio o salto de linea, una etiqueta con cifras
    DISTINTAS en el paquete (metrica multi-periodo, «crecimiento de
    ingresos» del DCF y del fundamental) no ancla y solo se juzga cuando la
    clase de unidad coincide (% con %, moneda con moneda: «los ingresos
    crecen un 12,5 %» no se juzga contra el nivel de ingresos). Solo MIDE:
    devuelve ids de seccion, nunca contenido. Ancla contra todo el paquete.
    """
    pack_figures: dict[str, set[tuple[str, bool]]] = {}
    for fact in facts:
        for field in (fact["texto"], fact["fuente"]):
            for match in _FIELD_LABEL_RE.finditer(field):
                label = match.group(1).lower()
                found = _nearest_figure(field, match.end())
                if found is not None:
                    pack_figures.setdefault(label, set()).add(found)
    # Regla de duplicados: una etiqueta con cifras DISTINTAS en el paquete
    # (dos periodos de la misma metrica, «crecimiento de ingresos» del DCF y
    # del fundamental) no ancla: se mide de menos, nunca se adivina cual vale.
    pack = {label: next(iter(figs)) for label, figs in pack_figures.items() if len(figs) == 1}
    if not pack:
        return []
    loose: list[str] = []
    for item in parsed["secciones"]:
        for parrafo in item["parrafos"]:
            text = _strip_markup(parrafo.strip())
            mismatched = False
            for match in _FIELD_LABEL_RE.finditer(text):
                label = match.group(1).lower()
                if label not in pack:
                    continue
                found = _nearest_figure(text, match.end())
                # Misma clase de unidad (pct vs no-pct) y cifra distinta: se mide.
                if found is not None and found[1] == pack[label][1] and found[0] != pack[label][0]:
                    mismatched = True
                    break
            if mismatched:
                loose.append(item["id"])
                break
    return loose


def sections_with_unanchored_small_figures(parsed, facts: list[dict]) -> list[str]:
    """Ids de seccion con un entero 0-12 con % o moneda que ningun hecho trae igual.

    ``_TRIVIAL_INTS`` deja pasar los enteros 0-12 siempre, asi que «8 %» se acepta
    aunque el paquete diga «12,5 %». Un «8» suelto del paquete (una fecha, una
    seccion) tampoco ancla «8 %»: debe haber la misma cifra con la misma clase de
    unidad. Solo MIDE: no cambia que se acepta, devuelve ids y nunca contenido.
    Ancla contra todo el paquete (no por seccion).
    """
    pack: set[tuple[str, str]] = set()
    for fact in facts:
        pack |= _figure_unit_pairs(fact["texto"]) | _figure_unit_pairs(fact["fuente"])
    loose: list[str] = []
    for item in parsed["secciones"]:
        for parrafo in item["parrafos"]:
            pairs = _figure_unit_pairs(_strip_markup(parrafo.strip()))
            if any(
                re.fullmatch(r"\d{1,2}", norm) and int(norm) <= 12 and (norm, unit) not in pack
                for norm, unit in pairs
            ):
                loose.append(item["id"])
                break
    return loose


_MONTH_NAMES = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)
# Mismas reglas que el cerebro personal (personal_answer): nombre completo solo
# en minusculas en la SALIDA (un mes con mayuscula es falso negativo declarado:
# se mide de menos, nunca de mas); el paquete de hechos se compara con
# IGNORECASE. Abreviatura solo con ano de 4 cifras pegado («1 oct 2026»): sin
# ano, «el mar 3 metros» o el «may» ingles no son mes. COTA SUPERIOR conocida:
# «may 2026» en ingles (modal + ano) sigue contando; NO endurecer tal cual.
_MONTH_FULL_RE = re.compile(r"\b(?:" + "|".join(_MONTH_NAMES) + r")\b")
_MONTH_FULL_CI_RE = re.compile(r"\b(?:" + "|".join(_MONTH_NAMES) + r")\b", re.IGNORECASE)
_YEAR = r"(?:19|20)\d\d"
_MONTH_ABBR_RE = re.compile(
    r"(?<!\w)(ene|feb|mar|abr|may|jun|jul|ago|sep|sept|oct|nov|dic)\.?(?=\s+" + _YEAR + r"(?!\d))",
    re.IGNORECASE,
)


def _month_index(token: str) -> int | None:
    # Los grupos que recibe (nombre completo o abreviatura) nunca traen el punto.
    prefix = token.lower()[:3]
    for index, name in enumerate(_MONTH_NAMES, 1):
        if name.startswith(prefix):
            return index
    return None


def _months_of(text: str, full_re=_MONTH_FULL_RE) -> set[int]:
    found = {_month_index(m.group(0)) for m in full_re.finditer(text or "")}
    for match in _MONTH_ABBR_RE.finditer(text or ""):
        found.add(_month_index(match.group(1)))
    return {m for m in found if m is not None}


def sections_with_unanchored_months(parsed, facts: list[dict]) -> list[str]:
    """Ids de seccion con un mes que el paquete de hechos no menciona.

    La guarda de cifras no ve las fechas en palabra: «en noviembre» pasaria
    aunque el paquete hablara de «octubre». Reglas del cerebro personal:
    nombre completo en minusculas en la salida (un mes con mayuscula es falso
    negativo declarado: se mide de menos, nunca de mas), el paquete ancla con
    IGNORECASE y la abreviatura solo cuenta con ano pegado. COTA SUPERIOR:
    casos como el «may 2026» ingles cuentan como mes; NO endurecer la
    aceptacion con esta funcion tal cual. Solo MIDE: devuelve ids y nunca
    contenido. Ancla contra todo el paquete (no por seccion).
    """
    pack: set[int] = set()
    for fact in facts:
        pack |= _months_of(fact["texto"], _MONTH_FULL_CI_RE) | _months_of(fact["fuente"], _MONTH_FULL_CI_RE)
    loose: list[str] = []
    for item in parsed["secciones"]:
        for parrafo in item["parrafos"]:
            if _months_of(_strip_markup(parrafo.strip())) - pack:
                loose.append(item["id"])
                break
    return loose


# Mismo regex de ticker que el cerebro personal (personal_answer).
_TICKER_RE = re.compile(r"\b[A-Z][A-Z0-9]{1,5}(?:\.[A-Z]{1,2})?\b")


def sections_with_unanchored_tickers(parsed, facts: list[dict]) -> list[str]:
    """Ids de seccion con una sigla en mayusculas que el paquete no trae.

    Las cifras estan ancladas una a una, pero un nombre en mayusculas
    («ASTS» en una tesis de META) pasaria todas las guardas duras. COTA
    SUPERIOR: los acronimos financieros (DCF, EPS, USD…) cuentan como sigla
    si el paquete no los trae literalmente; NO endurecer la aceptacion con
    esta funcion tal cual. Solo MIDE: devuelve ids y nunca contenido.
    Ancla contra todo el paquete (no por seccion).
    """
    pack: set[str] = set()
    for fact in facts:
        pack |= set(_TICKER_RE.findall(fact["texto"])) | set(_TICKER_RE.findall(fact["fuente"]))
    loose: list[str] = []
    for item in parsed["secciones"]:
        for parrafo in item["parrafos"]:
            if any(t not in pack for t in _TICKER_RE.findall(_strip_markup(parrafo.strip()))):
                loose.append(item["id"])
                break
    return loose


# Divisa explicita tras la cifra, solo para la serie de medicion
# «divisa_no_anclada». No toca ``_FIGURE_UNIT_RE``: esa regex alimenta
# guardas duras y su clase «moneda» agrupa todas las divisas a proposito.
_CURRENCY_FIGURE_RE = re.compile(
    r"(\d[\d.,]*\d|\d)\s?(€|\$|(?:d[óo]lar(?:es)?|euros?|USD|EUR|GBP|GBX)(?![A-Za-záéíóúñ]))"
)
_CURRENCY_CANON = {
    "€": "EUR", "euro": "EUR", "euros": "EUR", "eur": "EUR",
    "$": "USD", "dólar": "USD", "dolar": "USD", "dolares": "USD",
    "dólares": "USD", "usd": "USD", "gbp": "GBP", "gbx": "GBX",
}


def _currency_figure_pairs(text: str) -> set[tuple[str, str]]:
    """(cifra canonica, divisa canonica) de cada cifra con divisa explicita."""
    pairs: set[tuple[str, str]] = set()
    for number, token in _CURRENCY_FIGURE_RE.findall(text):
        norm = _norm_number(number)
        if norm is not None:
            pairs.add((norm, _CURRENCY_CANON[token.lower()]))
    return pairs


def sections_with_currency_mismatched_figures(parsed, facts: list[dict]) -> list[str]:
    """Ids de seccion con una cifra cuya divisa no es la del paquete.

    ``_unit_class`` agrupa €/$/USD/EUR... en una sola clase «moneda»:
    «valor esperado de 60 EUR» ancla contra un paquete que dice «60 USD».
    Aqui una cifra con divisa explicita debe encontrar el mismo valor con la
    MISMA divisa en el paquete; si el valor aparece solo con OTRA divisa se
    marca, y si no aparece con ninguna no se repite (ya lo cuentan las series
    de cifras). COTA SUPERIOR: «$» y «dólar» se leen como USD aunque
    puedan ser otra divisa dolar, y el anclaje es contra todo el paquete (una
    cifra de otro hecho con la misma divisa ancla); NO endurecer la aceptacion
    con esta funcion tal cual. Solo MIDE: devuelve ids, nunca contenido.
    """
    pack: set[tuple[str, str]] = set()
    for fact in facts:
        pack |= _currency_figure_pairs(fact["texto"]) | _currency_figure_pairs(fact["fuente"])
    loose: list[str] = []
    for item in parsed["secciones"]:
        for parrafo in item["parrafos"]:
            pairs = _currency_figure_pairs(_strip_markup(parrafo.strip()))
            mismatched = any(
                (norm, currency) not in pack and any(n == norm for n, _c in pack)
                for norm, currency in pairs
            )
            if mismatched:
                loose.append(item["id"])
                break
    return loose

_PROMPT = get_prompt("thesis_deep_narrative", allow_remote=False)
_SYSTEM = _PROMPT.text


def _prompt():
    """i18n B: resuelve el prompt en el idioma activo de la peticion.

    La constante de modulo queda en espanol (los tests la fijan); cada
    llamada pasa por ``get_prompt`` para heredar el idioma del scope.
    """
    return get_prompt("thesis_deep_narrative", allow_remote=False)



def _build_request(facts: list[dict], extra_note: str | None = None) -> LLMRequest:
    visible = [
        {"id": fact["id"], "texto": fact["texto"], "fuente": _visible_fuente(fact["fuente"])}
        for fact in facts
    ]
    user: dict = {"hechos": visible}
    if extra_note:
        user["nota"] = extra_note
    # Estándar profesional tras flag: la rúbrica del benchmark se suma a la
    # instrucción del generador sin cambiar el esquema de salida; apagado,
    # el prompt es byte a byte el de antes.
    system = _prompt().text
    if professional_standard_enabled():
        system += professional_standard_prompt_block()
    if discovery_sweep_enabled():
        system += discovery_sweep_prompt_block()
    return LLMRequest(
        messages=[
            Message("system", system),
            Message("user", json.dumps(user, ensure_ascii=False)),
        ],
        task="deep_thesis",
        temperature=0.2,
        # Con 4000 el razonamiento agotaba el tope (por eso iba en "none").
        # Medido 2026-10-27 con el modelo real: low usa 2-5,6k tokens de
        # salida (razonamiento incluido), high hasta 12,8k. 16000 deja sitio.
        max_tokens=16000,
        # Esfuerzo de la tabla por seccion (tesis_profunda); un valor
        # explicito en THESIS_DEEP_NARRATIVE_REASONING_EFFORT sigue ganando.
        reasoning_effort=_effort("tesis_profunda", get_settings().thesis_deep_narrative_reasoning_effort),
        response_format=ResponseFormat.json_schema(
            _OUTPUT_SCHEMA, name="thesis_deep_narrative"
        ),
        metadata=_prompt().trace_metadata(),
    )


def _resolve_fact_locators(db: Session, long_term_model: dict) -> dict[int, str]:
    """fact_id -> URL real del documento fuente (o etiqueta interna).

    Un id de financial_fact NO sustituye la URL recuperada del registro.
    """
    ids: list[int] = []
    for driver in (long_term_model or {}).get("driver_model") or []:
        ids.extend(driver.get("source_fact_ids") or [])
    if not ids:
        return {}
    locators: dict[int, str] = {}
    try:
        # IN por lotes: un driver_model grande con un IN unico aborta en
        # SQLite ("too many SQL variables").
        facts = []
        for batch in sql_in_chunks(sorted(set(ids))):
            facts.extend(db.query(FinancialFact).filter(FinancialFact.id.in_(batch)).all())
        # Un db.get por fact era un N+1 por driver; un solo IN para todos.
        source_ids = {fact.source_id for fact in facts if fact.source_id is not None}
        # IN por lotes: con miles de fuentes un solo IN aborta en SQLite
        # ("too many SQL variables").
        urls: dict[int, str | None] = {}
        for batch in sql_in_chunks(sorted(source_ids)):
            urls.update(
                db.execute(select(Document.id, Document.source_url).where(Document.id.in_(batch))).all()
            )
        for fact in facts:
            url = urls.get(fact.source_id) if fact.source_id is not None else None
            locators[fact.id] = url or f"Registro interno de datos financieros ({fact.source_type})."
    except Exception:  # noqa: BLE001 - sin localizador real, etiqueta interna
        return {}
    return locators


#: Plazo «idle in transaction» de la transacción en curso mientras la narrativa espera al modelo.
SLOW_CALL_IDLE_SECONDS = 900


def allow_slow_call(db: Session, seconds: int = SLOW_CALL_IDLE_SECONDS) -> None:
    """La narrativa corre dentro de la transacción de la tesis, que no se puede confirmar a medias. Mientras el
    modelo responde, la conexión queda «idle in transaction» y Postgres la corta a los
    ``idle_in_transaction_session_timeout`` de la conexión (120 s, app/core/database.py): se pierde la sesión, el
    gasto no se anota y el job entero falla. ``SET LOCAL`` sube ese plazo solo para esta transacción; al confirmarla
    o deshacerla vuelve el de la conexión."""
    try:
        if db.get_bind().dialect.name != "postgresql":
            return
        # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text -- SET LOCAL no admite binds; el unico valor interpolado es int(seconds) * 1000, nunca texto de usuario.
        db.execute(text(f"SET LOCAL idle_in_transaction_session_timeout = {int(seconds) * 1000}"))
    except Exception:  # noqa: BLE001 - sin el ajuste la llamada sigue, con el plazo de la conexión
        logger.warning("narrativa extensa: no se pudo ampliar el plazo de la transacción", exc_info=True)


# ---------------------------------------------------------------------------
# Fallback determinista: narrativa estructurada SIN modelo de lenguaje.
# Cada parrafo copia un hecho del paquete (cifra-campo-unidad-periodo ya
# verificados por el codigo) y su fuente; no se redacta ni se infiere nada
# nuevo. La hipotesis viaja etiquetada como interpretacion en su seccion.
# ---------------------------------------------------------------------------

_FALLBACK_REASON_LABELS = {
    "flag_off": "la narrativa con modelo está desactivada",
    "provider_unavailable": "el proveedor de modelo no está disponible",
    "paid_model_risk": "el proveedor configurado no es de coste cero confirmado",
    "budget_unavailable": "el presupuesto de modelo no permite la llamada",
    "provider_error": "el proveedor de modelo falló o su cuota está degradada",
    "validation_failed": "la salida del modelo no superó la validación de anclaje",
    "deterministic_only": "se genera sin modelo de lenguaje",
}


def _fact_bucket(texto: str) -> str:
    low = texto.lower()
    if any(marker in low for marker in (
        "hipótesis de trabajo", "inputs de valoración ausentes",
        "datos operativos del marco sin dato", "hueco del barrido",
        "comparación con la cotización n/d", "escenario pesimista (bear) n/d",
        "fuera de rango",
    )):
        return "huecos"
    if any(marker in low for marker in (
        "publicó", "filing", "documento disponible", "biblioteca",
        "geografía descubierta", "joint venture", "última noticia",
        "insider", "form 4", "13f",
    )):
        return "evidencia"
    if any(marker in low for marker in (
        "bloque de fundamentales", "dato reportado",
        "cifra derivada de partidas", "driver del marco",
        "estado de reporte",
    )):
        return "fundamentales"
    return "valoracion"


def deterministic_sections(facts: list[dict], reason: str) -> list[dict]:
    """Secciones estructuradas desde hechos ingeridos, sin LLM ni cifras nuevas."""
    if len(facts) < 3:
        return []
    label = _FALLBACK_REASON_LABELS.get(
        reason, "el análisis automático con modelo no está disponible"
    )
    sections: list[dict] = [{
        "titulo": "Síntesis determinista desde datos ingeridos",
        "parrafos": [
            f"Esta síntesis se genera sin modelo de lenguaje porque {label}. "
            "Ordena solo hechos ya ingeridos y la valoración de esta misma "
            "corrida: cada párrafo copia un hecho registrado con su fuente, "
            "sin añadir cifras. Lo que sea interpretación (la hipótesis) va "
            "etiquetado como tal, nunca como hecho."
        ],
    }]
    buckets: dict[str, list[dict]] = {
        "valoracion": [], "fundamentales": [], "evidencia": [], "huecos": [],
    }
    for fact in facts:
        buckets[_fact_bucket(str(fact.get("texto") or ""))].append(fact)
    titles = {
        "valoracion": "Valoración de esta corrida",
        "fundamentales": "Fundamentales registrados",
        "evidencia": "Evidencia reciente y documentos",
        "huecos": "Hipótesis y huecos",
    }
    for key in ("valoracion", "fundamentales", "evidencia", "huecos"):
        rows = buckets[key]
        if not rows:
            continue
        parrafos = [
            f"{fact['texto']} Fuente: {fact['fuente']}" for fact in rows[:14]
        ]
        if len(rows) > 14:
            parrafos.append(
                "Se muestran los primeros hechos registrados de esta "
                "sección; el resto consta en el memo de la tesis."
            )
        sections.append({"titulo": titles[key], "parrafos": parrafos})
    sections.append(dict(_DISCLAIMER_SECTION))
    return sections


def _deterministic_result(facts: list[dict], reason: str) -> dict | None:
    sections = deterministic_sections(facts, reason)
    if not sections:
        return None
    return {
        "sections": sections,
        "model": None,
        "requested_model": None,
        "fallback_trail": [],
        "provider": "deterministic",
        "mode": "factual",
        "fallback_reason": reason,
    }


def deterministic_narrative(
    db: Session,
    company: Company,
    valuation: dict,
    long_term_model: dict,
    hypothesis: str | None,
    news_items: list[dict] | None,
    *,
    filing_items: list[dict] | None = None,
    rag_context: list[dict] | None = None,
    financial_facts: list[FinancialFact] | None = None,
    ownership_facts: list[tuple[str, str]] | None = None,
) -> dict | None:
    """Narrativa estructurada sin LLM para cuando la capa extensa no corre.

    Mismo paquete de hechos que la narrativa con modelo (fundamentales,
    valoración de esta corrida, noticias/filings con cita y fecha), sin
    llamada a ningún proveedor: coste cero y sin cuota que degradar.
    """
    facts = fact_pack(
        company, valuation, long_term_model, hypothesis,
        list(news_items or []), filing_items, rag_context,
        financial_facts=financial_facts,
        fact_locators=_resolve_fact_locators(db, long_term_model),
        ownership_facts=ownership_facts,
    )
    return _deterministic_result(facts, "deterministic_only")


def maybe_deep_narrative(
    db: Session,
    company: Company,
    valuation: dict,
    long_term_model: dict,
    hypothesis: str | None,
    news_items: list[dict] | None,
    *,
    provider=None,
    filing_items: list[dict] | None = None,
    rag_context: list[dict] | None = None,
    financial_facts: list[FinancialFact] | None = None,
    ownership_facts: list[tuple[str, str]] | None = None,
) -> dict | None:
    """Narrativa extensa redactada por el modelo configurado, o None.

    Devuelve {"sections", "model", "provider"}: el modelo ejecutado queda en
    la traza para verificar que la tesis uso el modelo Go configurado y no un
    fallback. Con flag "0", proveedor ausente, presupuesto agotado, error de
    red/cuota, JSON invalido o validacion fallida degrada a la sintesis
    determinista del mismo paquete de hechos (mode="factual", model=None):
    la tesis nunca se queda sin contenido real por degradacion del LLM.
    Solo sin un minimo de hechos anclados devuelve None.
    """
    facts = fact_pack(
        company, valuation, long_term_model, hypothesis,
        list(news_items or []), filing_items, rag_context,
        financial_facts=financial_facts,
        fact_locators=_resolve_fact_locators(db, long_term_model),
        ownership_facts=ownership_facts,
    )
    if discovery_sweep_enabled():
        # Barrido automático (tras flag): geografía, JV/acuerdos y últimas
        # noticias descubiertos en lo ingerido entran como hechos citables
        # con su cita literal; los huecos buscados y no encontrados entran
        # como hecho de ausencia para declararlos, no para rellenarlos.
        # Apagado, el paquete es byte a byte el de antes. Un fallo del
        # barrido no degrada la narrativa determinista.
        try:
            sweep = run_discovery_sweep(db, company)
        except Exception:  # noqa: BLE001 - el barrido nunca rompe la tesis
            logger.warning(
                "barrido de descubrimiento falló; narrativa sin barrido",
                exc_info=True,
            )
            sweep = None
        if sweep is not None:
            labels = {
                "geography": "Geografía descubierta en fuentes ingeridas",
                "agreements_jv": "Joint venture/acuerdo descubierto en fuentes ingeridas",
                "latest_news": "Última noticia relevante ingerida",
            }
            for finding in sweep.findings[:24]:
                facts.append({
                    "id": _fact_id(len(facts) + 1),
                    "texto": f"{labels[finding.category]}: {finding.quote}",
                    "fuente": finding.source_url or (
                        f"{finding.source_title}"
                        + (f", {finding.published_at}" if finding.published_at else "")
                    ),
                })
            for gap in sweep.gaps:
                facts.append({
                    "id": _fact_id(len(facts) + 1),
                    "texto": (
                        "Hueco del barrido de completitud: "
                        f"{labels[gap.category]} sin ningún hecho en las "
                        f"fuentes ingeridas. Buscado en: {gap.searched_es}."
                    ),
                    "fuente": "Barrido automático de completitud sobre fuentes ingeridas.",
                })
    if len(facts) < 3:
        # Sin minimo de hechos anclados no hay explicacion honesta que redactar.
        return None
    # Activada por defecto (decision del dueno: narrativa real, no selector de
    # plantillas); THESIS_DEEP_NARRATIVE_LLM_ENABLED=0 apaga el LLM sin
    # desplegar, pero la tesis conserva la sintesis determinista.
    if os.getenv("THESIS_DEEP_NARRATIVE_LLM_ENABLED") == "0":
        return _deterministic_result(facts, "flag_off")
    try:
        provider = provider or create_thesis_narrative_provider()
        budget = BudgetController()
    except Exception:  # noqa: BLE001 - config rota: sintesis determinista
        return _deterministic_result(facts, "provider_unavailable")
    if provider.name == "disabled":
        return _deterministic_result(facts, "provider_unavailable")
    if paid_model_risk(provider, request=_build_request(facts, None)):
        logger.warning("narrativa extensa: proveedor rechazado por riesgo de coste (%s)", provider.name)
        return _deterministic_result(facts, "paid_model_risk")
    hy4_mode = getattr(provider, "name", "") == "hy4-go-zero"
    try:
        # Una llamada de hasta 4000 tokens de salida; margen conservador.
        if not budget.can_spend(db, 0 if hy4_mode else 0.15):
            return _deterministic_result(facts, "budget_unavailable")
    except Exception:  # noqa: BLE001 - sin contexto de tenant: sin LLM, con datos
        return _deterministic_result(facts, "budget_unavailable")

    def _record(response) -> None:
        try:
            budget.record(
                db,
                response.model,
                "thesis_deep_narrative",
                budget.estimate_cost_eur(
                    response.model,
                    response.usage.input_tokens,
                    response.usage.output_tokens,
                ),
                response.usage.total_tokens,
                commit=False,
            )
            # SessionLocal tiene autoflush=False: sin flush, el can_spend de la
            # siguiente llamada LLM del mismo generate no veria este consumo.
            db.flush()
        except Exception:  # noqa: BLE001 - el registro contable no decide el contenido
            logger.warning("budget_record_failed: el gasto LLM de esta narrativa no quedo contabilizado", exc_info=True)

    allow_slow_call(db)
    response = None
    last_reason: str | None = None
    for attempt in range(2):
        note = None
        if attempt == 1:
            specific = _RETRY_NOTES.get(last_reason or "")
            note = (
                "Tu respuesta anterior fue rechazada por validación. "
                + (specific + " " if specific else "")
                + "Responde solo con hechos del paquete."
            )
        request = _build_request(facts, note)
        try:
            response = run_from_any_context(provider.complete(request))
        except Exception as exc:  # noqa: BLE001 - el fallo del proveedor no degrada la tesis
            logger.warning(
                "narrativa extensa: fallo del proveedor (%s), sintesis determinista",
                type(exc).__name__,
            )
            return _deterministic_result(facts, "provider_error")
        _record(response)
        if getattr(response, "degraded", False):
            # Respuesta degradada del proveedor (warning, truncado, filtro):
            # no se publica como narrativa de tesis; un reintento y fuera.
            last_reason = "respuesta_degradada"
            logger.warning(
                "narrativa extensa: rechazada (%s) intento %s modelo=%s fallbacks=%s",
                last_reason,
                attempt + 1,
                response.model,
                list(getattr(response, "fallback_trail", ()) or ()),
            )
            continue
        try:
            parsed = parse_json_response(response.text)
        except Exception:  # noqa: BLE001 - JSON invalido: un reintento y fuera
            last_reason = "json_no_parseable"
            logger.warning(
                "narrativa extensa: rechazada (%s) intento %s modelo=%s fallbacks=%s",
                last_reason,
                attempt + 1,
                response.model,
                list(getattr(response, "fallback_trail", ()) or ()),
            )
            continue
        sections, reason = _validate_sections(parsed, facts)
        if sections is None:
            last_reason = reason
            logger.warning(
                "narrativa extensa: rechazada (%s) intento %s modelo=%s fallbacks=%s",
                reason,
                attempt + 1,
                response.model,
                list(getattr(response, "fallback_trail", ()) or ()),
            )
            continue
        # Nivel warning: la config de logs por defecto no emite INFO. Sin contenido.
        logger.warning(
            "narrativa extensa: aceptada modelo=%s intento=%s", response.model, attempt + 1
        )
        try:
            small = sections_with_unanchored_small_figures(parsed, facts)
            if small:
                # Medicion: grep «entero_pequeno_no_anclado».
                logger.warning(
                    "narrativa extensa: entero_pequeno_no_anclado secciones=%s modelo=%s",
                    small,
                    response.model,
                )
            unit_loose = sections_with_unit_mismatched_figures(parsed, facts)
            if unit_loose:
                # Medicion para decidir el endurecimiento: grep «cifra_unidad_no_anclada».
                logger.warning(
                    "narrativa extensa: cifra_unidad_no_anclada secciones=%s modelo=%s",
                    unit_loose,
                    response.model,
                )
            loose_months = sections_with_unanchored_months(parsed, facts)
            if loose_months:
                # Medicion: grep «mes_no_anclado».
                logger.warning(
                    "narrativa extensa: mes_no_anclado secciones=%s modelo=%s",
                    loose_months,
                    response.model,
                )
            mismatched_currency = sections_with_currency_mismatched_figures(parsed, facts)
            if mismatched_currency:
                # Medicion: grep «divisa_no_anclada».
                logger.warning(
                    "narrativa extensa: divisa_no_anclada secciones=%s modelo=%s",
                    mismatched_currency,
                    response.model,
                )
            mismatched_fields = sections_with_field_mismatched_figures(parsed, facts)
            if mismatched_fields:
                # Medicion: grep «campo_cifra_no_anclada».
                logger.warning(
                    "narrativa extensa: campo_cifra_no_anclada secciones=%s modelo=%s",
                    mismatched_fields,
                    response.model,
                )
            # Va la ultima a proposito: si lanzara, las series de cifras y
            # meses de esta corrida ya quedaron registradas.
            loose_tickers = sections_with_unanchored_tickers(parsed, facts)
            if loose_tickers:
                # Medicion: grep «ticker_no_anclado».
                logger.warning(
                    "narrativa extensa: ticker_no_anclado secciones=%s modelo=%s",
                    loose_tickers,
                    response.model,
                )
        except Exception:  # noqa: BLE001 - medir nunca rompe una narrativa aceptada
            logger.error("narrativa extensa: medicion_cifras_fallo modelo=%s", response.model, exc_info=False)
        requested_model = None
        try:
            requested_model = provider.model_router.resolve(request)
        except Exception:  # noqa: BLE001 - la traza nunca rompe la narrativa
            requested_model = None
        # Traza honesta: modelo PEDIDO por la ruta vs modelo EJECUTADO real
        # (si el adaptador cayo a su fallback, response.model lo delata) y
        # cadena de fallos previos. Nunca se declara Go si ejecuto otro.
        return {
            "sections": sections,
            "model": response.model,
            "requested_model": requested_model,
            "fallback_trail": list(getattr(response, "fallback_trail", ()) or ()),
            "provider": getattr(response, "provider", None) or getattr(provider, "name", "unknown"),
            "mode": "llm",
        }
    return _deterministic_result(facts, "validation_failed")


def is_sin_datos(sections) -> bool:
    """True si las secciones son el marcador «Sin datos» de la capa de noticias."""
    return (
        isinstance(sections, list)
        and len(sections) == 1
        and isinstance(sections[0], dict)
        and sections[0].get("parrafos") == ["Sin datos"]
    )
