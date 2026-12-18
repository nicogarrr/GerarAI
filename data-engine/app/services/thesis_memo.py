"""Memo Markdown descargable de una tesis (solo lectura de datos persistidos).

Nunca inventa contenido: cada seccion sale de ThesisVersion/ThesisSection/
ClaimEvidence tal cual esta persistida; lo que falta se marca como
"pendiente". Siempre cierra con el aviso de que no es asesoramiento
financiero.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.tenancy import session_tenant_id, tenant_filters
from app.models import (
    Claim,
    ClaimEvidence,
    Company,
    Document,
    Portfolio,
    Position,
    SourceAudit,
    ThesisSection,
    ThesisVersion,
)
from app.services.display_es import fecha_es
from app.services.memo_text_es import RATING_ES, STATUS_ES, label_es, money_thesis, percent_es
from app.services.position_value import position_base_value
from app.services.thesis_approval_service import APPROVAL_SECTION_TITLE
from app.services.thesis_completeness import (
    completeness_gate_enabled,
    completeness_lines,
    evaluate_thesis_completeness,
)
from app.services.thesis_discovery_sweep import (
    discovery_sweep_enabled,
    discovery_sweep_lines,
)
from app.services.thesis_lean_seal import lean_seal_lines, lean_seal_of
from app.services.thesis_pdf_readability import readability_enabled, readability_metadata
from app.services.thesis_professional_standard import (
    professional_standard_enabled,
    standard_template_lines,
)
from app.services.thesis_publication_gate import archived_thesis_notice, thesis_withheld_reason
from app.valuation.currency import normalize_currency
from app.valuation.margin_convention import (
    MARGIN_OF_SAFETY_CONVENTION,
    MARGIN_OF_SAFETY_FORMULA,
    guarded_stored_margin,
    guarded_upside,
    percent_sanity_reason_en,
    percent_sanity_reason_es,
)


def _footing_probabilities(thesis: ThesisVersion) -> dict:
    """Probabilidades persistidas solo si cuadran con valores y esperado.

    Las tesis generadas antes del arreglo UBER 2026-12-15 guardan
    probabilidades del modelo a largo plazo junto a valores del motor de
    valoración: su ponderado (144,16) no es el esperado publicado
    (160,54). Esas probabilidades no se pintan junto a la tabla —saldría
    una tercera versión del valor—; «pendiente» hasta regenerar.
    """
    from app.valuation.scenario_model import probabilities_foot_to_expected

    probs = thesis.scenario_probabilities or {}
    values = {
        "bear": thesis.bear_value, "base": thesis.base_value, "bull": thesis.bull_value,
    }
    return probs if probabilities_foot_to_expected(
        probs, values, thesis.expected_value
    ) else {}


def _download_valuation_review(thesis: ThesisVersion, probs: dict) -> str | None:
    """No avalar en portada lo que no se puede reproducir en las tablas.

    El control usa solo los pesos de esta versión, sin renormalizarlos ni
    buscar otra corrida. En ADR debe cuadrar también la unidad impresa.
    """
    from app.valuation.guardrails import probability_sum_issue
    from app.valuation.scenario_model import probabilities_foot_to_expected

    keys = ("bear", "base", "bull")
    stored = thesis.scenario_probabilities
    if not isinstance(stored, dict) or any(stored.get(k) is None for k in keys):
        return "missing_weights"
    # _footing_probabilities ya valida los tres valores ordinarios y el esperado.
    if not probs or probability_sum_issue((probs[k] for k in keys), tolerance=1e-12):
        return "unreconciled"
    bear, base, bull = thesis.bear_value, thesis.base_value, thesis.bull_value
    if bear is None or base is None or bull is None or not bear <= base <= bull:
        return "unreconciled"
    basis = thesis.valuation_basis or {}
    listed = basis.get("listed_share_values")
    if listed is not None and (
        not isinstance(listed, dict)
        or not probabilities_foot_to_expected(probs, listed, listed.get("expected"))
        or not listed["bear"] <= listed["base"] <= listed["bull"]
    ):
        return "unreconciled"
    return None


def _probability_label(value: float, pct) -> str:
    # 19,5 + 61 + 19,5 suma 100; redondeando cada peso a enteros se leía 101.
    fraction = f"{value * 100:.4f}".rstrip("0").partition(".")[2]
    return pct(value, decimals=len(fraction))


def _fecha_hora_utc(value: datetime, *, en: bool = False) -> str:
    """«24 oct 2026, 09:41 UTC»: la fecha en la forma corta que usa la web.

    La ficha pinta «generada el 24 oct 2026» (formatGeneratedDate, es-ES);
    el memo es el mismo documento y no puede fechar en ISO crudo. En inglés,
    «Oct 24, 2026, 09:41 UTC» (en-US, como la web en inglés).
    """
    return f"{_date_en(value) if en else fecha_es(value)}, {value:%H:%M} UTC"


_MONTHS_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_MADRID = ZoneInfo("Europe/Madrid")


def _date_en(value) -> str:
    """Misma fecha que ``fecha_es`` (día de Madrid para instantes) en inglés: «Oct 18, 2026».

    Un texto que no es ISO se devuelve tal cual: nunca se inventa un día.
    """
    if value is None:
        return "n/a"
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value[:10])
        except ValueError:
            return value
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        value = value.astimezone(_MADRID).date()
    return f"{_MONTHS_EN[value.month - 1]} {value.day}, {value.year}"


def _money_en(value, currency: str | None) -> str:
    """Valor por acción en inglés: «$343.46», «€1,234.50»; otra divisa con su código («1,234.50 GBP»)."""
    if value is None:
        return "pending"
    amount = float(value)
    sign = "-" if amount < 0 else ""
    if currency in ("USD", "EUR"):
        return f"{sign}{'$' if currency == 'USD' else '€'}{abs(amount):,.2f}"
    if currency and len(currency) == 3 and currency.isupper():
        return f"{amount:,.2f} {currency}"
    return f"{amount:,.2f}"


def _fraction_row_to_percent(line: str) -> str:
    """Fila de tabla con unidad EXPLÍCITA «fracción» y valor 0,xx -> «xx %».

    Solo si la celda de unidad dice exactamente «fracción» y el valor es un
    decimal simple; en cualquier otro caso la fila queda tal cual.
    """
    cells = line.split("|")
    # cells[0] y cells[-1] son los bordes vacíos de la fila.
    if len(cells) < 5 or cells[3].strip() != "fracción":
        return line
    raw = cells[2].strip()
    if not re.fullmatch(r"-?\d+,\d+", raw):
        return line
    # Decimal exacto: sin redondeo (0,2345 -> 23,45 %; 0,23 -> 23 %).
    pct = (Decimal(raw.replace(",", ".")) * 100).normalize()
    text = format(pct, "f").replace(".", ",")
    cells[2] = f" {text} % "
    cells[3] = " porcentaje "
    return "|".join(cells)


def _full_analysis_lines(markdown: str) -> list[str]:
    """Cuerpo del análisis persistido (thesis_markdown) listo para el memo.

    Se quita el título propio y se baja un nivel cada encabezado para que cuelgue
    de «Análisis completo». Es el mismo texto que ve la ficha: no se reescribe ni
    se rellena nada.
    """
    out: list[str] = []
    seen_refs: set[str] = set()
    for raw in markdown.splitlines():
        line = raw.rstrip()
        if line.startswith("# "):
            continue
        if line.startswith((
            "Doctrina de inversión",
            "Extracto documental",
            # Etiquetas por rol de Biblioteca (tesis adoptada/forkeada de la
            # comunidad y documento propio): mismo recorte, la prosa de
            # terceros o propia no entra en el documento exportable.
            "Tesis adoptada de la comunidad",
            "Tesis bifurcada de la comunidad",
            "Documento propio sobre esta empresa",
        )):
            # Contexto recuperado (biblioteca o documentos): solo la referencia
            # (título y fuente), nunca el texto del fragmento en un documento exportable.
            ref = re.split(r"\s(?:Biblioteca|Documento)\s\d+:", line, maxsplit=1)[0].rstrip()
            if ref in seen_refs:
                continue
            seen_refs.add(ref)
            line = f"- {ref} [texto del extracto omitido; consultar en la ficha]"
            out.append(line)
            continue
        # Solo campos identificados del productor, nunca prosa libre:
        # - "- Estado: `ok` publicable=True" (marca interna que contradice el estado);
        # - celdas "N hechos citados (id, id, ...)" de la tabla de procedencia
        #   (los ids siguen en la ficha).
        if line.startswith("- Estado:"):
            line = re.sub(r"\s+publicable=(?:True|False|None)\s*$", "", line)
        if line.startswith("|"):
            line = re.sub(r"(\d+ hechos? citados?) \(\d+(?:, \d+)*\)", r"\1", line)
            line = _fraction_row_to_percent(line)
        if line.startswith("### "):
            out.append(f"**{line[4:]}**")
        elif line.startswith("## "):
            out.append(f"### {line[3:]}")
        else:
            out.append(line)
    return _dedupe_and_reorder_analysis(out)


# Apartados numerados del productor (thesis_service._render_markdown) que el
# frente estructurado del memo ya cubre con dato estructurado y fechado. Solo
# se suprimen por título EXACTO (número + título): si el título no casa
# (versión vieja, otro productor, borrador de expertos), fail-open y el
# apartado se imprime entero. Lo suprimido deja una línea de remisión visible:
# la omisión es auditable y el original íntegro sigue en la ficha.
_ANALYSIS_DEDUP: dict[str, str] = {
    "1. Resumen ejecutivo": "Resumen ejecutivo",
    "2. Hipótesis": "Hipótesis",
    "15. Bear / Base / Bull": "Valoración y escenarios",
    "17. Qué invalidaría la tesis": "Criterios de invalidación",
}
# §20 del productor es el inventario de ingesta, no la bibliografía: se
# renombra para que «Fuentes» sea solo la bibliografía numerada del frente.
_ANALYSIS_RENAME: dict[str, str] = {
    "20. Fuentes": "20. Cobertura de ingesta",
}
# Orden profesional de los apartados supervivientes: negocio/moat ->
# resultados/histórico -> caja/balance -> dirección -> noticias -> riesgos ->
# valoración -> insiders/consenso -> cobertura/pendientes/procedencia ->
# contexto documental como anexo. Solo se reordena si TODOS los apartados
# numerados son títulos conocidos del productor; si aparece uno desconocido
# se conserva el orden original (fail-open).
_ANALYSIS_ORDER: tuple[str, ...] = (
    "3. Modelo de negocio",
    "12. Competencia y foso",
    "26. Inventario de impulsores de valor",
    "4. Últimos resultados",
    "5. Histórico financiero",
    "6. Flujo de caja libre",
    "7. Balance",
    "8. Asignación de capital",
    "9. Equipo directivo y calls",
    "10. Noticias y catalizadores",
    "11. Riesgos",
    "16. Red team",
    "18. Qué vigilar",
    "13. Valoración",
    "14. DCF inverso",
    "24. Insiders (Form 4) y fondos (13F)",
    "25. Contraste con el consenso de analistas",
    "19. Auditoría de fuentes",
    "20. Fuentes",
    "21. Datos pendientes",
    "22. Procedencia de los inputs",
    "23. Contexto y citas documentales",
    "27. Pipeline de expertos",
)
_ANALYSIS_KNOWN = frozenset(_ANALYSIS_ORDER) | frozenset(_ANALYSIS_DEDUP)


def _dedupe_and_reorder_analysis(lines: list[str]) -> list[str]:
    """Suprime apartados duplicados del frente y reordena el resto.

    Estructura solamente: el texto persistido de los apartados que quedan no
    se toca. Los apartados son los encabezados «### N. Título» que deja
    ``_full_analysis_lines`` al bajar un nivel los «##» del productor.
    """
    preamble: list[str] = []
    blocks: list[tuple[str, list[str]]] = []
    current: tuple[str, list[str]] | None = None
    for line in lines:
        # Todo «###» aquí fue un «##» del productor (los «###» originales ya
        # bajaron a negrita): es frontera de apartado, numerado o no.
        title = line[4:].strip() if line.startswith("### ") else None
        if title is not None:
            current = (title, [line])
            blocks.append(current)
        elif current is None:
            preamble.append(line)
        else:
            current[1].append(line)
    if not blocks:
        return lines
    remissions: list[str] = []
    survivors: list[tuple[str, list[str]]] = []
    for title, block in blocks:
        target = _ANALYSIS_DEDUP.get(title)
        if target is not None:
            remissions.append(
                f"- Apartado «{title}» del texto persistido: ver «{target}» "
                "en el frente de este documento (mismo contenido, dato "
                "estructurado; el original íntegro está en la ficha)."
            )
            continue
        renamed = _ANALYSIS_RENAME.get(title)
        if renamed is not None:
            block = [f"### {renamed}", *block[1:]]
        survivors.append((title, block))
    titles = [title for title, _ in blocks]
    # Apartados sin número conocidos (macro y la salvedad de cierre) van al
    # final en su orden; cualquier título desconocido bloquea la reordenación.
    tail_titles = {"Contexto macro oficial", "Salvedad"}
    if all(title in _ANALYSIS_KNOWN or title in tail_titles for title in titles):
        rank = {title: i for i, title in enumerate(_ANALYSIS_ORDER)}
        numbered = [item for item in survivors if item[0] in rank]
        tail = [item for item in survivors if item[0] not in rank]
        numbered.sort(key=lambda item: rank[item[0]])
        survivors = numbered + tail
    out = list(preamble)
    if remissions:
        out.extend([
            "**Apartados remitidos al frente (sin duplicar)**",
            "",
            *remissions,
            "",
        ])
    for _title, block in survivors:
        out.extend(block)
    return out


def narrative_markdown_lines(narrative: list | None, *, heading: str = "###") -> list[str]:
    """Secciones narrativas persistidas (mismo texto que la ficha), sin reescribir."""
    out: list[str] = []
    for section in narrative or []:
        if not isinstance(section, dict):
            continue
        # La marca técnica INFERIDO se sustituye, no se borra: la calificación
        # (interpretación a partir de titulares, no confirmada) se conserva.
        titulo = str(section.get("titulo") or "").strip()
        if re.search(r"\s*-?\s*INFERIDO$", titulo):
            titulo = re.sub(r"\s*-?\s*INFERIDO$", "", titulo).strip() + " (interpretación, no confirmado)"
        parrafos = [
            re.sub(r"^INFERIDO:\s*", "Interpretación a partir de titulares, no confirmada: ", str(p)).strip()
            for p in (section.get("parrafos") or [])
            if str(p).strip()
        ]
        if not titulo or not parrafos:
            continue
        out.append(f"{heading} {titulo}")
        # Cada párrafo es un párrafo: con salto simple se fusionaban en uno
        # solo en Markdown y salían pegados en el PDF. Las pistas «Evidencia»
        # consecutivas siguen juntas (una lista, no párrafos separados).
        primero = True
        prev_evidencia = False
        for parrafo in parrafos:
            es_evidencia = parrafo.startswith("Evidencia ")
            if not primero and not (es_evidencia and prev_evidencia):
                out.append("")
            out.append(f"- {parrafo}" if es_evidencia else parrafo)
            primero = False
            prev_evidencia = es_evidencia
        out.append("")
    return out


def _money(value, currency: str | None) -> str:
    """Valor por acción en la divisa del listado, como la ficha (thesisMoney).

    Nunca el símbolo $ a secas: para una acción en EUR seria una cifra
    inventada. Sin cifra, «pendiente».
    """
    return money_thesis(float(value), currency) if value is not None else "pendiente"


_ENGLISH_LABELS: dict[str, str] = {
    "changes_requested": "changes requested",
    "draft_failed_audit": "draft (audit not passed)",
    "incomplete_price": "incomplete price",
    "insufficient_data": "insufficient data",
}


def _english_label(value: str | None) -> str:
    """Rating/estado guardado (clave inglesa) legible en ingles."""
    key = (value or "").strip()
    if not key:
        return "n/a"
    return _ENGLISH_LABELS.get(key, key.replace("_", " "))


_DRAFT_VALUATION_CRITERION_RE = re.compile(
    r"reverse\s*dcf|margen de seguridad|valor intr[ií]nseco"
    r"|escenario\s+(?:base|optimista|pesimista|de\s+valoraci[oó]n)"
    r"|\d+(?:[.,]\d+)?\s*(?:%|€|\$|x\b|millones|por acci[oó]n)",
    re.IGNORECASE,
)


def _num_es(value, decimals: int = 4) -> str:
    """Cantidad es-ES sin ceros de relleno: 120,0000 -> «120»; 1,5 -> «1,5»."""
    text = f"{float(value):,.{decimals}f}"
    text = text.replace(",", "@").replace(".", ",").replace("@", ".")
    if "," in text:
        text = text.rstrip("0").rstrip(",")
    return text


def _position_lines(db: Session, company: Company, *, money, day, pct, tr, scenario_values=None, scenario_currency=None) -> list[str]:
    """Posición del tenant que descarga el memo y su peso en cartera.

    Solo con contexto de tenant (fail-closed: sin tenant no se lee ninguna
    posición) y solo cifras persistidas en ``positions``. El peso solo se
    calcula si TODAS las posiciones de esa cartera tienen valor en divisa
    base y ninguna está en suspenso de valoración; si no, se declara no
    disponible en vez de dar un porcentaje que no cuadra con Cartera.
    """
    if session_tenant_id(db) is None:
        return [tr(
            "Posición no disponible en este documento: se generó sin contexto de "
            "usuario, así que no se ha leído ninguna cartera.",
            "Position not available in this document: it was generated without a "
            "user context, so no portfolio was read.",
        ), ""]
    positions = [
        p for p in db.scalars(
            select(Position).where(
                Position.company_id == company.id, *tenant_filters(db, Position)
            )
        ).all()
        if p.quantity
    ]
    if not positions:
        return [tr(
            f"Sin posición registrada en {company.ticker} en la cartera del usuario "
            "a la fecha de generación de este documento. Es una tesis de seguimiento, "
            "no una posición.",
            f"No position in {company.ticker} recorded in the user's portfolio at "
            "the generation date of this document. This is a watchlist thesis, "
            "not a holding.",
        ), ""]
    # La misma máscara de conciliación IBKR que Cartera/ficha/gráfico: el
    # memo imprimía average_cost y la plusvalía crudos como hechos mientras
    # el resto de superficies dice «en revisión» sin coste verificado.
    from app.services.ibkr_cost_reconciliation import cost_review_masks, reconcile_ibkr_costs

    ibkr_positions = [p for p in positions if getattr(p, "source", None) == "ibkr_flex"]
    cost_reviews = reconcile_ibkr_costs(db, ibkr_positions) if ibkr_positions else {}
    out: list[str] = []
    for position in positions:
        cost_masked = cost_review_masks(cost_reviews.get(position.id))
        portfolio_name = None
        if position.portfolio_id is not None:
            portfolio_name = db.scalar(
                select(Portfolio.name).where(
                    Portfolio.id == position.portfolio_id,
                    *tenant_filters(db, Portfolio),
                )
            )
        out.append(f"### {portfolio_name or tr('Cartera', 'Portfolio')}")
        out.append(tr("| Concepto | Valor |", "| Item | Value |"))
        out.append("|---|---|")
        out.append(f"| {tr('Cantidad', 'Quantity')} | {_num_es(position.quantity)} |")
        # Coste medio 0/nulo = no consta (p. ej. posición declarada sin
        # coste): imprimir 0,00 sería inventar una plusvalía.
        out.append(
            f"| {tr('Coste medio', 'Average cost')} | "
            + (tr("en revisión (coste IBKR sin conciliar)", "under review (unreconciled IBKR cost)")
               if cost_masked
               else money(position.average_cost, position.currency)
               if position.average_cost else tr("no consta", "not recorded"))
            + " |"
        )
        if position.valuation_hold_reason:
            out.append(
                f"| {tr('Precio de mercado', 'Market price')} | "
                + tr("valoración en suspenso", "valuation on hold")
                + f" ({position.valuation_hold_reason}) |"
            )
        else:
            # Precio guardado de cartera, fechado en la misma fila: sin
            # fecha se leía como el precio de hoy y contradecía la
            # cabecera post-mercado y la serie del gráfico de la ficha.
            out.append(
                f"| {tr('Precio de mercado', 'Market price')} | "
                f"{money(position.market_price, position.currency)} ({day(position.as_of)}) |"
            )
        # Fuente unica P0: suspendida sin importes (antes solo el precio se
        # declaraba en suspenso y valor/plusvalia salian a su ultimo valor)
        # y valor en base canonico (derivable GBp/eur sin ledger entra).
        canonical_base = position_base_value(position)
        if position.market_value_native is not None and not position.valuation_hold_reason:
            out.append(
                f"| {tr('Valor de mercado', 'Market value')} | "
                f"{money(position.market_value_native, position.currency)} |"
            )
        if canonical_base is not None:
            out.append(
                f"| {tr('Valor en divisa base', 'Value in base currency')} | "
                f"{money(canonical_base, position.base_currency)} |"
            )
        if position.unrealized_pnl_base is not None and not position.valuation_hold_reason and not cost_masked:
            out.append(
                f"| {tr('Plusvalía latente (base)', 'Unrealized gain (base)')} | "
                f"{money(position.unrealized_pnl_base, position.base_currency)} |"
            )
        # Peso: denominador completo o nada (misma cifra que Cartera o ninguna).
        weight = None
        total_base = None
        own_major_value = None
        if position.portfolio_id is not None:
            siblings = db.scalars(
                select(Position).where(
                    Position.portfolio_id == position.portfolio_id,
                    *tenant_filters(db, Position),
                )
            ).all()
            live = [p for p in siblings if p.quantity]
            # Denominador canonico completo y en UNA divisa principal: la
            # derivable GBp/eur ya no anula el peso que Cartera si muestra,
            # y hermanas en bases distintas no se suman como si fueran una.
            majors = {normalize_currency(p.base_currency)[0] for p in live}
            values = {}
            if len(majors) == 1 and None not in majors:
                major = next(iter(majors))
                values = {p.id: position_base_value(p, major) for p in live}
            if live and values and all(v is not None for v in values.values()):
                total = sum(float(v) for v in values.values())
                own = values.get(position.id)
                if total > 0 and own is not None:
                    weight = float(own) / total
                    total_base = total
                    own_major_value = float(own)
        out.append(
            f"| {tr('Peso en cartera', 'Portfolio weight')} | "
            + (pct(weight, decimals=2) if weight is not None else tr(
                "no disponible (faltan valores en divisa base o hay valoración en suspenso)",
                "not available (missing base-currency values or a valuation is on hold)",
            ))
            + " |"
        )
        out.append(
            f"| {tr('Fecha de la posición', 'Position as of')} | {day(position.as_of)} |"
        )
        if position.statement_as_of is not None:
            out.append(
                f"| {tr('Fecha del extracto', 'Statement as of')} | "
                f"{day(position.statement_as_of)} |"
            )
        # Impacto en cartera por escenario (derivado etiquetado): cantidad x
        # valor del escenario persistido. El peso solo con denominador
        # completo, como el peso actual; el importe no lo necesita.
        scenario_values = [
            (tr("Bajista", "Bear"), (scenario_values or {}).get("bear")),
            ("Base", (scenario_values or {}).get("base")),
            (tr("Alcista", "Bull"), (scenario_values or {}).get("bull")),
            (tr("Esperado", "Expected"), (scenario_values or {}).get("expected")),
        ]
        if any(value is not None for _label, value in scenario_values):
            out.append("")
            out.append(tr(
                "#### Impacto en cartera por escenario (derivado)",
                "#### Portfolio impact by scenario (derived)",
            ))
            if (position.currency or "") != (scenario_currency or company.currency or ""):
                out.append(tr(
                    "No calculado: la posición está en otra divisa que los "
                    "escenarios y este documento no convierte divisas.",
                    "Not computed: the position is in a different currency than "
                    "the scenarios and this document does not convert currencies.",
                ))
            else:
                out.append(tr(
                    "Aritmética etiquetada: importe = cantidad x valor del "
                    "escenario de esta versión; peso solo si el denominador de "
                    "la cartera está completo (misma guarda que el peso actual).",
                    "Labelled arithmetic: amount = quantity x this version's "
                    "scenario value; weight only when the portfolio denominator "
                    "is complete (same guard as the current weight).",
                ))
                out.append("")
                out.append(tr(
                    "| Escenario | Valor por acción | Importe de la posición | Peso en cartera |",
                    "| Scenario | Value per share | Position amount | Portfolio weight |",
                ))
                out.append("|---|---|---|---|")
                fx = None
                native_value = (
                    position.market_value_native
                    if position.market_value_native is not None
                    else position.market_value
                )
                if native_value and own_major_value is not None:
                    # FX implicito canonico: valor en divisa principal de la
                    # base entre el nativo en su unidad de cotizacion.
                    fx = own_major_value / float(native_value)
                for label, value in scenario_values:
                    if value is None:
                        out.append(f"| {label} | {tr('pendiente', 'pending')} | "
                                   f"{tr('pendiente', 'pending')} | {tr('pendiente', 'pending')} |")
                        continue
                    amount = float(position.quantity) * float(value)
                    scenario_weight = None
                    if weight is not None and fx is not None and total_base and own_major_value is not None:
                        amount_base = amount * fx
                        scenario_total = total_base - own_major_value + amount_base
                        if scenario_total > 0:
                            scenario_weight = amount_base / scenario_total
                    out.append(
                        f"| {label} | {money(value, position.currency)} | "
                        f"{money(amount, position.currency)} | "
                        + (pct(scenario_weight, decimals=2) if scenario_weight is not None else tr(
                            "no disponible (denominador incompleto)",
                            "not available (incomplete denominator)"))
                        + " |"
                    )
            out.append("")
        out.append("")
    out.append(tr(
        "Cifras de la posición persistida del usuario (misma fuente que Cartera); "
        "no se han recalculado precios ni tipos de cambio para este documento.",
        "Figures from the user's stored position (same source as the portfolio "
        "page); prices and FX rates were not recomputed for this document.",
    ))
    out.append("")
    return out


def _sensitivity_lines(values: dict, probs: dict, *, money, pct, tr, currency=None, price=None) -> list[str]:
    """Sensibilidad aritmética de los escenarios persistidos frente al precio.

    No es un modelo nuevo: cada fila deriva de valor/probabilidad/precio ya
    persistidos en esta versión (valor/precio - 1 y probabilidad x valor).
    Lo que falta se marca pendiente; la suma de contribuciones se contrasta
    con el valor esperado persistido para que el lector vea si cuadra.
    """
    rows = []
    contributions = []
    for key, label, value in (
        ("bear", tr("Bajista", "Bear"), values.get("bear")),
        ("base", "Base", values.get("base")),
        ("bull", tr("Alcista", "Bull"), values.get("bull")),
    ):
        prob = probs.get(key)
        prob = (
            float(prob)
            if isinstance(prob, (int, float)) and not isinstance(prob, bool)
            and math.isfinite(prob)
            else None
        )
        try:
            amount = float(value) if value is not None and not isinstance(value, bool) else None
        except (TypeError, ValueError, OverflowError):
            amount = None
        if amount is not None and not math.isfinite(amount):
            amount = None
        # Banda 0,2x-5x compartida: un escenario 10x (o 0,1x) el precio no
        # deriva un +900 %/-90 % en la tabla; «no calculable», como el margen.
        upside, _reason = guarded_upside(value, price)
        if upside is not None:
            vs_price = pct(upside, decimals=1)
        elif value is None or price is None:
            vs_price = tr("pendiente", "pending")
        else:
            vs_price = tr("no calculable", "not calculable")
        contribution = amount * prob if amount is not None and prob is not None else None
        if contribution is not None:
            contributions.append(contribution)
        rows.append(
            f"| {label} | {money(value)} | "
            f"{_probability_label(prob, pct) if prob is not None else tr('pendiente', 'pending')} | "
            f"{vs_price} | "
            f"{money(contribution) if contribution is not None else tr('pendiente', 'pending')} |"
        )
    out = [
        tr("### Sensibilidad de escenarios (derivada)", "### Scenario sensitivity (derived)"),
        tr(
            "Aritmética sobre las cifras persistidas de esta versión, sin modelo nuevo: "
            "«frente al precio» es valor/precio del modelo - 1 y «contribución» es "
            "probabilidad x valor.",
            "Arithmetic on this version's stored figures, no new model: "
            "\"vs price\" is value/model price - 1 and \"contribution\" is "
            "probability x value.",
        ),
        "",
        tr(
            "| Escenario | Valor | Probabilidad | Frente al precio | Contribución al esperado |",
            "| Scenario | Value | Probability | Vs price | Contribution to expected |",
        ),
        "|---|---|---|---|---|",
        *rows,
        "",
    ]
    if len(contributions) == 3 and values.get("expected") is not None:
        total = sum(contributions)
        out.append(tr(
            f"Suma de contribuciones: {money(total)} · valor esperado persistido: "
            f"{money(values['expected'])}.",
            f"Sum of contributions: {money(total)} · stored expected value: "
            f"{money(values['expected'])}.",
        ))
        out.append("")
    # Gráfico de escenarios para el maquetador PDF (bloque gerarai-chart):
    # mismas cifras persistidas de la tabla, sin modelo nuevo. Si falta alguna
    # cifra no se emite gráfico: nunca se rellena un hueco con un cero.
    scenario_values = [values.get("bear"), values.get("base"), values.get("bull"),
                       values.get("expected")]
    if all(value is not None for value in scenario_values):
        chart = {
            "type": "bar",
            "title": tr("Escenarios y valor esperado", "Scenarios and expected value"),
            "labels": [tr("Bajista", "Bear"), "Base", tr("Alcista", "Bull"),
                       tr("Esperado", "Expected")],
            "series": [{
                "name": tr("Valor por acción", "Value per share"),
                "values": [float(value) for value in scenario_values],
            }],
            "unit": {"EUR": "€", "USD": "$"}.get(currency or "", currency or ""),
        }
        out.append("```gerarai-chart")
        out.append(json.dumps(chart, ensure_ascii=False))
        out.append("```")
        out.append("")
    return out


_SESSION_ES = {
    "time-pre-market": "antes de la apertura",
    "time-after-hours": "tras el cierre",
    "time-not-supplied": "hora no indicada",
    "before-market": "antes de la apertura",
    "after-market": "tras el cierre",
    "bmo": "antes de la apertura",
    "amc": "tras el cierre",
}
_SESSION_EN = {
    "antes de la apertura": "before market open",
    "tras el cierre": "after market close",
    "hora no indicada": "time not supplied",
}


def _cell(value) -> str:
    """Texto seguro para una celda de tabla Markdown."""
    return " ".join(str(value).split()).replace("|", "\\|")


def _safe_source_link(url, tr) -> str | None:
    """Enlace Markdown solo http(s) y sin caracteres que rompan el destino.

    Las URL vienen de evidencia/documentos ingeridos: un esquema tipo
    javascript: o un parentesis en la URL no deben convertirse en enlace
    clicable en el PDF ni romper el Markdown del memo.
    """
    text = str(url or "").strip()
    if not text.startswith(("https://", "http://")):
        return None
    if any(ch in text for ch in " \t\r\n()<>"):
        return None
    return f"[{tr('fuente', 'source')}]({text})"

def _catalyst_lines(catalysts: list, *, draft: bool, day, tr) -> list[str]:
    """Catalizadores con TODOS los campos persistidos, sin tirar ninguno.

    confirmado/estimado se rotula siempre: una fecha estimada nunca se vende
    como firme y, si la fuente no dice si está confirmada, se dice que no
    consta. En borrador se retienen importe y BPA estimado (cifras), como el
    resto de la lista blanca.
    """
    if not catalysts:
        return [tr("_Pendiente._", "_Pending._"), ""]
    out = [
        tr("| Fecha | Catalizador | Estado | Detalle |",
           "| Date | Catalyst | Status | Detail |"),
        "|---|---|---|---|",
    ]
    for item in catalysts:
        if not isinstance(item, dict):
            out.append(f"| — | {_cell(item)} | {tr('no consta', 'not stated')} | — |")
            continue
        label = item.get("label") or item.get("title") or item.get("name") or tr(
            "Catalizador sin etiqueta", "Unlabelled catalyst")
        when_raw = item.get("date") or item.get("when") or ""
        when = day(str(when_raw)) if when_raw else tr("sin fecha", "no date")
        if item.get("confirmed") is True:
            status = tr("confirmado", "confirmed")
        elif item.get("confirmed") is False or item.get("estimated") is True:
            status = tr("estimado", "estimated")
        else:
            status = tr("no consta si está confirmado", "confirmation not stated")
        detail: list[str] = []
        if item.get("fiscal_label"):
            detail.append(_cell(item["fiscal_label"]))
        if item.get("time"):
            session = _SESSION_ES.get(str(item["time"]), str(item["time"]))
            detail.append(_SESSION_EN.get(session, session) if tr("es", "en") == "en" else session)
        if not draft and item.get("eps_forecast") is not None:
            eps = f"{float(item['eps_forecast']):,.2f}"
            if tr("es", "en") == "es":
                eps = eps.replace(",", "@").replace(".", ",").replace("@", ".")
            detail.append(tr(f"BPA estimado {eps}", f"EPS forecast {eps}"))
        if not draft and item.get("amount") not in (None, ""):
            amount = item["amount"]
            detail.append(tr(f"importe {_cell(amount)}", f"amount {_cell(amount)}"))
        if item.get("basis"):
            detail.append(_cell(item["basis"]))
        link = _safe_source_link(item.get("url"), tr)
        if link:
            detail.append(link)
        out.append(
            f"| {_cell(when)} | {_cell(label)} | {status} | "
            f"{' · '.join(detail) if detail else '—'} |"
        )
    out.append("")
    return out


_RULE_METRIC_ES = {
    "precio": "precio",
    "margen_seguridad_pct": "margen de seguridad (%)",
    "variacion_desde_tesis_pct": "variación desde la tesis (%)",
}
_RULE_OPERATOR = {">": ">", "<": "<", ">=": "≥", "<=": "≤", "==": "=", "!=": "≠"}


def _invalidation_rule_lines(thesis: ThesisVersion, *, tr) -> list[str]:
    """Reglas de invalidación medibles persistidas (las que vigilan las alertas)."""
    rules = [r for r in (thesis.invalidation_rules or []) if isinstance(r, dict)]
    if not rules:
        return []
    out = [
        tr("### Reglas medibles que vigila GerarAI", "### Measurable rules GerarAI watches"),
        tr(
            "Criterios estructurados persistidos en esta versión; el evaluador de "
            "alertas los comprueba y avisa si uno salta. Sin dato no dispara nunca.",
            "Structured criteria stored in this version; the alert evaluator checks "
            "them and warns if one triggers. With no data it never triggers.",
        ),
        "",
        tr("| Métrica | Operador | Umbral | Descripción |",
           "| Metric | Operator | Threshold | Description |"),
        "|---|---|---|---|",
    ]
    for rule in rules:
        metric = str(rule.get("metric") or "")
        if metric.startswith("metrica:"):
            metric_label = metric[len("metrica:"):].strip() or metric
        else:
            metric_label = _RULE_METRIC_ES.get(metric, metric)
        operator = _RULE_OPERATOR.get(str(rule.get("operator") or ""), str(rule.get("operator") or ""))
        threshold = rule.get("threshold")
        threshold_text = (
            _num_es(threshold, decimals=4) if isinstance(threshold, (int, float)) else _cell(threshold or "—")
        )
        description = _cell(rule.get("description") or "—")
        out.append(f"| {_cell(metric_label)} | {operator} | {threshold_text} | {description} |")
    out.append("")
    return out


_EXPERT_NAME_ES = {
    "fundamental": "Fundamental", "valuation": "Valoración", "risk": "Riesgo",
    "news": "Noticias", "tax": "Fiscal",
}
_EXPERT_STANCE_ES = {
    "positive": "a favor", "negative": "en contra", "bullish": "a favor",
    "bearish": "en contra", "neutral": "neutral",
}
_EXPERT_STATUS_ES = {
    "ok": "respondió", "no_data": "sin datos suficientes",
    "timeout": "no respondió a tiempo", "error": "no disponible",
}


def _expert_panel_lines(
    db: Session, company: Company, thesis: ThesisVersion, *, day, tr
) -> list[str]:
    """Última corrida persistida del grupo de expertos de la compañía.

    Vía B (anexo vivo fechado): la corrida es un borrador propio
    (``ThesisSection`` con ``section_key="expert_team"`` y su traza en
    ``metadata_``), no parte de esta versión de la tesis; se rotula con su
    fecha y su estado borrador y nunca se fusiona con el rating. Sin corrida
    registrada se declara; jamás se inventa un veredicto. Fail-closed: sin
    contexto de tenant no se lee ninguna corrida.
    """
    header = tr("## Grupo de expertos", "## Expert panel")
    if session_tenant_id(db) is None:
        return [header, tr(
            "Panel no disponible en este documento: se generó sin contexto de "
            "usuario, así que no se ha leído ninguna corrida del grupo de expertos.",
            "Panel not available in this document: it was generated without a "
            "user context, so no expert-panel run was read.",
        ), ""]
    section = db.scalars(
        select(ThesisSection)
        .where(
            ThesisSection.company_id == company.id,
            ThesisSection.section_key == "expert_team",
            *tenant_filters(db, ThesisSection),
        )
        .order_by(ThesisSection.created_at.desc(), ThesisSection.id.desc())
        .limit(1)
    ).first()
    if section is None:
        return [header, tr(
            "Sin corrida del panel registrada para esta compañía: el grupo de "
            "expertos aún no ha dejado un veredicto persistido. No se inventa "
            "ninguna postura.",
            "No panel run recorded for this company: the expert panel has not "
            "left a stored verdict yet. No stance is invented.",
        ), ""]
    meta = section.metadata_ if isinstance(section.metadata_, dict) else {}
    out = [header]
    run_date = day(section.created_at) if section.created_at else tr("fecha no registrada", "date not recorded")
    out.append(tr(
        f"Última corrida persistida del panel: {run_date}. Estado: borrador no "
        "aprobado, sin valoración propia; no es el rating de esta tesis ni la "
        "sustituye. Anexo vivo al descargar: la corrida puede ser posterior a "
        f"la versión {thesis.version} de la tesis.",
        f"Latest stored panel run: {run_date}. Status: unapproved draft, with "
        "no valuation of its own; it is not this thesis's rating and does not "
        "replace it. Live annex at download time: the run may postdate thesis "
        f"version {thesis.version}.",
    ))
    out.append("")
    verdict = meta.get("verdict") if isinstance(meta.get("verdict"), dict) else None
    out.append(tr("### Veredicto del juez", "### Judge's verdict"))
    if verdict is None:
        out.append(tr(
            "Sin veredicto del juez: los expertos no discreparon en postura o el "
            "conflicto quedó sin resolver.",
            "No judge verdict: the experts did not disagree on stance or the "
            "conflict was left unresolved.",
        ))
    elif verdict.get("source") == "timeout" or meta.get("judge_timed_out"):
        out.append(tr(
            "El juez no respondió a tiempo: sin veredicto, quedan las posturas "
            "de cada experto.",
            "The judge did not answer in time: no verdict, each expert's stance stands.",
        ))
    elif verdict.get("source") == "judge":
        label = _EXPERT_STANCE_ES.get(str(verdict.get("label") or ""), str(verdict.get("label") or ""))
        rationale = str(verdict.get("rationale") or "").strip()
        out.append(tr(f"Veredicto del juez: **{label}**.", f"Judge's verdict: **{label}**."))
        if rationale:
            out.append(rationale)
    else:
        out.append(tr(
            "Sin veredicto del juez: el conflicto quedó sin resolver.",
            "No judge verdict: the conflict was left unresolved.",
        ))
    out.append("")

    sources = [s for s in meta.get("sources") or [] if isinstance(s, dict) and s.get("id")]
    numbers = {str(s["id"]): n for n, s in enumerate(sources, start=1)}
    experts = [e for e in meta.get("experts") or [] if isinstance(e, dict)]
    if experts:
        out.append(tr("### Postura de cada experto", "### Each expert's stance"))
        out.append(tr("| Experto | Postura | Estado | Afirmaciones validadas | Descartadas |",
                      "| Expert | Stance | Status | Validated claims | Dropped |"))
        out.append("|---|---|---|---|---|")
        for expert in experts:
            name = _EXPERT_NAME_ES.get(str(expert.get("name") or ""), str(expert.get("name") or "—"))
            stance = _EXPERT_STANCE_ES.get(str(expert.get("stance") or ""), str(expert.get("stance") or "—"))
            status = _EXPERT_STATUS_ES.get(str(expert.get("status") or ""), str(expert.get("status") or "—"))
            claims = [c for c in expert.get("claims") or [] if isinstance(c, dict)]
            dropped = [c for c in expert.get("dropped") or [] if isinstance(c, dict)]
            out.append(f"| {_cell(name)} | {_cell(stance)} | {_cell(status)} | {len(claims)} | {len(dropped)} |")
        out.append("")
        for expert in experts:
            name = _EXPERT_NAME_ES.get(str(expert.get("name") or ""), str(expert.get("name") or "—"))
            stance = _EXPERT_STANCE_ES.get(str(expert.get("stance") or ""), str(expert.get("stance") or "—"))
            out.append(f"#### {name} — {stance}")
            summary = str(expert.get("summary") or "").strip()
            if summary:
                out.append(summary)
                out.append("")
            claims = [c for c in expert.get("claims") or [] if isinstance(c, dict) and str(c.get("text") or "").strip()]
            if not claims:
                out.append(tr("Sin afirmaciones validadas en esta corrida.",
                              "No validated claims in this run."))
            for claim in claims:
                refs = "".join(
                    f"[{numbers[str(cid)]}]"
                    for cid in claim.get("citations") or []
                    if str(cid) in numbers
                )
                out.append(f"- {claim['text']}{(' ' + refs) if refs else ''}")
            dropped = [
                c for c in expert.get("dropped") or []
                if isinstance(c, dict) and str(c.get("text") or "").strip()
            ]
            if dropped:
                out.append(tr(
                    f"Descartadas por el validador de citas: {len(dropped)} "
                    "(no se muestran como evidencia).",
                    f"Dropped by the citation validator: {len(dropped)} "
                    "(not shown as evidence).",
                ))
            out.append("")

    conflicts = [c for c in meta.get("conflicts") or [] if isinstance(c, dict)]
    out.append(tr("### Disenso entre expertos", "### Disagreement between experts"))
    if not conflicts:
        out.append(tr("Sin conflictos registrados entre expertos en esta corrida.",
                      "No conflicts recorded between experts in this run."))
    for conflict in conflicts:
        if conflict.get("type") == "stance":
            pos = ", ".join(
                _EXPERT_NAME_ES.get(str(e), str(e)) for e in conflict.get("positive") or []
            )
            neg = ", ".join(
                _EXPERT_NAME_ES.get(str(e), str(e)) for e in conflict.get("negative") or []
            )
            out.append(tr(f"- {pos} a favor y {neg} en contra.",
                          f"- {pos} lean positive and {neg} negative."))
        else:
            metric = conflict.get("metric") or tr("métrica sin nombre", "unnamed metric")
            values = conflict.get("values")
            suffix = f": {values}" if values else ""
            out.append(tr(f"- {metric}: cifras distintas según el experto{suffix}.",
                          f"- {metric}: different figures depending on the expert{suffix}."))
    out.append("")

    if sources:
        out.append(tr("### Fuentes del panel", "### Panel sources"))
        for src in sources:
            title = str(src.get("title") or src.get("label") or src.get("source") or src.get("table") or "—")
            url = str(src.get("url") or "").strip()
            date_part = str(src.get("date") or src.get("period") or "").strip()
            if date_part:
                date_part = day(date_part)
            entry = f"{numbers[str(src['id'])]}. {_cell(title)}"
            if date_part:
                entry += f" ({_cell(date_part)})"
            link = _safe_source_link(url, tr)
            if link:
                entry += f" — {link}"
            out.append(entry)
        out.append("")
    validated = meta.get("validated_claims")
    dropped_total = meta.get("dropped_claims")
    if validated is not None or dropped_total is not None:
        out.append(tr(
            f"Trazabilidad: {validated if validated is not None else '—'} afirmaciones "
            f"validadas y {dropped_total if dropped_total is not None else '—'} descartadas "
            "por falta de cita en esta corrida"
            + (f"; corrida del workflow {meta['workflow_run_id']}." if meta.get("workflow_run_id") else "."),
            f"Traceability: {validated if validated is not None else '—'} validated claims "
            f"and {dropped_total if dropped_total is not None else '—'} dropped for lack of "
            "a citation in this run"
            + (f"; workflow run {meta['workflow_run_id']}." if meta.get("workflow_run_id") else "."),
        ))
        out.append("")
    return out


_TIER_ES = {
    "primary": "primaria", "secondary": "secundaria", "official": "oficial",
    "inferred": "inferida", "tier_unknown": "nivel desconocido",
    "unknown": "nivel desconocido",
}


def _sources_lines(rows: list, total: int, *, day, tr) -> list[str]:
    """Bibliografía numerada [1]..[n], una entrada por fuente (sin duplicar).

    Cada fila trae la afirmación y su evidencia; el título, la fecha de
    publicación y el enlace salen de la evidencia o, si no los trae, del
    ``Document`` enlazado (join en la consulta). La cita exacta se imprime
    cuando existe; si no existe, no se inventa.
    """
    out = [
        tr("## Fuentes", "## Sources"),
        tr(
            "Bibliografía numerada de esta versión: cada fuente una sola vez, con "
            "su nivel, fecha de publicación cuando consta, enlace y las "
            "afirmaciones que respalda con su cita exacta registrada cuando existe.",
            "Numbered bibliography for this version: each source once, with its "
            "tier, publication date when recorded, link and the claims it backs "
            "with their exact stored quote when one exists.",
        ),
        "",
    ]
    entries: dict[str, dict] = {}
    order: list[str] = []
    for row in rows:
        (statement, url, tier, quote, recorded_at,
         doc_title, doc_url, doc_published, doc_source_type) = row
        link = url or doc_url
        key = link or f"doc:{doc_title}:{doc_published}"
        if key not in entries:
            entries[key] = {
                "title": doc_title, "url": link, "tier": tier,
                "published": doc_published, "source_type": doc_source_type,
                "claims": [],
            }
            order.append(key)
        entries[key]["claims"].append((statement, quote, recorded_at))
    for n, key in enumerate(order, start=1):
        entry = entries[key]
        tier_label = entry["tier"] if tr("es", "en") == "en" else _TIER_ES.get(
            str(entry["tier"] or ""), str(entry["tier"] or "nivel desconocido"))
        title = " ".join(str(entry["title"] or "").split()) or tr(
            "Fuente sin título registrado", "Source with no recorded title")
        head = f"{n}. [{tier_label}] **{_cell(title)}**"
        if entry["published"] is not None:
            head += tr(f" — publicado el {day(entry['published'])}",
                       f" — published {day(entry['published'])}")
        link = _safe_source_link(entry["url"], tr)
        if link:
            head += f" — {link}"
        out.append(head)
        for statement, quote, recorded_at in entry["claims"]:
            text = " ".join((statement or "").split())
            if len(text) > 300:
                text = text[:297].rstrip() + "…"
            claim_line = f"   - {text}"
            if quote and str(quote).strip():
                exact = " ".join(str(quote).split())
                if len(exact) > 280:
                    exact = exact[:277].rstrip() + "…"
                claim_line += f" — «{exact}»"
            if recorded_at is not None:
                claim_line += tr(f" (registrada el {day(recorded_at)})",
                                 f" (recorded {day(recorded_at)})")
            out.append(claim_line)
    if total > len(rows):
        out.append(tr(
            f"- … y {total - len(rows)} evidencias más registradas en esta versión "
            "(se muestran las 30 primeras; el resto está en la ficha).",
            f"- … and {total - len(rows)} more evidence records in this version "
            "(first 30 shown; the rest is on the company page).",
        ))
    out.append("")
    return out


def _pdf_metadata_comment(
    company: Company, thesis: ThesisVersion, *, en: bool, draft: bool,
    probs: dict, valuation_review: str | None,
    completeness: dict | None = None,
    readability: dict | None = None,
) -> str:
    """Metadatos estructurados para la portada/gráficos del PDF.

    Viajan en un comentario HTML del memo (invisible al renderizar el .md)
    solo cuando la ruta de descarga pide la variante PDF; el maquetador los
    consume y los retira del cuerpo. Todo sale de la versión persistida.
    """
    def num(value):
        return float(value) if value is not None else None

    # Misma base que la tabla de valoración del cuerpo: valores por unidad
    # cotizada (listed_share_values, p. ej. por ADR) y divisa declarada; la
    # portada no puede dar un esperado distinto al de la ficha.
    basis = thesis.valuation_basis if isinstance(thesis.valuation_basis, dict) else {}
    listed = basis.get("listed_share_values")
    listed = listed if isinstance(listed, dict) else None

    def scenario_num(key, raw):
        if listed is not None:
            value = listed.get(key)
            return float(value) if isinstance(value, (int, float)) else None
        return num(raw)

    value_ccy = str(basis.get("value_currency") or "").strip().upper() or company.currency
    payload = {
        "ticker": company.ticker,
        "name": company.name or company.ticker,
        "currency": value_ccy,
        "version": thesis.version,
        "status": _english_label(thesis.status) if en else label_es(STATUS_ES, thesis.status),
        "rating": None if draft or valuation_review else (
            _english_label(thesis.rating) if en else label_es(RATING_ES, thesis.rating)
        ),
        "draft": draft,
        "generated_at": thesis.created_at.isoformat() if thesis.created_at else None,
        "updated_at": thesis.updated_at.isoformat() if thesis.updated_at else None,
        "price": None if draft else num(thesis.current_price),
        "price_as_of": (thesis.valuation_basis or {}).get("price_as_of"),
        "bear": None if draft else scenario_num("bear", thesis.bear_value),
        "base": None if draft else scenario_num("base", thesis.base_value),
        "bull": None if draft else scenario_num("bull", thesis.bull_value),
        "expected": None if draft else scenario_num("expected", thesis.expected_value),
        "margin_of_safety": None if draft or valuation_review else num(thesis.margin_of_safety),
        "probabilities": {
            key: (float(probs[key]) if isinstance(probs.get(key), (int, float)) else None)
            for key in ("bear", "base", "bull")
        },
        "scores": {
            "data_confidence": thesis.data_confidence_score,
            "source_coverage": thesis.source_coverage_score,
            "red_team": thesis.red_team_score,
            "valuation_risk": thesis.valuation_risk_score,
        },
        "fingerprint": thesis.input_fingerprint,
    }
    if valuation_review:
        payload["valuation_review"] = valuation_review
    # Puerta de completitud (tras flag): solo viaja si se evaluó; con el
    # flag apagado los metadatos son idénticos a los de antes.
    if completeness is not None:
        payload["completeness"] = completeness
    # Legibilidad (tras flag): el interruptor viaja al maquetador del
    # frontend; con el flag apagado los metadatos son los de antes.
    if readability is not None:
        payload["readability"] = readability
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    # Un «-->» dentro de un texto cerraría el comentario antes de tiempo.
    return f"<!-- gerarai-pdf:{raw.replace('-->', '-- >')} -->"


def build_memo_markdown(
    db: Session,
    company: Company,
    thesis: ThesisVersion,
    *,
    stale: bool = False,
    latest_data_at: datetime | None = None,
    draft: bool = False,
    isolated: bool = False,
    language: str = "es",
    engine_stale: bool = False,
    include_position: bool = False,
    include_expert_panel: bool = False,
    pdf_metadata: bool = False,
) -> str:
    """``draft=True``: memo de un borrador sin publicar, por lista blanca.

    Solo cabecera sin veredicto, catalizadores, criterios de invalidacion y
    calidad de la evidencia. Sin rating, hipotesis, resumen, valoracion,
    secciones ni fuentes: pueden llevar cifras o veredicto que la ficha oculta.

    ``include_position=True`` (solo la descarga del propio usuario) añade su
    posición y peso en cartera; por defecto no, para que la sincronización a
    conocimiento y el audio nunca lleven datos privados de cartera.
    ``include_expert_panel=True`` (misma descarga del usuario) añade la última
    corrida persistida del grupo de expertos como anexo vivo fechado y en
    estado borrador; nunca en borrador, conocimiento ni audio.
    ``pdf_metadata=True`` añade el comentario estructurado que consume la
    portada del PDF; por defecto no, para no ensuciar el .md ni el RAG.

    Puerta de completitud (flag ``THESIS_COMPLETENESS_GATE_ENABLED``,
    apagado por defecto): solo en la descarga del propio usuario
    (``include_position``/``pdf_metadata``) y nunca en borrador —que ya se
    rotula y retiene cifras— ni en conocimiento/audio. Si faltan bloques
    núcleo, el documento se rotula «borrador incompleto» con los faltantes
    y dónde se buscaron, en vez de presentarse como informe profesional.
    Estándar profesional (flag ``THESIS_PROFESSIONAL_STANDARD_ENABLED``,
    apagado por defecto): añade los bloques de calidad del benchmark a la
    puerta (encenderlo enciende la puerta completa) y la plantilla/rúbrica
    de 11 secciones v7 tras la sección de completitud.
    """
    reason = thesis_withheld_reason(db, thesis)
    if reason and language == "en":
        return (
            f"# Thesis memo - {company.ticker}\n\n"
            f"{archived_thesis_notice(thesis, reason, language)}\n\n"
            "The stored original is kept; this document does not publish its archived analysis.\n\n"
            "Informational research document. It is NOT financial advice "
            "or a recommendation to buy or sell.\n"
        )
    if reason:
        return (
            f"# Memo de tesis - {company.ticker}\n\n"
            f"{archived_thesis_notice(thesis, reason)}\n\n"
            "El original persistido se conserva; este documento no publica su análisis archivado.\n\n"
            "Documento informativo de investigación. NO es asesoramiento financiero "
            "ni recomendación de compra o venta.\n"
        )
    sections = list(
        db.scalars(
            select(ThesisSection)
            .where(ThesisSection.thesis_version_id == thesis.id)
            .order_by(ThesisSection.order_index, ThesisSection.id)
        ).all()
    )
    # Fuentes reales: la evidencia de la generación suele traer document_id
    # sin source_url ni quote; el join con Document recupera título, fecha de
    # publicación y enlace. El filtro de tenant del documento va en el ON del
    # outer join: un documento de otro tenant no se lee y la evidencia sin
    # documento no se pierde.
    evidence_filter = or_(
        ClaimEvidence.source_url.is_not(None),
        ClaimEvidence.document_id.is_not(None),
    )
    evidence_query = (
        select(
            Claim.statement,
            ClaimEvidence.source_url,
            ClaimEvidence.source_tier,
            ClaimEvidence.quote,
            ClaimEvidence.created_at,
            Document.title,
            Document.source_url,
            Document.published_at,
            Document.source_type,
        )
        .join(ClaimEvidence, ClaimEvidence.claim_id == Claim.id)
        .outerjoin(
            Document,
            and_(
                Document.id == ClaimEvidence.document_id,
                *tenant_filters(db, Document),
            ),
        )
        .where(
            Claim.thesis_version_id == thesis.id,
            evidence_filter,
            *tenant_filters(db, Claim, ClaimEvidence),
        )
        .order_by(ClaimEvidence.id)
    )
    evidence_rows = db.execute(evidence_query.limit(30)).all()
    evidence_total = db.scalar(
        select(func.count())
        .select_from(ClaimEvidence)
        .join(Claim, ClaimEvidence.claim_id == Claim.id)
        .where(
            Claim.thesis_version_id == thesis.id,
            evidence_filter,
            *tenant_filters(db, Claim, ClaimEvidence),
        )
    ) or len(evidence_rows)

    probs = _footing_probabilities(thesis)
    valuation_review = None
    if not draft and thesis.status == "published" and (include_position or pdf_metadata):
        valuation_review = _download_valuation_review(thesis, probs)
        if valuation_review:
            probs = {}
    # Ingles (Ajustes): solo el andamiaje fijo del memo; el contenido persistido
    # (hipotesis, secciones, catalizadores...) sale en el idioma en que se genero.
    en = language == "en"

    def tr(es: str, english: str) -> str:
        return english if en else es

    def pct(value: float, decimals: int = 1) -> str:
        return f"{value * 100:.{decimals}f}%" if en else percent_es(value, decimals=decimals)

    def _margin_text(raw) -> str:
        # Guarda general: fuera de banda no se imprime el porcentaje
        # absurdo (ASTS -1.546 %); no calculable con el motivo en llano.
        if raw is None:
            return tr("pendiente", "pending")
        mos, reason = guarded_stored_margin(raw)
        if mos is None:
            detail = percent_sanity_reason_en(reason) if en else percent_sanity_reason_es(reason)
            return tr("no calculable", "not calculable") + f" ({detail})"
        return pct(mos)

    def money(value) -> str:
        return _money_en(value, company.currency) if en else _money(value, company.currency)

    def day(value) -> str:
        return _date_en(value) if en else fecha_es(value)

    pending = tr("_Pendiente._", "_Pending._")
    scenario_values_resolved: dict = {}
    scenario_currency_resolved: list = [company.currency]

    def _prob(key: str) -> str:
        value = probs.get(key)
        if isinstance(value, (int, float)):
            return _probability_label(float(value), pct)
        return tr("pendiente", "pending")

    completeness = None
    standard = professional_standard_enabled()
    # Barrido automático tras su flag: enciende la puerta aunque la de
    # presencia esté apagada (mismo patrón que el estándar profesional).
    discovery = discovery_sweep_enabled()
    if (
        not draft
        and (include_position or pdf_metadata)
        and (completeness_gate_enabled() or standard or discovery)
    ):
        completeness = evaluate_thesis_completeness(
            db, company, thesis, sections=sections,
            include_position=include_position, quality=standard,
            discovery=discovery,
        )
        if valuation_review:
            # La puerta básica comprueba la presencia de campos. Que existan no
            # basta para dar por completo el veredicto retirado de esta descarga.
            completeness = replace(completeness, blocks=tuple(
                replace(
                    block, present=False,
                    detail_es="pendiente de conciliar los pesos, escenarios y valor esperado",
                    detail_en="stored weights, scenarios and expected value need reconciliation",
                ) if block.key == "verdict_scenarios" and block.present else block
                for block in completeness.blocks
            ))

    lines: list[str] = []
    lines.append(f"# {tr('Memo de tesis', 'Thesis memo')} — {company.ticker} ({company.name or company.ticker})")
    lines.append("")
    if pdf_metadata:
        lines.append(_pdf_metadata_comment(
            company, thesis, en=en, draft=draft, probs=probs, valuation_review=valuation_review,
            completeness=completeness.to_metadata() if completeness else None,
            readability=readability_metadata() if readability_enabled() else None,
        ))
        lines.append("")
    if en:
        rating_part = "" if draft or valuation_review else f"rating {_english_label(thesis.rating)} · "
        lines.append(
            f"Version {thesis.version} · status {_english_label(thesis.status)} · {rating_part}"
            f"generated {_fecha_hora_utc(thesis.created_at, en=True)} · "
            f"updated {_fecha_hora_utc(thesis.updated_at, en=True)}"
        )
    else:
        rating_part = "" if draft or valuation_review else f"rating {label_es(RATING_ES, thesis.rating)} · "
        lines.append(
            f"Versión {thesis.version} · estado {label_es(STATUS_ES, thesis.status)} · "
            f"{rating_part}"
            f"generada {_fecha_hora_utc(thesis.created_at)} · actualizada {_fecha_hora_utc(thesis.updated_at)}"
        )
    if stale:
        when = day(latest_data_at) if latest_data_at else tr("desconocida", "unknown")
        lines.append(tr(f"\n> AVISO: tesis potencialmente DESACTUALIZADA: hay datos mas nuevos (hasta {when}).",
                        f"\n> WARNING: thesis possibly OUT OF DATE: there is newer data (up to {when})."))
    if engine_stale:
        lines.append(tr("\n> AVISO: el motor de valoracion cambio desde que se genero esta version; los numeros pueden no coincidir con la ficha actual. Regenera la tesis para recalcularla.",
                        "\n> WARNING: the valuation engine changed after this version was generated; figures may not match the current company page. Regenerate the thesis to recompute."))
    lines.append("")

    if valuation_review:
        detail = (
            tr("Faltan pesos de escenario en esta versión.", "Missing weights for this version's scenarios.")
            if valuation_review == "missing_weights"
            else tr("Los pesos, escenarios y valor esperado de esta versión no cuadran.",
                    "The stored weights, scenarios and expected value do not reconcile.")
        )
        lines.append(tr(
            f"> Valoración en revisión. {detail} Las cifras históricas no son un veredicto.",
            f"> Valuation under review. {detail} Historical figures are not a verdict.",
        ))
        lines.append("")

    if not draft and thesis.margin_of_safety is not None:
        convention = (thesis.valuation_basis or {}).get("margin_of_safety_convention")
        if convention == MARGIN_OF_SAFETY_CONVENTION:
            lines.append(tr(
                f"> Convención del margen de seguridad: {MARGIN_OF_SAFETY_FORMULA}; "
                "V es el valor de referencia del modelo y P el precio comparable de esta versión.",
                f"> Margin of safety convention: {MARGIN_OF_SAFETY_FORMULA}; "
                "V is the model's reference value and P the comparable price of this version.",
            ))
        else:
            lines.append(tr(
                "> AVISO: margen de seguridad histórico sin convención de fórmula verificada. "
                "Se conserva la cifra y el texto originales; no se ha recalculado. "
                "No comparar este porcentaje con el margen actual (V - P) / V.",
                "> WARNING: historical margin of safety without a verified formula convention. "
                "The original figure and text are kept; it has not been recalculated. "
                "Do not compare this percentage with the current margin (V - P) / V.",
            ))
        lines.append("")

    if not draft:
        audit = db.scalars(
            select(SourceAudit)
            .where(SourceAudit.thesis_version_id == thesis.id, *tenant_filters(db, SourceAudit))
            .order_by(SourceAudit.id.desc())
            .limit(1)
        ).first()
        if audit is not None and not audit.passed:
            lines.append(tr(
                "> AVISO: la auditoría de fuentes de esta versión NO pasó. La valoración puede estar "
                "incompleta y es solo indicativa, no un veredicto. Correcciones pendientes de la auditoría:",
                "> WARNING: the source audit of this version did NOT pass. The valuation may be "
                "incomplete and is only indicative, not a verdict. Fixes pending from the audit:",
            ))
            for fix in (audit.required_fixes or [])[:5]:
                lines.append(f"> - {fix}")
            lines.append("")
        elif audit is None:
            lines.append(tr("> Sin auditoría de fuentes registrada para esta versión.",
                            "> No source audit recorded for this version."))
            lines.append("")

    if isolated:
        lines.append(tr(
            "> ARTEFACTO DE PRUEBA AISLADA: generada en una transacción con rollback; NO está "
            "persistida, ni publicada ni aprobada.",
            "> ISOLATED TEST ARTIFACT: generated in a rolled-back transaction; it is NOT "
            "stored, published or approved.",
        ))
        lines.append("")
    if not draft and thesis.status != "published":
        lines.append(tr(
            f"> ESTADO: versión en estado «{label_es(STATUS_ES, thesis.status)}», no publicada ni "
            "aprobada. Es una lectura de seguimiento, no un veredicto ni una recomendación.",
            f"> STATUS: version in status «{_english_label(thesis.status)}», not published or "
            "approved. It is a follow-up reading, not a verdict or a recommendation.",
        ))
        lines.append("")

    if completeness is not None:
        lines.extend(completeness_lines(completeness, en=en))
        if completeness.discovery is not None:
            lines.extend(discovery_sweep_lines(completeness.discovery, en=en))
        if standard:
            lines.extend(standard_template_lines(en=en))

    if draft:
        lines.append(tr(
            "> BORRADOR sin publicar. No incluye veredicto, hipótesis, resumen, "
            "valoración ni secciones de la tesis.",
            "> Unpublished DRAFT. It does not include the verdict, hypothesis, summary, "
            "valuation or sections of the thesis.",
        ))
        lines.append("")
    else:
        same_text = bool(thesis.hypothesis) and (thesis.hypothesis or "").strip() == (
            thesis.executive_summary or ""
        ).strip()
        if same_text:
            # Hipótesis y resumen idénticos: se dice una vez, no dos.
            lines.append(tr("## Hipótesis y resumen ejecutivo", "## Hypothesis and executive summary"))
            lines.append(thesis.executive_summary or pending)
            lines.append("")
        else:
            lines.append(tr("## Hipótesis", "## Hypothesis"))
            lines.append(thesis.hypothesis or pending)
            lines.append("")

            lines.append(tr("## Resumen ejecutivo", "## Executive summary"))
            lines.append(thesis.executive_summary or pending)
            lines.append("")

        # Coherencia de cifra con la pantalla de tesis (thesisScenarioDisplay):
        # el motor valora por acción ordinaria y la tesis persiste los
        # valores por unidad cotizada (listed_share_values, p. ej. por ADR)
        # y la divisa declarada (value_currency). El memo pintaba los
        # valores ordinarios crudos con company.currency: para un ADR el
        # PDF daba un valor esperado distinto (÷ ratio) al de la ficha y
        # al valor justo canónico. Misma elección y mismo rótulo de base
        # que la pantalla; sin base persistida se dice no verificada.
        basis = thesis.valuation_basis if isinstance(thesis.valuation_basis, dict) else None
        listed = (basis or {}).get("listed_share_values")
        listed = listed if isinstance(listed, dict) else None
        ratio = (basis or {}).get("adr_ratio")
        ratio_ok = isinstance(ratio, (int, float)) and not isinstance(ratio, bool) and ratio > 0

        def scenario_value(key: str, raw):
            if listed is not None:
                value = listed.get(key)
                return float(value) if isinstance(value, (int, float)) else None
            return raw

        if listed is not None:
            basis_label = tr(" (por ADR", " (per ADR") + (f", ×{ratio:g})" if ratio_ok else ")")
        elif basis is None or (ratio_ok and ratio != 1):
            basis_label = tr(" (base por acción no verificada)", " (per-share basis not verified)")
        else:
            basis_label = ""
        value_ccy = str((basis or {}).get("value_currency") or "").strip().upper() or company.currency

        def scenario_money(key: str, raw) -> str:
            value = scenario_value(key, raw)
            if value is None:
                return tr("pendiente", "pending")
            return _money_en(value, value_ccy) if en else _money(value, value_ccy)

        lines.append(tr("## Valoración y escenarios", "## Valuation and scenarios"))
        lines.append(tr(f"| Escenario | Valor{basis_label} | Probabilidad |",
                        f"| Scenario | Value{basis_label} | Probability |"))
        lines.append("|---|---|---|")
        lines.append(f"| {tr('Bajista', 'Bear')} | {scenario_money('bear', thesis.bear_value)} | {_prob('bear')} |")
        lines.append(f"| Base | {scenario_money('base', thesis.base_value)} | {_prob('base')} |")
        lines.append(f"| {tr('Alcista', 'Bull')} | {scenario_money('bull', thesis.bull_value)} | {_prob('bull')} |")
        # El precio guardado es el que usó el modelo al generar la versión,
        # no la cotización de hoy: se rotula como tal, con la fecha de la
        # cotización solo si quedó persistida (nunca una fecha inventada).
        price_as_of = (thesis.valuation_basis or {}).get("price_as_of")
        price_label = tr("Precio del modelo", "Model price") + (
            f" {tr('al', 'as of')} {day(price_as_of)}" if price_as_of else ""
        )
        price_ccy = str((basis or {}).get("price_currency") or "").strip().upper() or value_ccy
        price_text = (
            tr("pendiente", "pending") if thesis.current_price is None
            else _money_en(thesis.current_price, price_ccy) if en
            else _money(thesis.current_price, price_ccy)
        )
        if valuation_review:
            expected_label = tr("Valor esperado histórico", "Historical expected value")
            margin_label = tr("Margen histórico", "Historical margin")
        else:
            expected_label = tr("Valor esperado", "Expected value")
            margin_label = tr("Margen de seguridad", "Margin of safety")
        lines.append(
            f"\n{price_label}: {price_text} · {expected_label}{basis_label}: "
            f"{scenario_money('expected', thesis.expected_value)} · {margin_label}: "
            + _margin_text(thesis.margin_of_safety)
        )
        lines.append("")
        # Misma base que la tabla: valores por unidad cotizada y su divisa;
        # frente al precio solo si la divisa del precio es la misma.
        resolved_values = {
            key: scenario_value(key, raw)
            for key, raw in (
                ("bear", thesis.bear_value), ("base", thesis.base_value),
                ("bull", thesis.bull_value), ("expected", thesis.expected_value),
            )
        }
        if valuation_review:
            # La cifra sigue arriba como histórica, no como proyección sobre la cartera.
            resolved_values["expected"] = None
        scenario_values_resolved.update(resolved_values)
        scenario_currency_resolved[0] = value_ccy
        lines.extend(_sensitivity_lines(
            resolved_values, probs,
            money=lambda value: (
                _money_en(value, value_ccy) if en else _money(value, value_ccy)
            ),
            pct=pct, tr=tr, currency=value_ccy,
            price=(float(thesis.current_price)
                   if thesis.current_price and price_ccy == value_ccy else None),
        ))

    lines.append(tr("## Catalizadores", "## Catalysts"))
    lines.extend(_catalyst_lines(
        thesis.catalysts or [], draft=draft, day=day, tr=tr,
    ))

    lines.append(tr("## Criterios de invalidación", "## Invalidation criteria"))
    criteria = thesis.invalidation_criteria or []
    if draft:
        # Un criterio con terminos o cifras de valoracion (p. ej. el reverse DCF)
        # reproduce lo que el borrador retiene. Anos y recuentos cualitativos pasan.
        criteria = [item for item in criteria if not _DRAFT_VALUATION_CRITERION_RE.search(str(item))]
    if criteria:
        for item in criteria:
            lines.append(f"- {item}")
    else:
        lines.append(pending)
    lines.append("")
    if not draft:
        lines.extend(_invalidation_rule_lines(thesis, tr=tr))

    lines.append(tr("## Calidad de la evidencia", "## Evidence quality"))

    def _score(value) -> str:
        # Un 0 persistido es ausencia de dato/corrida, no una medición de cero.
        return f"{value}/100" if value else tr("sin dato", "no data")

    lines.append(tr(
        f"Confianza de datos {_score(thesis.data_confidence_score)} · cobertura de fuentes "
        f"{_score(thesis.source_coverage_score)} · red-team {_score(thesis.red_team_score)} · "
        f"riesgo de valoración {_score(thesis.valuation_risk_score)}",
        f"Data confidence {_score(thesis.data_confidence_score)} · source coverage "
        f"{_score(thesis.source_coverage_score)} · red-team {_score(thesis.red_team_score)} · "
        f"valuation risk {_score(thesis.valuation_risk_score)}",
    ))
    lines.append("")

    if include_position and not draft:
        lines.append(tr("## Posición y peso en cartera", "## Position and portfolio weight"))
        lines.extend(_position_lines(
            db, company,
            scenario_values=scenario_values_resolved,
            scenario_currency=scenario_currency_resolved[0],
            money=lambda value, currency: (
                _money_en(value, currency) if en else _money(value, currency)
            ),
            day=day, pct=pct, tr=tr,
        ))

    if include_expert_panel and not draft:
        lines.extend(_expert_panel_lines(db, company, thesis, day=day, tr=tr))

    if not draft:
        # La aprobación por Telegram es un registro operativo, no análisis.
        # La sección del grupo de expertos no sale por aquí: tiene su propia
        # sección con puerta (solo descarga del usuario, ver
        # _expert_panel_lines); en conocimiento/audio no viaja.
        sections = [
            sec for sec in sections
            if sec.title != APPROVAL_SECTION_TITLE and sec.section_key != "expert_team"
        ]
        narrative = narrative_markdown_lines(thesis.narrative_sections)
        if narrative:
            lines.append(tr("## Análisis narrativo", "## Narrative analysis"))
            lines.extend(narrative)

        if sections:
            lines.append(tr("## Secciones", "## Sections"))
            for section in sections:
                lines.append(f"### {section.title}")
                lines.append(section.body or pending)
                lines.append("")

        analysis = _full_analysis_lines(thesis.thesis_markdown or "")
        if any(item.strip() for item in analysis):
            lines.append(tr("## Análisis completo", "## Full analysis"))
            origin = (
                tr("Texto de la tesis de una ejecución aislada (no persistida)",
                   "Thesis text from an isolated run (not stored)")
                if isolated
                else tr("Texto de la tesis persistida (misma versión que la ficha)",
                        "Stored thesis text (same version as the company page)")
            )
            lines.append(tr(
                f"{origin}. Descriptivo: no garantiza que cifras, fuentes o inferencias "
                "estén validadas.",
                f"{origin}. Descriptive: it does not guarantee that figures, sources or inferences "
                "are validated.",
            ))
            lines.append("")
            lines.extend(analysis)
            lines.append("")

        if evidence_rows:
            lines.extend(_sources_lines(evidence_rows, evidence_total, day=day, tr=tr))
        else:
            lines.append(tr("## Fuentes", "## Sources"))
            lines.append(tr(
                "Sin evidencias con enlace o documento registrado en esta versión: "
                "la bibliografía está vacía y se declara, no se rellena.",
                "No evidence with a link or recorded document in this version: "
                "the bibliography is empty and is declared as such, not filled in.",
            ))
            lines.append("")

    # Sello Lean 4 aditivo: solo si hay sello persistido en esta versión;
    # sin sello el memo es idéntico al anterior.
    lean_seal = lean_seal_of(thesis) if not draft else None
    if lean_seal is not None:
        lines.append(tr("## Sello Lean 4", "## Lean 4 seal"))
        for seal_line in lean_seal_lines(lean_seal, en=en):
            lines.append(f"- {seal_line}")
        lines.append(tr(
            f"- Fichero comprobable: `GET /api/thesis/{company.ticker}/lean` "
            "(descarga el .lean sellado; compílalo tú y compara el SHA-256).",
            f"- Checkable file: `GET /api/thesis/{company.ticker}/lean` "
            "(downloads the sealed .lean; compile it yourself and compare the SHA-256).",
        ))
        lines.append("")

    if not draft:
        # Tesis viva al dia: apendice de hitos y cambios desde la publicacion.
        # Solo si hay hitos persistidos (flag encendido en su dia); si no, el
        # memo queda byte a byte como antes.
        try:
            from sqlalchemy import select as _select

            from app.models.entities import ThesisWatchItem as _WatchItem
            from app.services.thesis_watch import watch_appendix_markdown

            if db.scalar(_select(_WatchItem.id).where(_WatchItem.thesis_version_id == thesis.id)) is not None:
                lines.append(watch_appendix_markdown(db, company, thesis))
                lines.append("")
        except Exception:
            pass
        lines.append(tr("## Metodología y límites", "## Methodology and limits"))
        lines.append(tr(
            "Este documento se compone solo con datos persistidos de esta versión de la "
            "tesis (misma fuente que la ficha): nada se recalcula ni se completa al "
            "exportar, salvo la sensibilidad de escenarios, que es aritmética etiquetada "
            "sobre las cifras persistidas. Las cifras oficiales, inferidas y pendientes "
            "se distinguen en el texto; lo que falta se declara pendiente en vez de "
            "estimarse. El precio es el que usó el modelo al generar la versión, no la "
            "cotización de hoy, y los escenarios son salidas de un modelo con supuestos, "
            "no precios objetivo garantizados.",
            "This document is composed only from this thesis version's stored data "
            "(same source as the company page): nothing is recomputed or filled in on "
            "export, except the scenario sensitivity, which is labelled arithmetic on "
            "the stored figures. Official, inferred and pending figures are told apart "
            "in the text; what is missing is declared pending instead of estimated. "
            "The price is the one the model used when this version was generated, not "
            "today's quote, and scenarios are model outputs under assumptions, not "
            "guaranteed price targets.",
        ))
        lines.append("")
        lines.append(tr(
            "Procedencia de cada cifra: oficial es lo publicado por la compañía o "
            "un organismo (nivel primaria/oficial en Fuentes); inferido es una "
            "estimación o interpretación etiquetada como tal en el texto; derivado "
            "es aritmética sobre cifras persistidas (sensibilidad de escenarios e "
            "impacto en cartera por escenario), sin modelo nuevo. Ninguna cifra se "
            "completa de memoria: lo que falta se declara pendiente o sin datos.",
            "Provenance of each figure: official is what the company or a public "
            "body published (primary/official tier in Sources); inferred is an "
            "estimate or interpretation labelled as such in the text; derived is "
            "arithmetic on stored figures (scenario sensitivity and portfolio "
            "impact by scenario), with no new model. No figure is filled in from "
            "memory: what is missing is declared pending or as no data.",
        ))
        lines.append("")
        lines.append(tr(
            "Dos vías de datos: la vía A es lo persistido en esta versión de la "
            "tesis (hipótesis, escenarios, catalizadores, invalidación, análisis "
            "completo y bibliografía); la vía B es el anexo vivo fechado que solo "
            "lleva la descarga del propio usuario (posición y peso en cartera y "
            "última corrida del grupo de expertos, en estado borrador). La vía B "
            "se rotula con su fecha y nunca se mezcla sin rótulo con el veredicto "
            "de la versión. Los apartados del análisis completo que duplican el "
            "frente estructurado se remiten a su sección en vez de repetirse; el "
            "texto original íntegro está en la ficha.",
            "Two data paths: path A is what this thesis version stored (hypothesis, "
            "scenarios, catalysts, invalidation, full analysis and bibliography); "
            "path B is the dated live annex that only the user's own download "
            "carries (portfolio position and weight, and the expert panel's latest "
            "run, in draft status). Path B is labelled with its date and never "
            "mixed unlabelled with the version's verdict. Full-analysis sections "
            "that duplicate the structured front matter refer to their section "
            "instead of repeating; the full original text is on the company page.",
        ))
        lines.append("")
        lines.append(tr(
            "Huecos declarados de esta versión: la traza completa del DCF "
            "(WACC, crecimiento terminal y camino de supuestos por escenario) no "
            "queda persistida en la versión, así que este documento no puede "
            "auditarla cifra a cifra; sin datos ESG ni de gobierno corporativo "
            "formal en GerarAI para esta versión salvo lo que el análisis "
            "persistido declare expresamente; la cita exacta solo existe donde "
            "la evidencia la guardó. Declarar el hueco es parte del informe: no "
            "se rellena con estimaciones sin etiquetar.",
            "Declared gaps in this version: the full DCF trace (WACC, terminal "
            "growth and the assumption path per scenario) is not stored in the "
            "version, so this document cannot audit it figure by figure; no ESG "
            "or formal corporate-governance data in GerarAI for this version "
            "beyond what the stored analysis expressly declares; the exact quote "
            "exists only where the evidence stored it. Declaring the gap is part "
            "of the report: it is not filled with unlabelled estimates.",
        ))
        lines.append("")
        lines.append(tr(
            "Documento de investigación con fines informativos. Not financial advice: "
            "no es asesoramiento financiero ni recomendación de compra o venta.",
            "Informational research document. Not financial advice: it is not "
            "financial advice or a recommendation to buy or sell.",
        ))
        lines.append("")

    lines.append("---")
    if isolated:
        lines.append(tr(
            f"Generado {_fecha_hora_utc(datetime.now(UTC))} desde una ejecución aislada "
            "(rollback, no persistida; sin fingerprint persistido).",
            f"Generated {_fecha_hora_utc(datetime.now(UTC), en=True)} from an isolated run "
            "(rolled back, not stored; no stored fingerprint).",
        ))
    else:
        lines.append(tr(
            f"Generado {_fecha_hora_utc(datetime.now(UTC))} desde la versión persistida "
            f"{thesis.version} (fingerprint {thesis.input_fingerprint or 'n/a'}).",
            f"Generated {_fecha_hora_utc(datetime.now(UTC), en=True)} from stored version "
            f"{thesis.version} (fingerprint {thesis.input_fingerprint or 'n/a'}).",
        ))
    lines.append(tr(
        "Documento informativo de investigación. NO es asesoramiento financiero "
        "ni recomendación de compra o venta.",
        "Informational research document. It is NOT financial advice "
        "or a recommendation to buy or sell.",
    ))
    return "\n".join(lines) + "\n"
