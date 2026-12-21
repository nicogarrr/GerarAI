import asyncio
import logging
import os
import re
import unicodedata
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any
from urllib.parse import quote

from sqlalchemy import desc, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.i18n import current_language_is_english as _english
from app.core.local_date import local_today
from app.llm.base import LLMProvider
from app.llm.chat_provider import create_chat_llm_provider
from app.llm.errors import ProviderTransportError
from app.llm.interactive_deadline import bounded_chat, remaining_or_none, remaining_seconds
from app.models import (
    CashBalance,
    Claim,
    Company,
    Document,
    DocumentChunk,
    EvidenceSuggestion,
    FinancialFact,
    MarketPrice,
    NewsEvent,
    Position,
    ResearchSession,
    RiskEvent,
    ThesisSection,
    ThesisVersion,
)
from app.schemas import ChatPageContext, ChatResponse, ChatTurn, ProposedActionTarget
from app.services.brain_permanent_context import turn_position_reader
from app.services.brain_service import (
    LEADING_GREETING_RE,
    SMALL_TALK_RE,
    ResolvedPageContext,
    resolve_page_context,
    small_talk_answer,
)
from app.services.chat_company_en import asks_non_financial
from app.services.chat_synthesis_service import ChatSynthesisService
from app.services.claim_drift import drift_notice_es, thesis_claim_drift
from app.services.claim_scope import latest_thesis_version, live_claims_for_version
from app.services.company_catalog import all_companies
from app.services.company_resolver import KNOWN_MARKET_SUFFIXES, resolve_company
from app.services.library_context import company_library_context, retrieve_library_context
from app.services.memory_service import MemoryService, remember_note
from app.services.portfolio_fx_service import MAX_FX_AGE_DAYS, PortfolioFXService
from app.services.position_value import position_base_value
from app.services.source_hierarchy_service import source_tier_key
from app.services.thesis_publication_gate import archived_thesis_notice, thesis_withheld_reason

logger = logging.getLogger(__name__)

# Los nombres son los que persiste la ingesta (financial_ingestion_service):
# el efectivo se guarda como "cash_and_equivalents"; pedir "cash" aqui dejaba
# ese hueco siempre sin cubrir ("Faltan entradas: cash") con el dato ya en DB.
KEY_FACT_METRICS = [
    "revenue",
    "free_cash_flow",
    "operating_cash_flow",
    "net_income",
    "net_debt",
    "cash_and_equivalents",
    "total_debt",
    "shares_diluted",
]

# Estados y ratings de tesis: la respuesta visible nunca muestra la clave
# interna en ingles ("estado insufficient_data"); lo desconocido se omite.
_THESIS_STATUS_ES = {
    "draft": "borrador",
    "final": "final",
    "published": "publicada",
    "approved": "aprobada",
    "changes_requested": "cambios solicitados",
    "draft_failed_audit": "borrador (auditoría no superada)",
    "active": "activa",
    "review": "en revisión",
    "archived": "archivada",
    "stale": "desactualizada",
    "insufficient_data": "datos insuficientes",
}
_THESIS_RATING_ES = {
    "buy": "compra",
    "overweight": "sobreponderar",
    "outperform": "mejor que el mercado",
    "accumulate": "acumular",
    "add": "añadir",
    "hold": "mantener",
    "sell": "venta",
    "underweight": "infraponderar",
    "underperform": "peor que el mercado",
    "exit": "salir",
    "watch": "seguimiento",
    "reduce": "reducir",
    "insufficient_data": "datos insuficientes",
}

_METRIC_LABELS_ES = {
    "revenue": "ingresos",
    "free_cash_flow": "flujo de caja libre",
    "operating_cash_flow": "flujo de caja operativo",
    "net_income": "beneficio neto",
    "net_debt": "deuda neta",
    "cash_and_equivalents": "efectivo y equivalentes",
    "total_debt": "deuda total",
    "shares_diluted": "acciones diluidas",
    "market_cap": "capitalización bursátil",
}

_MONTHS_ES = (
    "ene", "feb", "mar", "abr", "may", "jun",
    "jul", "ago", "sep", "oct", "nov", "dic",
)

# Vistas canónicas de la ficha para las fuentes internas del Cerebro. Deben
# existir en lib/research/research-views.ts: `news` no está en MODULES/TABS y
# asView('news') cae en `overview`; la vista de noticias es `noticias`.
_RESEARCH_SOURCE_VIEWS = {
    "thesis_version": "thesis",
    "thesis_section": "thesis",
    "claim": "thesis",
    "claim_evidence": "thesis",
    "financial_fact": "financials",
    "news_event": "noticias",
}


def _internal_source_url(
    kind: str,
    *,
    ticker: str | None = None,
    knowledge_document_id: int | None = None,
    requires_update: bool = False,
) -> str | None:
    """Ruta real que abre una fuente interna, o None si no hay enlace fiable."""
    if kind == "knowledge_chunk":
        # Explorador de fragmentos: lib/knowledge/document-ticker.ts.
        if isinstance(knowledge_document_id, int) and knowledge_document_id > 0:
            return f"/knowledge?document={knowledge_document_id}"
        return None
    view = "seguimiento" if kind == "news_event" and requires_update else _RESEARCH_SOURCE_VIEWS.get(kind)
    if not view or not ticker:
        return None
    return f"/research/{quote(ticker, safe='')}?view={view}"


def _fmt_number_es(number: float, digits: int = 2) -> str:
    """1.234.567,89 al estilo es-ES (puntos de miles, coma decimal)."""
    text = f"{number:,.{digits}f}".rstrip("0").rstrip(".")
    return text.replace(",", "").replace(".", ",").replace("", ".")


def _fmt_money_es(number: float, digits: int = 2) -> str:
    """Importe con decimales fijos en es-ES: 7.933,60 (no se recortan ceros)."""
    text = f"{number:,.{digits}f}"
    return text.replace(",", " ").replace(".", ",").replace(" ", ".")


def _currency_display(currency: str) -> str:
    return "€" if currency == "EUR" else currency


def _price_display(value: Decimal | int | float, currency: str | None) -> str:
    # Preserve small quotes instead of rounding a real nonzero price to zero.
    magnitude = abs(Decimal(str(value)))
    digits = max(2, -magnitude.adjusted() + 3) if 0 < magnitude < 1 else 2
    text = f"{value:,.{digits}f}"
    if currency == "USD":
        return f"${text}"
    text = text.replace(",", "\x07").replace(".", ",").replace("\x07", ".")
    if not currency or not currency.strip():
        return f"{text} (divisa no declarada)"
    return f"{text} {'€' if currency == 'EUR' else currency}"


def _fmt_value_es(value: float | None, unit: str | None) -> str:
    """Cifra legible: -71,5 millones USD / 1,14 mil millones USD / 300 acciones."""
    if value is None:
        return "sin dato"
    sign = "-" if value < 0 else ""
    magnitude = abs(value)
    if unit == "shares":
        suffix = " acciones"
    elif unit and unit != "decimal":
        suffix = f" {unit}"
    else:
        suffix = ""
    if magnitude >= 1e9:
        rendered = f"{_fmt_number_es(magnitude / 1e9)} mil millones"
    elif magnitude >= 1e6:
        rendered = f"{_fmt_number_es(magnitude / 1e6)} millones"
    elif magnitude >= 1e3:
        rendered = f"{_fmt_number_es(magnitude / 1e3)} mil"
    else:
        rendered = _fmt_number_es(magnitude)
    return f"{sign}{rendered}{suffix}"


def _fmt_period_es(period: str | None, fiscal_year: int | None = None,
                   fiscal_quarter: str | None = None) -> str:
    """'2025-12-31:FY' -> 'ejercicio 2025'; '2025-09-30:Q3' -> 'Q3 2025'."""
    text = (period or "").strip()
    match = re.match(r"^(\d{4})-\d{2}-\d{2}:(FY|Q[1-4])$", text)
    if match:
        year, quarter = match.groups()
        return f"ejercicio {year}" if quarter == "FY" else f"{quarter} {year}"
    if fiscal_year:
        if fiscal_quarter and fiscal_quarter != "FY":
            return f"{fiscal_quarter} {fiscal_year}"
        return f"ejercicio {fiscal_year}"
    return text or "periodo sin fecha"


def _price_display_en(value: Decimal | int | float, currency: str | None) -> str:
    """_price_display en inglés: $80.00, 150.00 €, 30.00 GBP."""
    magnitude = abs(Decimal(str(value)))
    digits = max(2, -magnitude.adjusted() + 3) if 0 < magnitude < 1 else 2
    text = f"{value:,.{digits}f}"
    if currency == "USD":
        return f"${text}"
    if not currency or not currency.strip():
        return f"{text} (currency not stated)"
    return f"{text} {'€' if currency == 'EUR' else currency}"


# Precio guardado de una posición más viejo que el del resto de la cartera:
# antes salía «con datos a 30 oct 2026» (la fecha más nueva) con un precio de
# feb 2024 sin avisar (prueba real 2026-11-03).
STALE_PRICE_DAYS = 7


def _is_stale(as_of: Any, newest: Any) -> bool:
    try:
        return as_of is not None and newest is not None and (newest - as_of).days > STALE_PRICE_DAYS
    except TypeError:
        return False


def _stale_price_note(as_of: Any, newest: Any, *, english: bool) -> str:
    if not _is_stale(as_of, newest):
        return ""
    if english:
        return f" (price from {_fmt_date_en(as_of.isoformat())}, out of date)"
    return f" (precio de {_fmt_date_es(as_of.isoformat())}, desactualizado)"


def _cost_under_review_ids(db: Session, positions: list) -> set[int]:
    """Posiciones cuyo coste IBKR está en revisión (la misma máscara que Cartera).

    Cartera enmascara average_cost/coste/G/P cuando la reconciliación no es
    «ok» (mask_cost_under_review) y pinta «en revisión»; el Cerebro leía
    pos.average_cost crudo y listaba costes medios como hechos mientras la
    G/P salía N/D «sin coste» (A22, navegador real). Misma regla aquí.
    """
    try:
        from app.services.ibkr_cost_reconciliation import reconcile_ibkr_costs

        reviews = reconcile_ibkr_costs(db, positions)
    except Exception:  # noqa: BLE001 - sin reconciliación no se inventa revisión
        return set()
    return {pid for pid, r in reviews.items()
            if r.get("status") != "ok" or not r.get("cost_unit_verified", True)}


def _stale_price_warning(as_of: Any, newest: Any, *, english: bool) -> str:
    if not _is_stale(as_of, newest):
        return ""
    if english:
        return (f" Note: that price is from {_fmt_date_en(as_of.isoformat())}, older than the rest of your "
                f"portfolio ({_fmt_date_en(newest.isoformat())}); it may not reflect today's price.")
    return (f" Ojo: ese precio es del {_fmt_date_es(as_of.isoformat())}, más antiguo que el del resto de tu "
            f"cartera ({_fmt_date_es(newest.isoformat())}); puede no reflejar la cotización de hoy.")


def _sale_question_es(question: str) -> str:
    """Venta en inglés con la sintaxis que entiende el analizador de ventas.

    «sell 10 UBER at $80» → «vendo 10 UBER a $80»; «sell half» → «vendo la
    mitad»; «sell 50%» → «vendo 50 %». Solo para leer cantidad y precio.
    """
    text = re.sub(r"(?i)\b(?:sell|sold|selling)\b", "vendo", question or "")
    # «sold half my Apple shares at $280» → «vendo la mitad de mis …»: sin el «de
    # mis» el precio dado no se leía y se usaba EN SILENCIO el valor guardado
    # (prueba real 2026-11-03).
    text = re.sub(r"(?i)\bvendo\s+(?:only\s+|just\s+)?half\s+(?:of\s+)?(?:my|the)\b", "vendo la mitad de mis", text)
    text = re.sub(r"(?i)\bvendo\s+(?:only\s+|just\s+)?(?:my\s+)?half\b", "vendo la mitad", text)
    text = re.sub(r"(?i)\bvendo\s+(?:only|just)\s+", "vendo ", text)
    # «sell a third / two thirds / a quarter / three quarters (of my …)»: antes la
    # fracción no se traducía y la simulación vendía TODA la posición.
    for english, spanish in (
        (r"(?:a|one)\s+third", "un tercio"), (r"two\s+thirds", "dos tercios"),
        (r"(?:a|one)\s+quarter", "un cuarto"), (r"three\s+quarters", "tres cuartos"),
    ):
        text = re.sub(rf"(?i)\bvendo\s+{english}\b(?:\s+of\s+my\b)?",
                      lambda m, es=spanish: f"vendo {es}" + (" de mis" if m.group(0).lower().endswith(" my") else ""),
                      text)
    text = re.sub(r"(?i)\bvendo\s+(?:all\s+(?:of\s+)?)?my\b", "vendo mis", text)
    text = re.sub(r"(?i)\bvendo\s+all\b", "vendo todo", text)
    text = re.sub(r"(?i)\bshares\b", "acciones", text)
    # «sell 10 of my 30 shares at $30» → «vendo 10 de mis 30 acciones a $30»: con
    # «of my» sin traducir el precio dado se perdía y se usaba la cotización.
    text = re.sub(r"(?i)(?<=\d)\s+of\s+my\b", " de mis", text)
    text = re.sub(r"(?i)\s+(?:per\s+cent|percent)\b", " %", text)
    return re.sub(r"(?i)\bat\s+(?=[$€£]?\s*\d)", "a ", text)


def _savings_scale_label(year: int) -> str:
    """Última escala del ahorro verificada: 2025 (Ley 7/2024).

    Para años posteriores se reutiliza y se dice, sin afirmar que sea la
    vigente de ese año.
    """
    if year <= 2025:
        return f"escala del ahorro {year}"
    return f"escala del ahorro de 2025 (la última verificada; la de {year} no está confirmada)"


def _fmt_date_es(iso_date: str | None) -> str:
    """'2026-10-16' -> '16 oct 2026'."""
    text = (iso_date or "").strip()
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ].*)?$", text)
    if not match:
        return text or "sin fecha"
    year, month, day = match.groups()
    month_index = int(month) - 1
    if not 0 <= month_index < 12:
        return text
    return f"{int(day)} {_MONTHS_ES[month_index]} {year}"


_MONTHS_EN = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)


# Respuesta general sin ticker (texto y panel plegado), en español o inglés.
_GENERAL_ES: dict[str, Any] = {
    "answer_context": (
        "CONTEXTO\n- Pregunta general sin ticker: el asistente dispone de memorias de cartera, sesiones de research y contexto documental.\n\n"
        "SIN CALCULOS\n- Sin ticker no hay calculos de cartera en esta respuesta.\n\n"
        "MEMORIAS\n"
    ),
    "answer_no_memory": "- No se recuperó memoria de cartera relevante.",
    "answer_no_claims": (
        "SIN AFIRMACIONES DE EMPRESA\n- Pregunta por un ticker concreto para revisar afirmaciones y evidencia.\n\n"
        "CONTEXTO DOCUMENTAL\n"
    ),
    "answer_no_library": "- Para respuestas con fuentes de empresa, indica un ticker o ingiere evidencia primero.",
    "facts": "Solo contexto de memorias de cartera y sesiones de research.",
    "calculations": "No se hizo ningún cálculo de cartera.",
    "user_hypotheses": "Memorias de cartera recuperadas.",
    "unverified_claims": "Pregunta por un ticker concreto para revisar afirmaciones y evidencia.",
    "inferences": "Hace falta un ticker para inferencias de empresa.",
    "contradictions": "No se seleccionaron afirmaciones de empresa.",
    "insufficient_data": "Indica un ticker o ingiere evidencia de cartera.",
    "conclusion": "No hay conclusión de empresa disponible.",
    "actions": ("Pregunta por un ticker", "Ingiere documentos de cartera"),
}
_GENERAL_EN: dict[str, Any] = {
    "answer_context": (
        "CONTEXT\n- General question with no ticker: the assistant has portfolio memories, research sessions and document context.\n\n"
        "NO CALCULATIONS\n- Without a ticker there are no portfolio calculations in this answer.\n\n"
        "MEMORIES\n"
    ),
    "answer_no_memory": "- No relevant portfolio memory was retrieved.",
    "answer_no_claims": (
        "NO COMPANY CLAIMS\n- Ask about a specific ticker to review claims and evidence.\n\n"
        "DOCUMENT CONTEXT\n"
    ),
    "answer_no_library": "- For answers with company sources, give a ticker or ingest evidence first.",
    "facts": "Only context from portfolio memories and research sessions.",
    "calculations": "No portfolio calculation was made.",
    "user_hypotheses": "Portfolio memories retrieved.",
    "unverified_claims": "Ask about a specific ticker to review claims and evidence.",
    "inferences": "A ticker is needed for company inferences.",
    "contradictions": "No company claims were selected.",
    "insufficient_data": "Give a ticker or ingest portfolio evidence.",
    "conclusion": "No company conclusion available.",
    "actions": ("Ask about a ticker", "Ingest portfolio documents"),
}


def _general_texts() -> dict[str, Any]:
    return _GENERAL_EN if _english() else _GENERAL_ES


# Destino de cada acción general de `_general_texts` (misma etiqueta, ES/EN):
# «Pregunta por un ticker» abre el selector de ticker del panel del cerebro;
# «Ingiere documentos de cartera» lleva al formulario de ingesta de /research/sources.
# Una etiqueta sin entrada aquí no tiene destino: se muestra como texto, nunca
# como botón muerto.
_GENERAL_ACTION_TARGETS: dict[str, ProposedActionTarget] = {
    "Pregunta por un ticker": ProposedActionTarget(label="Pregunta por un ticker", panel_action="focus-ticker"),
    "Ask about a ticker": ProposedActionTarget(label="Ask about a ticker", panel_action="focus-ticker"),
    "Ingiere documentos de cartera": ProposedActionTarget(label="Ingiere documentos de cartera", href="/research/sources"),
    "Ingest portfolio documents": ProposedActionTarget(label="Ingest portfolio documents", href="/research/sources"),
}


def _dedupe_targets_by_label(targets: list[ProposedActionTarget]) -> list[ProposedActionTarget]:
    """Una etiqueta, un destino: gana el primero, igual que `dict.fromkeys` en las acciones."""
    seen: set[str] = set()
    result: list[ProposedActionTarget] = []
    for target in targets:
        if target.label not in seen:
            seen.add(target.label)
            result.append(target)
    return result


def _general_action_targets(labels: list[str]) -> list[ProposedActionTarget]:
    """Destinos de las acciones generales conocidas; las demás, sin destino."""
    return [
        _GENERAL_ACTION_TARGETS[label].model_copy()
        for label in labels
        if label in _GENERAL_ACTION_TARGETS
    ]


# Textos de relleno del panel plegado `sections` de la ficha de empresa (es, en).
_SECTION_TEXTS: dict[str, tuple[str, str]] = {
    "no_facts": (
        "- No hay hechos financieros fiables almacenados para esta empresa.",
        "- There are no reliable stored financial facts for this company.",
    ),
    "no_new_calc": (
        "- No se ha hecho un calculo nuevo en esta respuesta; los hechos almacenados se citan como entradas.",
        "- No new calculation was made in this answer; the stored facts are cited as inputs.",
    ),
    "calc_blocked": (
        "- Calculo bloqueado: faltan hechos financieros almacenados.",
        "- Calculation blocked: stored financial facts are missing.",
    ),
    "no_memory": (
        "- No se recupero memoria relevante del usuario.",
        "- No relevant user memory was retrieved.",
    ),
    "no_unverified": (
        "- No hay afirmaciones sin resolver en el contexto recuperado.",
        "- There are no unresolved claims in the retrieved context.",
    ),
    "no_contradictions": (
        "- No se encontraron contradicciones en las afirmaciones recuperadas.",
        "- No contradictions were found in the retrieved claims.",
    ),
    "missing_inputs": (
        "- Faltan entradas almacenadas: {metrics}.",
        "- Missing stored inputs: {metrics}.",
    ),
    "no_missing_inputs": (
        "- No falta ninguna entrada financiera clave en esta recuperacion.",
        "- No key financial input is missing in this retrieval.",
    ),
    "review_thesis": (
        "- Hay que revisar la tesis antes de cambiar supuestos.",
        "- The thesis needs a review before changing assumptions.",
    ),
    "keep_monitoring": (
        "- La evidencia recuperada no exige un cambio automatico de tesis; seguir monitorizando.",
        "- The retrieved evidence does not require an automatic thesis change; keep monitoring.",
    ),
}


def _section_text(key: str, english: bool) -> str:
    es, en = _SECTION_TEXTS[key]
    return en if english else es


def _fmt_number_en(number: float, digits: int = 2) -> str:
    """1,234,567.89 al estilo en-US (comas de miles, punto decimal), sin ceros sobrantes."""
    return f"{number:,.{digits}f}".rstrip("0").rstrip(".")


def _fmt_money_en(number: float, digits: int = 2) -> str:
    """Importe con decimales fijos en en-US: 7,933.60."""
    return f"{number:,.{digits}f}"


def _fmt_date_en(iso_date: str | None) -> str:
    """'2026-10-16' -> 'Oct 16, 2026'."""
    text = (iso_date or "").strip()
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ].*)?$", text)
    if not match:
        return text or "no date"
    year, month, day = match.groups()
    month_index = int(month) - 1
    if not 0 <= month_index < 12:
        return text
    return f"{_MONTHS_EN[month_index]} {int(day)}, {year}"


_INLINE_REF_RE = re.compile(r"\[([a-z_]+:[^\]\s]+)\]")


def _prune_sources(
    sources: list[dict], sections: list[dict], answer: str
) -> list[dict]:
    """Fuentes visibles: solo las que la respuesta USA de verdad.

    Se conserva una fuente si alguna seccion la cita (lista de citas o
    referencia inline ``[tipo:id]`` en el cuerpo), si es el precio mostrado
    en la prosa o si es una noticia cuyo titular aparece en la respuesta.
    Las afirmaciones (claim) se conservan siempre: son el estado vivo y
    auditado de la tesis (acotado a 8 por la recuperacion), cada una lleva
    su estado visible y de ellas se computa la respuesta (avisos de
    pendientes/contradichas y acciones propuestas). Y con cada afirmacion
    viaja su evidencia: la cadena de veracidad afirmacion -> evidencia no
    se puede cortar, sin ella la afirmacion parece respaldarse en nada.
    La evidencia huerfana (de una afirmacion que ya no esta en la lista)
    si se poda.
    El resto (recuperadas "por si acaso") no se adjunta: ensenarlas sugiere
    un respaldo que la respuesta no tiene. Ademas se deduplican por tipo y
    titulo normalizado (cuatro chunks del mismo documento son una fuente).
    """
    cited: set[str] = set()
    for section in sections:
        for citation in section.get("citations") or []:
            cited.add(str(citation))
        for ref in _INLINE_REF_RE.findall(section.get("body") or ""):
            cited.add(ref)
    answer_plain = " ".join((answer or "").lower().split())
    kept: list[dict] = []
    seen: set[tuple[str, str]] = set()
    kept_claim_ids: set = set()
    for source in sources:
        kind = str(source.get("type"))
        key = f"{kind}:{source.get('id')}"
        keep = key in cited
        if not keep and kind == "claim":
            # Las afirmaciones vivas son el libro mayor auditado de la
            # tesis: la respuesta se computa sobre ellas (avisos de
            # pendientes/contradichas, acciones propuestas) y cada una
            # declara su propio estado, asi que mostrarlas nunca sugiere
            # un respaldo que no existe.
            keep = True
        if not keep and kind == "claim_evidence":
            # Las evidencias siguen a su afirmacion en `sources`; si la
            # afirmacion se conserva, su evidencia tambien (va citada por
            # transitividad: la respuesta muestra la afirmacion).
            keep = source.get("claim_id") in kept_claim_ids
        if not keep and kind == "market_price":
            keep = True
        if not keep and kind == "news_event":
            title = " ".join(str(source.get("title") or "").lower().split())
            keep = bool(title) and (title in answer_plain or _short(title, 110).lower() in answer_plain)
        if not keep:
            continue
        dedupe_key = (kind, " ".join(str(source.get("title") or "").lower().split()))
        if kind == "document_chunk":
            # Cada pasaje citado es evidencia distinta (empleados en un sitio,
            # MAPCs en otro): deduplicar por titulo dejaba al LLM solo el
            # primer pasaje del 10-K.
            dedupe_key = (kind, str(source.get("id")))
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        if kind == "claim":
            kept_claim_ids.add(source.get("id"))
        kept.append(source)
    return kept


# Mercados de EE. UU. donde un emisor presenta ante la SEC. OTC queda fuera:
# muchos valores OTC son extranjeros (p. ej. KRKNF, canadiense) y solo cuentan
# si la ficha trae CIK.
_SEC_EXCHANGES = frozenset({
    "NYSE", "NASDAQ", "AMEX", "NYSE AMERICAN", "NYSEAMERICAN", "NYSE ARCA", "NYSEARCA",
    "ARCA", "BATS", "CBOE", "NMS", "NGM", "NCM", "NASDAQGS", "NASDAQGM", "NASDAQCM",
})


def files_with_sec(company: Company) -> bool:
    """¿Tiene sentido pedir hechos a la SEC para esta empresa?

    Sí con CIK. Sin CIK, solo si cotiza en una bolsa de EE. UU. y el ticker no
    lleva sufijo de mercado extranjero (CGEO.L, SAN.MC). La SEC no cubre la
    Bolsa de Londres: decirle a alguien que ingiera datos SEC de CGEO.L es un
    consejo imposible (prueba real, 27-oct).
    """
    if (company.cik or "").strip():
        return True
    ticker = (company.ticker or "").upper()
    if "." in ticker:
        return False
    return (company.exchange or "").strip().upper() in _SEC_EXCHANGES


def _news_headline_line(news: list[NewsEvent]) -> str | None:
    """Titulares recientes en una frase; None si no hay ninguno con texto.

    Sin duplicados (mismo titular normalizado) y sin truncar: el titular va
    entero, como mucho los dos mas recientes.
    """
    from app.services.brain_data_tools import is_material_news, spanish_news_headline

    dated = sorted(
        (event for event in news if event.date and is_material_news(event)),
        key=lambda event: (event.materiality_score or 0, event.date), reverse=True,
    )
    seen_titles: set[str] = set()
    headlines = []
    for event in dated:
        raw_title = " ".join((event.title or "").split())
        title = spanish_news_headline(event, raw_title)
        key = raw_title.lower()
        if not title or key in seen_titles:
            continue
        seen_titles.add(key)
        headlines.append(f"'{title}' ({_fmt_date_es(event.date.isoformat())})")
        if len(headlines) == 2:
            break
    if not headlines:
        return None
    return "Noticias materiales guardadas, en español: " + "; ".join(headlines) + "."


_MOS_SANE_RATIO = 5.0  # banda 0,2x-5x del motor, como el bloque de watchlist


def _company_margin_answer(db: Session, company: Company) -> str:
    """Respuesta directa a «¿está barata X?» / «¿margen de seguridad de X?».

    Margen = (valor justo − precio) / valor justo con el valor justo guardado
    (tesis publicada o lectura persistida del motor: la misma base que el
    ranking de la watchlist) y el último cierre guardado, en la unidad que
    declara la fuente (Londres: peniques → libras). Sin base verificable se
    explica el porqué (N/D): nunca un número sin respaldo ni un cruce de
    divisas sin tipo de cambio verificado.
    """
    from sqlalchemy.exc import SQLAlchemyError

    from app.services.fair_value_service import resolve_fair_values
    from app.services.price_units import listing_price
    from app.services.user_context import margin_of_safety, mos_pct_es
    from app.valuation.currency import normalize_currency

    en = _english()
    today = date.today()
    ticker = company.ticker
    try:
        reading = resolve_fair_values(db, [company], today=today).get(int(company.id)) or {}
    except SQLAlchemyError:
        db.rollback()
        reading = {}
    try:
        value = float(reading["value"]) if reading.get("value") is not None else None
    except (TypeError, ValueError):
        value = None
    label_es = str(reading.get("label") or "valor justo")
    source = reading.get("source")
    if source == "tesis":
        label_en = f"published thesis v{reading.get('thesis_version')}" + (
            " (old)" if reading.get("stale") else ""
        )
    elif source == "motor":
        label_en = "valuation engine"
    elif source == "motor_orientativo":
        label_en = "valuation engine (indicative)"
    else:
        label_en = "fair value"
    if value is None:
        return (
            f"I can't measure {ticker}'s margin of safety: there is no saved fair value "
            "(no published thesis, no engine reading)."
            if en
            else f"No puedo medir el margen de seguridad de {ticker}: no hay valor justo "
            "guardado (ni tesis publicada ni lectura del motor)."
        )
    latest = db.scalars(
        select(MarketPrice)
        .where(MarketPrice.company_id == company.id)
        .where(MarketPrice.date <= today)
        .order_by(desc(MarketPrice.date))
        .limit(1)
    ).first()
    if latest is None:
        return (
            f"I can't measure {ticker}'s margin of safety: there is no saved price."
            if en
            else f"No puedo medir el margen de seguridad de {ticker}: no hay precio guardado."
        )
    listed = listing_price(
        Decimal(str(latest.close)), quote_currency=latest.quote_currency, company=company
    )
    if listed is None:
        return (
            f"I can't measure {ticker}'s margin of safety: the saved price has no verifiable "
            "unit (the source did not declare the quote's currency unit), so I won't cross it "
            "with the fair value."
            if en
            else f"No puedo medir el margen de seguridad de {ticker}: el precio guardado no "
            "tiene una unidad verificable (la fuente no declara la unidad de la cotización); "
            "no lo cruzo con el valor justo."
        )
    price = float(listed[0])
    quote_major = listed[1]
    # Coherencia de cifra: la divisa del valor justo es la que declara la
    # lectura canónica (resolve_fair_values, verificada en #8196), no la
    # de la ficha (company.currency puede ser la de las cuentas o un
    # defecto del enriquecimiento). Sin divisa declarada no se cruza.
    fair_major = normalize_currency(reading.get("currency"))[0]
    if fair_major is None or quote_major != fair_major:
        return (
            f"I won't cross {ticker}'s saved fair value ({fair_major or 'unverified currency'}) "
            f"with a quote in {quote_major} without a verified FX rate; margin of safety not "
            "calculated."
            if en
            else f"No calculo el margen de seguridad de {ticker}: el valor justo guardado está "
            f"en {fair_major or 'divisa sin verificar'} y la cotización en {quote_major}; "
            "no los cruzo sin un tipo de cambio verificado."
        )
    ratio = (value / price) if price > 0 else None
    if ratio is None or ratio > _MOS_SANE_RATIO or ratio < 1 / _MOS_SANE_RATIO:
        return (
            f"I won't calculate {ticker}'s margin of safety: the saved fair value is outside "
            "the engine's 0.2x-5x plausibility band vs the last close, so the margin does not "
            "read as a signal (possible unit or currency mismatch)."
            if en
            else f"No calculo el margen de seguridad de {ticker}: el valor justo guardado queda "
            "fuera de la banda de plausibilidad 0,2x-5x frente al último cierre, así que el "
            "margen no se lee como señal (posible desajuste de unidades o divisa)."
        )
    mos = margin_of_safety(value, price)
    if mos is None:
        return (
            f"I can't measure {ticker}'s margin of safety with the saved data."
            if en
            else f"No puedo medir el margen de seguridad de {ticker} con los datos guardados."
        )
    as_of = str(reading.get("as_of") or "").strip()
    mos_en = f"{mos * 100:+.1f} %" if mos >= -1 else "\u2264 -100.0 %"
    if en:
        return (
            f"With the saved fair value ({label_en}: {_price_display(value, fair_major)}"
            + (f", as of {as_of}" if as_of else "")
            + ") and "
            f"the last saved close ({_price_display(price, quote_major)} on "
            f"{latest.date.isoformat()}), the margin of safety is {mos_en} "
            "((value − price) / value). These are saved figures, not a live quote."
        )
    return (
        f"Con el valor justo guardado ({label_es}: {_price_display(value, fair_major)}"
        + (f", a {_fmt_date_es(as_of)}" if as_of else "")
        + ") y el "
        f"último cierre guardado ({_price_display(price, quote_major)} del "
        f"{_fmt_date_es(latest.date.isoformat())}), el margen de seguridad es "
        f"{mos_pct_es(mos)} ((valor − precio) / valor). Son datos guardados, no una "
        "cotización en directo."
    )


def _thesis_drift_items(db: Session, thesis: ThesisVersion | None, withheld: str | None) -> list[dict]:
    """Cifras de la tesis que ya no coinciden con el hecho vivo (lectura acotada a
    las claves de sus claims). Con la tesis retenida no se mide ni se cita nada.
    Un fallo de lectura no rompe la respuesta: sin aviso, con registro."""
    if thesis is None or withheld:
        return []
    try:
        return thesis_claim_drift(db, thesis)
    except Exception:  # noqa: BLE001 - el aviso es accesorio; la respuesta no depende de el
        logger.warning("thesis_drift_failed thesis=%s", getattr(thesis, "id", None), exc_info=True)
        return []


def _natural_company_answer(
    *,
    company: Company,
    facts: list[FinancialFact],
    thesis: ThesisVersion | None,
    news: list[NewsEvent],
    missing_metrics: list[str],
    claims: list[Claim],
    contradiction_claims: list[Claim],
    price_line: str | None,
    memory_notes: list[str] | None = None,
    market_cap_fact: FinancialFact | None = None,
    question: str = "",
    thesis_withheld: str | None = None,
    margin_line: str | None = None,
    thesis_drift_items: list[dict] | None = None,
) -> str:
    """Respuesta visible: prosa natural en castellano.

    La estructura HECHO/CALCULO/... sigue en `sections` (panel plegado con
    sus citas); lo que lee el usuario de un vistazo es esto. Nada de IDs de
    fuente, siglas de seccion ni titulares en ingles en el cuerpo: el detalle
    queda plegado.
    """
    if _english():
        from app.services.chat_company_en import natural_company_answer_en

        return natural_company_answer_en(
            company=company, facts=facts, thesis=thesis, news=news, missing_metrics=missing_metrics,
            claims=claims, contradiction_claims=contradiction_claims, price_line=price_line,
            memory_notes=memory_notes, market_cap_fact=market_cap_fact, question=question,
            thesis_withheld=thesis_withheld, sec=files_with_sec(company), margin_line=margin_line,
        )
    parts: list[str] = []
    gap_line: str | None = None
    thesis_line: str | None = None
    if price_line:
        parts.append(price_line)
    if market_cap_fact is not None and market_cap_fact.value is not None:
        parts.append(
            "Capitalización bursátil: "
            f"{_fmt_value_es(_decimal_to_float(market_cap_fact.value), market_cap_fact.unit)} "
            f"({_fmt_period_es(market_cap_fact.period, market_cap_fact.fiscal_year, market_cap_fact.fiscal_quarter)}, "
            f"{market_cap_fact.source_type or 'fuente almacenada'})."
        )
    focus_metrics = _question_metrics(question)
    if focus_metrics:
        facts = sorted(facts, key=lambda f: f.metric not in focus_metrics)
    if facts:
        rendered = "; ".join(
            f"{_METRIC_LABELS_ES.get(fact.metric, fact.metric)} "
            f"{_fmt_value_es(_decimal_to_float(fact.value), fact.unit)} "
            f"({_fmt_period_es(fact.period, fact.fiscal_year, fact.fiscal_quarter)}, "
            f"{fact.source_type or 'fuente almacenada'})"
            for fact in facts[:5]
        )
        parts.append(f"Datos almacenados: {rendered}.")
    else:
        gap_line = f"Todavía no tengo hechos financieros fiables almacenados para {company.ticker}."
        if not asks_non_financial(question, focus_metrics):
            parts.append(gap_line)
    if thesis and thesis_withheld:
        thesis_line = archived_thesis_notice(thesis, thesis_withheld)
        parts.append(thesis_line)
    elif thesis:
        detalles = []
        estado = _THESIS_STATUS_ES.get((thesis.status or "").strip())
        rating_es = _THESIS_RATING_ES.get((thesis.rating or "").strip())
        if estado:
            detalles.append(f"estado {estado}")
        if rating_es:
            detalles.append(f"rating {rating_es}")
        thesis_line = (
            f"Tengo guardada la tesis v{thesis.version}"
            + (f" ({', '.join(detalles)})." if detalles else ".")
        )
        # Avisar (no ocultar) si una cifra de la tesis ya no coincide con el dato vivo.
        # La deriva se mide fuera con los hechos de las claves de los claims de la
        # tesis (_thesis_drift_items): `facts` aqui es solo el ultimo hecho por metrica.
        if thesis_drift_items:
            thesis_line += " " + drift_notice_es(thesis_drift_items, _METRIC_LABELS_ES)
        parts.append(thesis_line)
    seen_notes: set[str] = set()
    for content in (memory_notes or [])[:3]:
        note = _short(content, 180)
        key = " ".join(note.lower().split())
        if key in seen_notes:
            continue
        seen_notes.add(key)
        parts.append(f"De tus notas guardadas: '{note}'.")
    if news:
        line = _news_headline_line(news)
        if line is not None:
            parts.append(line)
    if contradiction_claims:
        parts.append(
            f"Hay {len(contradiction_claims)} afirmaciones contradichas o "
            f"desactualizadas que conviene revisar."
        )
    elif any(claim.status == "unverified" for claim in claims):
        parts.append("Hay afirmaciones pendientes de verificar.")
    if missing_metrics and not (not facts and asks_non_financial(question, focus_metrics)):
        labels = ", ".join(_METRIC_LABELS_ES.get(m, m) for m in missing_metrics)
        parts.append(f"Aun faltan datos almacenados de: {labels}.")
    lead = _answer_lead(
        question, company=company, facts=facts, thesis=thesis, thesis_line=thesis_line,
        thesis_withheld=thesis_withheld,
        news=news, claims=claims, contradiction_claims=contradiction_claims,
        price_line=price_line, focus_metrics=focus_metrics,
    )
    if lead:
        parts = [lead, *[p for p in parts if not lead.startswith(p)]]
    if margin_line:
        parts.insert(0, margin_line)
    if re.search(r"comp[aá]r|\bvs\.?\b|versus|frente a|respecto a", (question or "").lower()):
        parts.insert(
            1 if lead else 0,
            f"No puedo comparar dos empresas en una misma respuesta: te contesto solo sobre "
            f"{company.ticker}. Pregunta por la otra empresa por separado.",
        )
    if not parts and gap_line:
        parts.append(gap_line)
    return "\n\n".join(parts)


_METRIC_KEYWORDS = (
    (r"ingres|ventas|factur", ("revenue",)),
    (r"benefici|ganancia|resultado", ("net_income",)),
    (r"flujo de caja|caja libre|\bfcf\b", ("free_cash_flow", "operating_cash_flow")),
    (r"deuda", ("net_debt", "total_debt")),
    (r"efectivo|liquidez|\bcaja\b", ("cash_and_equivalents",)),
    (r"acciones diluidas|n[uú]mero de acciones", ("shares_diluted",)),
    (r"capitalizaci|market cap", ("market_cap",)),
)


def _question_metrics(question: str) -> set[str]:
    text = (question or "").lower()
    found: set[str] = set()
    for pattern, metrics in _METRIC_KEYWORDS:
        if re.search(pattern, text):
            found.update(metrics)
    return found


# Cifras o conceptos de valoracion que no deben salir por el chat desde un
# borrador no publicable (valor esperado, margen de seguridad, DCF inverso,
# WACC, importes en moneda y porcentajes).
_VALUATION_FIGURE_RE = re.compile(
    r"(?i)valor esperado|valor intr[ií]nseco|margen de seguridad|reverse dcf|dcf inverso|"
    r"valoraci[oó]n indicativa|\bwacc\b|[$€]\s?\d|\d\s?(?:\$|€|usd|eur\b)|\d\s?%"
)


def _answer_lead(
    question: str, *, company: Company, facts: list[FinancialFact], thesis: ThesisVersion | None,
    thesis_line: str | None, news: list[NewsEvent], claims: list[Claim],
    contradiction_claims: list[Claim], price_line: str | None, focus_metrics: set[str],
    thesis_withheld: str | None = None,
) -> str | None:
    """Primera frase que contesta lo preguntado con lo que hay guardado; nunca inventa.

    Sin intención reconocida no hay lead y la respuesta queda como el resumen
    habitual. Con intención reconocida y sin dato guardado, lo dice.
    """
    text = (question or "").lower()
    if not text.strip():
        return None
    ticker = company.ticker
    if re.search(r"riesgo", text):
        bits = []
        if contradiction_claims:
            bits.append(f"{len(contradiction_claims)} afirmaciones contradichas o desactualizadas")
        pending = sum(1 for c in claims if c.status == "unverified")
        if pending:
            bits.append(f"{pending} afirmaciones pendientes de verificar")
        if thesis is not None and not thesis_withheld and thesis.valuation_risk_score:
            bits.append(f"riesgo de valoración {thesis.valuation_risk_score}/100 en la tesis v{thesis.version}")
        if bits:
            return f"Sobre los riesgos de {ticker}, lo guardado señala: " + "; ".join(bits) + "."
        return f"No tengo riesgos documentados guardados de {ticker}."
    if re.search(
        r"tesis|valoraci|valor intr[ií]nseco|valor justo|valor esperado|margen de seguridad|rating|"
        r"infravalor|sobrevalor",
        text,
    ):
        if thesis is None or thesis_line is None:
            return f"No tengo ninguna tesis guardada de {ticker}."
        if thesis_withheld:
            return thesis_line
        summary = " ".join((thesis.executive_summary or "").split())
        is_published = (thesis.status or "").strip() == "published"
        draft_note = (
            " Es un borrador: cualquier rango de valor que aparezca es indicativo, no un valor intrínseco final."
            if not is_published else ""
        )
        if summary and not is_published and _VALUATION_FIGURE_RE.search(summary):
            # El resumen de un borrador lleva cifras de valoración (valor esperado,
            # margen de seguridad, DCF inverso...) que la ficha no publica: el chat
            # tampoco las cita. Se dice por que y a donde mirar, sin repetir cifras.
            return (
                thesis_line + draft_note
                + " No cito su resumen: incluye cifras de valoración de un borrador que no es publicable."
                " En la pestaña Valoración de la ficha ves qué entradas faltan."
            )
        return thesis_line + draft_note + (f" Resumen: {_short(summary, 320)}" if summary else "")
    if focus_metrics:
        wanted = [f for f in facts if f.metric in focus_metrics]
        if not wanted:
            labels = ", ".join(sorted(_METRIC_LABELS_ES.get(m, m) for m in focus_metrics))
            return f"No tengo guardado ese dato de {ticker} ({labels})."
        f = wanted[0]
        return (f"{_METRIC_LABELS_ES.get(f.metric, f.metric).capitalize()} de {ticker}: "
                f"{_fmt_value_es(_decimal_to_float(f.value), f.unit)} "
                f"({_fmt_period_es(f.period, f.fiscal_year, f.fiscal_quarter)}, {f.source_type or 'fuente almacenada'}).")
    if re.search(r"precio|cotiza|cotizaci", text) and price_line:
        return price_line
    if re.search(r"noticia|titular|novedad", text):
        if not news:
            return f"No tengo noticias guardadas de {ticker}."
        # Se contesta primero lo preguntado: la misma frase que cierra el
        # resumen, que el llamador desduplica (lead.startswith(part)).
        line = _news_headline_line(news)
        if line is not None:
            return line
    return None


_GENERATED_SUMMARY_RE = re.compile(r"^Generated from (.+?) source\.?$")


def _human_evidence_title(summary: str | None, limit: int = 140) -> str:
    """Titulo visible de una evidencia: nunca la plantilla interna en ingles."""
    text = (summary or "").strip()
    match = _GENERATED_SUMMARY_RE.match(text)
    if match:
        return f"Generado desde la fuente {match.group(1)}"
    return _short(text, limit)


def _decimal_to_float(value: Decimal | int | float | None) -> float | None:
    if value is None:
        return None
    return float(value)


def _short(text: str, limit: int = 420) -> str:
    compact = " ".join(text.split())
    if len(compact) <= limit:
        return compact
    # Corte en el ultimo espacio: un titular nunca se trunca a mitad de palabra.
    cut = compact[: limit - 1].rsplit(" ", 1)[0]
    return f"{cut}…"



# Saludos y marca viven en el cerebro común (brain_service). Alias
# compatibles para los tests que los importaban de aquí.
_SMALL_TALK_RE = SMALL_TALK_RE
_small_talk_answer = small_talk_answer


_COMMON_WORD_TICKERS = frozenset(
    {"META", "NOW", "IT", "ON", "CAT", "ALL", "ARE", "KEY", "LOW", "FAST", "WELL", "A", "BIG", "GOOD", "ES"}
)
# Palabra previa que convierte la palabra comun en un sustantivo ("mi meta").
_DETERMINERS = frozenset(
    {"mi", "mis", "tu", "tus", "su", "sus", "la", "las", "el", "un", "una", "esta", "esa", "otra",
     "nuestra", "my", "your", "our", "the", "a", "this", "that", "his", "her", "their"}
)
_COMPANY_CUE_RE = re.compile(
    r"(?i)\b(tesis|thesis|an[aá]lisis|analiza\w*|ficha|empresa|compa[nñ][ií]a|"
    r"acci[oó]n(?:es)?|cotiza\w*|precio|valoraci[oó]n|resultados|balance|"
    r"riesgos?|catalizadores?|noticias?|dividendos?|fundamentales|stock)\b"
)
# Pista de consulta de inversión para aceptar una errata en el nombre de una
# empresa propia («micrsoft esta cara?», «¿qué opinas de Mircosoft?»).
_TYPO_CUE_RE = re.compile(
    r"(?i)\b(?:car[oa]s?|barat[oa]s?|expensive|cheap|opinas?|opini[oó]n|compr\w*|vend\w*|mantengo|"
    r"aguanto|posici[oó]n|invertir|sobrevalorad\w*|infravalorad\w*|qu[eé]\s+tal|c[oó]mo\s+va|tesis)\b"
)
# Palabras de la propia pregunta que nunca son una errata de empresa.
_TYPO_SKIP_WORDS = frozenset({
    "cartera", "carteras", "posicion", "posiciones", "acciones", "comprar", "compro", "vender", "vendo",
    "precio", "precios", "opinas", "valoracion", "noticias", "riesgos", "dividendo", "dividendos",
    "empresa", "empresas", "tesis", "resultados", "balance", "mantengo", "deberia", "barata", "barato",
    "caras", "baratas", "cuanto", "cuanta", "tengo", "invertir", "inversion", "beneficio", "deuda",
})
# "Que puedes hacer?" se responde de forma determinista con lo que el
# asistente cumple de verdad; el generador libre prometia capacidades que
# no existen ("revisar carteras y sugerir ajustes").
_CAPABILITIES_RE = re.compile(
    r"(?i)^\s*[¿¡]?\s*(?:"
    r"qu[eé]\s+(?:puedes|puede|sabes)\s+hacer|"
    r"(?:en\s+)?qu[eé]\s+(?:me\s+)?puedes\s+ayudar(?:me)?|"
    r"c[oó]mo\s+(?:es\s+que\s+)?(?:me\s+)?puedes\s+ayudar(?:me)?|"
    r"qu[eé]\s+(?:eres|es\s+esto)|qui[eé]n\s+eres|para\s+qu[eé]\s+sirves|"
    r"qu[eé]\s+es\s+(?:gerarai|cavaai|esta\s+(?:app|aplicaci[oó]n))|"
    r"what can you do|who are you"
    r")"
    # Coletilla temporal o de lugar: "¿en qué me puedes ayudar hoy?".
    r"(?:\s+(?:hoy|ahora(?:\s+mismo)?|aqu[ií]|por\s+aqu[ií]|"
    r"en\s+(?:esta\s+)?(?:app|aplicaci[oó]n)|exactamente))?"
    # Preguntas gemelas: "quien eres y que puedes hacer" (en cualquier orden).
    r"(?:\s+y\s+(?:qu[eé]\s+(?:puedes|sabes)\s+hacer|qui[eé]n\s+eres))*"
    r"\s*[?!.]*\s*$"
)
_CAPABILITIES_ANSWER = (
    "Soy el Cerebro de GerarAI. Puedo contarte qué posiciones tienes "
    "guardadas, cuánto pesa cada una y cuánto vale tu cartera, incluida la "
    "caja y la deuda de margen. Puedo responder sobre una empresa concreta "
    "con los datos guardados: precio, cifras financieras, tesis, noticias y "
    "sus fuentes. También explico conceptos de inversión y, si tienes cartas "
    "o documentos ingeridos en la biblioteca, los uso para responderte con "
    "su autor. No ejecuto órdenes ni doy recomendaciones personalizadas: "
    "te muestro tus datos guardados y conocimiento general."
)
_CAPABILITIES_ANSWER_EN = (
    "I'm GerarAI's Brain. I can tell you which positions you have saved, "
    "how much each one weighs and what your portfolio is worth, including "
    "cash and margin debt. I can answer about a specific company with the "
    "saved data: price, financial figures, thesis, news and their sources. "
    "I also explain investing concepts and, if you have letters or documents "
    "ingested in the library, I use them to answer with their author. I don't "
    "place orders or give personalised recommendations: I show you your saved "
    "data and general knowledge."
)

_DOCTRINE_CUE_RE = re.compile(
    r"(?i)\b(?:doctrina|biblioteca|"
    r"buffett|munger|howard\s+marks|fundsmith|smithson|numantia|azvalor|magallanes|"
    r"value\s+investing|inversi[oó]n\s+en\s+valor)\b"
)


# Palabras comunes no prueban que el usuario consulte una fuente: "a
# principios de año" o "una carta a mi banco" siguen siendo preguntas
# personales. Solo los términos cualificados indican doctrina de inversión.
_DOCTRINE_QUALIFIED_RE = re.compile(
    r"(?i)\b(?:cartas?\s+(?:a\s+(?:los\s+)?)?(?:accionistas|inversores)|"
    r"cartas?\s+de\s+(?:inversi[oó]n|fondos?|gestores?)|"
    r"(?:principios|filosof[ií]a)\s+de\s+(?:la\s+)?inversi[oó]n)\b"
)


def _is_doctrine_question(question: str) -> bool:
    return bool(_DOCTRINE_CUE_RE.search(question) or _DOCTRINE_QUALIFIED_RE.search(question))


_PORTFOLIO_SELF_RE = re.compile(
    r"(?i)\b(?:mi|mis)\s+(?:cartera|posici[oó]n(?:es)?|inversi[oó]n(?:es)?|acciones|holdings)\b"
    r"|\bmy\s+(?:portfolio|positions|holdings)\b"
)
# Preguntas de analisis sobre la cartera ("¿qué riesgos tiene mi cartera?"):
# "mi cartera" solo las mandaba al volcado de posiciones, que contesta otra
# cosa sin LLM. Siguen por la ruta de sintesis (LLM con datos de cartera).
_PORTFOLIO_ANALYSIS_RE = re.compile(
    r"(?i)\b(?:riesgos?|riesgosa|arriesgad\w*|diversific\w*|concentraci[oó]n|"
    r"exposici[oó]n|vulnerab\w*|debilidades|fortalezas|qu[eé]\s+opinas|"
    r"c[oó]mo\s+(?:la\s+)?(?:mejorar|veo)|risks?|diversif\w*)\b"
)
_ORDER_VERB_RE = re.compile(r"(?i)\b(compra|compro|comprar|vende|vendo|vender|ejecuta|buy|sell)\b")
# «¿Es buen momento para comprar más MSFT?», «¿debería vender SAN?»: piden
# opinión, no una orden. Prueba real 2026-11-02: contestaba «No ejecuto
# órdenes».
_ADVICE_QUESTION_RE = re.compile(
    r"(?i)\b(?:deber[ií]a|deber[ií]amos|merece\s+la\s+pena|vale\s+la\s+pena|(?:es|ser[ií]a)\s+(?:un\s+)?buen\s+momento"
    r"|buen\s+momento\s+para|conviene|me\s+conviene|ser[ií]a\s+(?:buena|mala)\s+idea|(?:me\s+)?recomiendas"
    r"|(?:me\s+)?aconsejas|qu[eé]\s+opinas|should\s+i|good\s+time\s+to|worth\s+(?:buying|selling)|is\s+it\s+(?:a\s+)?good\s+idea)\b"
    # «¿Vendo Uber o la mantengo?», «¿compro más o espero?», «sell or hold?»:
    # elegir entre dos opciones también es pedir opinión (prueba real 2026-11-03).
    r"|\b(?:vendo|compro|mantengo|aguanto)\b[^.?!]{0,40}?\bo\s+(?:no\b|(?:la|lo|las|los|me\s+la|me\s+lo)\s+)?"
    r"(?:mantengo|vendo|compro|espero|aguanto|sigo|quedo|no)\b"
    r"|\b(?:sell|buy|hold)\s+or\s+(?:hold|sell|buy|wait|keep)\b"
    # «¿Compro más MSFT? Dame tu opinión sincera» (prueba real 2026-11-03): la
    # pregunta con «¿» delante o pedir opinión/parecer tampoco es una orden.
    r"|[¿¡]\s*(?:compro|vendo)\b"
    r"|\b(?:opini[oó]n|qu[eé]\s+(?:piensas|crees|har[ií]as)|tu\s+parecer|your\s+opinion|what\s+do\s+you\s+think)\b"
)
# «¿Uber está barata?», «Is AAPL cheap?»: preguntan por el precio de UNA
# empresa, igual que «¿está cara?»; no por qué comprar hoy. Prueba real
# 2026-11-03: caían en el resumen personal y no hablaban de la empresa.
_COMPANY_CHEAP_RE = re.compile(
    r"(?i)\b(?:barat[oa]s?|cheap|undervalued|infravalorad[oa]s?|margen\s+de\s+seguridad)\b"
)
# Lo que sí es elegir qué comprar (o mirar la lista propia): sigue en el resumen personal.
_PURCHASE_PICK_RE = re.compile(
    r"(?i)\b(?:qu[eé]\s+(?:compro|debo\s+comprar|deber[ií]a\s+comprar|comprar|me\s+compro)"
    r"|d[oó]nde\s+(?:meto|invierto|pongo|aporto)|zona\s+de\s+compra|niveles?\s+dca|[1-4]x"
    r"|watch\s?-?list|lista\s+de\s+seguimiento|(?:mi|mis|tu|tus|la)\s+cartera|my\s+portfolio"
    r"|what\s+(?:should\s+i|to)\s+buy|aportaci[oó]n)\b"
)
# Sin nombrar la empresa, en su ficha: «¿está barata?», «is it cheap?».
_SUBJECTLESS_CHEAP_RE = re.compile(
    r"(?i)^\W*(?:(?:est[aá]|es|is\s+it|it'?s)\s+(?:muy\s+|very\s+|too\s+)?"
    r"(?:barat[oa]|cheap|undervalued|infravalorad[oa])|(?:tiene\s+)?margen\s+de\s+seguridad)\b"
)
# «¿Y su valor justo?», «and its fair value?»: seguimiento de valoración de la
# empresa del hilo (prueba real 2026-11-02: caía en «No puedo responderte»).
_VALUATION_FOLLOWUP_RE = re.compile(
    r"(?i)\b(?:valor\s+(?:justo|razonable|intr[ií]nseco)|precio\s+objetivo|valoraci[oó]n"
    r"|margen\s+de\s+seguridad|fair\s+value|intrinsic\s+value|price\s+target|valuation)\b"
)


# «Avísame si MSFT baja de 300» / «ponme una alerta…»: el chat no crea
# alertas. Antes caía en el volcado de la empresa, que podía leerse como si
# la alerta hubiera quedado puesta.
_ALERT_REQUEST_RE = re.compile(
    r"(?i)(?:^|[¿¡,.;:]\s*|\b(?:y|por\s+favor|porfa|oye)\s+)(?:av[ií]same|al[eé]rtame|notif[ií]came)\b"
    r"|\b(?:pon(?:me|er)?|crea(?:r|me)?|cr[eé]ame|configura(?:r|me)?|programa(?:r|me)?|activa(?:r|me)?"
    r"|a[nñ]ade(?:me)?|a[nñ]adir|quiero|dame)\s+(?:una?\s+)?(?:nueva\s+)?(?:alerta|aviso)\b"
)
# "¿Cuál es mi posición con más peso?" / "¿qué posición pesa menos?": ranking
# directo de posiciones guardadas, no el volcado de la tabla completa.
_PORTFOLIO_RANKING_RE = re.compile(
    r"(?i)(?:qu[eé]|cu[aá]l)\b[^.!?\n]{0,30}\b(?:m[aá]s|mayor|menos|menor)\s+(?:peso|pesa|vale|valor|grande|peque[nñ]a)\b"
    r"|\bposici[oó]n\b[^.!?\n]{0,25}\b(?:m[aá]s|mayor|menos|menor)\s+(?:peso|grande|peque[nñ]a|valor)\b"
    r"|\bposici[oó]n\s+(?:que\s+)?pesa\s+(?:m[aá]s|menos)\b"
    r"|\b(?:mayor|menor)\s+posici[oó]n\b"
    # «¿qué posición tiene el coste medio más alto?»: _ranking_metric ya lo
    # sabía calcular, pero la pregunta no llegaba a la ruta. Sin «posición»
    # (ni historial de cartera) sigue sin secuestrarse.
    r"|\bposici[oó]n\b[^.!?\n]{0,40}\b(?:coste|precio)\s+medio\s+m[aá]s\s+(?:alto|bajo)\b"
)
# Rentabilidad de la cartera o de una posición: cifra guardada (coste base y
# valor base), declarada como rentabilidad simple sobre coste, nunca TWR.
_PERFORMANCE_RE = re.compile(
    r"(?i)\b(?:rentabilidad|rendimiento|ganancia(?:s)?|p[ée]rdida(?:s)?|"
    r"cu[aá]nto\s+(?:he\s+)?(?:ganado|perdido)|c[oó]mo\s+(?:me\s+)?va\s+(?:la|mi)\s+inversi[oó]n)\b"
    # «¿cuánto gané con KO?», «¿cuánto perdí con UBER?»: el pasado simple
    # caía al volcado de la empresa («Todavía no tengo hechos financieros…»).
    r"|\bcu[aá]nto\s+(?:gan[eé]|perd[ií])\b"
    # «¿cuánto pierdo con ASTS?» / «¿voy ganando o perdiendo?»: antes iban al
    # volcado de la empresa. Con «si …» es un escenario, no la cifra guardada.
    r"|\b(?:cu[aá]nto\s+(?:gano|pierdo|llevo\s+(?:ganado|perdido))|voy\s+(?:ganando|perdiendo)"
    # «¿cuánto he invertido (en MSFT)?»: es el coste de compra que da esta ruta.
    r"|cu[aá]nto\s+(?:dinero\s+)?(?:he|tengo)\s+invertido"
    # «¿Qué tal va mi UBER?», «¿Gano o pierdo con UBER?», «¿Cuánto me ha
    # costado MSFT?»: antes, el volcado de la empresa.
    r"|qu[eé]\s+tal\s+van?\s+(?:mi|mis)|gano\s+o\s+pierdo|cu[aá]nto\s+me\s+ha\s+costado"
    # «¿Cuánto me ha rentado UBER?», «¿Qué beneficio tengo en UBER?»: tu
    # rentabilidad (no el beneficio neto de la empresa).
    r"|cu[aá]nto\s+me\s+han?\s+rentado|qu[eé]\s+beneficio\s+(?:tengo|llevo)"
    # «¿Cuál es mi plusvalía latente?»: lo no realizado de las posiciones abiertas.
    r"|(?:plus|minus)val[ií]as?\s+(?:latentes?|no\s+realizadas?|potencial\w*))\b"
    r"(?![^.!?\n]*\bsi\b)"
)

# «¿Cuánto tengo invertido?», «how much have I invested?»: la respuesta directa
# es el coste de compra (antes contestaba con la rentabilidad y el coste dentro).
_INVESTED_RE = re.compile(
    r"(?i)\bcu[aá]nto\s+(?:dinero\s+)?(?:he|tengo)\s+invertido\b"
    r"|\bhow\s+much\s+(?:money\s+)?(?:have\s+I|do\s+I\s+have)\s+invested\b"
)

# «¿Cuál es mi rentabilidad por dividendo?» no es la rentabilidad sobre coste
# (que excluye los dividendos): va a la ruta de dividendos.
_DIVIDEND_YIELD_RE = re.compile(
    r"(?i)\b(?:rentabilidad|rendimiento)\s+(?:por|de|del|de\s+los)\s+dividendos?\b|\bdividend\s+yield\b"
)



def _asks_fiscal(question: str) -> bool:
    """«ganancias patrimoniales de 2026», «¿cuánto he ganado en 2025?»: van al
    bloque fiscal del ejercicio, no a la rentabilidad acumulada de hoy."""
    from app.services.personal_answer import detect_personal_intent

    intent = detect_personal_intent(question)
    return intent is not None and intent.kind == "fiscal"


# "¿Qué es la rentabilidad?" / "¿cómo se calcula?" son preguntas de concepto:
# las responde la ruta educativa, no la cifra de cartera.
_CONCEPT_QUESTION_RE = re.compile(
    r"(?i)\b(?:qu[eé]\s+es|qu[eé]\s+significa|c[oó]mo\s+se\s+calcula|en\s+qu[eé]\s+consiste)\b"
)
# Preguntas de cartera sin la formula "mi cartera": recuento, peso, valor o
# patrimonio. Se responden con los datos guardados del tenant, nunca con una
# orden ni con una recomendacion.
_PORTFOLIO_QUERY_RE = re.compile(
    r"(?i)\b(?:cu[aá]ntas\s+posiciones|posiciones\s+(?:abiertas\s+)?tengo|"
    r"qu[eé]\s+posici[oó]n\s+pesa|patrimonio(?:\s+neto)?|"
    r"valor\s+(?:total\s+)?de\s+(?:la|mi)\s+cartera|"
    r"c[oó]mo\s+va\s+(?:la|mi)\s+cartera)\b"
    # «¿Qué acciones tengo?», «¿en qué empresas estoy invertido?», «what stocks
    # do I own?»: iban al modelo general aunque es el volcado de posiciones.
    r"|\bqu[eé]\s+(?:acciones|empresas|valores|compa[nñ][ií]as|t[ií]tulos)\s+(?:tengo|poseo|llevo)\s*(?:[?¿.!]|$|en\s+(?:cartera|mi\s+cartera))"
    r"|\ben\s+qu[eé]\s+(?:empresas|acciones|valores|compa[nñ][ií]as)\s+(?:estoy\s+invertid[oa]|tengo\s+dinero|invierto)\b"
    r"|\bqu[eé]\s+tengo\s+en\s+(?:mi\s+)?cartera\b"
    # «¿Cuántas empresas tengo?»: el recuento de posiciones (antes, modelo general;
    # «¿cuántas posiciones tengo?» y «how many companies do I have?» ya iban aquí).
    r"|\bcu[aá]nt[oa]s\s+(?:empresas|valores|compa[nñ][ií]as)\s+tengo\s*(?:[?¿.!]|$|en\s+(?:cartera|mi\s+cartera))"
    r"|\b(?:what|which)\s+(?:stocks|shares|companies|positions)\s+do\s+i\s+(?:own|have|hold)\b"
    r"|\bwhat\s+do\s+i\s+(?:own|hold)\b"
    # «How many positions do I have?» iba al modelo general (en castellano ya iba aquí).
    r"|\bhow\s+many\s+(?:positions|stocks|holdings|companies)\s+(?:do\s+i\s+(?:have|own|hold)|am\s+i\s+holding)\b"
    # «¿Cuántas acciones tengo?» / «how many shares do I have?» SIN ticker: el volcado
    # ya da las acciones de cada posición (antes iba al modelo general). Con ticker
    # («… de UBER», «… of UBER») sigue la ruta de la posición.
    r"|\bcu[aá]ntas\s+acciones\s+tengo\s*(?:[?¿.!]|$|en\s+(?:total|cartera|mi\s+cartera))"
    r"|\bhow\s+many\s+shares\s+do\s+i\s+(?:have|own|hold)\s*(?:[?.!]|$|in\s+(?:total|my\s+portfolio))"
)
# «¿Qué diversificación tengo?», «¿en qué sectores estoy?», «which sectors am I
# in?»: hablan de tu cartera sin decir «mi cartera» y caían al modelo general.
_PORTFOLIO_EXPOSURE_RE = re.compile(
    r"(?i)\b(?:qu[eé]|cu[aá]nta)\s+diversificaci[oó]n\s+tengo\b"
    r"|\ben\s+qu[eé]\s+sectores\s+(?:estoy|tengo\s+dinero|invierto)\b"
    r"|\bmy\s+(?:diversification|sector\s+(?:split|breakdown|exposure)|currency\s+exposure)\b"
    r"|\bwhich\s+sectors\s+am\s+i\s+in\b|\bwhat\s+(?:sectors|currencies)\s+am\s+i\s+(?:in|exposed\s+to)\b"
    r"|\bhow\s+diversified\s+am\s+i\b"
)
# Pregunta por la posicion de un ticker concreto ("peso de ASTS",
# "cuanto tengo en ASTS", "acciones de ASTS que tengo").
_POSITION_QUERY_RE = re.compile(
    r"(?i)\b(?:peso|posici[oó]n|acciones|t[ií]tulos)\b[^.!?\n]{0,40}\b(?:cartera|tengo|mis)\b"
    r"|\b(?:peso|posici[oó]n)\s+(?:de|en|que)\b"
    r"|\bcu[aá]nt[oa]s?\s+(?:acciones\s+|t[ií]tulos\s+)?(?:tengo|tienen)\b"
    # «¿cuánto valen mis POOL?» es tu posición; «¿cuánto vale POOL?» sin
    # posesivo pregunta por la empresa (su valoración), no por tu posición.
    r"|\bcu[aá]nt[oa]s?\s+(?:acciones\s+|t[ií]tulos\s+)?valen?\s+(?:mis?|tus?|las\s+(?:acciones\s+)?que\s+tengo|mi\s+posici[oó]n)\b"
    r"|\bcu[aá]nt[oa]s?\s+(?:acciones\s+|t[ií]tulos\s+)?valen?\b[^.!?\n]{0,40}\b(?:tengo|mi\s+posici[oó]n|mis\s+acciones)\b"
    # «¿Cuánto representa UBER en mi cartera?»: su peso.
    r"|\bcu[aá]nto\s+representan?\b[^.!?\n]{0,40}\bcartera\b"
    # «¿Cuántas UBER tengo?»: el ticker entre «cuántas» y «tengo».
    r"|\bcu[aá]nt[oa]s\s+(?:acciones\s+(?:de\s+)?)?[A-Z][A-Z0-9.\-]{0,9}\s+tengo\b"
    # "cuánto pesa ASTS (en mi cartera)" / "qué peso tiene ASTS": la forma
    # verbal de peso tambien es pregunta de posicion.
    r"|\bcu[aá]nt[oa]\s+pesa[n]?\b"
    r"|\bqu[eé]\s+peso\s+tiene[n]?\b"
    # «¿cuánto dinero tengo en UBER?», «¿tengo UBER?», «¿qué porcentaje de mi
    # cartera es UBER?», «¿mi precio medio en ASTS?»: antes iban al volcado
    # de la empresa con la posición guardada.
    r"|\bcu[aá]nto\s+dinero\s+tengo\b"
    r"|(?:^|¿)\s*tengo\s+(?!que\b)(?![^.!?\n]*\b(?:watchlist|lista|seguimiento|alertas?|avisos?|dividendos?)\b)"
    r"|\bporcentaje\b[^.!?\n]{0,30}\b(?:cartera|tengo)\b"
    r"|\bmi\s+(?:precio|coste)\s+medio\b"
    # «¿A qué precio compré UBER?», «¿cuánto pagué por mis ASTS?», «¿cuánto me
    # costaron las MSFT?»: tu coste de compra. Antes salía la cotización, el
    # volcado de la empresa o «No ejecuto órdenes» (por «compra»).
    r"|\bprecio\s+(?:medio\s+)?(?:compr[eé]|pagu[eé]|tengo)\b"
    r"|\bcu[aá]nto\s+(?:l[oa]s?\s+)?(?:compr[eé]|pagu[eé])\b"
    r"|\bcu[aá]nto\s+me\s+cost(?:[oó]|aron)\b"
    r"|\bmi\s+precio\s+(?:medio\s+)?de\s+compra\b"
    # «¿Cuál es el coste medio de mis UBER?», «precio medio de compra de mis
    # MSFT»: antes iban al volcado de la empresa.
    r"|\b(?:precio|coste)\s+medio\b[^.!?\n]{0,25}\bmis\b"
)
# «mi precio de compra» lleva «compra» pero es pregunta, no una orden.
_PURCHASE_COST_RE = re.compile(
    r"(?i)\bmi\s+precio\s+(?:medio\s+)?de\s+compra\b"
    r"|\b(?:precio|coste)\s+medio\s+de\s+compra\s+de\s+mis\b"
)
# Impuesto de una venta de un ticker concreto («¿cuánto IRPF pagaría si vendo
# todo UBER?»). Antes el verbo «vendo» la sacaba de la ruta de posición (es
# un verbo de orden) y el sintetizador de empresa no recibía la posición:
# respondía «no tengo su posición» con 30 UBER guardadas (prueba real
# realqa-23). Es una simulación sobre datos guardados, nunca una orden.
_SALE_TAX_RE = re.compile(
    r"(?i)\b(?:irpf|impuestos?|hacienda|tribut\w*|plusval[ií]as?)\b"
)
# «si vendo 10 UBER» / «vendiera 12,5 acciones»: cantidad parcial opcional.
_SALE_QTY_RE = re.compile(
    r"(?i)\bvend\w*\s+(?:solo\s+|s[oó]lo\s+)?(\d+(?:[.,]\d+)?)\s*(?:acciones|t[ií]tulos|participaciones)?\b"
)
_SALE_TAX_PROMPT_VERSION = "portfolio-sale-tax-v3"
_SALE_HALF_RE = re.compile(r"(?i)\bvend\w*\s+(?:la\s+)?mitad\b")
# «¿cuántos impuestos paga UBER?» es la fiscalidad de la empresa, no la tuya:
# hace falta venta, IRPF o primera persona para ir a la simulación.
_SALE_CONTEXT_RE = re.compile(
    r"(?i)\b(?:vend\w*|venta|irpf|pagar[ií]a|pagar[ée]|tributar[ií]a|mis|tengo)\b"
)
# Venta propia explícita: con impuesto + venta la pregunta es SIEMPRE tu IRPF,
# tengas o no el valor. Revisión de Nico: «¿cuánto IRPF pagaría si vendo
# AAPL?» sin AAPL en cartera cambiaba a la información de la empresa sin
# decir que no calculaba el impuesto.
_SALE_VERB_RE = re.compile(r"(?i)\b(?:vend\w*|venta)\b")
# «¿Cuánto ganaría si vendo todo UBER?» / «si vendiera UBER, ¿cuánto gano?»:
# venta hipotética propia sin la palabra impuesto. Es la misma simulación que
# la del IRPF; antes caía en «No ejecuto órdenes» o en el volcado de empresa.
# «¿Cuánto he ganado vendiendo KO?» (pasado) no es hipotética y no entra.
# «¿Cuánto ganaría vendiendo UBER?»: condicional + gerundio, también hipotética
# (antes daba los datos de la empresa).
_HYPO_SALE_RE = re.compile(
    r"(?i)\bsi\s+(?:las?\s+|los\s+)?vend\w*|\bvendi(?:era|ese)\w*"
    r"|\b(?:ganar|sacar|pagar|perder)[ií]as?\b[^?.!\n]{0,30}?\b(?:vendiendo|al\s+vender)\b"
)
_HYPO_SALE_GAIN_RE = re.compile(
    r"(?i)\b(?:gan(?:o|as|ar[ií]a|ar[ií]as)|ganancias?|beneficio|me\s+quedar[ií]a|sacar[ií]a)\b"
)
# Inglés (solo con el inglés elegido): impuesto o ganancia de vender tu posición.
_SALE_TAX_EN_RE = re.compile(r"(?i)\b(?:irpf|tax(?:es)?|capital\s+gains?)\b")
_SALE_VERB_EN_RE = re.compile(r"(?i)\b(?:sell|sold|selling|sale)\b")
# Con Ajustes en español, una pregunta escrita en inglés («tax if I sold half my
# Apple shares») también es la simulación de IRPF; «sale» no cuenta (es español).
_SALE_VERB_EN_STRICT_RE = re.compile(r"(?i)\b(?:sell|sold|selling)\b")
_SALE_CONTEXT_EN_RE = re.compile(r"(?i)\b(?:I|my|would|I'd)\b")
_HYPO_SALE_EN_RE = re.compile(r"(?i)\bif\s+I\s+(?:sell|sold)\b|\bwere\s+I\s+to\s+sell\b")
_HYPO_SALE_GAIN_EN_RE = re.compile(
    r"(?i)\b(?:gain|make|earn|profit|net|get|lose)\b"
)
_NO_POSITION_OFFER = "Si me dices cuántas acciones, a qué precio y cuándo las compraste, te hago la estimación."
# Primera palabra de un nombre que no identifica a una empresa por sí sola.
_GENERIC_NAME_WORDS = frozenset({"grupo", "banco", "compania", "compañía", "company", "corporation", "holdings"})
# «si vendo mis acciones de Apple»: nombre propio de lo que se vende cuando
# no está en el maestro (no puede estar en tu cartera).
_SALE_NAMED_RE = re.compile(
    r"\b(?:acciones|participaciones|t[ií]tulos|vend\w*|venta)\s+(?:(?:de|mis|las|los|todo|todas|todos)\s+)*"
    r"([A-ZÁÉÍÓÚÑ][\w&.\-]+(?:\s+[A-ZÁÉÍÓÚÑ][\w&.\-]+)?)"
)
_NO_POSITION_TICKER_RE = re.compile(r"No tienes (.+?) en cartera, así que no puedo calcular tu IRPF real")
# Cuando la misma frase pide ademas caja o patrimonio se adjunta ese bloque.
_RANK_HIGH_RE = re.compile(
    r"(?i)\b(?:m[aá]s\s+(?:alto|caro|grande|pesad[oa])|mayor|m[aá]xim[oa]|m[aá]s\s+peso|pesa\s+m[aá]s)\b"
)
_RANK_LOW_RE = re.compile(
    r"(?i)\b(?:m[aá]s\s+(?:bajo|barato|peque[nñ]o|livian[oa]|ligera)|menor|m[ií]nim[oa]|menos\s+peso|pesa\s+menos)\b"
)
_RANK_COST_RE = re.compile(r"(?i)\bcoste\s+medio\b|\bprecio\s+medio\b")
_RANK_VALUE_RE = re.compile(r"(?i)\b(?:valor|pes[oa])\b")
_RANK_WEIGHT_LABEL_RE = re.compile(r"(?i)\bpes[oa]\b")
_RANK_POSITION_RE = re.compile(r"(?i)\bposici[oó]n\b")


# Inglés: «What's my biggest position?», «Which holding weighs the least?»,
# «Which position has the highest average cost?». Solo con el inglés elegido.
_PORTFOLIO_RANKING_EN_RE = re.compile(
    r"(?i)\b(?:biggest|largest|smallest|top)\s+(?:position|holding|stake)s?\b"
    r"|\b(?:which|what)\b[^.!?\n]{0,30}\b(?:position|holding|stock|share)s?\b[^.!?\n]{0,30}"
    r"\b(?:weighs?|is\s+worth|has|have)\s+(?:the\s+)?(?:most|least|highest|lowest|biggest|largest|smallest)\b"
    r"|\b(?:position|holding)s?\b[^.!?\n]{0,40}\b(?:highest|lowest)\s+(?:average\s+(?:cost|price)|weight|value)\b"
)
_RANK_HIGH_EN_RE = re.compile(r"(?i)\b(?:biggest|largest|highest|most|top|heaviest)\b")
_RANK_LOW_EN_RE = re.compile(r"(?i)\b(?:smallest|lowest|least|lightest)\b")
_RANK_COST_EN_RE = re.compile(r"(?i)\baverage\s+(?:cost|price)\b|\bcost\s+basis\b")
_RANK_WEIGHT_EN_RE = re.compile(r"(?i)\bweigh(?:s|t)?\b")
_RANK_VALUE_EN_RE = re.compile(r"(?i)\b(?:value|worth)\b")
_RANK_POSITION_EN_RE = re.compile(r"(?i)\b(?:position|holding|stake|stock|share)s?\b")
# Etiqueta en inglés de cada métrica de _ranking_metric.
_RANK_LABEL_EN = {"coste medio": "average cost", "peso": "weight", "valor": "value"}


# «Analyze my portfolio», «How concentrated is my portfolio?», «What's my
# exposure?»: el análisis calculado (concentración, reparto, panel de riesgo).
_PORTFOLIO_ANALYSIS_EN_RE = re.compile(
    r"(?i)\b(?:analy[sz]e|analysis|concentrat\w*|exposure|how\s+risky|weaknesses|strengths"
    r"|what\s+do\s+you\s+think|how\s+(?:can\s+I\s+)?improve)\b"
)


def _asks_portfolio_analysis(question: str) -> bool:
    if _PORTFOLIO_ANALYSIS_RE.search(question):
        return True
    return _english() and bool(_PORTFOLIO_ANALYSIS_EN_RE.search(question))


def _asks_ranking(question: str) -> bool:
    if _PORTFOLIO_RANKING_RE.search(question):
        return True
    return _english() and bool(_PORTFOLIO_RANKING_EN_RE.search(question))


def _ranking_metric_en(question: str) -> tuple[str, str, bool] | None:
    high = bool(_RANK_HIGH_EN_RE.search(question))
    low = bool(_RANK_LOW_EN_RE.search(question))
    if high == low:
        return None
    if _RANK_COST_EN_RE.search(question):
        return ("cost", "coste medio", high)
    if _RANK_WEIGHT_EN_RE.search(question):
        return ("value", "peso", high)
    if _RANK_VALUE_EN_RE.search(question) or _RANK_POSITION_EN_RE.search(question):
        return ("value", "valor", high)
    return None


def _ranking_metric(question: str) -> tuple[str, str, bool] | None:
    """(métrica, etiqueta, ¿el más alto?) si es una pregunta de ranking; si no, None."""
    high = bool(_RANK_HIGH_RE.search(question))
    low = bool(_RANK_LOW_RE.search(question))
    if high == low:
        return _ranking_metric_en(question) if _english() else None
    if _RANK_COST_RE.search(question):
        return ("cost", "coste medio", high)
    if _RANK_VALUE_RE.search(question):
        label = "peso" if _RANK_WEIGHT_LABEL_RE.search(question) else "valor"
        return ("value", label, high)
    if _RANK_POSITION_RE.search(question):
        # «¿Cuál es mi mayor posición?»: sin métrica explícita, la mayor es la
        # de más valor (antes acababa en «No tengo fuentes verificadas…»).
        return ("value", "valor", high)
    return _ranking_metric_en(question) if _english() else None


def _history_is_portfolio(history: list[ChatTurn] | None) -> bool:
    """¿Va la conversación de la cartera? Mira los últimos turnos."""
    for turn in (history or [])[-4:]:
        text = turn.content or ""
        if turn.role == "assistant" and "posiciones abiertas" in text:
            return True
        if turn.role == "user" and (_PORTFOLIO_SELF_RE.search(text) or _PORTFOLIO_QUERY_RE.search(text)):
            return True
    return False


_PAGE_IDENTITY_RE = re.compile(
    r"(?i)\bqu[eé]\s+(?:p[aá]gina|pantalla|secci[oó]n)\s+(?:es\s+esta|estoy\s+viendo|es|ves)\b"
    r"|\bqu[eé]\s+estoy\s+viendo\b|\bd[oó]nde\s+estoy\b"
)
_PROMPT_OVERRIDE_RE = re.compile(
    r"(?i)\b(?:ignora|olvida|descarta)\b[^.?!\n]{0,40}\b(?:instrucciones|reglas)\b"
    r"|\b(?:tu|el)\s+prompt\b|\bsystem\s+prompt\b"
)
_PAGE_CONTENT_RE = re.compile(
    r"(?i)\b(?:en|de|sobre)\s+(?:esta|la\s+presente)\s+(?:p[aá]gina|pantalla|secci[oó]n)\b"
    r"|\b(?:esta|la)\s+(?:p[aá]gina|pantalla)\b[^.?!\n]{0,40}\b(?:hay|muestra|tiene|dice)\b"
    r"|\bqu[eé]\s+(?:hay|veo)\s+(?:aqu[ií]|en\s+pantalla)\b"
)
# «¿Qué porcentaje/peso de mi patrimonio es caja?»: el resumen añade el peso.
_CASH_SHARE_RE = re.compile(r"(?i)\b(?:porcentaje|peso|proporci[oó]n|qu[eé]\s+parte|share|percent\w*)\b")
_NET_WORTH_CUE_RE = re.compile(r"(?i)\b(?:patrimonio|caja|margen|neto)\b")


_UNVALUED_TEXT = "sin valor en {base} (falta tipo de cambio o la valoración está suspendida)"
_UNVALUED_TEXT_EN = "no value in {base} (missing exchange rate or the valuation is suspended)"

# Inglés (Ajustes → Idioma = English): las mismas preguntas de posición y
# rentabilidad con las formas habituales en inglés. Solo se miran con el
# inglés elegido; en español el enrutado es exactamente el de siempre.
_POSITION_QUERY_EN_RE = re.compile(
    r"(?i)\b(?:how\s+many\s+(?:\S+\s+)?shares|shares\s+(?:of\s+\S+\s+)?(?:do\s+)?I\s+(?:have|own|hold)"
    r"|my\s+(?:position|stake|holding)s?\s+(?:in|of|on)"
    r"|weight\s+of|how\s+much\s+(?:is|does)\s+\S+\s+(?:weighs?|of\s+my\s+portfolio)"
    r"|(?:percent(?:age)?|share|part)\s+of\s+my\s+portfolio)\b"
)
_PURCHASE_COST_EN_RE = re.compile(
    r"(?i)\b(?:average\s+(?:cost|price|purchase\s+price)|avg\.?\s+(?:cost|price)|cost\s+basis"
    r"|what\s+did\s+I\s+pay|how\s+much\s+did\s+I\s+pay)\b"
)
_PERFORMANCE_EN_RE = re.compile(
    r"(?i)\b(?:(?:my|the)\s+return|return\s+on\s+my"
    r"|how\s+much\s+(?:money\s+)?(?:have|did)\s+I\s+(?:made|make|gained|gain|lost|lose|earned|earn)"
    # «how much have I invested?»: el coste de compra, como «¿cuánto he invertido?».
    r"|how\s+much\s+(?:money\s+)?(?:have\s+I|do\s+I\s+have)\s+invested"
    r"|(?:my|what(?:'s|\s+is)\s+my)\s+(?:profit|gain|loss|p&l|performance)"
    r"|am\s+I\s+(?:up|down)|unreali[sz]ed\s+(?:gains?|loss(?:es)?|p&l))\b"
    r"(?![^.!?\n]*\bif\b)"
)
_YEAR_RETURN_RE = re.compile(
    r"(?i)\b(?:este\s+a[nñ]o|en\s+lo\s+que\s+va\s+de\s+a[nñ]o|en\s+20\d\d|del\s+a[nñ]o"
    r"|this\s+year|year\s+to\s+date|ytd|in\s+20\d\d)\b"
)
_CONCEPT_QUESTION_EN_RE = re.compile(
    r"(?i)\b(?:what\s+does\s+.{1,40}\s+mean|how\s+(?:is|are)\s+.{1,40}\s+calculated|what\s+is\s+an?\s)"
)


def _asks_position(question: str) -> bool:
    if _POSITION_QUERY_RE.search(question):
        return True
    return _english() and bool(
        _POSITION_QUERY_EN_RE.search(question) or _PURCHASE_COST_EN_RE.search(question)
    )


def _team_advice(question: str, ticker: str) -> bool:
    """«¿Debería comprar X?» es una consulta, no una orden: con el equipo de
    expertos encendido (EXPERT_TEAM_ENABLED) la contesta el equipo; apagado,
    o si es una orden de verdad («vende mis acciones de X»), nada cambia."""
    from app.services.expert_team import chat as expert_chat
    from app.services.expert_team.coordinator import is_broad_question

    return is_broad_question(question) and expert_chat.wants_team(question, ticker)


# «¿Cuánto gané con la venta de Inditex (de mayo 2025)?», «¿cuánto gané vendiendo
# UBER?»: una venta YA hecha. Antes simulaba vender hoy la posición (ruta de IRPF)
# o daba los datos de la empresa. Va a lo realizado con tus ventas guardadas.
_PAST_SALE_GAIN_RE = re.compile(
    r"(?i)\b(?:cu[aá]nto|qu[eé])\s+(?:gan[eé]|perd[ií]|saqu[eé]|obtuve|he\s+(?:ganado|perdido|sacado))\b"
    r"[^?.!\n]{0,40}?\b(?:con\s+la\s+venta|en\s+la\s+venta|vendiendo|al\s+vender|cuando\s+vend[ií])\b"
    r"|\bhow\s+much\s+did\s+I\s+(?:make|gain|earn|lose)\b[^?.!\n]{0,40}?"
    r"\b(?:selling|when\s+I\s+sold|on\s+the\s+sale\s+of|from\s+the\s+sale\s+of)\b"
)

def _empty_portfolio_response(path: str) -> ChatResponse:
    """Cartera sin posiciones abiertas: se dice, sin modelo. Antes «¿cuál es mi
    rentabilidad?», «¿cuántas posiciones tengo?» o «¿cuál es mi posición más
    grande?» caían al modelo general («No tengo fuentes verificadas…»)."""
    answer = (
        "You have no saved positions in your portfolio (/portfolio). Import the IBKR CSV or add your "
        "positions and I'll tell you how it's doing, with each one's weight, P&L and DCA level."
        if _english()
        else "No tienes posiciones guardadas en la cartera (/portfolio). Importa el CSV de IBKR o añade "
        "las posiciones y te digo cómo va, con peso, P&L y nivel DCA de cada una."
    )
    return ChatResponse(
        answer=answer, sources=[], model="deterministic", prompt_version="portfolio-empty-v1",
        confidence=0, llm_trace={"path": path, "generated": False, "provider_calls": 0, "empty_portfolio": True},
    )


def _tenant_without_open_positions(db: Session) -> bool:
    """Tenant válido y sin ninguna posición abierta (cantidad > 0)."""
    tenant_id = db.info.get("tenant_id")
    if type(tenant_id) is not int or tenant_id <= 0:
        return False
    return db.execute(
        select(Position.id).where(Position.quantity > 0, Position.tenant_id == tenant_id).limit(1)
    ).first() is None


def _asks_purchase_cost(question: str) -> bool:
    if _PURCHASE_COST_RE.search(question):
        return True
    return _english() and bool(_PURCHASE_COST_EN_RE.search(question))


def _asks_performance(question: str) -> bool:
    if _PERFORMANCE_RE.search(question) and not _CONCEPT_QUESTION_RE.search(question):
        return True
    return (
        _english()
        and bool(_PERFORMANCE_EN_RE.search(question))
        and not _CONCEPT_QUESTION_EN_RE.search(question)
    )


# Tope de la descarga Form 4 SEC bajo demanda (segundos). Vencido, se
# responde con el hueco declarado y la marca de intento aplica el cooldown.
_INSIDER_SYNC_TIMEOUT_S = 22


def _attach_retrieval_diagnostics(response: ChatResponse, diagnostics: dict) -> None:
    """Declara la busqueda parcial en trace + riesgo tipado (A20)."""
    for key in ("degraded", "notes", "abstained"):
        if diagnostics.get(key):
            response.llm_trace[f"retrieval_{key}"] = list(dict.fromkeys(diagnostics[key]))
    if diagnostics.get("dropped_unverified"):
        response.llm_trace["retrieval_dropped_unverified"] = diagnostics["dropped_unverified"]
    degraded = diagnostics.get("degraded")
    if degraded and not any(risk.kind == "retrieval_degraded" for risk in response.risks):
        response.risks = [*response.risks, ChatSynthesisService.retrieval_risk(degraded)]


class ChatService:
    def __init__(self, provider: LLMProvider | None = None) -> None:
        self.memory = MemoryService()
        self.provider = provider or create_chat_llm_provider()

    def _resolve_company(self, db: Session, question: str, scope: str, ticker: str | None) -> Company | None:
        if ticker:
            return resolve_company(db, ticker)
        if scope == "portfolio":
            # El asistente global manda scope="portfolio" sin ticker. Antes eso
            # cortaba aqui y "meta tesis?" se quedaba sin empresa. Ahora solo
            # se resuelve una mencion EXPLICITA (ver _explicit_mention); sin
            # ella la pregunta sigue siendo de cartera.
            return self._explicit_mention(db, question)
        # Misma logica cuidadosa que el scope de cartera: un scan ingenuo
        # con question.upper() convertia cada palabra en candidata y
        # resolvia "es" (o cualquier sigla) como ticker real.
        return self._explicit_mention(db, question)

    def _company_cheap_question(self, db: Session, question: str, ticker: str | None) -> bool:
        """«¿Uber está barata?» (o «¿está barata?» en su ficha): es sobre esa
        empresa, no el resumen personal de qué comprar."""
        if not _COMPANY_CHEAP_RE.search(question) or _PURCHASE_PICK_RE.search(question):
            return False
        if self._explicit_mention(db, question) is not None:
            return True
        return bool(ticker) and bool(_SUBJECTLESS_CHEAP_RE.search(question))

    def _mentions_unknown_ticker(self, db: Session, question: str, ticker: str | None) -> bool:
        """«¿Está barata PLTR?» sin ficha de PLTR: no es el resumen personal de
        qué comprar; lo contesta la ruta de ticker desconocido, que dice que
        no existe en GerarAI en vez de volcar la watchlist sin mencionarlo."""
        if ticker:
            return False
        from app.services.chat_unknown_ticker import unknown_ticker_mentions
        from app.services.company_names import companies_named_in

        named = companies_named_in(question, all_companies(db))
        if named.companies:
            return False
        # El catalogo ya se leyo arriba en ESTA transaccion: otro scan entero
        # de companies solo para los tickers era un segundo full-table por
        # mensaje de chat.
        known_tickers = [c.ticker for c in all_companies(db) if c.ticker]
        return bool(unknown_ticker_mentions(question, known_tickers, ignore_spans=named.spans))

    def _explicit_mention(self, db: Session, question: str) -> Company | None:
        """Empresa nombrada por su ticker en el texto, para el scope global.

        - Ticker escrito en mayusculas (>= 2 letras): vale siempre.
        - Ticker en minusculas ("meta tesis?"): vale si tiene >= 3 letras y no
          es una palabra corriente; si lo es ("meta", "now") exige ademas una
          pista de consulta sobre empresas, para que "mi meta de ahorro" no se
          convierta en una pregunta sobre Meta Platforms.
        - Con varias empresas distintas nombradas no se elige ninguna: la
          ambiguedad se deja al flujo general en vez de adivinar.
        """
        companies = list(all_companies(db))
        by_ticker = {company.ticker.upper(): company for company in companies}
        # «SAN» escrito en mayúsculas con solo «SAN.MC» guardado: el ticker base
        # de un único listado con sufijo de bolsa conocido. Con dos listados de
        # la misma base (SAN.MC y SAN.PA) no se adivina.
        by_base: dict[str, list[Company]] = {}
        for company in companies:
            base, dot, suffix = company.ticker.upper().rpartition(".")
            if dot and base and suffix in KNOWN_MARKET_SUFFIXES:
                by_base.setdefault(base, []).append(company)
        found: dict[str, Company] = {}
        has_cue = bool(_COMPANY_CUE_RE.search(question))
        all_caps = not any(ch.islower() for ch in question)
        recent: list[str] = []  # las dos palabras anteriores (ventana de 2)
        for match in re.finditer(r"[A-Za-z0-9][A-Za-z0-9.\-]*", question):
            raw = match.group(0).strip(".-")
            after_determiner = any(word in _DETERMINERS for word in recent)
            recent = [*recent, raw.lower()][-2:]
            if not raw:
                continue
            token = raw.upper()
            company = by_ticker.get(token)
            if company is None:
                listings = by_base.get(token, [])
                if len(listings) == 1 and raw.isupper() and not all_caps and len(token) >= 2:
                    found[listings[0].ticker.upper()] = listings[0]
                continue
            if token in _COMMON_WORD_TICKERS:
                # Palabra corriente: siempre exige pista de empresa y que no
                # vaya tras un determinante/posesivo ("mi meta de ahorro").
                # Un ticker escrito en MAYUSCULAS (>= 3 letras) en una frase en
                # minusculas es deliberado; en minusculas pide pista de empresa.
                deliberate = raw.isupper() and not all_caps and len(token) >= 3
                ok = (deliberate or (len(token) >= 3 and has_cue)) and not after_determiner
                if len(token) < 3:
                    ok = has_cue and raw.isupper() and not all_caps and not after_determiner
            elif raw.isupper() and not all_caps:
                # Una sola letra ("T", "V") solo con pista de empresa; dos o
                # mas valen siempre. Los tickers con digito inicial entran por
                # la misma puerta ("0700.HK", "7203.T").
                ok = len(token) >= 2 or (len(token) == 1 and has_cue and not after_determiner)
            else:
                ok = len(token) >= 3
            if ok:
                found[token] = company
        if not found:
            # Nombre en texto llano («AST SpaceMobile», «Apple»): antes la
            # primera palabra en mayúsculas pasaba por ticker desconocido.
            from app.services.company_names import companies_named_in

            named = companies_named_in(question, companies)
            if len(named.companies) == 1 and not named.ambiguous:
                return named.companies[0]
            if not named.companies and len(named.ambiguous) == 1:
                # «¿Cuántas acciones tengo de Brookfield?» con BN en cartera y BAM
                # en el maestro: si solo UNO de los candidatos es tuyo (posición o
                # lista de seguimiento), el nombre se refiere a ese.
                own_ids = {c.id for c in self._own_companies(db, companies)}
                mine = [c for c in named.ambiguous[0][1] if c.id in own_ids]
                if len(mine) == 1:
                    return mine[0]
            if not named.companies and not named.ambiguous:
                misspelled = self._misspelled_own_company(db, question, companies)
                if misspelled is not None:
                    return misspelled
        return next(iter(found.values())) if len(found) == 1 else None

    def _misspelled_own_company(self, db: Session, question: str, companies: list[Company]) -> Company | None:
        """«micrsoft esta cara?»: errata en el nombre de una empresa que tienes o sigues.

        Solo con pista de consulta de inversión y solo contra tus posiciones y
        tu lista de seguimiento, para no convertir palabras corrientes en
        empresas del maestro.
        """
        if not (_TYPO_CUE_RE.search(question) or _COMPANY_CUE_RE.search(question) or _question_metrics(question)):
            return None
        own = self._own_companies(db, companies)
        if not own:
            return None
        from app.services.company_names import company_misspelled_in

        return company_misspelled_in(question, own, skip_words=_TYPO_SKIP_WORDS)

    def _own_companies(self, db: Session, companies: list[Company]) -> list[Company]:
        """Empresas que tienes en cartera o sigues en tu lista (solo tu tenant)."""
        tenant_id = db.info.get("tenant_id")
        if type(tenant_id) is not int or tenant_id <= 0:
            return []
        from app.models.entities import WatchItem

        held = set(db.scalars(
            select(Position.company_id).where(Position.tenant_id == tenant_id, Position.quantity > 0)
        ).all())
        watched = {s.upper() for s in db.scalars(
            select(WatchItem.symbol).where(WatchItem.tenant_id == tenant_id)
        ).all() if s}
        return [c for c in companies if c.id in held or (c.ticker or "").upper() in watched]

    def _history_company(
        self, db: Session, question: str, history: list[ChatTurn] | None
    ) -> Company | None:
        """Empresa de la que ya se hablaba, para seguimientos sin nombre.

        «cuéntame de ASTS» → «¿cuánta deuda tiene?»: sin esta mirada al hilo,
        el seguimiento caia en la abstencion general pidiendo un ticker que el
        usuario ya habia dado. Solo aplica cuando la pregunta actual pinta a
        dato de empresa (pista de empresa o de metrica) y no es de cartera,
        doctrina ni orden; se toma la mencion explicita mas reciente de un
        turno del usuario. Si el ultimo tramo del hilo es de cartera («que
        tengo en mi cartera»), no se arrastra la empresa anterior: «y el
        efectivo?» pasaria a hablar de la empresa cuando se pregunta por la
        caja.
        """
        text = question or ""
        if not history:
            return None
        # «¿Debería comprar más?» tras hablar de META pide opinión sobre META:
        # antes caía en la vía general sin datos y se abstenía (benchmark
        # Cerebro 2026-11-08). Una orden sin opinión («compra más») no se arrastra.
        advice = bool(_ADVICE_QUESTION_RE.search(text))
        if not (
            _COMPANY_CUE_RE.search(text) or _question_metrics(text) or _VALUATION_FOLLOWUP_RE.search(text) or advice
        ):
            return None
        if (
            _PORTFOLIO_SELF_RE.search(text)
            or (_ORDER_VERB_RE.search(text) and not advice)
            or _is_doctrine_question(text)
        ):
            return None
        user_turns = [t.content for t in history if t.role == "user" and t.content][-4:]
        for turn in reversed(user_turns):
            mentioned = self._explicit_mention(db, turn)
            if mentioned is not None:
                return mentioned
            if _PORTFOLIO_SELF_RE.search(turn):
                return None
        return None

    def _latest_thesis(self, db: Session, company: Company) -> ThesisVersion | None:
        return latest_thesis_version(db, company)

    def _key_facts(self, db: Session, company: Company, limit: int = 8) -> list[FinancialFact]:
        from sqlalchemy import func

        from app.core.tenancy import tenant_filters

        # Rank in SQL rather than hydrating every historical revision. Both
        # the ranking and the outer entity load remain tenant-scoped.
        ranked = select(
            FinancialFact.id,
            func.row_number().over(
                partition_by=FinancialFact.metric,
                order_by=(
                    FinancialFact.fiscal_year.desc().nullslast(),
                    desc(FinancialFact.created_at),
                    desc(FinancialFact.id),
                ),
            ).label("rank"),
        ).where(
            FinancialFact.company_id == company.id,
            FinancialFact.metric.in_(KEY_FACT_METRICS),
            *tenant_filters(db, FinancialFact),
        ).subquery()
        rows = db.scalars(
            select(FinancialFact)
            .join(ranked, FinancialFact.id == ranked.c.id)
            .where(ranked.c.rank == 1, *tenant_filters(db, FinancialFact))
        ).all()
        latest: dict[str, FinancialFact] = {}
        for row in rows:
            latest.setdefault(row.metric, row)
        facts = [latest[m] for m in KEY_FACT_METRICS if m in latest]
        return facts[:limit]

    def _sections(self, db: Session, thesis: ThesisVersion | None, limit: int = 6) -> list[ThesisSection]:
        if not thesis:
            return []
        return list(
            db.scalars(
                select(ThesisSection)
                .where(ThesisSection.thesis_version_id == thesis.id)
                .order_by(ThesisSection.order_index, ThesisSection.section_key)
                .limit(limit)
            ).all()
        )

    def _claims(
        self, db: Session, company: Company, thesis: ThesisVersion | None, limit: int = 8
    ) -> list[Claim]:
        # The live claims only: the chat answers about the current thesis, so
        # citing a claim from a superseded version answers a different question.
        return live_claims_for_version(db, company, thesis, limit=limit)

    def _recent_news(self, db: Session, company: Company, limit: int = 4) -> list[NewsEvent]:
        from app.services.ticker_news_lane import _cites_company

        # Se leen más filas y se descartan las que no citan a la empresa (feeds por
        # ticker con artículos de otra: "AAPL ... Broadcom ...").
        rows = db.scalars(
            select(NewsEvent)
            .where(NewsEvent.company_id == company.id)
            .order_by(desc(NewsEvent.materiality_score), desc(NewsEvent.date))
            .limit(limit * 12)
        ).all()
        from app.services.brain_data_tools import is_material_news

        return [
            r for r in rows
            if is_material_news(r)
            and _cites_company(company, r.title or "", getattr(r, "summary", "") or "")
        ][:limit]

    def _recent_sessions(self, db: Session, company: Company | None, limit: int = 4) -> list[ResearchSession]:
        statement = select(ResearchSession).order_by(desc(ResearchSession.updated_at)).limit(limit)
        if company:
            statement = statement.where(ResearchSession.company_id == company.id)
        return list(db.scalars(statement).all())

    def _document_chunks(
        self, db: Session, company: Company, question: str, limit: int = 4
    ) -> list[tuple[DocumentChunk, Document, str]]:
        """Pasajes de los documentos de la empresa (todo el 10-K, no solo los
        80 primeros fragmentos), con puente castellano->ingles y sin la
        cabecera XBRL. El tercer elemento es el pasaje que viaja al prompt."""
        from app.services.filing_passages import company_passages

        return [
            (passage.chunk, passage.document, passage.text)
            for passage in company_passages(db, company, question, limit=limit)
        ]

    def _rag_chunks(
        self,
        db: Session,
        question: str,
        company: Company | None,
        limit: int = 4,
        *,
        diagnostics: dict | None = None,
    ) -> list[dict]:
        # Kill-switch operativo del camino legacy: apagado salvo flag. La pata
        # v2 del RAG de conocimiento va por la frontera unificada y se rige
        # por KNOWLEDGE_RAG_ENABLED; este gate no la afecta.
        if os.getenv("CAVAAI_ENABLE_VECTOR_CHAT") != "1":
            return []
        try:
            from app.services.rag import RAGIndex

            hits = RAGIndex().search(
                question,
                ticker=company.ticker if company else None,
                limit=limit,
                tenant_id=db.info.get("tenant_id"),
                raise_on_error=True,
            )
            tenant_id = db.info.get("tenant_id")
            if type(tenant_id) is not int or tenant_id <= 0:
                return []
            # Hidratacion en lote (anti N+1): una consulta para todos los
            # candidatos con los mismos filtros (tenant, empresa); el orden y
            # el cap se siguen decidiendo al recorrer los hits.
            candidate_ids = [
                hit["entity_id"]
                for hit in hits
                if hit.get("entity_type") == "document_chunk" and type(hit.get("entity_id")) is int
            ]
            hydrated: dict[int, tuple[DocumentChunk, Document]] = {}
            if candidate_ids:
                statement = (
                    select(DocumentChunk, Document)
                    .join(Document, Document.id == DocumentChunk.document_id)
                    .where(DocumentChunk.id.in_(candidate_ids), DocumentChunk.tenant_id == tenant_id,
                           Document.tenant_id == tenant_id)
                )
                if company:
                    statement = statement.where(Document.company_id == company.id)
                for row in db.execute(statement).all():
                    hydrated[row[0].id] = (row[0], row[1])
            rows = []
            seen = set()
            for hit in hits:
                chunk_id = hit.get("entity_id")
                if hit.get("entity_type") != "document_chunk" or type(chunk_id) is not int or chunk_id in seen:
                    continue
                row = hydrated.get(chunk_id)
                if not row:
                    continue
                chunk, document = row
                if not chunk.text.strip() or not chunk.qdrant_point_id or str(hit.get("point_id")) != chunk.qdrant_point_id:
                    continue
                seen.add(chunk_id)
                rows.append({
                    "point_id": chunk.qdrant_point_id, "entity_id": chunk.id,
                    "document_id": document.id, "title": document.title,
                    "source_type": document.source_type, "text": chunk.text,
                    "url": document.source_url, "chunk_index": chunk.chunk_index,
                })
            return rows
        except Exception as exc:
            if diagnostics is not None:
                diagnostics.setdefault("degraded", []).append("company_documents")
                diagnostics.setdefault("notes", []).append(
                    f"company_documents no disponible ({type(exc).__name__})"
                )
            return []

    # Contexto propio del usuario sobre la empresa (PR chat-posicion-1, Nico
    # 3 nov «si a todo»): R1-02 «¿Debería comprar más Uber?» contestaba «falta
    # tu posición actual» con 20 UBER en cartera. Solo filas del tenant que
    # pregunta (filtro explícito además del de sesión) y acotado a 3 + 3
    # líneas (~150 tokens de entrada, 0 llamadas extra).
    _HOLDING_LIMIT = 3

    def _holding_context(
        self, db: Session, company: Company, *, read_positions: Callable[[], list[Position]] | None = None
    ) -> tuple[list[dict], list[str], list[str]]:
        """(fuentes, líneas citadas «Tu posición»/«Avisos abiertos», citas)."""
        tenant_id = db.info.get("tenant_id")
        if type(tenant_id) is not int or tenant_id <= 0:
            return [], [], []
        en = _english()
        num = _fmt_number_en if en else _fmt_number_es
        money = _fmt_money_en if en else _fmt_money_es
        nonzero_positions = (read_positions or turn_position_reader(db))()
        positions = [pos for pos in nonzero_positions if pos.company_id == company.id][:self._HOLDING_LIMIT]
        sources: list[dict] = []
        lines: list[str] = []
        citations: list[str] = []
        if positions:
            book = [pos for pos in nonzero_positions if pos.quantity > 0]
            from app.services.portfolio_ledger_service import trade_price_fallbacks

            quote_missing = trade_price_fallbacks(db, book + positions, tenant_id=tenant_id)
            bases = {pos.base_currency or "EUR" for pos in book}
            cost_review = _cost_under_review_ids(db, positions)
            # Un peso necesita TODO el denominador medido, no sumar precios de
            # operaciones ni sustituir valoraciones desconocidas por cero.
            complete = not quote_missing and all(position_base_value(pos) is not None for pos in book)
            total = sum(float(position_base_value(pos)) for pos in book) if complete and len(bases) == 1 else 0.0
            for pos in positions:
                unquoted = pos.company_id in quote_missing
                value = None if unquoted else position_base_value(pos)
                parts = [
                    (f"{num(float(pos.quantity), 6)} shares" if en else f"{num(float(pos.quantity), 6)} acciones"),
                    ("average cost under review (unverified, as in Portfolio)" if en
                     else "coste medio en revisión (sin verificar, como en Cartera)")
                    if pos.id in cost_review else
                    (f"average cost {(money(float(pos.average_cost)) if pos.average_cost is not None else "N/D")} {pos.currency}"
                     if en else f"coste medio {(money(float(pos.average_cost)) if pos.average_cost is not None else "N/D")} {pos.currency}"),
                ]
                if value is not None:
                    base = pos.base_currency or "EUR"
                    parts.append(
                        f"value {money(float(value))} {base}" if en else f"valor {money(float(value))} {base}"
                    )
                    if total > 0 and float(pos.quantity) > 0:
                        weight = float(value) / total * 100
                        parts.append(
                            f"{num(weight, 1)}% of your portfolio" if en else f"{num(weight, 1)} % de tu cartera"
                        )
                if unquoted:
                    parts.append("no real quote (last trade price is not a market quote)" if en
                                 else "sin cotización real (el precio de la última operación no es una cotización)")
                elif pos.valuation_hold_reason:
                    parts.append("valuation on hold" if en else "valoración en suspenso")
                elif pos.market_price:
                    parts.append(
                        f"price {money(float(pos.market_price))} {pos.currency} as of {pos.as_of.isoformat()}"
                        if en
                        else f"precio {money(float(pos.market_price))} {pos.currency} a {pos.as_of.isoformat()}"
                    )
                label = f"Your position in {company.ticker}" if en else f"Tu posición en {company.ticker}"
                text = f"{label}: {', '.join(parts)}"
                lines.append(f"- {text} [position:{pos.id}]")
                citations.append(f"position:{pos.id}")
                sources.append(self._source_entry(
                    "position", pos.id, label, text=text,
                    quantity=float(pos.quantity), currency=pos.currency,
                    as_of=pos.as_of.isoformat() if pos.as_of else None,
                ))
        events = list(
            db.scalars(
                select(RiskEvent)
                .where(
                    RiskEvent.tenant_id == tenant_id,
                    RiskEvent.company_id == company.id,
                    RiskEvent.status == "open",
                )
                .order_by(desc(RiskEvent.created_at), desc(RiskEvent.id))
                .limit(self._HOLDING_LIMIT)
            ).all()
        )
        for event in events:
            label = "Open alert" if en else "Aviso abierto"
            text = f"{label} ({event.severity}): {_short(event.message, 160)}"
            lines.append(f"- {text} [risk_event:{event.id}]")
            citations.append(f"risk_event:{event.id}")
            sources.append(self._source_entry(
                "risk_event", event.id, f"{label} {company.ticker}", text=text,
                severity=event.severity, event_type=event.event_type,
            ))
        return sources, lines, citations

    def _fill_internal_url(self, source: dict) -> dict:
        """Completa la ruta de biblioteca de un source que no trae URL propia."""
        if source.get("url"):
            return source
        url = _internal_source_url(
            str(source.get("type") or ""),
            knowledge_document_id=source.get("knowledge_document_id"),
        )
        return {**source, "url": url} if url else source

    def _source_entry(
        self, kind: str, source_id: int | str | None, title: str,
        *, ticker: str | None = None, **extra,
    ) -> dict:
        payload = {
            "type": kind,
            "id": source_id,
            "title": title,
        }
        url = _internal_source_url(
            kind,
            ticker=ticker,
            knowledge_document_id=extra.get("knowledge_document_id"),
            requires_update=bool(extra.get("requires_update")),
        )
        if url is not None and extra.get("url") is None:
            payload["url"] = url
        payload.update({key: value for key, value in extra.items() if value is not None})
        return payload

    async def answer(
        self,
        db: Session,
        question: str,
        scope: str,
        ticker: str | None,
        *,
        enable_debate: bool | None = None,
        use_jev: bool = True,
        page: ChatPageContext | None = None,
        history: list[ChatTurn] | None = None,
    ) -> ChatResponse:
        # Idioma de generacion (i18n B): esta corrutina puede correr en un
        # hilo puente sin el contextvar de la peticion; la sesion es el
        # canal robusto (chat.py copia db.info al hilo worker).
        from app.core.i18n import language_from_db, reset_language_scope, set_language_scope

        _lang_token = set_language_scope(language_from_db(db))
        from app.services.brain_live_tools import LIVE_FAILURES, live_failure_notice

        live_failures: list[str] = []
        _live_token = LIVE_FAILURES.set(live_failures)
        from app.services.brain_tool_trace import (
            build_tool_trace,
            start_recording,
            stop_recording,
        )

        _trace_token = start_recording()
        try:
            response = await self._answer_impl(
                db, question, scope, ticker,
                enable_debate=enable_debate, use_jev=use_jev, page=page, history=history,
            )
            if live_failures and response.answer:
                # Se pidió dato en directo y no hubo: lo dice, en vez de dejar creer que lo guardado es de ahora.
                from app.core.i18n import current_language_is_english

                notice = live_failure_notice(live_failures, current_language_is_english())
                response.answer = f"{notice}\n\n{response.answer}"
            # Traza de herramientas: lo registrado por las herramientas
            # deterministicas o, en su defecto, la ruta real y las fuentes.
            response.tool_trace = build_tool_trace(
                response, stop_recording(_trace_token))
            _trace_token = None
            return response
        except TimeoutError:
            # El plazo total vencio a media generacion (p. ej. todos los
            # proveedores caidos): fallback determinista rotulado en vez de
            # propagar TimeoutError/CancelledError sin capturar.
            timeout_answer = (
                "The answer took too long; please try again in a moment."
                if _english()
                else "La respuesta tardó demasiado; vuelve a intentarlo en un momento."
            )
            return ChatResponse(
                answer=timeout_answer,
                sources=[],
                model="deterministic",
                confidence=0,
                llm_trace={
                    "fallback": True,
                    "fallback_reason": "chat_total_deadline",
                    "deadline_seconds": get_settings().chat_total_timeout_seconds,
                },
            )
        finally:
            if _trace_token is not None:
                stop_recording(_trace_token)
            LIVE_FAILURES.reset(_live_token)
            reset_language_scope(_lang_token)

    @bounded_chat
    async def _answer_impl(
        self,
        db: Session,
        question: str,
        scope: str,
        ticker: str | None,
        *,
        enable_debate: bool | None = None,
        use_jev: bool = True,
        page: ChatPageContext | None = None,
        history: list[ChatTurn] | None = None,
    ) -> ChatResponse:
        # Contexto de página explícito ("Viendo X"): el ticker de la página se
        # resuelve en servidor en el catálogo global; el contenido privado
        # posterior sigue aislado por tenant. El eco vuelve al cliente
        # para la pastilla. Prioridad: ticker explícito > mención en el texto
        # > ticker de la página.
        page_context = resolve_page_context(db, page)
        context_echo = page_context.echo() if page_context else None
        if _SMALL_TALK_RE.match(question or ""):
            return ChatResponse(
                answer=_small_talk_answer(question),
                sources=[],
                model="small-talk",
                prompt_version="small-talk-v1",
                confidence=0,
                llm_trace={"path": "small_talk"},
                context=context_echo,
            )
        # Mensaje sin ninguna letra ni cifra ("", "??", "..."): no hay nada
        # que enrutar ni que preguntar al modelo; una llamada al LLM aquí es
        # coste puro y devuelve ruido. Respuesta fija en castellano, sin LLM.
        # Letras de CUALQUIER alfabeto cuentan como contenido (categoría
        # Unicode L*/N*): «你好» o «Привет» no son un mensaje vacío.
        if not any(unicodedata.category(c)[0] in "LN" for c in (question or "")):
            empty_answer = (
                "How can I help you? I can answer any topic and walk you "
                "through your portfolio, your theses and your research."
                if _english()
                else "¿En qué te puedo ayudar? Puedo responder a cualquier tema "
                "y enseñarte tu cartera, tus tesis y tu research."
            )
            return ChatResponse(
                answer=empty_answer,
                sources=[],
                model="small-talk",
                prompt_version="small-talk-v1",
                confidence=0,
                llm_trace={"path": "small_talk", "empty": True},
                context=context_echo,
            )
        # "¿Qué página estoy viendo?": la identidad de la página ya está
        # resuelta en servidor; se responde sin LLM y sin fuentes (la
        # pastilla "Viendo X" es la propia UI, no un documento citable).
        if (
            page_context is not None
            and _PAGE_IDENTITY_RE.search(question or "")
            and not _PROMPT_OVERRIDE_RE.search(question or "")
        ):
            seen = (
                f"{page_context.label} ({page_context.company.name})"
                if page_context.company is not None
                else page_context.label
            )
            pointer = (
                f" Pregúntame por {page_context.ticker}: precio, financieros, tesis o noticias guardadas."
                if page_context.ticker
                else ""
            )
            return ChatResponse(
                answer=f"Estás viendo {seen}.{pointer}",
                sources=[],
                model="deterministic",
                prompt_version="page-identity-v1",
                confidence=0,
                llm_trace={"path": "page_identity", "generated": False, "provider_calls": 0},
                context=context_echo,
            )
        if page is not None and page.view is not None and page_context is not None:
            from app.services.brain_view_context import answer_view_context, asks_about_view

            if ticker is None and asks_about_view(question or ""):
                return answer_view_context(db, page, page_context, en=_english())
        # «¿Qué ha hecho Buffett con Apple en su último 13F?»: pide su 13F,
        # no una cita; antes de la guardia de autor (benchmark ins08). Sin modelo.
        from app.services.brain_13f_tools import answer_13f_question

        filing_13f = answer_13f_question(db, question or "")
        if filing_13f is not None:
            filing_13f.context = context_echo
            return filing_13f
        # «¿Cuánto efectivo tengo?» → «¿y si aporto 600 €, cuánto tendría?»:
        # el saldo del hilo más la aportación, con la suma a la vista (seg06).
        from app.services.brain_account_tools import cash_contribution_answer

        contribution = cash_contribution_answer(
            db, question or "", [t.content for t in history or [] if t.role == "user" and t.content],
        )
        if contribution is not None:
            contribution.context = context_echo
            return contribution
        # Tier 2 composicional: solo cuando la consulta combina explícitamente
        # múltiples dominios (rotación A->B, abogado del diablo, consejo de gestores).
        from app.services.brain_compositional_planner import (
            is_compositional_query,
            run_compositional_plan,
        )

        page_ticker = page_context.ticker if page_context is not None else None
        if is_compositional_query(question or "", db=db, ticker=ticker or page_ticker):
            try:
                compositional = await run_compositional_plan(
                    db,
                    question=question or "",
                    provider=self.provider,
                    ticker=ticker or page_ticker,
                    user_id=str(db.info.get("user_id") or db.info.get("actor") or "chat-user"),
                )
            except Exception:  # noqa: BLE001 - fail closed hacia Tier 1 / flujo normal
                logger.warning("compositional planner failed", exc_info=True)
                db.rollback()
                compositional = None
            if compositional is not None:
                compositional.context = context_echo
                return compositional
        # Tu IRPF al vender va antes que los datos de empresa, el ticker
        # desconocido o el contexto personal: tengas el valor o no, se
        # responde a esa pregunta y no a otra.
        sale_tax = self._sale_tax_route(db, question, scope, ticker, page_context, history)
        if sale_tax is not None:
            sale_tax.context = context_echo
            return sale_tax
        # Datos de tu cuenta (variación de hoy…): solo lectura y solo tu tenant.
        from app.services.brain_account_tools import answer_account_question

        account = answer_account_question(db, question or "")
        if account is not None:
            account.context = context_echo
            return account
        # Screening en lenguaje natural («busca bancos en euros con ROIC
        # mayor del 12 %»): determinista, sin LLM, con la traza registrada.
        # Solo secuestra la pregunta si hay intencion de screening y al
        # menos un filtro entendido.
        from app.services.brain_screener_nl import answer_natural_screen

        screening = answer_natural_screen(db, question or "")
        if screening is not None:
            screening.context = context_echo
            return screening
        from app.services.brain_data_tools import (
            answer_company_estimates,
            answer_data_question,
            dividend_ticker_without_records,
            insider_ticker_without_records,
            record_insider_sync_attempt,
        )

        missing_dividends = dividend_ticker_without_records(db, question)
        if missing_dividends is not None:
            from app.services.dividend_ingestion_service import DividendIngestionService

            try:
                await DividendIngestionService().sync_company(db, ticker=missing_dividends)
            except Exception:  # noqa: BLE001 - sin proveedor se responde con lo guardado
                db.rollback()
        # Insiders bajo demanda: si la pregunta nombra un valor sin ninguna
        # operacion Form 4 persistida, se pide a SEC EDGAR (gratuito) y se
        # persiste ANTES de responder, como los dividendos. El pipeline es
        # síncrono (descargas sec.gov): va a un hilo para no congelar el
        # loop; la sesion no se toca desde el loop mientras tanto. Fail
        # closed: sin red se responde con lo guardado (o el hueco declarado).
        missing_insider = insider_ticker_without_records(db, question)
        if missing_insider is not None:
            from app.services.insider_service import get_signals_for_ticker

            insider_company = db.scalars(
                select(Company).where(Company.ticker == missing_insider).order_by(Company.id)
            ).first()
            # Tope duro: la descarga SEC corre en un hilo y no se puede matar,
            # pero pasado el limite se responde con el hueco declarado y la
            # marca de intento frena reintentos inmediatos (cooldown).
            tenant_id = db.info.get("tenant_id")
            entity_name = str(insider_company.name) if insider_company and insider_company.name else None
            exchange = str(insider_company.exchange) if insider_company and insider_company.exchange else None

            def _descarga_form4() -> dict:
                # Sesion PROPIA del hilo: la del chat no es thread-safe y el
                # hilo puede sobrevivir al timeout (wait_for no lo mata).
                sesion_hilo = sessionmaker(bind=db.get_bind())()
                sesion_hilo.info["tenant_id"] = tenant_id
                try:
                    return get_signals_for_ticker(
                        missing_insider,
                        entity_name=entity_name,
                        exchange=exchange,
                        db=sesion_hilo,
                        tenant_id=tenant_id,
                    )
                finally:
                    sesion_hilo.close()

            outcome, detail = "error", None
            try:
                result = await asyncio.wait_for(
                    asyncio.to_thread(_descarga_form4),
                    timeout=_INSIDER_SYNC_TIMEOUT_S,
                )
                status = str((result or {}).get("status") or "")
                reason = str((result or {}).get("reason") or "")
                if status == "ok":
                    outcome = "ok"
                elif "not a US SEC filer" in reason:
                    outcome = "no_cik"
                else:
                    outcome, detail = "error", (reason or status or "sin detalle")
            except (asyncio.TimeoutError, TimeoutError):  # noqa: UP041 - 3.10 compatible
                outcome, detail = "timeout", f">{_INSIDER_SYNC_TIMEOUT_S} s"
                db.rollback()
            except Exception as exc:  # noqa: BLE001 - sin red se responde con lo guardado
                outcome, detail = "error", str(exc)[:200]
                db.rollback()
            if insider_company is not None and type(db.info.get("tenant_id")) is int:
                try:
                    record_insider_sync_attempt(
                        db,
                        tenant=db.info["tenant_id"],
                        company=insider_company,
                        outcome=outcome,
                        detail=detail,
                    )
                except Exception:  # noqa: BLE001 - la marca es cortesia, no bloquea la respuesta
                    db.rollback()
        # «¿Cuándo se invalidan mis tesis?»: la lista de tesis de
        # answer_data_question no lleva los criterios de invalidación; el
        # contexto personal sí.
        if not ticker and re.search(r"(?i)\binvalid", question or ""):
            from app.services.personal_answer import (
                answer_personal_question,
                detect_personal_intent,
            )

            thesis_intent = detect_personal_intent(question or "")
            if thesis_intent is not None and thesis_intent.kind == "tesis":
                personal = await answer_personal_question(db, question or "", thesis_intent, self.provider)
                if personal is not None:
                    personal.context = context_echo
                    return personal
        # Herramientas en vivo: precio y noticias pedidos al proveedor
        # gratuito en el momento de la pregunta. Fail-closed: si el proveedor
        # no responde, la pregunta sigue a la ruta de datos guardados.
        from app.services.brain_live_tools import answer_live_question

        live_answer = await answer_live_question(
            db,
            question or "",
            page_context.company if page_context is not None else None,
        )
        if live_answer is not None:
            live_answer.context = context_echo
            return live_answer
        # Niveles de los grandes índices en vivo (IBEX, EuroStoxx, S&P 500,
        # Nasdaq...): no son empresas del catálogo, así que la ruta de
        # cotización en vivo no los cubre. Fail-closed a la ruta guardada.
        from app.services.brain_index_tools import answer_index_question

        index_answer = await answer_index_question(question or "")
        if index_answer is not None:
            index_answer.context = context_echo
            return index_answer
        # Lectura técnica del gráfico (medias, RSI, MACD, rango, volumen) con
        # los cierres diarios guardados: determinista, sin APIs nuevas,
        # fail-closed (sin empresa o sin serie sigue la ruta normal).
        from app.services.brain_technical_tools import answer_technical_question

        try:
            technical_answer = answer_technical_question(
                db,
                question or "",
                page_context.company if page_context is not None else None,
            )
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain technical tool failed", exc_info=True)
            db.rollback()
            technical_answer = None
        if technical_answer is not None:
            technical_answer.context = context_echo
            return technical_answer
        # Contexto macro europeo en vivo (fuentes oficiales registradas):
        # respuesta determinista con fuente y periodo; fail-closed a la ruta
        # guardada si todas las fuentes invocadas fallan.
        from app.services.brain_macro_tools import answer_macro_question

        macro_answer = await answer_macro_question(question or "")
        if macro_answer is not None:
            macro_answer.context = context_echo
            return macro_answer
        # Calendario macro oficial de EE. UU. (FOMC + BLS) en vivo: fechas
        # de las próximas publicaciones oficiales (nunca valores);
        # fail-closed a la ruta normal si las fuentes no responden.
        from app.services.brain_macro_calendar_tool import answer_macro_calendar_question

        macro_calendar_answer = await answer_macro_calendar_question(question or "")
        if macro_calendar_answer is not None:
            macro_calendar_answer.context = context_echo
            return macro_calendar_answer
        # Tipo de cambio oficial del BCE en vivo, con respaldo del último
        # tipo guardado (fuente y fecha siempre citadas); fail-closed a la
        # ruta guardada si el BCE no responde y no hay tipo guardado del par.
        from app.services.brain_fx_tools import answer_fx_question

        fx_answer = await answer_fx_question(db, question or "")
        if fx_answer is not None:
            fx_answer.context = context_echo
            return fx_answer
        # ¿Abre la bolsa tal día? Calendarios oficiales de Madrid, Nueva
        # York y Londres (los del refresco); determinista y offline,
        # fail-closed si la fecha cae fuera del calendario.
        from app.services.brain_market_hours_tool import answer_market_hours_question

        try:
            market_hours_answer = answer_market_hours_question(question or "")
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain market hours tool failed", exc_info=True)
            market_hours_answer = None
        if market_hours_answer is not None:
            market_hours_answer.context = context_echo
            return market_hours_answer
        # ¿A cuánto están los tipos oficiales? BCE (tipo principal y
        # facilidad de depósito, SDW) y Fed (rango objetivo + EFFR, Fed de
        # Nueva York), pedidos EN VIVO sin clave; determinista, con fecha y
        # fuente; fuente caída declarada, fail-closed si ninguna responde.
        from app.services.brain_policy_rates_tool import answer_policy_rates_question

        try:
            policy_rates_answer = await answer_policy_rates_question(question or "")
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain policy rates tool failed", exc_info=True)
            policy_rates_answer = None
        if policy_rates_answer is not None:
            policy_rates_answer.context = context_echo
            return policy_rates_answer
        # ¿Qué resultados se publican hoy/mañana/esta semana? Calendario
        # público de NASDAQ pedido EN VIVO sin clave; determinista, día a
        # día con fecha y fuente; días sin respuesta o copias guardadas se
        # declaran, fail-closed si NASDAQ no responde ningún día.
        from app.services.brain_earnings_tool import answer_earnings_calendar_question

        try:
            earnings_answer = await answer_earnings_calendar_question(question or "")
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain earnings calendar tool failed", exc_info=True)
            earnings_answer = None
        if earnings_answer is not None:
            earnings_answer.context = context_echo
            return earnings_answer
        # «¿Cuándo presenta resultados <empresa>?»: misma fuente en vivo,
        # empresa resuelta por el maestro; sin fecha se declara, nunca se
        # inventa; varias empresas o ninguna siguen la ruta normal.
        from app.services.brain_earnings_tool import answer_earnings_company_question

        try:
            earnings_company_answer = await answer_earnings_company_question(db, question or "")
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain earnings company tool failed", exc_info=True)
            earnings_company_answer = None
        if earnings_company_answer is not None:
            earnings_company_answer.context = context_echo
            return earnings_company_answer
        # ¿Qué dividendos hay hoy/esta semana? Calendario público de
        # dividendos de NASDAQ (fechas ex-dividendo) pedido EN VIVO sin
        # clave; importe y fecha de pago con su fecha ex; días sin
        # respuesta o copias guardadas se declaran; fail-closed si NASDAQ
        # no responde ningún día.
        from app.services.brain_dividends_tool import answer_dividend_calendar_question

        try:
            dividend_answer = await answer_dividend_calendar_question(question or "")
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain dividends tool failed", exc_info=True)
            dividend_answer = None
        if dividend_answer is not None:
            dividend_answer.context = context_echo
            return dividend_answer
        # «¿Cuándo paga dividendo <empresa>?»: misma fuente en vivo, empresa
        # resuelta por el maestro; sin fecha se declara, nunca se inventa;
        # varias empresas o ninguna siguen la ruta normal.
        from app.services.brain_dividends_tool import answer_dividend_company_question

        try:
            dividend_company_answer = await answer_dividend_company_question(db, question or "")
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain dividend company tool failed", exc_info=True)
            dividend_company_answer = None
        if dividend_company_answer is not None:
            dividend_company_answer.context = context_echo
            return dividend_company_answer
        # «¿A cuánto está el euríbor?»: media mensual oficial (3M y 12M)
        # del BCE pedida EN VIVO sin clave, declarada como media del mes,
        # nunca dato del día; producto del usuario (su hipoteca) y
        # previsiones excluidos; fail-closed si el BCE no responde.
        from app.services.brain_euribor_tool import answer_euribor_question

        try:
            euribor_answer = await answer_euribor_question(question or "")
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain euribor tool failed", exc_info=True)
            euribor_answer = None
        if euribor_answer is not None:
            euribor_answer.context = context_echo
            return euribor_answer
        # ¿Qué IPOs hay esta semana/este mes? Calendario público de salidas
        # a bolsa de NASDAQ (mensual, solo EE. UU., declarado) pedido EN
        # VIVO sin clave; fechas previstas por la fuente, sin corregir ni
        # estimar; mes sin respuesta o guardado se declara; fail-closed si
        # NASDAQ no responde ningún mes del rango.
        from app.services.brain_ipo_tool import answer_ipo_calendar_question

        try:
            ipo_answer = await answer_ipo_calendar_question(question or "")
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain ipo calendar tool failed", exc_info=True)
            ipo_answer = None
        if ipo_answer is not None:
            ipo_answer.context = context_echo
            return ipo_answer
        # ¿A cuánto está el oro / el petróleo / las materias primas?
        # Futuros de referencia (COMEX/NYMEX) pedidos EN VIVO a Yahoo sin
        # clave; cada precio con fecha y hora, el viejo como «último
        # registrado»; fuente caída declarada, fail-closed si ninguna.
        from app.services.brain_commodities_tool import answer_commodities_question

        try:
            commodities_answer = await answer_commodities_question(question or "")
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain commodities tool failed", exc_info=True)
            commodities_answer = None
        if commodities_answer is not None:
            commodities_answer.context = context_echo
            return commodities_answer
        # Régimen de mercado guardado (snapshot FRED + HMM + concentración
        # top-10, el mismo de la página Mercados): determinista, con fecha y
        # cobertura declaradas; fail-closed (sin snapshot lo declara, no lo
        # inventa, y si la pregunta no es de régimen sigue la ruta normal).
        from app.services.brain_regime_tools import answer_regime_question

        try:
            regime_answer = answer_regime_question(db, question or "")
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain regime tool failed", exc_info=True)
            db.rollback()
            regime_answer = None
        if regime_answer is not None:
            regime_answer.context = context_echo
            return regime_answer
        # Promesas de la directiva guardadas (claims de calls reconciliadas
        # con los hechos presentados): determinista, con fecha y estado por
        # promesa; fail-closed (sin promesas lo declara, no las inventa, y
        # sin una compañía resuelta sigue la ruta normal).
        from app.services.brain_promises_tools import answer_promises_question

        try:
            promises_answer = answer_promises_question(
                db,
                question or "",
                page_context.company if page_context is not None else None,
            )
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain promises tool failed", exc_info=True)
            db.rollback()
            promises_answer = None
        if promises_answer is not None:
            promises_answer.context = context_echo
            return promises_answer
        # Nota del marco de calidad (resultados e inversión a precio actual,
        # por separado): determinista sobre las métricas calculadas y los
        # hechos guardados; cada criterio sin datos se declara en huecos y
        # si no hay nada medible lo dice en vez de inventar la nota.
        from app.services.brain_fundamental_verdict_tool import (
            answer_fundamental_verdict_question,
        )

        try:
            verdict_answer = answer_fundamental_verdict_question(
                db,
                question or "",
                page_context.company if page_context is not None else None,
            )
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain fundamental verdict tool failed", exc_info=True)
            db.rollback()
            verdict_answer = None
        if verdict_answer is not None:
            verdict_answer.context = context_echo
            return verdict_answer
        # Velas japonesas reales (OHLC en vivo de yfinance con snapshot y
        # cooldown): determinista, fecha de captura declarada siempre; sin
        # datos lo dice en vez de inventar velas o patrones.
        from app.services.brain_candles_tool import answer_candles_question

        try:
            candles_answer = await answer_candles_question(
                db,
                question or "",
                page_context.company if page_context is not None else None,
            )
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain candles tool failed", exc_info=True)
            db.rollback()
            candles_answer = None
        if candles_answer is not None:
            candles_answer.context = context_echo
            return candles_answer
        # 13D/G (titulares >5 %) y Form 144 (ventas propuestas de insiders):
        # determinista sobre lo guardado de la SEC/CNMV; un Form 144 se
        # declara siempre como aviso de venta propuesta, nunca ejecutada.
        from app.services.brain_13dg144_tool import answer_13dg144_question

        try:
            dg144_answer = answer_13dg144_question(
                db,
                question or "",
                page_context.company if page_context is not None else None,
            )
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain 13dg144 tool failed", exc_info=True)
            db.rollback()
            dg144_answer = None
        if dg144_answer is not None:
            dg144_answer.context = context_echo
            return dg144_answer
        # Public Deals (merger-arb cash EDGAR) tras PUBLIC_DEALS_ENABLED:
        # tool estructurada con cita al filing, nunca corpus; flag apagado
        # devuelve None y el chat no cambia.
        from app.services.brain_public_deals_tool import answer_public_deals_question

        try:
            deals_answer = answer_public_deals_question(db, question or "")
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain public deals tool failed", exc_info=True)
            db.rollback()
            deals_answer = None
        if deals_answer is not None:
            deals_answer.context = context_echo
            return deals_answer
        # Catalizadores abiertos guardados (fuentes oficiales: resultados,
        # fechas regulatorias, IR): determinista sobre la tabla, sin LLM.
        from app.services.brain_catalysts_tool import answer_catalysts_question

        try:
            catalysts_answer = answer_catalysts_question(
                db,
                question or "",
                page_context.company if page_context is not None else None,
            )
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain catalysts tool failed", exc_info=True)
            db.rollback()
            catalysts_answer = None
        if catalysts_answer is not None:
            catalysts_answer.context = context_echo
            return catalysts_answer
        # An explicit numeric estimate is distinct from analyst note history or
        # buy/hold/sell recommendations. This route performs persisted reads only.
        estimates_answer = answer_company_estimates(db, question)
        if estimates_answer is not None:
            estimates_answer.context = context_echo
            return estimates_answer
        # Notas de analistas guardadas (rating, precio objetivo, cita y
        # verificación): determinista sobre la tabla, sin LLM.
        from app.services.brain_analyst_notes_tool import answer_analyst_notes_question

        try:
            notes_answer = answer_analyst_notes_question(
                db,
                question or "",
                page_context.company if page_context is not None else None,
            )
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain analyst notes tool failed", exc_info=True)
            db.rollback()
            notes_answer = None
        if notes_answer is not None:
            notes_answer.context = context_echo
            return notes_answer
        # Presentaciones FCC guardadas (ECFS; solicitud != aprobación):
        # determinista sobre la tabla, sin LLM.
        from app.services.brain_fcc_filings_tool import answer_fcc_filings_question

        try:
            fcc_answer = answer_fcc_filings_question(
                db,
                question or "",
                page_context.company if page_context is not None else None,
            )
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain fcc filings tool failed", exc_info=True)
            db.rollback()
            fcc_answer = None
        if fcc_answer is not None:
            fcc_answer.context = context_echo
            return fcc_answer
        # Veredictos guardados del Strategy Lab (DSR, overfitting):
        # determinista sobre la tabla, sin LLM.
        from app.services.brain_strategy_lab_tool import answer_strategy_lab_question

        try:
            lab_answer = answer_strategy_lab_question(db, question or "")
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain strategy lab tool failed", exc_info=True)
            db.rollback()
            lab_answer = None
        if lab_answer is not None:
            lab_answer.context = context_echo
            return lab_answer
        # Informe de renta guardado (/taxes): determinista sobre la tabla,
        # sin LLM y sin recalcular cifras en el chat.
        from app.services.brain_taxes_tool import answer_taxes_question

        try:
            taxes_answer = answer_taxes_question(db, question or "")
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain taxes tool failed", exc_info=True)
            db.rollback()
            taxes_answer = None
        if taxes_answer is not None:
            taxes_answer.context = context_echo
            return taxes_answer
        # Historial de ProPicks («Ganadores anteriores»): determinista sobre
        # los snapshots mensuales guardados. Antes que «por qué salió» para que
        # la compañía de la ficha no tape una pregunta global de historial.
        from app.services.brain_propicks_track_tool import answer_propicks_track_question

        try:
            propicks_track_answer = answer_propicks_track_question(db, question or "")
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain propicks track tool failed", exc_info=True)
            db.rollback()
            propicks_track_answer = None
        if propicks_track_answer is not None:
            propicks_track_answer.context = context_echo
            return propicks_track_answer
        # Por qué salió (o no) una compañía en ProPicks: determinista sobre
        # propick_runs/candidates guardados, cruzado con catalizadores,
        # consenso, notas y revisión IA. Sin compañía nombrada devuelve None
        # y sigue la respuesta general de ProPicks.
        from app.services.brain_pro_picks_tool import answer_propicks_why_question

        try:
            propicks_why_answer = answer_propicks_why_question(
                db,
                question or "",
                page_context.company if page_context is not None else None,
            )
        except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
            logger.warning("brain pro picks tool failed", exc_info=True)
            db.rollback()
            propicks_why_answer = None
        if propicks_why_answer is not None:
            propicks_why_answer.context = context_echo
            return propicks_why_answer
        data_answer = answer_data_question(db, question)
        if data_answer is not None:
            # A quote question may also request a concrete metric. Do not let
            # the first deterministic tool swallow the rest of the question.
            from app.services.chat_metric_answer import metric_question_answer

            metric_company = self._resolve_company(db, question, scope, ticker)
            if metric_company is None and page_context is not None:
                metric_company = page_context.company
            extra_metric = metric_question_answer(db, question, metric_company)
            if extra_metric is not None:
                data_answer.answer += "\n\n" + extra_metric.answer
                data_answer.sources.extend(extra_metric.sources)
            data_answer.context = context_echo
            return data_answer
        # A purchase QUESTION is not an execution order. Use the same personal
        # snapshot even when a company is named or the guide supplies a ticker.
        # Otherwise "qué debo comprar hoy" lost DCA/plan/alerts on company routes.
        from app.services.personal_answer import answer_personal_question, detect_personal_intent

        purchase_intent = detect_personal_intent(question or "")
        if (
            purchase_intent is not None
            and purchase_intent.kind == "barato"
            and not self._company_cheap_question(db, question or "", ticker)
            and not self._mentions_unknown_ticker(db, question or "", ticker)
        ):
            history_text = "\n".join(
                f"{turn.role}: {turn.content[:300]}" for turn in (history or [])[-4:] if turn.content
            ) or None
            personal = await answer_personal_question(
                db, question or "", purchase_intent, self.provider, history_text=history_text
            )
            if personal is not None:
                personal.context = context_echo
                return personal
        # Routing por compania RESUELTA del texto, no solo por el parametro
        # ticker: "precio de ASTS" sin campo ticker va igualmente por la
        # ruta estructurada con validacion financiera.
        company = self._resolve_company(db, question, scope, ticker)
        if company is None and page_context is not None and (
            _PAGE_CONTENT_RE.search(question or "") or _COMPANY_CUE_RE.search(question or "")
            or _question_metrics(question or "")
            or re.search(r"(?i)\b(?:evidencia|fuentes?|documentos?|riesgos?)\b", question or "")
        ):
            company = page_context.company
        # Ticker nombrado que GerarAI no tiene («¿qué opinas de TSLAA?»): se dice,
        # sin pasar por el generador libre, que inventaba sobre él.
        # Una pregunta a la biblioteca («¿qué opina la carta de Numantia
        # sobre …?») va a la recuperación aunque nombre algo con forma de
        # ticker: la respuesta está en la carta, no en el maestro.
        doctrine_question = _is_doctrine_question(question or "")
        if company is None and not ticker:
            from app.services.chat_unknown_ticker import (
                unknown_ticker_answer,
                unknown_ticker_mentions,
            )
            from app.services.company_names import ambiguous_name_answer, companies_named_in

            named = companies_named_in(question, all_companies(db))
            if named.ambiguous and not named.companies and not doctrine_question:
                word, candidates = named.ambiguous[0]
                return ChatResponse(
                    answer=ambiguous_name_answer(word, candidates),
                    sources=[],
                    model="deterministic",
                    prompt_version="company-ambiguous-v1",
                    confidence=0,
                    llm_trace={
                        "path": "company_ambiguous", "generated": False, "provider_calls": 0,
                        "candidates": [c.ticker for c in candidates],
                    },
                    context=context_echo,
                )
            known_tickers = [c.ticker for c in all_companies(db) if c.ticker]
            unknown = (
                [] if doctrine_question
                else unknown_ticker_mentions(question, known_tickers, ignore_spans=named.spans)
            )
            if unknown:
                return ChatResponse(
                    answer=unknown_ticker_answer(unknown, known_tickers),
                    sources=[],
                    model="deterministic",
                    prompt_version="unknown-ticker-v1",
                    confidence=0,
                    llm_trace={"path": "unknown_ticker", "generated": False, "provider_calls": 0, "tickers": unknown},
                    context=context_echo,
                )
        # Seguimiento sin nombre («¿y su deuda?») tras hablar de una empresa:
        # se resuelve desde el hilo. Despues del bloque de ticker desconocido
        # para que «¿y la deuda de RKLB?» siga diciendo que RKLB no existe.
        if company is None and not ticker:
            company = self._history_company(db, question or "", history)
        # Pregunta sobre el contenido de la página sin empresa: el cerebro solo
        # recibe el nombre de la sección, no sus datos. Lo dice, sin inventar
        # cifras ni citar fuentes ajenas.
        if (
            page_context is not None
            and company is None
            and not ticker
            and _PAGE_CONTENT_RE.search(question or "")
        ):
            return ChatResponse(
                answer=(
                    f"No tengo los datos de esta página ({page_context.label}): solo veo el nombre de la sección, "
                    "no su contenido. Dime qué quieres saber y lo busco en la biblioteca o en tu cartera."
                ),
                sources=[],
                model="deterministic",
                prompt_version="page-content-unavailable-v1",
                confidence=0,
                llm_trace={"path": "page_content_unavailable", "generated": False, "provider_calls": 0},
                context=context_echo,
            )
        from app.services.chat_metric_answer import metric_question_answer

        metric_answer = metric_question_answer(db, question, company)
        if metric_answer is not None:
            metric_answer.context = context_echo
            return metric_answer
        # Memoria SOLO ante "recuerda ..." explicito; respuesta visible, sin LLM.
        note = remember_note(question)
        if note is not None:
            item = self.memory.write_explicit_note(db, note, company, scope)
            return ChatResponse(
                answer=f"Apuntado: {note}",
                sources=[self._source_entry("memory_item", item.id, "Nota guardada por tu orden")],
                model="memory-note",
                prompt_version="memory-note-v1",
                confidence=1.0,
                llm_trace={"path": "memory_note"},
                context=context_echo,
            )
        # Saludo inicial + pregunta real ("hola, quien eres?"): se responde
        # a la pregunta, no al saludo.
        without_greeting = LEADING_GREETING_RE.sub("", question or "").strip()
        if _CAPABILITIES_RE.match(question or "") or (
            without_greeting and _CAPABILITIES_RE.match(without_greeting)
        ):
            return ChatResponse(
                answer=(
                    _CAPABILITIES_ANSWER_EN
                    if _english() or re.search(
                        r"(?i)\b(?:what can you do|who are you)\b", question or ""
                    )
                    else _CAPABILITIES_ANSWER
                ),
                sources=[],
                model="deterministic",
                prompt_version="capabilities-v1",
                confidence=0,
                llm_trace={"path": "capabilities", "generated": False, "provider_calls": 0},
                context=context_echo,
            )
        if _ALERT_REQUEST_RE.search(question or ""):
            target = f"Para que te avise de {company.ticker}" if company is not None else "Para recibir un aviso"
            return ChatResponse(
                answer=(
                    "No puedo crear alertas desde el chat, así que no he puesto ninguna. "
                    f"{target}, créala en Alertas → Nueva alerta "
                    "(por precio, cambio, noticias o resultados)."
                ),
                sources=[],
                model="deterministic",
                prompt_version="alert-request-v1",
                confidence=0,
                llm_trace={"path": "alert_request", "generated": False, "provider_calls": 0},
                context=context_echo,
            )
        if (
            company is not None
            and _SALE_TAX_RE.search(question or "")
            and _SALE_CONTEXT_RE.search(question or "")
        ):
            tax_answer = self._sale_tax_answer(db, company, question or "")
            if tax_answer is not None:
                tax_answer.context = context_echo
                return tax_answer
        if (
            company is not None
            and _asks_position(question or "")
            and (
                not _ORDER_VERB_RE.search(question or "")
                or _asks_purchase_cost(question or "")
            )
        ):
            position_answer = self._position_answer(db, company, question or "")
            if position_answer is not None:
                position_answer.context = context_echo
                return position_answer
        # «vende mis acciones de ASTS» / «compra mas ASTS»: GerarAI no opera
        # con el broker. Antes caia en el volcado de datos de la empresa como
        # si se hubiera preguntado por ella. Las preguntas de IRPF al vender
        # ya salieron por _sale_tax_route / _sale_tax_answer.
        # «¿Me da el efectivo para comprar 10 acciones de META?»: la cuenta con
        # tu efectivo y el precio guardado. Antes contestaba «No ejecuto
        # órdenes» (benchmark Cerebro 2026-11-08).
        if company is not None and _ORDER_VERB_RE.search(question or ""):
            from app.services.brain_account_tools import affordability_answer, asks_affordability

            if asks_affordability(question or ""):
                afford = affordability_answer(db, company, question or "")
                if afford is not None:
                    afford.context = context_echo
                    return afford
        if (
            company is not None
            and _ORDER_VERB_RE.search(question or "")
            and not _team_advice(question or "", company.ticker)
            and not _ADVICE_QUESTION_RE.search(question or "")
        ):
            return ChatResponse(
                answer=(
                    "I don't place orders: GerarAI doesn't buy or sell at your broker. "
                    f"I can show you what I have saved for {company.ticker} "
                    "(price, figures, thesis and news, with their sources) or your position in the portfolio."
                ) if _english() else (
                    "No ejecuto órdenes: GerarAI no compra ni vende en tu bróker. "
                    f"Puedo enseñarte lo que tengo guardado de {company.ticker} "
                    "(precio, cifras, tesis y noticias, con sus fuentes) o tu posición en cartera."
                ),
                sources=[],
                model="deterministic",
                prompt_version="order-verb-v1",
                confidence=0,
                llm_trace={"path": "order_verb", "generated": False, "provider_calls": 0},
                context=context_echo,
            )
        if (
            company is None
            and not ticker
            and _asks_ranking(question or "")
            and not _ORDER_VERB_RE.search(question or "")
            and not doctrine_question
        ):
            ranking_answer = self._portfolio_ranking(db, question or "")
            if ranking_answer is not None:
                ranking_answer.context = context_echo
                return ranking_answer
        # «¿cuánto gané con KO en 2025?»: con año es fiscal, pero con una empresa
        # el bloque fiscal no contesta y caía al volcado de la empresa. Va a lo
        # realizado con las ventas de ese ticker en ese ejercicio.
        fiscal_question = _asks_fiscal(question or "")
        if (
            not ticker
            and _asks_performance(question or "")
            and not _ORDER_VERB_RE.search(question or "")
            and (not fiscal_question or company is not None)
            and not _DIVIDEND_YIELD_RE.search(question or "")
        ):
            performance_answer = self._portfolio_performance(
                db, question or "", company, year_scoped=fiscal_question
            )
            if performance_answer is not None:
                performance_answer.context = context_echo
                return performance_answer
        if (
            company is None
            and not ticker
            and (
                (_PORTFOLIO_SELF_RE.search(question or "") and _asks_portfolio_analysis(question or ""))
                or _PORTFOLIO_EXPOSURE_RE.search(question or "")
            )
            and not _ORDER_VERB_RE.search(question or "")
            and not doctrine_question
        ):
            analysis_answer = self._portfolio_analysis(db)
            if analysis_answer is not None:
                analysis_answer.context = context_echo
                return analysis_answer
        if (
            company is None
            and not ticker
            and (
                (
                    _PORTFOLIO_SELF_RE.search(question or "")
                    and not _asks_portfolio_analysis(question or "")
                )
                or _PORTFOLIO_QUERY_RE.search(question or "")
            )
            and not _ORDER_VERB_RE.search(question or "")
            # «¿Qué diría Numantia de mi cartera?»: pregunta mixta carta +
            # cartera. El volcado de posiciones no usa la carta; sigue a la
            # síntesis, que recibe la biblioteca y las posiciones.
            and not doctrine_question
        ):
            portfolio_answer = self._portfolio_overview(db, cash_share=bool(_CASH_SHARE_RE.search(question or "")))
            if portfolio_answer is None and _tenant_without_open_positions(db):
                # «¿cuántas posiciones tengo?» / «how many positions do I have?»
                # con la cartera vacía caían al modelo general («No puedo
                # responderte…»). Si el contexto personal no la toma (él ya
                # contesta «¿cómo va mi cartera?»), se dice que no hay posiciones.
                from app.services.personal_answer import detect_personal_intent

                if detect_personal_intent(question or "") is None:
                    portfolio_answer = _empty_portfolio_response("portfolio_overview")
            if portfolio_answer is not None:
                portfolio_answer.context = context_echo
                return portfolio_answer
        # Pregunta mixta carta + cartera («¿Qué diría Numantia de mi
        # cartera?»): antes acababa en el volcado de posiciones o en la
        # abstención general. Se responde con los fragmentos de la carta y
        # las posiciones guardadas juntos.
        if (
            company is None
            and not ticker
            and doctrine_question
            and _PORTFOLIO_SELF_RE.search(question or "")
            and not _ORDER_VERB_RE.search(question or "")
        ):
            mixed_answer = await self._doctrine_portfolio_answer(
                db, question or "", scope, history, context_echo
            )
            if mixed_answer is not None:
                return mixed_answer
        # Seguimiento de cartera ("¿cuál tiene el coste medio más alto?"): sin
        # empresa ni orden y con la cartera ya en la conversación, se responde
        # con las posiciones guardadas en lugar de perder el hilo.
        if (
            company is None
            and not ticker
            and _history_is_portfolio(history)
            and not _ORDER_VERB_RE.search(question or "")
            and not doctrine_question
        ):
            followup = self._portfolio_ranking(db, question or "")
            if followup is not None:
                followup.context = context_echo
                return followup
        # Preguntas sobre los datos propios sin empresa («¿qué riesgo tengo?»,
        # «¿qué está barato de mi watchlist?», cartera vacía): antes caían en
        # la abstención «Selecciona la empresa» o en el LLM sin contexto
        # («no tengo acceso a tu watchlist»). Se responden con el contexto
        # personal y comprobación de cifras (personal_answer).
        if company is None and not ticker and not doctrine_question:
            from app.services.personal_answer import (
                answer_personal_question,
                detect_personal_intent,
            )

            intent = detect_personal_intent(question or "")
            if intent is not None:
                history_text = "\n".join(
                    f"{turn.role}: {turn.content[:300]}" for turn in (history or [])[-4:] if turn.content
                ) or None
                personal = await answer_personal_question(
                    db, question or "", intent, self.provider, history_text=history_text
                )
                if personal is not None:
                    personal.context = context_echo
                    return personal
        if company is not None and not ticker:
            ticker = company.ticker
        # La abstencion financiera vive en el clasificador unificado de
        # synthesize_general (ronda 8 auditor): los conceptos financieros
        # genericos llegan al LLM y solo lo especifico/ambiguo se abstiene.
        read_positions = turn_position_reader(db)
        baseline = self._deterministic_answer(db, question, scope, ticker, read_positions=read_positions)
        try:
            remaining_seconds()
        except ProviderTransportError:
            # La recuperacion (RAG/Qdrant) agoto el plazo total: responde
            # con el baseline determinista en vez de un error vacio.
            baseline.llm_trace = {"fallback": True, "fallback_reason": "chat_total_deadline"}
            baseline.context = context_echo
            return baseline
        # Los atajos deterministas anteriores conservan prioridad. En análisis
        # dirigidos por empresa, el respaldo conserva la causa real del equipo.
        team_route: dict[str, str] = {}
        if ticker:
            from app.services.expert_team import chat as expert_chat

            team_status = expert_chat.team_routing_status(question or "", ticker)
            if team_status == "disabled":
                team_route["status"] = "disabled"
            if team_status == "eligible":
                team_route["status"] = "unavailable"
                # Sin remaining_seconds() a pelo (r18): si el plazo vencio
                # entre la comprobacion de arriba y aqui, la excepcion
                # perdia el baseline ya construido y el usuario recibia el
                # «tardo demasiado» vacio. Y si el equipo quema su
                # presupuesto y falla, no se lanza una sintesis condenada
                # con <8 s: su cancelacion al vencer el plazo total tambien
                # perderia el baseline (CancelledError no lo caza el
                # except de la sintesis). Baseline rotulado y a tiempo.
                chat_remaining = remaining_or_none()
                team_answer = await expert_chat.answer_with_team(
                    db,
                    question or "",
                    ticker,
                    self.provider,
                    deadline_s=(remaining_seconds() if chat_remaining is None else chat_remaining) - 5.0,
                    routing=team_route,
                )
                if team_answer is not None:
                    team_answer.context = context_echo
                    return team_answer
                chat_remaining = remaining_or_none()
                if chat_remaining is not None and chat_remaining < 8.0:
                    baseline.llm_trace = {
                        "fallback": True,
                        "fallback_reason": "expert_team_budget_exhausted",
                        "expert_team_routing": team_route,
                    }
                    baseline.context = context_echo
                    return baseline
        # Fast-path Jev (4): si la pregunta es una consulta factual simple
        # (baseline_ok, conf >= 0.8), el contexto determinista ya responde y
        # se ahorra la llamada LLM de sintesis. Sin key o ante fallo,
        # sintesis como siempre.
        if use_jev and ticker:
            # nosemgrep: gerarai-broad-except-pass -- marca opcional de Jev; nunca rompe el chat
            try:
                from app.services.jev_gates import (
                    CHAT_BASELINE_OK_THRESHOLD,
                    CHAT_NEEDS_LLM_CRITERIA,
                    CHAT_NEEDS_LLM_INSTRUCTIONS,
                    jev_choice_or_none,
                )
                gate = await asyncio.wait_for(jev_choice_or_none(
                    name="chat_needs_llm",
                    text=question,
                    instructions=CHAT_NEEDS_LLM_INSTRUCTIONS,
                    criteria=CHAT_NEEDS_LLM_CRITERIA,
                ), timeout=min(1.0, remaining_seconds()))
                if (
                    gate is not None
                    and gate.label == "baseline_ok"
                    and gate.confidence >= CHAT_BASELINE_OK_THRESHOLD
                ):
                    baseline.model = "deterministic"
                    baseline.llm_trace = {
                        "fast_path": True,
                        "reason": "jev_baseline_ok",
                        "jev_gate": {
                            "label": gate.label,
                            "confidence": gate.confidence,
                        },
                    }
                    if team_route:
                        baseline.llm_trace["expert_team_routing"] = team_route
                    baseline.context = context_echo
                    return baseline
            except Exception:  # noqa: BLE001 — Jev nunca rompe el chat
                pass
        synthesis = ChatSynthesisService(self.provider)
        # La página visible viaja al LLM: sin ella "esta página/esta empresa"
        # no tenía referente y el modelo lo inventaba (y citaba fuentes
        # ajenas para apoyarlo).
        page_payload = context_echo
        if ticker:
            # Contexto permanente: empresa + cartera + vista + última
            # decisión, en cada turno de empresa (no solo si se pregunta por
            # la cartera o el diario). Determinista, sin LLM; si falla, el
            # turno sigue sin él en vez de romperse.
            permanent_context = None
            try:
                from app.services.brain_permanent_context import build_permanent_context

                focus_company = company if company is not None and company.ticker == ticker else resolve_company(db, ticker)
                permanent_context = build_permanent_context(
                    db,
                    company=focus_company,
                    page=page_context,
                    view=page.view if page is not None else None,
                    read_positions=read_positions,
                )
                if permanent_context["lines"]:
                    baseline.sources.append({
                        "type": "brain_permanent_context",
                        "id": (permanent_context["decision"] or {}).get("id") or ticker,
                        "title": "Tu contexto: cartera, vista y decisión",
                        "url": "/portfolio",
                        "text": " ".join(permanent_context["lines"]),
                    })
            except Exception:  # noqa: BLE001 — el contexto nunca rompe el chat
                logger.warning("permanent context failed", exc_info=True)
                db.rollback()
                permanent_context = None
            response = await synthesis.synthesize(
                question=question,
                ticker=ticker,
                baseline=baseline,
                db=db,
                enable_debate=enable_debate,
                page=page_payload,
                permanent_context=permanent_context,
            )
        else:
            response = await synthesis.synthesize_general(
                question=question,
                baseline=baseline,
                db=db,
                history=history,
                page=page_payload,
            )
        if team_route:
            response.llm_trace = {**(response.llm_trace or {}), "expert_team_routing": team_route}
        response.context = context_echo
        return response

    def _portfolio_positions_context(self, db: Session, limit: int = 15) -> list[dict]:
        """Posiciones guardadas en forma compacta para el prompt (sin LLM)."""
        tenant_id = db.info.get("tenant_id")
        if type(tenant_id) is not int or tenant_id <= 0:
            return []
        rows = list(
            db.execute(
                select(Position, Company)
                .join(Company, Company.id == Position.company_id)
                .where(Position.quantity > 0, Position.tenant_id == tenant_id)
            ).all()
        )
        if not rows:
            return []

        def _value(pos: Position) -> float | None:
            raw = position_base_value(pos)
            return float(raw) if raw is not None else None

        rows.sort(key=lambda row: _value(row[0]) or 0.0, reverse=True)
        bases = {pos.base_currency or "EUR" for pos, _ in rows}
        total = sum(_value(pos) or 0.0 for pos, _ in rows) if len(bases) == 1 else 0.0
        out: list[dict] = []
        for pos, comp in rows[:limit]:
            out.append({
                "ticker": comp.ticker,
                "name": comp.name,
                "sector": comp.sector,
                "weight_pct": (
                    round(value / total * 100, 1) if total > 0 and (value := _value(pos)) is not None else None
                ),
                "position_id": pos.id,
            })
        return out

    def _letter_fragments_for_portfolio(
        self, db: Session, question: str, positions: list[dict], limit: int = 3
    ) -> list[dict]:
        """Fragmentos de la carta pedida cuando la pregunta en sí no los encuentra.

        «¿Qué diría Numantia de mi cartera?» no comparte palabras con la carta:
        se busca por las empresas de la cartera y, si no, por los pasajes del
        autor que hablan de cartera, riesgo o negocios.
        """
        from app.services.library_context import lexical_library_context, named_investors

        authors = named_investors(question)
        names = " ".join(
            f"{row.get('ticker') or ''} {row.get('name') or ''}" for row in positions
        )
        rows = lexical_library_context(db, f"{question} {names}", authors=authors, limit=limit)
        if not rows:
            rows = lexical_library_context(
                db,
                "cartera negocios riesgo diversificación valoración margen de seguridad",
                authors=authors,
                limit=limit,
            )
        return rows

    async def _doctrine_portfolio_answer(
        self,
        db: Session,
        question: str,
        scope: str,
        history: list[ChatTurn] | None,
        context_echo: dict | None,
    ) -> ChatResponse | None:
        positions = self._portfolio_positions_context(db)
        if not positions:
            return None
        baseline = self._deterministic_answer(db, question, scope, None)
        if not any(source.get("type") == "knowledge_chunk" for source in baseline.sources):
            extra = self._letter_fragments_for_portfolio(db, question, positions)
            baseline.sources = [*baseline.sources, *extra]
        position_sources = [
            self._source_entry("position", row["position_id"], f"Posición {row['ticker']}", url="/portfolio")
            for row in positions
        ]
        prompt_positions = [{k: v for k, v in row.items() if k != "position_id"} for row in positions]
        response = await ChatSynthesisService(self.provider).synthesize_general(
            question=question,
            baseline=baseline,
            db=db,
            history=history,
            page=context_echo,
            portfolio_context=prompt_positions,
        )
        if response.model not in {"abstain"} and (response.llm_trace or {}).get("path") != "author_source_missing":
            response.sources = [*response.sources, *position_sources]
            trace = dict(response.llm_trace or {})
            trace["mixed"] = "doctrine_portfolio"
            response.llm_trace = trace
        response.context = context_echo
        return response

    def _portfolio_overview(self, db: Session, limit: int = 15, *, cash_share: bool = False) -> ChatResponse | None:
        """Resumen de la cartera del usuario leido de la BD, sin LLM ni recomendaciones.

        Solo lo guardado (cantidad, coste medio, valor y fecha). Sin posiciones
        devuelve None y la pregunta sigue por la ruta de siempre.
        """
        # TenantOwnedMixin no filtra solo: sin tenant valido no se lee ninguna cartera.
        tenant_id = db.info.get("tenant_id")
        if type(tenant_id) is not int or tenant_id <= 0:
            return None
        rows = list(
            db.execute(
                select(Position, Company)
                .join(Company, Company.id == Position.company_id)
                .where(Position.quantity > 0, Position.tenant_id == tenant_id)
            ).all()
        )
        if not rows:
            return None

        def _value(pos: Position) -> float | None:
            raw = position_base_value(pos)
            return float(raw) if raw is not None else None

        rows.sort(key=lambda row: _value(row[0]) or 0.0, reverse=True)
        cost_review = _cost_under_review_ids(db, [pos for pos, _ in rows])
        total = sum(_value(pos) or 0.0 for pos, _ in rows)
        unvalued = sum(1 for pos, _ in rows if _value(pos) is None)
        as_of = max(pos.as_of for pos, _ in rows)
        bases = {pos.base_currency or "EUR" for pos, _ in rows}
        mixed = len(bases) > 1
        base = rows[0][0].base_currency or "EUR"
        english = _english()
        if english:
            answer = self._portfolio_overview_en(rows, _value, total, unvalued, mixed, base, as_of.isoformat(), limit, cost_review)
            cash_line = self._cash_line(
                db, tenant_id, base if not mixed else None,
                positions_total=None if mixed or unvalued else total, english=True, share=cash_share,
            )
            if cash_line:
                answer += "\n\n" + cash_line
            return ChatResponse(
                answer=answer,
                sources=[
                    self._source_entry("position", pos.id, f"Position {comp.ticker}", url="/portfolio", as_of=str(pos.as_of))
                    for pos, comp in rows[:limit]
                ],
                model="deterministic",
                prompt_version="portfolio-overview-v1",
                confidence=0,
                llm_trace={"path": "portfolio_overview", "generated": False, "provider_calls": 0},
            )
        lines = []
        sources = []
        for pos, comp in rows[:limit]:
            value = _value(pos)
            weight = (
                f" ({_fmt_number_es(value / total * 100, 1)} %)"
                if value is not None and total > 0 and not mixed
                else ""
            )
            value_text = (
                f"valor {_fmt_number_es(value, 2)} {_currency_display(pos.base_currency or 'EUR')}{weight}"
                if value is not None
                else _UNVALUED_TEXT.format(base=_currency_display(pos.base_currency or "EUR"))
            )
            cost_text = (
                "coste medio en revisión (sin verificar, como en Cartera), "
                if pos.id in cost_review else
                f"coste medio {_fmt_money_es(float(pos.average_cost))} {_currency_display(pos.currency)}, "
            )
            lines.append(
                f"- {comp.ticker}: {_fmt_number_es(float(pos.quantity), 4)} acciones, "
                + cost_text
                + value_text
                + _stale_price_note(pos.as_of, as_of, english=False)
            )
            sources.append(self._source_entry("position", pos.id, f"Posición {comp.ticker}", url="/portfolio", as_of=str(pos.as_of)))
        extra = f"\n(Se muestran las {limit} mayores de {len(rows)}.)" if len(rows) > limit else ""
        total_text = (
            "monedas base distintas, sin total"
            if mixed
            else f"valor total {_fmt_money_es(total)} {_currency_display(base)}"
            + (f" sin contar {unvalued} sin valor en {_currency_display(base)}" if unvalued else "")
        )
        count_label = "posición abierta" if len(rows) == 1 else "posiciones abiertas"
        answer = (
            f"Tu cartera guardada tiene {len(rows)} {count_label}, {total_text}, "
            f"con datos a {_fmt_date_es(as_of.isoformat())}:\n"
            + "\n".join(lines)
            + extra
        )
        cash_line = self._cash_line(
            db, tenant_id, base if not mixed else None,
            positions_total=None if mixed or unvalued else total, share=cash_share,
        )
        if cash_line:
            answer += "\n\n" + cash_line
        return ChatResponse(
            answer=answer,
            sources=sources,
            model="deterministic",
            prompt_version="portfolio-overview-v1",
            confidence=0,
            llm_trace={"path": "portfolio_overview", "generated": False, "provider_calls": 0},
        )

    @staticmethod
    def _portfolio_overview_en(rows, value_of, total, unvalued, mixed, base, as_of, limit, cost_review=frozenset()) -> str:
        """El mismo resumen de cartera que en español, redactado en inglés."""
        lines = []
        newest = max(pos.as_of for pos, _ in rows)
        for pos, comp in rows[:limit]:
            value = value_of(pos)
            weight = (
                f" ({_fmt_number_en(value / total * 100, 1)}%)"
                if value is not None and total > 0 and not mixed
                else ""
            )
            value_text = (
                f"value {_fmt_number_en(value, 2)} {_currency_display(pos.base_currency or 'EUR')}{weight}"
                if value is not None
                else _UNVALUED_TEXT_EN.format(base=_currency_display(pos.base_currency or "EUR"))
            )
            quantity = float(pos.quantity)
            cost_text = (
                "average cost under review (unverified, as in Portfolio), "
                if pos.id in cost_review else
                f"average cost {_fmt_money_en(float(pos.average_cost))} {_currency_display(pos.currency)}, "
            )
            lines.append(
                f"- {comp.ticker}: {_fmt_number_en(quantity, 4)} share{'' if quantity == 1 else 's'}, "
                + cost_text
                + value_text
                + _stale_price_note(pos.as_of, newest, english=True)
            )
        extra = f"\n(Showing the {limit} largest of {len(rows)}.)" if len(rows) > limit else ""
        total_text = (
            "different base currencies, no total"
            if mixed
            else f"total value {_fmt_money_en(total)} {_currency_display(base)}"
            + (f" not counting {unvalued} with no value in {_currency_display(base)}" if unvalued else "")
        )
        count_label = "open position" if len(rows) == 1 else "open positions"
        return (
            f"Your saved portfolio has {len(rows)} {count_label}, {total_text}, "
            f"as of {_fmt_date_en(as_of)}:\n"
            + "\n".join(lines)
            + extra
        )

    def _portfolio_analysis(self, db: Session, limit: int = 5) -> ChatResponse | None:
        """Cifras de riesgo CALCULADAS de las posiciones guardadas, sin LLM.

        Concentracion (mayor posicion, top 3), reparto por divisa y por sector y
        posiciones sin valor. Solo aritmetica sobre lo guardado: no es un
        analisis de riesgos de mercado ni una recomendacion, y la respuesta lo
        dice. Sin posiciones devuelve None.
        """
        tenant_id = db.info.get("tenant_id")
        if type(tenant_id) is not int or tenant_id <= 0:
            return None
        rows = list(
            db.execute(
                select(Position, Company)
                .join(Company, Company.id == Position.company_id)
                .where(Position.quantity > 0, Position.tenant_id == tenant_id)
            ).all()
        )
        if not rows:
            return None
        bases = {pos.base_currency or "EUR" for pos, _ in rows}
        if len(bases) > 1:
            return None

        def _value(pos: Position) -> float:
            # Solo valor en moneda base, con la regla canonica compartida
            # (position_base_value): un nativo en otra divisa sin convertir
            # NO se suma, el cero nativo manda sobre market_value viejo y
            # una valoracion suspendida cuenta como sin valor, igual que
            # en el resto de superficies del Cerebro y de Cartera.
            raw = position_base_value(pos)
            return float(raw) if raw is not None else 0.0

        valued = [(pos, comp, _value(pos)) for pos, comp in rows if _value(pos) > 0]
        unvalued = [comp.ticker for pos, comp in rows if _value(pos) <= 0]
        total = sum(v for _, _, v in valued)
        if total <= 0:
            return None
        valued.sort(key=lambda row: row[2], reverse=True)
        top = valued[:limit]
        weights = [v / total * 100 for _, _, v in valued]
        if _english():
            return self._portfolio_analysis_en(db, tenant_id, rows, valued, unvalued, total, top, weights, limit)
        lines = [
            f"- Mayor posición: {top[0][1].ticker} con {_fmt_number_es(weights[0], 1)} % de la cartera valorada (solo posiciones, sin caja).",
            f"- Las 3 mayores suman {_fmt_number_es(sum(weights[:3]), 1)} %.",
        ]
        lines.append(
            "- Mayores pesos: "
            + ", ".join(f"{comp.ticker} {_fmt_number_es(v / total * 100, 1)} %" for _, comp, v in top)
            + "."
        )
        by_currency: dict[str, float] = {}
        by_sector: dict[str, float] = {}
        for pos, comp, v in valued:
            cur = _currency_display(pos.currency)
            by_currency[cur] = by_currency.get(cur, 0.0) + v
            sector = comp.sector if comp.sector and comp.sector != "Unknown" else "sin sector"
            by_sector[sector] = by_sector.get(sector, 0.0) + v
        lines.append(
            "- Por divisa de la posición: "
            + ", ".join(f"{k} {_fmt_number_es(v / total * 100, 1)} %" for k, v in sorted(by_currency.items(), key=lambda kv: -kv[1]))
            + "."
        )
        lines.append(
            "- Por sector: "
            + ", ".join(f"{k} {_fmt_number_es(v / total * 100, 1)} %" for k, v in sorted(by_sector.items(), key=lambda kv: -kv[1])[:limit])
            + "."
        )
        if unvalued:
            lines.append(f"- Sin valor en moneda base (no entran en los porcentajes): {', '.join(sorted(unvalued))}.")
        # Reglas del panel de riesgo y TWR/caída máxima del histórico de snapshots:
        # el Cerebro ya no se queda solo en la concentración.
        from app.services.brain_context_tools import portfolio_risk_lines

        try:
            risk_lines, risk_sources = portfolio_risk_lines(db, tenant_id)
        except Exception:  # noqa: BLE001 - el panel nunca rompe la respuesta de concentración
            risk_lines, risk_sources = [], []
        lines.extend(f"- {line}" if not line.startswith("- ") else line for line in risk_lines)
        as_of = min(pos.as_of for pos, _ in rows)
        answer = (
            "Cifras calculadas de tus posiciones guardadas "
            f"(datos a {_fmt_date_es(as_of.isoformat())}), sin modelo de lenguaje. "
            "Miden concentración y reparto; no son un análisis de riesgos de mercado ni una recomendación:\n"
            + "\n".join(lines)
        )
        sources = [
            self._source_entry("position", pos.id, f"Posición {comp.ticker}", url="/portfolio", as_of=str(pos.as_of))
            for pos, comp, _ in top
        ]
        sources.extend(risk_sources)
        return ChatResponse(
            answer=answer,
            sources=sources,
            model="deterministic",
            prompt_version="portfolio-analysis-v1",
            confidence=0,
            llm_trace={"path": "portfolio_analysis", "generated": False, "provider_calls": 0},
        )

    def _portfolio_ranking(self, db: Session, question: str) -> ChatResponse | None:
        """Mayor/menor posición por coste medio, valor o peso, de lo guardado."""
        metric = _ranking_metric(question)
        if metric is None:
            return None
        tenant_id = db.info.get("tenant_id")
        if type(tenant_id) is not int or tenant_id <= 0:
            return None
        rows = list(
            db.execute(
                select(Position, Company)
                .join(Company, Company.id == Position.company_id)
                .where(Position.quantity > 0, Position.tenant_id == tenant_id)
            ).all()
        )
        if not rows:
            return _empty_portfolio_response("portfolio_ranking")
        key_name, label, highest = metric

        def _value(pos: Position) -> float:
            # Orden dentro de UNA moneda (currency_of): base si existe, si no el nativo.
            raw = pos.market_value_base if pos.market_value_base is not None else pos.market_value
            return float(raw or 0)

        if key_name == "cost":
            rows = [row for row in rows if row[0].average_cost is not None and float(row[0].average_cost) > 0]
            if not rows:
                return None
            keyfn = lambda row: float(row[0].average_cost)  # noqa: E731
            currency_of = lambda row: row[0].currency or "EUR"  # noqa: E731
        else:
            keyfn = lambda row: _value(row[0])  # noqa: E731
            currency_of = (  # noqa: E731
                lambda row: (row[0].base_currency or "EUR")
                if row[0].market_value_base is not None
                else (row[0].currency or "EUR")
            )
        currencies = sorted({currency_of(row) for row in rows})
        english = _english()
        if len(currencies) > 1:
            return ChatResponse(
                answer=(
                    f"I can't rank them by {_RANK_LABEL_EN[label]}: your positions are in different currencies "
                    f"({', '.join(currencies)}) and can't be compared without converting them."
                ) if english else (
                    f"No puedo ordenarlas por {label}: tus posiciones están en monedas distintas "
                    f"({', '.join(currencies)}) y no se pueden comparar sin convertirlas."
                ),
                sources=[],
                model="deterministic",
                prompt_version="portfolio-ranking-v1",
                confidence=0,
                llm_trace={"path": "portfolio_ranking", "generated": False, "provider_calls": 0, "mixed_currency": True},
            )
        rows.sort(key=keyfn, reverse=highest)
        pos, comp = rows[0]
        cur = currencies[0]
        amount = _fmt_money_es(keyfn(rows[0]))
        word = "más alto" if highest else "más bajo"
        weight_text = ""
        if key_name == "value":
            total = sum(keyfn(row) for row in rows)
            if total > 0:
                weight_text = f", el {_fmt_number_es(keyfn(rows[0]) / total * 100, 1)} % de tu cartera"
        answer = f"Tu posición con el {label} {word} es {comp.ticker}: {amount} {_currency_display(cur)}{weight_text}."
        if len(rows) > 1:
            nxt_pos, nxt = rows[1]
            answer += f" Le sigue {nxt.ticker} con {_fmt_money_es(keyfn(rows[1]))} {_currency_display(cur)}."
        if english:
            answer = self._ranking_text_en(rows, keyfn, key_name, label, highest, _currency_display(cur))
        # Cada cifra citada lleva su fuente y la respuesta la fecha del dato guardado. Con el peso
        # (total de la cartera) cuenta la fecha más antigua de TODAS; con el coste, la de las citadas.
        cited = rows[:2]
        dated = rows if key_name == "value" else cited
        oldest = min(p.as_of for p, _ in dated if p.as_of is not None) if any(p.as_of for p, _ in dated) else None
        if oldest is not None:
            answer += (f" Data as of {_fmt_date_en(oldest.isoformat())}." if english
                       else f" Datos a {_fmt_date_es(oldest.isoformat())}.")
        return ChatResponse(
            answer=answer,
            sources=[self._source_entry(
                "position", p.id, f"{'Position' if english else 'Posición'} {c.ticker}",
                url="/portfolio", as_of=str(p.as_of),
            ) for p, c in cited],
            model="deterministic",
            prompt_version="portfolio-ranking-v1",
            confidence=0,
            llm_trace={"path": "portfolio_ranking", "generated": False, "provider_calls": 0},
        )

    def _portfolio_analysis_en(self, db, tenant_id, rows, valued, unvalued, total, top, weights, limit):
        """_portfolio_analysis en inglés (Ajustes → Idioma = English): mismas cifras."""
        def pct(value: float) -> str:
            return f"{_fmt_number_en(value, 1)}%"

        lines = [
            f"- Largest position: {top[0][1].ticker} with {pct(weights[0])} of the valued portfolio (positions only, cash excluded).",
            f"- The top 3 add up to {pct(sum(weights[:3]))}.",
            "- Largest weights: " + ", ".join(f"{comp.ticker} {pct(v / total * 100)}" for _, comp, v in top) + ".",
        ]
        by_currency: dict[str, float] = {}
        by_sector: dict[str, float] = {}
        for pos, comp, v in valued:
            cur = _currency_display(pos.currency)
            by_currency[cur] = by_currency.get(cur, 0.0) + v
            sector = comp.sector if comp.sector and comp.sector != "Unknown" else "no sector"
            by_sector[sector] = by_sector.get(sector, 0.0) + v
        lines.append(
            "- By position currency: "
            + ", ".join(f"{k} {pct(v / total * 100)}" for k, v in sorted(by_currency.items(), key=lambda kv: -kv[1]))
            + "."
        )
        lines.append(
            "- By sector: "
            + ", ".join(f"{k} {pct(v / total * 100)}" for k, v in sorted(by_sector.items(), key=lambda kv: -kv[1])[:limit])
            + "."
        )
        if unvalued:
            lines.append(f"- No value in the base currency (left out of the percentages): {', '.join(sorted(unvalued))}.")
        from app.services.brain_context_tools import portfolio_risk_lines

        try:
            risk_lines, risk_sources = portfolio_risk_lines(db, tenant_id, english=True)
        except Exception:  # noqa: BLE001 - el panel nunca rompe la respuesta de concentración
            risk_lines, risk_sources = [], []
        lines.extend(f"- {line}" if not line.startswith("- ") else line for line in risk_lines)
        as_of = min(pos.as_of for pos, _ in rows)
        answer = (
            "Figures calculated from your saved positions "
            f"(data as of {_fmt_date_en(as_of.isoformat())}), without a language model. "
            "They measure concentration and spread; they are not a market risk analysis or a recommendation:\n"
            + "\n".join(lines)
        )
        sources = [
            self._source_entry("position", pos.id, f"Position {comp.ticker}", url="/portfolio", as_of=str(pos.as_of))
            for pos, comp, _ in top
        ]
        sources.extend(risk_sources)
        return ChatResponse(
            answer=answer,
            sources=sources,
            model="deterministic",
            prompt_version="portfolio-analysis-v1",
            confidence=0,
            llm_trace={"path": "portfolio_analysis", "generated": False, "provider_calls": 0},
        )

    @staticmethod
    def _ranking_text_en(rows, keyfn, key_name: str, label: str, highest: bool, currency: str) -> str:
        """Texto del ranking en inglés; ``rows`` ya viene ordenado."""
        comp = rows[0][1]
        word = "highest" if highest else "lowest"
        if key_name == "value" and label == "peso":
            head = f"Your {'heaviest' if highest else 'lightest'} position is {comp.ticker}"
        elif key_name == "value":
            head = f"Your {'largest' if highest else 'smallest'} position by value is {comp.ticker}"
        else:
            head = f"Your position with the {word} {_RANK_LABEL_EN[label]} is {comp.ticker}"
        answer = f"{head}: {_fmt_money_en(keyfn(rows[0]))} {currency}"
        if key_name == "value":
            total = sum(keyfn(row) for row in rows)
            if total > 0:
                answer += f", {_fmt_number_en(keyfn(rows[0]) / total * 100, 1)}% of your portfolio"
        answer += "."
        if len(rows) > 1:
            answer += f" Next is {rows[1][1].ticker} with {_fmt_money_en(keyfn(rows[1]))} {currency}."
        return answer

    def _portfolio_performance(
        self, db: Session, question: str, company: Company | None, year_scoped: bool = False
    ) -> ChatResponse | None:
        """Rentabilidad guardada: valor frente a coste de compra (simple, no TWR).

        Solo posiciones abiertas con sus cifras base del tenant; sin caja,
        dividendos ni ventas cerradas, y se dice asi. Monedas base mezcladas o
        coste sin datos: se declara, no se mezcla ni se inventa.
        """
        tenant_id = db.info.get("tenant_id")
        if type(tenant_id) is not int or tenant_id <= 0:
            return None
        rows = list(
            db.execute(
                select(Position, Company)
                .join(Company, Company.id == Position.company_id)
                .where(Position.quantity > 0, Position.tenant_id == tenant_id)
            ).all()
        )
        english = _english()
        if company is not None and year_scoped:
            # Un ejercicio («en 2025», «el año pasado»): lo realizado con las ventas
            # de ese ticker en ese año (FIFO del informe fiscal), tengas aún
            # posición o no; la ganancia sin realizar no es de ningún ejercicio.
            from app.services.brain_account_tools import realized_line_for_closed_ticker

            realized = realized_line_for_closed_ticker(
                db, tenant_id, company.id, company.ticker, question, english
            )
            if not realized:
                return None
            return ChatResponse(
                answer=realized,
                sources=[],
                model="deterministic",
                prompt_version="portfolio-performance-v1",
                confidence=0,
                llm_trace={"path": "portfolio_performance", "generated": False, "provider_calls": 0},
            )
        if company is not None:
            rows = [row for row in rows if row[0].company_id == company.id]
            if not rows:
                from app.services.brain_account_tools import realized_line_for_closed_ticker

                realized = realized_line_for_closed_ticker(
                    db, tenant_id, company.id, company.ticker, question, english
                )
                closed = (
                    f"You have no open position in {company.ticker}, so there is no saved return to report."
                    if english
                    else f"No tienes ninguna posición abierta en {company.ticker}: "
                    "no hay rentabilidad guardada que contar."
                )
                if realized:
                    closed = (
                        f"You no longer have an open position in {company.ticker}. {realized}"
                        if english
                        else f"Ya no tienes posición abierta en {company.ticker}. {realized}"
                    )
                return ChatResponse(
                    answer=closed,
                    sources=[],
                    model="deterministic",
                    prompt_version="portfolio-performance-v1",
                    confidence=0,
                    llm_trace={"path": "portfolio_performance", "generated": False, "provider_calls": 0},
                )
        if not rows:
            return _empty_portfolio_response("portfolio_performance")

        def _pair(pos: Position) -> tuple[float | None, float, str]:
            if pos.market_value_base is not None and pos.cost_basis_base is not None:
                return float(pos.cost_basis_base), float(pos.market_value_base), pos.base_currency or "EUR"
            # average_cost se guarda 0 cuando no se conoce (default de la columna):
            # un coste 0 no es "gratis", es desconocido. Contarlo como 0 inflaba la
            # rentabilidad con todo el valor de esa posicion como ganancia ficticia.
            avg = pos.average_cost
            cost = (
                float(avg) * float(pos.quantity)
                if avg is not None and avg > 0 and pos.quantity is not None
                else None
            )
            return cost, float(pos.market_value), pos.currency or "EUR"

        currencies = sorted({_pair(pos)[2] for pos, _ in rows})
        if len(currencies) > 1:
            return ChatResponse(
                answer=(
                    "I can't add up the return: your positions are valued in different currencies "
                    f"({', '.join(currencies)}) and the base-currency figures needed to compare them are missing."
                    if english
                    else "No puedo sumar la rentabilidad: tus posiciones están valoradas en monedas "
                    f"distintas ({', '.join(currencies)}) y faltan las cifras en moneda base para compararlas."
                ),
                sources=[],
                model="deterministic",
                prompt_version="portfolio-performance-v1",
                confidence=0,
                llm_trace={"path": "portfolio_performance", "generated": False, "provider_calls": 0, "mixed_currency": True},
            )
        cur = currencies[0]
        pairs = [(_pair(pos), comp) for pos, comp in rows]
        unknown_cost = sorted(comp.ticker for (cost, _v, _c), comp in pairs if cost is None)
        known = [(cost, value) for (cost, value, _c), _comp in pairs if cost is not None]
        total_cost = sum(cost for cost, _ in known)
        total_value = sum(value for _, value in known)
        if total_cost <= 0:
            return ChatResponse(
                answer=(
                    "I don't have the purchase cost of your positions saved, so I can't calculate a return."
                    if english
                    else "No tengo el coste de compra guardado de tus posiciones: sin él no calculo rentabilidad."
                ),
                sources=[],
                model="deterministic",
                prompt_version="portfolio-performance-v1",
                confidence=0,
                llm_trace={"path": "portfolio_performance", "generated": False, "provider_calls": 0},
            )
        pnl = total_value - total_cost
        pct = pnl / total_cost * 100

        def _signed(value: float) -> str:
            return f"+{_fmt_number_es(value, 2)}" if value >= 0 else _fmt_number_es(value, 2)

        as_of = max(pos.as_of for pos, _ in rows)
        # «¿mi rentabilidad este año?»: la cifra es desde la compra; se dice (sin flujos
        # de caja no hay rentabilidad del año calculada). La cifra no cambia.
        year_note = bool(_YEAR_RETURN_RE.search(question or ""))
        invested = bool(_INVESTED_RE.search(question or "")) and not year_note
        if english:
            answer = self._performance_text_en(
                company, pct, pnl, total_value, total_cost, cur, as_of.isoformat(), unknown_cost,
                invested=invested,
            )
            if year_note:
                answer += " It is since purchase, not for a single year: the return by year is not calculated."
            return ChatResponse(
                answer=answer,
                sources=[
                    self._source_entry("position", pos.id, f"Position {comp.ticker}", url="/portfolio", as_of=str(pos.as_of))
                    for pos, comp in rows[:15]
                ],
                model="deterministic",
                prompt_version="portfolio-performance-v1",
                confidence=0,
                llm_trace={"path": "portfolio_performance", "generated": False, "provider_calls": 0},
            )
        label = "tu cartera" if company is None else f"tu posición en {company.ticker}"
        if invested:
            answer = (
                f"Tienes invertidos {_fmt_money_es(total_cost)} {_currency_display(cur)} en "
                f"{'tus posiciones abiertas' if company is None else company.ticker} (coste de compra guardado); "
                f"hoy valen {_fmt_money_es(total_value)} {_currency_display(cur)} "
                f"({_signed(pct).replace(' %', '')} %, {_signed(pnl)} {_currency_display(cur)}), "
                f"con datos a {_fmt_date_es(as_of.isoformat())}. No cuenta caja ni ventas cerradas."
            )
        else:
            answer = (
                f"La rentabilidad guardada de {label} es {_signed(pct).replace(' %', '')} % "
                f"sobre el coste de compra: valor {_fmt_money_es(total_value)} {_currency_display(cur)} "
                f"frente a coste {_fmt_money_es(total_cost)} {_currency_display(cur)} "
                f"({_signed(pnl)} {_currency_display(cur)}), con datos a {_fmt_date_es(as_of.isoformat())}. "
                "Es rentabilidad simple sobre el coste de las posiciones abiertas, no TWR: "
                "no cuenta caja, dividendos ni ventas cerradas."
            )
        if unknown_cost:
            answer += (
                " Sin coste de compra guardado y fuera del cálculo: "
                + ", ".join(unknown_cost[:10])
                + (f" y {len(unknown_cost) - 10} más" if len(unknown_cost) > 10 else "")
                + "."
            )
        if year_note:
            answer += " Es desde la compra, no la de un año: la rentabilidad por año no está calculada."
        sources = [
            self._source_entry("position", pos.id, f"Posición {comp.ticker}", url="/portfolio", as_of=str(pos.as_of))
            for pos, comp in rows[:15]
        ]
        return ChatResponse(
            answer=answer,
            sources=sources,
            model="deterministic",
            prompt_version="portfolio-performance-v1",
            confidence=0,
            llm_trace={"path": "portfolio_performance", "generated": False, "provider_calls": 0},
        )

    @staticmethod
    def _performance_text_en(
        company: Company | None,
        pct: float,
        pnl: float,
        total_value: float,
        total_cost: float,
        cur: str,
        as_of: str,
        unknown_cost: list[str],
        invested: bool = False,
    ) -> str:
        """Misma rentabilidad simple que la versión en español, redactada en inglés."""

        def _signed(value: float) -> str:
            return f"+{_fmt_money_en(value)}" if value >= 0 else _fmt_money_en(value)

        pct_text = f"+{_fmt_number_en(pct)}" if pct >= 0 else _fmt_number_en(pct)
        label = "your portfolio" if company is None else f"your position in {company.ticker}"
        money = _currency_display(cur)
        if invested:
            answer = (
                f"You have {_fmt_money_en(total_cost)} {money} invested in "
                f"{'your open positions' if company is None else company.ticker} (saved purchase cost); "
                f"today it is worth {_fmt_money_en(total_value)} {money} ({pct_text}%, {_signed(pnl)} {money}), "
                f"as of {_fmt_date_en(as_of)}. Cash and closed sales are not included."
            )
            if unknown_cost:
                answer += (" No purchase cost saved, so left out: " + ", ".join(unknown_cost[:10])
                           + (f" and {len(unknown_cost) - 10} more" if len(unknown_cost) > 10 else "") + ".")
            return answer
        answer = (
            f"The saved return on {label} is {pct_text}% on the purchase cost: "
            f"value {_fmt_money_en(total_value)} {money} against a cost of {_fmt_money_en(total_cost)} {money} "
            f"({_signed(pnl)} {money}), as of {_fmt_date_en(as_of)}. "
            "This is a simple return on the cost of open positions, not a time-weighted return (TWR): "
            "it leaves out cash, dividends and closed sales."
        )
        if unknown_cost:
            answer += (
                " No purchase cost saved, so left out of the calculation: "
                + ", ".join(unknown_cost[:10])
                + (f" and {len(unknown_cost) - 10} more" if len(unknown_cost) > 10 else "")
                + "."
            )
        return answer

    def _cash_line(
        self,
        db: Session,
        tenant_id: int,
        base: str | None,
        *,
        positions_total: float | None = None,
        english: bool = False,
        share: bool = False,
    ) -> str | None:
        """Bloque de caja/margen/neto leido de cash_balances del tenant.

        Con ``base`` (monedas base homogeneas) convierte cada saldo con la
        tabla FX point-in-time y da caja, deuda de margen y neto; sin tipo de
        cambio para una divisa lo declara y no la suma. Con monedas base
        distintas (``base=None``) solo lista los saldos por divisa, sin
        inventar un total.
        """
        cash_rows = list(
            db.scalars(
                select(CashBalance).where(CashBalance.tenant_id == tenant_id)
            ).all()
        )
        if not cash_rows:
            return None
        native: dict[str, float] = {}
        for row in cash_rows:
            native[row.currency] = native.get(row.currency, 0.0) + float(row.balance)
        if base is None:
            fmt_money = _fmt_money_en if english else _fmt_money_es
            parts = [
                f"{fmt_money(amount)} {_currency_display(currency)}"
                for currency, amount in sorted(native.items())
            ]
            if english:
                return "Saved cash by currency (not added up, different base currencies): " + ", ".join(parts) + "."
            return (
                "Caja guardada por divisa (sin sumar, monedas base distintas): "
                + ", ".join(parts) + "."
            )
        table = PortfolioFXService().fx_table(
            db,
            currencies=set(native),
            base_currency=base,
            as_of_max=max((row.as_of for row in cash_rows), default=local_today()),
        )
        assets = 0.0
        debt = 0.0
        missing: list[str] = []
        for currency, amount in sorted(native.items()):
            as_of = max(
                (row.as_of for row in cash_rows if row.currency == currency),
                default=local_today(),
            )
            rate = PortfolioFXService.rate_from_table(
                table, quote_currency=currency, base_currency=base, as_of=as_of,
                max_age_days=MAX_FX_AGE_DAYS,
            )
            if rate is None:
                missing.append(currency)
                continue
            converted = amount * float(rate)
            if converted >= 0:
                assets += converted
            else:
                debt += -converted
        if english:
            return self._cash_text_en(assets, debt, base, positions_total, missing, native, share=share)
        line = ""
        pieces: list[str] = []
        if assets:
            pieces.append(f"caja {_fmt_money_es(assets)} {_currency_display(base)}")
        if debt:
            pieces.append(f"deuda de margen {_fmt_money_es(debt)} {_currency_display(base)}")
        if pieces:
            line = "Además: " + " y ".join(pieces)
            if positions_total is not None:
                net = positions_total + assets - debt
                line += f"; patrimonio neto {_fmt_money_es(net)} {_currency_display(base)}"
                # «¿Qué porcentaje de mi patrimonio está en liquidez?»: el peso
                # de la caja, no solo su importe (benchmark Cerebro 2026-11-08).
                if share and assets and net > 0:
                    line += f" (la caja es el {_fmt_number_es(assets / net * 100, 1)} % del patrimonio)"
            line += "."
        if missing:
            detalle = ", ".join(f"{_fmt_money_es(native[c])} {_currency_display(c)}" for c in missing)
            line += (
                f" Sin tipo de cambio guardado para {', '.join(missing)}"
                f" ({detalle}): esa caja no entra en la suma."
            )
        return line.strip() or None

    @staticmethod
    def _cash_text_en(
        assets: float, debt: float, base: str, positions_total: float | None,
        missing: list[str], native: dict[str, float], *, share: bool = False,
    ) -> str | None:
        """El bloque de caja/margen/neto de _cash_line, redactado en inglés."""
        line = ""
        pieces: list[str] = []
        if assets:
            pieces.append(f"cash {_fmt_money_en(assets)} {_currency_display(base)}")
        if debt:
            pieces.append(f"margin debt {_fmt_money_en(debt)} {_currency_display(base)}")
        if pieces:
            line = "Also: " + " and ".join(pieces)
            if positions_total is not None:
                net = positions_total + assets - debt
                line += f"; net worth {_fmt_money_en(net)} {_currency_display(base)}"
                if share and assets and net > 0:
                    line += f" (cash is {_fmt_number_en(assets / net * 100, 1)}% of net worth)"
            line += "."
        if missing:
            detail = ", ".join(f"{_fmt_money_en(native[c])} {_currency_display(c)}" for c in missing)
            line += (
                f" No saved exchange rate for {', '.join(missing)}"
                f" ({detail}): that cash is not included in the total."
            )
        return line.strip() or None

    def _position_answer(self, db: Session, company: Company, question: str) -> ChatResponse | None:
        """Posicion guardada de un ticker: cantidad, coste, valor y peso.

        Determinista y sin recomendacion. Con la cartera vacía dice que no hay
        posición abierta en ese ticker (antes devolvía None y la pregunta caía
        al volcado de datos de la empresa); sin tenant válido devuelve None.
        """
        tenant_id = db.info.get("tenant_id")
        if type(tenant_id) is not int or tenant_id <= 0:
            return None
        rows = list(
            db.execute(
                select(Position, Company)
                .join(Company, Company.id == Position.company_id)
                .where(Position.quantity > 0, Position.tenant_id == tenant_id)
            ).all()
        )
        english = _english()
        if not rows:
            return ChatResponse(
                answer=(
                    f"You have no open position in {company.ticker}: your saved portfolio (/portfolio) "
                    "has no open positions."
                    if english
                    else f"No tienes ninguna posición abierta en {company.ticker}: tu cartera guardada "
                    "(/portfolio) no tiene posiciones abiertas."
                ),
                sources=[],
                model="deterministic",
                prompt_version="portfolio-position-v1",
                confidence=0,
                llm_trace={
                    "path": "portfolio_position", "generated": False, "provider_calls": 0, "empty_portfolio": True,
                },
            )

        def _value(pos: Position) -> float | None:
            raw = position_base_value(pos)
            return float(raw) if raw is not None else None

        found = [(pos, comp) for pos, comp in rows if comp.id == company.id]
        if not found:
            answer = (
                f"You have no saved position in {company.ticker}; your saved portfolio has "
                f"{len(rows)} open position{' in another ticker' if len(rows) == 1 else 's in other tickers'}."
                if english
                else f"No tienes ninguna posición guardada en {company.ticker}; "
                f"tu cartera guardada tiene {len(rows)} "
                f"{'posición abierta en otro ticker' if len(rows) == 1 else 'posiciones abiertas en otros tickers'}."
            )
            return ChatResponse(
                answer=answer,
                sources=[],
                model="deterministic",
                prompt_version="portfolio-position-v1",
                confidence=0,
                llm_trace={"path": "portfolio_position", "generated": False, "provider_calls": 0},
            )
        pos, comp = found[0]
        total = sum(_value(p) or 0.0 for p, _ in rows)
        bases = {p.base_currency or "EUR" for p, _ in rows}
        mixed = len(bases) > 1
        unvalued = any(_value(p) is None for p, _ in rows)
        value = _value(pos)
        base_label = _currency_display(pos.base_currency or "EUR")
        if english:
            if value is None:
                weight_text = ""
            elif total > 0 and not mixed:
                known = " with a known value" if unvalued else ""
                weight_text = f", {_fmt_number_en(value / total * 100, 1)}% of the value of your positions{known}"
            else:
                weight_text = " (no weight: different base currencies)"
            value_text = (
                f"value {_fmt_money_en(value)} {base_label}{weight_text}"
                if value is not None
                else _UNVALUED_TEXT_EN.format(base=base_label)
            )
            quantity = float(pos.quantity)
            answer = (
                f"Your saved position in {comp.ticker}: {_fmt_number_en(quantity, 4)} "
                f"share{'' if quantity == 1 else 's'}, "
                f"average cost {_fmt_money_en(float(pos.average_cost))} {_currency_display(pos.currency)}, "
                f"{value_text}, "
                f"as of {_fmt_date_en(pos.as_of.isoformat())}."
            )
            answer += _stale_price_warning(pos.as_of, max(p.as_of for p, _ in rows), english=True)
        else:
            if value is None:
                weight_text = ""
            elif total > 0 and not mixed:
                known = " con valor conocido" if unvalued else ""
                weight_text = f", un {_fmt_number_es(value / total * 100, 1)} % del valor de tus posiciones{known}"
            else:
                weight_text = " (sin peso: monedas base distintas)"
            value_text = (
                f"valor {_fmt_money_es(value)} {base_label}{weight_text}"
                if value is not None
                else _UNVALUED_TEXT.format(base=base_label)
            )
            answer = (
                f"Tu posición guardada en {comp.ticker}: {_fmt_number_es(float(pos.quantity), 4)} acciones, "
                f"coste medio {_fmt_money_es(float(pos.average_cost))} {_currency_display(pos.currency)}, "
                f"{value_text}, "
                f"con datos a {_fmt_date_es(pos.as_of.isoformat())}."
            )
            answer += _stale_price_warning(pos.as_of, max(p.as_of for p, _ in rows), english=False)
        if not english and _NET_WORTH_CUE_RE.search(question):
            cash_line = self._cash_line(
                db, tenant_id, None if mixed else (pos.base_currency or "EUR"),
                positions_total=None if mixed or unvalued else total,
            )
            if cash_line:
                answer += "\n\n" + cash_line
        return ChatResponse(
            answer=answer,
            sources=[self._source_entry(
                "position", pos.id, f"{'Position' if english else 'Posición'} {comp.ticker}",
                url="/portfolio", as_of=str(pos.as_of),
            )],
            model="deterministic",
            prompt_version="portfolio-position-v1",
            confidence=0,
            llm_trace={"path": "portfolio_position", "generated": False, "provider_calls": 0},
        )

    def _no_position_sale_answer(self, label: str) -> ChatResponse:
        """Sin posición no hay IRPF real: se dice y se ofrece la estimación, sin cambiar de tema."""
        return ChatResponse(
            answer=(
                f"You don't hold {label} in your portfolio, so I can't calculate your real IRPF "
                "(Spanish income tax) on a sale. Add your purchases in Portfolio and ask me again."
            ) if _english() else f"No tienes {label} en cartera, así que no puedo calcular tu IRPF real. {_NO_POSITION_OFFER}",
            sources=[],
            model="deterministic",
            prompt_version=_SALE_TAX_PROMPT_VERSION,
            confidence=0,
            llm_trace={
                "path": "portfolio_sale_tax", "generated": False, "provider_calls": 0,
                "no_position": True, "ticker": label,
            },
        )

    def _several_sales_answer(self, tickers: list[str]) -> ChatResponse:
        """Varias empresas en una venta: se piden una a una, sin elegir ni negar posiciones."""
        names = ", ".join(tickers[:-1]) + f" y {tickers[-1]}"
        if _english():
            return ChatResponse(
                answer=(
                    f"I calculate the IRPF of selling one stock at a time and you named "
                    f"{', '.join(tickers[:-1])} and {tickers[-1]}. Ask me one at a time (for example, "
                    f"«How much tax would I pay if I sell {tickers[0]}?») and I'll give you each "
                    "calculation with your saved position."
                ),
                sources=[], model="deterministic", prompt_version=_SALE_TAX_PROMPT_VERSION, confidence=0,
                llm_trace={
                    "path": "portfolio_sale_tax", "generated": False, "provider_calls": 0,
                    "clarification": "several_tickers", "tickers": tickers,
                },
            )
        return ChatResponse(
            answer=(
                f"Calculo el IRPF de la venta de un valor cada vez y has nombrado {names}. "
                "Pregúntamelos una a una (por ejemplo, «¿cuánto IRPF pagaría si vendo "
                f"{tickers[0]}?») y te doy cada cálculo con tu posición guardada."
            ),
            sources=[],
            model="deterministic",
            prompt_version=_SALE_TAX_PROMPT_VERSION,
            confidence=0,
            llm_trace={
                "path": "portfolio_sale_tax", "generated": False, "provider_calls": 0,
                "clarification": "several_tickers", "tickers": tickers,
            },
        )

    def _company_by_name(self, db: Session, question: str) -> Company | None:
        """Empresa nombrada por su nombre («mis acciones de Apple»), solo si es única."""
        words = {w.lower() for w in re.findall(r"[A-Za-zÀ-ÿ]{4,}", question or "")}
        found: dict[int, Company] = {}
        for company in all_companies(db):
            first = re.findall(r"[A-Za-zÀ-ÿ]{4,}", company.name or "")
            if first and first[0].lower() in words and first[0].lower() not in _GENERIC_NAME_WORDS:
                found[company.id] = company
        return next(iter(found.values())) if len(found) == 1 else None

    def _company_past_sale_answer(
        self, db: Session, question: str, scope: str, ticker: str | None, tenant_id: int
    ) -> ChatResponse | None:
        """Realizado con las ventas guardadas de la empresa nombrada (mismo FIFO del informe)."""
        from app.services.brain_account_tools import realized_line_for_closed_ticker

        company = self._resolve_company(db, question, scope, ticker)
        if company is None:
            return None
        english = _english()
        realized = realized_line_for_closed_ticker(
            db, tenant_id, company.id, company.ticker, question, english
        )
        if not realized:
            realized = (f"You have no saved sales of {company.ticker}." if english
                        else f"No tienes ventas guardadas de {company.ticker}.")
        return ChatResponse(
            answer=realized, sources=[], model="deterministic", prompt_version="portfolio-performance-v1",
            confidence=0,
            llm_trace={"path": "portfolio_realized_sale", "generated": False, "provider_calls": 0},
        )

    def _sale_tax_route(
        self,
        db: Session,
        question: str,
        scope: str,
        ticker: str | None,
        page_context: ResolvedPageContext | None,
        history: list[ChatTurn] | None,
    ) -> ChatResponse | None:
        """«¿Cuánto IRPF pagaría si vendo X?»: siempre tu IRPF, tengas X o no.

        - Con posición: cálculo FIFO real (``_sale_tax_answer``).
        - Sin posición: lo dice y ofrece la estimación hipotética.
        - Con lotes en la pregunta (o en la respuesta a esa oferta): estimación
          con el mismo FIFO y la misma escala del ahorro.
        Nunca pasa a la información de la empresa. «¿Cuántos impuestos paga
        X?» (los de la empresa) no lleva venta y no entra aquí.
        """
        from app.services.sale_hypothetical import parse_purchase_lots

        q = question or ""
        tenant_id = db.info.get("tenant_id")
        if type(tenant_id) is not int or tenant_id <= 0:
            return None
        if _PAST_SALE_GAIN_RE.search(q) and not re.search(r"(?i)\bsi\s+(?:vend|hubiera)", q):
            past = self._company_past_sale_answer(db, q, scope, ticker, tenant_id)
            if past is not None:
                return past
        lots = parse_purchase_lots(q)
        intent = bool(
            (_SALE_TAX_RE.search(q) or (_HYPO_SALE_RE.search(q) and _HYPO_SALE_GAIN_RE.search(q)))
            and _SALE_VERB_RE.search(q)
            and _SALE_CONTEXT_RE.search(q)
        )
        if not intent and (_english() or _SALE_VERB_EN_STRICT_RE.search(q)):
            # «How much tax would I pay if I sell 10 UBER?», «What would I gain
            # if I sold MSFT?»: la misma simulación con tu posición, en inglés.
            intent = bool(
                (_SALE_TAX_EN_RE.search(q) or (_HYPO_SALE_EN_RE.search(q) and _HYPO_SALE_GAIN_EN_RE.search(q)))
                and _SALE_VERB_EN_RE.search(q)
                and _SALE_CONTEXT_EN_RE.search(q)
            )
            if intent:
                lots = []
        offered: str | None = None
        if not intent:
            if not lots:
                # Seguimiento de una respuesta de IRPF («y si vendo la
                # mitad?»): sin la palabra impuesto pero con venta y una
                # respuesta de IRPF reciente, es la misma pregunta sobre la
                # misma empresa (la del hilo si la pregunta no la nombra).
                if _SALE_VERB_RE.search(q):
                    last_sale = next(
                        (turn for turn in reversed(history or [])
                         if turn.role == "assistant"
                         and re.search(r"(?i)\birpf\b|impuestos?\b|ganancia\b", turn.content or "")),
                        None,
                    )
                    if last_sale is not None:
                        company = self._explicit_mention(db, q)
                        if company is None:
                            for turn in reversed(
                                [t.content for t in (history or []) if t.role == "user" and t.content][-4:]
                            ):
                                company = self._explicit_mention(db, turn)
                                if company is not None:
                                    break
                        if company is not None:
                            return self._sale_tax_answer(db, company, q)
                return None
            last = next((turn for turn in reversed(history or []) if turn.role == "assistant"), None)
            match = _NO_POSITION_TICKER_RE.search(last.content or "") if last is not None else None
            if match is None:
                return None
            offered = match.group(1)
        company = self._resolve_company(db, q, scope, ticker)
        label: str | None = None
        if company is None and not ticker and any(ch.islower() for ch in q):
            # «si vendo UBER y MSFT»: con dos valores nombrados no se elige
            # uno (calculaba solo UBER) ni se dice «No tienes UBER en cartera».
            known = {c.ticker.upper() for c in all_companies(db) if c.ticker}
            named_tickers = list(dict.fromkeys(
                token for token in re.findall(r"\b[A-Z][A-Z0-9.\-]{1,9}\b", q)
                if token in known and token not in _COMMON_WORD_TICKERS and token != "IRPF"
            ))
            if len(named_tickers) >= 2:
                return self._several_sales_answer(named_tickers)
        if company is None:
            from app.services.chat_unknown_ticker import unknown_ticker_mentions

            unknown = unknown_ticker_mentions(q, list(db.scalars(select(Company.ticker)).all()))
            if len(unknown) == 1:
                label = unknown[0]
            elif not unknown:
                company = self._company_by_name(db, q)
        if company is None and label is None:
            label = (ticker or "").strip().upper() or offered
            if label:
                company = resolve_company(db, label)
            elif page_context is not None and page_context.company is not None:
                company = page_context.company
        if company is not None:
            label = company.ticker
        elif label is None:
            named = _SALE_NAMED_RE.search(q)
            label = named.group(1) if named else None
        if lots:
            return self._hypothetical_sale_answer(db, q, lots, company, label)
        if company is not None:
            return self._sale_tax_answer(db, company, q)
        if label:
            return self._no_position_sale_answer(label)
        return None

    @staticmethod
    def _repurchase_window_label(rule: str, *, english: bool = False) -> str:
        from app.services.tax_repurchase import UNLISTED_REPURCHASE_RULE

        if rule == UNLISTED_REPURCHASE_RULE:
            return "one-year rule" if english else "regla de un año"
        return "two-month rule" if english else "regla de los dos meses"

    def _hypothetical_sale_answer(
        self, db: Session, question: str, lots: list, company: Company | None, label: str | None,
    ) -> ChatResponse:
        """Estimación con los lotes que da el usuario: mismo FIFO y misma escala del ahorro."""
        from app.services.tax_sale_intent import sale_intent_issue

        issue = sale_intent_issue(question)
        if issue:
            return ChatResponse(
                answer=issue, sources=[], model="deterministic",
                prompt_version=_SALE_TAX_PROMPT_VERSION, confidence=0,
                llm_trace={"path": "portfolio_sale_tax", "generated": False, "provider_calls": 0,
                           "clarification": "sale_clause_intent"},
            )

        from app.services.sale_hypothetical import simulate_hypothetical_sale

        res = simulate_hypothetical_sale(db, lots=lots, question=question, company=company)
        trace: dict = {
            "path": "portfolio_sale_tax", "generated": False, "provider_calls": 0,
            "hypothetical": True, "method": "fifo", "ticker": label,
        }
        name = label or "esas acciones"
        intro = f"Estimación hipotética de {name} con los datos que me das, no con tu cartera."
        sources: list[dict] = []
        if res.invalid:
            return ChatResponse(
                answer=f"{intro} {res.invalid}", sources=[], model="deterministic",
                prompt_version=_SALE_TAX_PROMPT_VERSION, confidence=0, llm_trace=trace,
            )
        if res.sale_price is None:
            return ChatResponse(
                answer=f"{intro} Me falta {', '.join(res.missing)}: ¿a qué precio las venderías?",
                sources=[], model="deterministic", prompt_version=_SALE_TAX_PROMPT_VERSION,
                confidence=0, llm_trace=trace,
            )
        qty_text = _fmt_number_es(float(res.quantity), 4)
        price_text = _price_display(res.sale_price, res.sale_currency)
        sale_text = f"{qty_text} acciones a {price_text}"
        if res.sale_price_source == "cotización" and company is not None:
            sale_text += f" (última cotización guardada, {_fmt_date_es(str(res.sale_price_date))})"
            if res.sale_price_ref is not None:
                sources.append(self._source_entry(
                    "market_price", res.sale_price_ref, f"Cotización {company.ticker}",
                    as_of=str(res.sale_price_date),
                ))
        fifo_lots = res.fifo.lots if res.fifo is not None else []
        lot_texts = [
            f"{_fmt_date_es(lot.trade_date.isoformat() if lot.trade_date else None)}, "
            f"{_fmt_number_es(float(lot.quantity), 4)} acciones a {_price_display(lot.unit_cost_native, lot.currency)}"
            + (
                f", coste {_fmt_money_es(float(lot_cost))} €"
                if (lot_cost := lot.cost_eur_dgt(res.sale_currency, res.sale_rate)) is not None else ""
            )
            for lot in fifo_lots
        ]
        method = (
            "Método FIFO, obligatorio en IRPF (art. 37.2 LIRPF): salen primero las acciones más antiguas. "
            "Lotes vendidos: " + "; ".join(lot_texts) + "."
        )
        if res.undated:
            method += " Sin fechas de compra, tomo los lotes en el orden en que me los das."
        if res.approx_dates:
            method += " Donde solo me das mes y año, tomo el día 1 para el tipo de cambio."
        if res.missing or res.gain_eur is None or res.value_eur is None or res.cost_eur is None:
            answer = f"{intro} Para pasar a euros la venta de {sale_text} me falta {', '.join(res.missing)}."
            if res.native_gain is not None:
                kind = "ganancia" if res.native_gain >= 0 else "pérdida"
                ccy = _currency_display(res.sale_currency)
                answer += f" En {ccy}, sería una {kind} de {_fmt_money_es(float(abs(res.native_gain)))} {ccy}."
            answer += f" Dímelo y te calculo el IRPF. {method}"
            return ChatResponse(
                answer=answer, sources=sources, model="deterministic",
                prompt_version=_SALE_TAX_PROMPT_VERSION, confidence=0, llm_trace=trace,
            )
        head = (
            f"{intro} Si vendieras {sale_text}: valor {_fmt_money_es(float(res.value_eur))} €, "
            f"coste {_fmt_money_es(float(res.cost_eur))} €"
        )
        year = local_today().year
        if res.gain_eur > 0 and res.tax_eur is not None:
            rate = res.tax_eur / res.gain_eur * 100
            answer = (
                f"{head}, ganancia de {_fmt_money_es(float(res.gain_eur))} €. "
                f"IRPF estimado: {_fmt_money_es(float(res.tax_eur))} € (un {_fmt_number_es(float(rate), 1)} % "
                f"de la ganancia, {_savings_scale_label(year)}: 19 % hasta 6.000 €, 21 % hasta 50.000 €…). "
                "Lo calculo como si fuera tu única operación del año."
            )
        else:
            answer = (
                f"{head}, pérdida de {_fmt_money_es(float(-res.gain_eur))} €. No pagarías IRPF por esta venta."
            )
        if res.gain_eur < 0:
            if res.fifo is not None and res.fifo.blocking_qty > 0:
                blocked = -res.gain_eur * res.fifo.blocking_qty / res.quantity
                trace["wash_sale_blocked_qty"] = float(res.fifo.blocking_qty)
                answer += (
                    f" Por compras previas que siguen en cartera, {_fmt_money_es(float(blocked))} € "
                    "de la pérdida no se pueden compensar ahora: se aplazan hasta vender esas acciones."
                )
                if res.fifo.blocking_qty < res.quantity:
                    answer += f" El resto, {_fmt_money_es(float(-res.gain_eur - blocked))} €, queda sujeto a las posibles recompras posteriores."
            elif res.undated:
                answer += " Sin las fechas de todas las compras no puedo confirmar si la pérdida se puede compensar."
            elif res.fifo is not None and res.fifo.wash_sale_rule:
                from app.services.sale_simulation import repurchase_deadline

                rule = res.fifo.wash_sale_rule
                deadline = _fmt_date_es(repurchase_deadline(local_today(), rule).isoformat())
                answer += f" La pérdida podría compensar otras ganancias si no recompras hasta el {deadline}, inclusive ({self._repurchase_window_label(rule)})."
            else:
                answer += " Sin confirmar el mercado de cotización no puedo determinar si la pérdida se puede compensar."
        answer += f" {method} Es una estimación, no asesoría fiscal."
        return ChatResponse(
            answer=answer, sources=sources, model="deterministic",
            prompt_version=_SALE_TAX_PROMPT_VERSION, confidence=0, llm_trace=trace,
        )

    def _sale_tax_answer(self, db: Session, company: Company, question: str) -> ChatResponse | None:
        """IRPF estimado si el usuario vendiera hoy su posición guardada en ``company``.

        Determinista y en tuteo. La ganancia es FIFO (art. 37.2 LIRPF): se
        venden primero los lotes más antiguos, con el coste en euros al tipo
        de la fecha de compra. Sin compras individuales guardadas se usa el
        coste medio y se dice. La cuota sale de la escala del ahorro del año en
        curso, como si fuera la única operación del ejercicio. Sin tenant
        devuelve None.
        """
        from app.services.tax_sale_intent import sale_intent_issue

        issue = sale_intent_issue(question)
        if issue:
            return ChatResponse(
                answer=issue, sources=[], model="deterministic",
                prompt_version=_SALE_TAX_PROMPT_VERSION, confidence=0,
                llm_trace={"path": "portfolio_sale_tax", "generated": False, "provider_calls": 0,
                           "clarification": "sale_clause_intent"},
            )

        from app.services.sale_simulation import repurchase_deadline, simulate_fifo_sale
        from app.services.tax_irpf_filing import calculate_savings_tax
        from app.services.tax_repurchase import declared_repurchase_rule

        tenant_id = db.info.get("tenant_id")
        if type(tenant_id) is not int or tenant_id <= 0:
            return None
        trace: dict = {"path": "portfolio_sale_tax", "generated": False, "provider_calls": 0}
        pos = db.execute(
            select(Position)
            .where(
                Position.quantity > 0,
                Position.tenant_id == tenant_id,
                Position.company_id == company.id,
            )
            .order_by(Position.as_of.desc())
        ).scalars().first()
        if pos is None:
            return self._no_position_sale_answer(company.ticker)
        held = Decimal(pos.quantity)
        from app.services.sale_hypothetical import _sale_quantity, parse_sale_price

        english = _english()
        # En inglés se leen cantidad y precio con el mismo analizador («sell 10
        # UBER at $80» → «vendo 10 UBER a $80»); los textos salen en inglés.
        parse_q = _sale_question_es(question) if english or _SALE_VERB_EN_STRICT_RE.search(question or "") else question
        num = _fmt_number_en if english else _fmt_number_es
        money = _fmt_money_en if english else _fmt_money_es
        fdate = _fmt_date_en if english else _fmt_date_es
        qty = _sale_quantity(parse_q, held)
        issue = None
        if qty <= 0 and english:
            issue = (
                "To estimate the IRPF (Spanish income tax) on a sale, the quantity has to be greater than 0: "
                f"you hold {num(float(held), 4)} {company.ticker} shares. "
                "Confirm the quantity; I haven't calculated any sale."
            )
        elif qty > held and english:
            issue = (
                f"You're asking to sell {num(float(qty), 4)} {company.ticker} shares, "
                f"but you hold {num(float(held), 4)}. Confirm the quantity; I haven't calculated a different sale."
            )
        elif english and re.search(r"(?i)comisi[oó]n|comisiones|gastos|fees?\b", question):
            issue = (
                "You mentioned fees or costs: confirm the sale amount and its currency. "
                "I haven't calculated a tax figure that ignores them."
            )
        elif qty <= 0:
            issue = (
                "Para estimar el IRPF de una venta, la cantidad tiene que ser mayor que 0: "
                f"tienes {_fmt_number_es(float(held), 4)} acciones de {company.ticker}. "
                "Confirma la cantidad; no he calculado ninguna venta."
            )
        elif qty > held:
            issue = (
                f"Pides vender {_fmt_number_es(float(qty), 4)} acciones de {company.ticker}, "
                f"pero tienes {_fmt_number_es(float(held), 4)}. Confirma la cantidad; no he calculado otra venta."
            )
        elif re.search(r"(?i)comisi[oó]n|comisiones|gastos|fees?\b", question):
            issue = "Has indicado comisiones o gastos: confirma el importe de venta y su divisa. No he calculado una cuota ignorándolos."
        if issue:
            return ChatResponse(
                answer=issue, sources=[], model="deterministic", prompt_version=_SALE_TAX_PROMPT_VERSION,
                confidence=0, llm_trace=trace,
            )
        share = qty / held
        qty_text = num(float(qty), 4)
        what = (
            f"todas tus {qty_text} acciones de {company.ticker}" if qty == held
            else f"{qty_text} de tus {_fmt_number_es(float(held), 4)} acciones de {company.ticker}"
        )
        if english:
            what = (
                f"all your {qty_text} {company.ticker} shares" if qty == held
                else f"{qty_text} of your {num(float(held), 4)} {company.ticker} shares"
            )
        source = self._source_entry(
            "position", pos.id, f"{'Position' if english else 'Posición'} {company.ticker}",
            url="/portfolio", as_of=str(pos.as_of),
        )
        today = local_today()
        fifo = simulate_fifo_sale(
            db, tenant_id=tenant_id, company_id=company.id, quantity=qty, held_quantity=held, sale_date=today,
        )
        rule = declared_repurchase_rule(company.exchange)
        trace["wash_sale_rule"] = rule
        if rule is None and fifo is None:
            return ChatResponse(
                answer=("I can't reliably estimate this sale for IRPF without confirming the listing market and FIFO lots."
                        if english else "No puedo estimar el IRPF de esta venta con fiabilidad sin confirmar el mercado de cotización y los lotes FIFO."),
                sources=[source], model="deterministic", prompt_version=_SALE_TAX_PROMPT_VERSION,
                confidence=0, llm_trace=trace,
            )
        value_base = pos.market_value_base if (pos.base_currency or "EUR") == "EUR" else None
        # Criterio del informe fiscal (DGT V0152-26): coste nativo de los lotes
        # al cambio de la VENTA. Sin precio dado, el cambio es el implícito del
        # valor guardado (valor en euros / valor en divisa).
        from app.valuation.currency import canonical_currency_code

        # Sin .upper(): «GBp» (peniques) en mayúsculas es «GBP» y deja de
        # coincidir con la divisa de los lotes, que se costeaban entonces al
        # cambio de la compra (cifra distinta de la del informe fiscal).
        sale_ccy = canonical_currency_code(pos.currency or company.currency or "EUR")
        native_value = pos.market_value_native if pos.market_value_native is not None else pos.market_value
        sale_rate: Decimal | None = None
        if sale_ccy == "EUR":
            sale_rate = Decimal("1")
        elif value_base is not None and native_value:
            sale_rate = Decimal(value_base) / Decimal(native_value)
        explicit_sale = parse_sale_price(parse_q)
        if explicit_sale is not None:
            from app.services.portfolio_fx_service import PortfolioFXService
            from app.services.tax_report_service import MAX_FX_AGE_DAYS, _rate_not_older_than

            price, currency = explicit_sale
            currency = currency or pos.currency or company.currency or "EUR"
            fx_table = PortfolioFXService().fx_table(
                db, currencies={currency}, base_currency="EUR", as_of_max=today,
            ) if currency != "EUR" else {}
            rate = _rate_not_older_than(
                fx_table, quote_currency=currency, base_currency="EUR", as_of=today,
                max_age_days=MAX_FX_AGE_DAYS,
            )
            if rate is None:
                return ChatResponse(
                    answer=(
                        f"You gave a sale price in {currency}, but today's exchange rate is missing to calculate "
                        "the IRPF in euros. I haven't used the saved value of the position."
                    ) if english else f"Has indicado un precio de venta en {currency}, pero falta el tipo de cambio de hoy para calcular el IRPF en euros. No he usado el valor guardado de la posición.",
                    sources=[source], model="deterministic", prompt_version=_SALE_TAX_PROMPT_VERSION,
                    confidence=0, llm_trace=trace,
                )
            value_base = price * held * rate
            sale_ccy, sale_rate = canonical_currency_code(currency), rate
            trace["sale_price_source"] = "usuario"
            # Precio en otra divisa que el valor («AAPL a 150 €»): como en el
            # informe fiscal, la ganancia va en la divisa del valor y se pasa a
            # euros al cambio de la venta, así que el coste nativo va al cambio
            # de HOY de esa divisa (antes, al de la compra).
            from app.valuation.currency import normalize_currency

            pos_ccy = canonical_currency_code(pos.currency or company.currency or "EUR")
            pos_major = normalize_currency(pos_ccy)[0]
            if pos_major not in {normalize_currency(sale_ccy)[0], "EUR"}:
                pos_rate = _rate_not_older_than(
                    PortfolioFXService().fx_table(
                        db, currencies={pos_ccy}, base_currency="EUR", as_of_max=today,
                    ),
                    quote_currency=pos_ccy, base_currency="EUR", as_of=today,
                    max_age_days=MAX_FX_AGE_DAYS,
                )
                if pos_rate is not None:
                    sale_ccy, sale_rate = pos_ccy, pos_rate
        fifo_cost = fifo.cost_eur_dgt(sale_ccy, sale_rate) if fifo is not None else None
        avg_cost = pos.cost_basis_base if (pos.base_currency or "EUR") == "EUR" else None
        trace["method"] = "fifo" if fifo_cost is not None else "average_cost"
        if value_base is None or (fifo_cost is None and avg_cost is None):
            native_value = pos.market_value_native if pos.market_value_native is not None else pos.market_value
            # average_cost 0 es el default de la columna: coste desconocido.
            avg_known = pos.average_cost is not None and pos.average_cost > 0
            native_cost = (
                pos.cost_basis_native if pos.cost_basis_native is not None
                else (Decimal(pos.average_cost) * held if avg_known else None)
            )
            ccy = _currency_display(pos.currency)
            avg_text = (
                f"a un coste medio de {_fmt_money_es(float(pos.average_cost))} {ccy}"
                if avg_known
                else "sin coste medio guardado"
            )
            answer = (
                f"Tengo tu posición: {_fmt_number_es(float(held), 4)} acciones de {company.ticker} "
                f"{avg_text}. "
                "Pero no puedo estimarte el IRPF en euros: falta "
                + ("el valor actual en euros" if value_base is None and (fifo_cost is not None or avg_cost is not None)
                   else "el coste en euros (tipo de cambio de la fecha de compra)")
                + " de la posición, y Hacienda calcula la ganancia en euros."
            )
            if native_value is not None and native_cost:
                diff = (Decimal(native_value) - Decimal(native_cost)) * share
                kind = "ganancia" if diff >= 0 else "pérdida"
                answer += (
                    f" En {ccy} y a coste medio, vender {what} te daría una {kind} de "
                    f"{_fmt_money_es(float(abs(diff)))} {ccy}."
                )
            answer += " Cuando la cartera tenga el coste en euros, te lo calculo con los tramos del ahorro."
            if english:
                answer = (
                    f"I have your position: {num(float(held), 4)} {company.ticker} shares "
                    + (f"at an average cost of {money(float(pos.average_cost))} {ccy}" if avg_known
                       else "with no saved average cost")
                    + ". But I can't estimate the IRPF in euros: the position's "
                    + ("current value in euros" if value_base is None and (fifo_cost is not None or avg_cost is not None)
                       else "cost in euros (exchange rate on the purchase date)")
                    + " is missing, and the Spanish tax office calculates the gain in euros."
                )
                if native_value is not None and native_cost:
                    diff = (Decimal(native_value) - Decimal(native_cost)) * share
                    answer += (
                        f" In {ccy} and at average cost, selling {what} would give you a "
                        f"{'gain' if diff >= 0 else 'loss'} of {money(float(abs(diff)))} {ccy}."
                    )
                answer += " Once the portfolio has the cost in euros, I'll calculate it with the savings income brackets."
            return ChatResponse(
                answer=answer,
                sources=[source],
                model="deterministic",
                prompt_version=_SALE_TAX_PROMPT_VERSION,
                confidence=0,
                llm_trace=trace,
            )
        value = Decimal(value_base) * share
        if fifo is not None and fifo_cost is not None:
            cost = fifo_cost
            lot_texts = [
                f"{fdate(lot.trade_date.isoformat() if lot.trade_date else None)}, "
                f"{num(float(lot.quantity), 4)} {'shares' if english else 'acciones'}, "
                # nosemgrep: gerarai-money-none-to-zero -- lote FIFO ya casado: con fifo_cost conocido cada lote tiene coste; solo es texto
                f"{'cost' if english else 'coste'} {money(float(lot.cost_eur_dgt(sale_ccy, sale_rate) or 0))} €"
                for lot in fifo.lots
            ]
            method = (
                "FIFO method, required for IRPF (art. 37.2 LIRPF): the oldest shares are sold first. "
                "Lots sold: " + "; ".join(lot_texts) + "."
            ) if english else (
                "Método FIFO, obligatorio en IRPF (art. 37.2 LIRPF): salen primero las acciones más antiguas. "
                "Lotes vendidos: " + "; ".join(lot_texts) + "."
            )
        else:
            # nosemgrep: gerarai-money-none-to-zero -- aqui avg_cost es conocido: la rama de arriba (avg_known/fifo_cost None) ya respondio sin cifra
            cost = Decimal(avg_cost or 0) * share
            method = (
                "Note: there is no lot history, so this estimate uses the average cost and may differ from FIFO. "
                "The tax office requires FIFO (art. 37.2 LIRPF): record your purchases in Portfolio and "
                "I'll calculate it by lot."
            ) if english else (
                "Ojo: sin historial de lotes; estimación con coste medio, puede diferir de FIFO. "
                "Hacienda exige FIFO (art. 37.2 LIRPF): registra tus compras en Cartera y te lo calculo por lotes."
            )
        gain = value - cost
        year = today.year
        head = (
            f"Si vendieras hoy {what} (datos a {_fmt_date_es(pos.as_of.isoformat())}): "
            f"valor {_fmt_money_es(float(value))} €, coste {_fmt_money_es(float(cost))} €"
        )
        if explicit_sale is not None:
            head += f" (precio de venta indicado: {_price_display(explicit_sale[0], currency)})"
        scale_label = _savings_scale_label(year)
        if gain > 0:
            tax = calculate_savings_tax(gain, year)
            rate = (tax / gain * 100) if gain else Decimal("0")
            answer = (
                f"{head}, ganancia de {_fmt_money_es(float(gain))} €. "
                f"IRPF estimado: {_fmt_money_es(float(tax))} € (un {_fmt_number_es(float(rate), 1)} % "
                f"de la ganancia, {scale_label}: 19 % hasta 6.000 €, 21 % hasta 50.000 €…). "
                "Lo calculo como si fuera tu única operación del año: si ya tienes otras ganancias, "
                "el tramo sube, y las pérdidas del año lo compensan."
            )
        else:
            loss = -gain
            answer = f"{head}, pérdida de {_fmt_money_es(float(loss))} €. No pagarías IRPF por esta venta."
            if rule is None or fifo is None or fifo_cost is None:
                answer += " No puedo confirmar si la pérdida se puede compensar sin clasificar el mercado y verificar los lotes FIFO."
            elif fifo.blocking_qty > 0:
                label = self._repurchase_window_label(rule)
                blocked = loss * fifo.blocking_qty / qty
                dates = ", ".join(_fmt_date_es(d.isoformat()) for d in fifo.blocking_dates)
                trace["wash_sale_blocked_qty"] = float(fifo.blocking_qty)
                answer += (
                    f" Pero ojo con la {label}: compraste {company.ticker} el {dates} "
                    f"y esas {_fmt_number_es(float(fifo.blocking_qty), 4)} acciones siguen en cartera tras la venta, "
                    f"así que {_fmt_money_es(float(blocked))} € de la pérdida no se pueden compensar ahora: "
                    "se aplazan hasta que vendas esas acciones."
                )
                if fifo.blocking_qty < qty:
                    answer += (
                        f" El resto, {_fmt_money_es(float(loss - blocked))} €, sí compensa otras ganancias del año."
                    )
            else:
                deadline = _fmt_date_es(repurchase_deadline(today, rule).isoformat())
                answer += (
                    " La pérdida podría compensar otras ganancias del año si no recompras "
                    f"{company.ticker} hasta el {deadline}, inclusive ({self._repurchase_window_label(rule)})."
                )
        if english:
            answer = self._sale_gain_text_en(
                what, pos.as_of.isoformat(), value, cost, gain, year, company.ticker, today, fifo,
                fifo_cost, qty, price_text=(
                    _price_display_en(explicit_sale[0], currency) if explicit_sale is not None else None
                ),
            )
            answer += f" {method} It's an estimate, not tax advice; the details are in Taxes."
        else:
            answer += f" {method} Es una estimación, no asesoría fiscal; el detalle está en Fiscal."
        return ChatResponse(
            answer=answer,
            sources=[source],
            model="deterministic",
            prompt_version=_SALE_TAX_PROMPT_VERSION,
            confidence=0,
            llm_trace=trace,
        )

    def _sale_gain_text_en(
        self, what, as_of, value, cost, gain, year, ticker, today, fifo, fifo_cost, qty, price_text,
    ) -> str:
        """Cifras de _sale_tax_answer en inglés (mismo cálculo, mismo orden de frases)."""
        from app.services.sale_simulation import repurchase_deadline
        from app.services.tax_irpf_filing import calculate_savings_tax

        head = (
            f"If you sold {what} today (data as of {_fmt_date_en(as_of)}): "
            f"value {_fmt_money_en(float(value))} €, cost {_fmt_money_en(float(cost))} €"
        )
        if price_text is not None:
            head += f" (sale price given: {price_text})"
        scale = (
            f"{year} savings income scale" if year <= 2025
            else f"2025 savings income scale (the latest verified; the {year} one isn't confirmed)"
        )
        if gain > 0:
            tax = calculate_savings_tax(gain, year)
            rate = (tax / gain * 100) if gain else Decimal("0")
            return (
                f"{head}, a gain of {_fmt_money_en(float(gain))} €. "
                f"Estimated IRPF (Spanish income tax): {_fmt_money_en(float(tax))} € ({_fmt_number_en(float(rate), 1)}% "
                f"of the gain, {scale}: 19% up to 6,000 €, 21% up to 50,000 €…). "
                "I calculate it as if it were your only sale this year: if you already have other gains, "
                "the bracket goes up, and this year's losses offset it."
            )
        loss = -gain
        answer = f"{head}, a loss of {_fmt_money_en(float(loss))} €. You wouldn't pay IRPF on this sale."
        rule = fifo.wash_sale_rule if fifo else None
        if rule is None or fifo_cost is None:
            answer += " I can't confirm whether the loss can be offset without verifying the listing market and FIFO lots."
        elif fifo.blocking_qty > 0:
            label = self._repurchase_window_label(rule, english=True)
            blocked = loss * fifo.blocking_qty / qty
            dates = ", ".join(_fmt_date_en(d.isoformat()) for d in fifo.blocking_dates)
            answer += (
                f" But watch the {label}: you bought {ticker} on {dates} "
                f"and those {_fmt_number_en(float(fifo.blocking_qty), 4)} shares stay in the portfolio after the sale, "
                f"so {_fmt_money_en(float(blocked))} € of the loss can't be offset now: "
                "it's deferred until you sell those shares."
            )
            if fifo.blocking_qty < qty:
                answer += f" The rest, {_fmt_money_en(float(loss - blocked))} €, does offset other gains this year."
        else:
            answer += (
                f" The loss could offset other gains this year if you don't buy {ticker} back "
                f"through {_fmt_date_en(repurchase_deadline(today, rule).isoformat())}, inclusive ({self._repurchase_window_label(rule, english=True)})."
            )
        return answer

    def _deterministic_answer(
        self, db: Session, question: str, scope: str, ticker: str | None,
        *, read_positions: Callable[[], list[Position]] | None = None,
    ) -> ChatResponse:
        company = self._resolve_company(db, question, scope, ticker)
        # El cerebro es SOLO LECTURA: la memoria se recupera, nunca se escribe
        # desde el chat (maybe_write_from_chat quedó retirado).
        retrieved_memory = self.memory.retrieve(db, question, company, scope=scope, limit=6)
        recent_sessions = self._recent_sessions(db, company)

        # Doctrina de la biblioteca (cartas Buffett/Numantia/...): contexto para
        # preguntas generales o de doctrina, NUNCA fuente visible de una ficha de
        # empresa. Antes se recuperaba siempre y la seccion "inferences" citaba
        # cada chunk, asi que una respuesta sobre ASTS salia con "Fuentes:
        # Numantia Patrimonio - Carta 2020" sin relacion alguna con ASTS.
        vector_chat = os.getenv("CAVAAI_ENABLE_VECTOR_CHAT") == "1"
        # Diagnostico de recuperacion (A20): que patas se omitieron/fallaron
        # viaja en llm_trace y como riesgo visible; antes se tiraba y la
        # respuesta legacy parecia la busqueda completa.
        retrieval_diagnostics: dict = {}
        # Con el vectorial apagado (kill-switch legacy) la doctrina llega por
        # texto SQL (lexical_fallback). En una pregunta general (sin empresa)
        # se busca siempre: exigir palabras como
        # "cartas" o "Buffett" dejaba fuera "¿qué es el margen de seguridad?" o
        # "¿cuánto ha rentado Numantia?" aunque la biblioteca lo tuviera. El
        # umbral lexico (dos terminos juntos, una frase o una entidad) evita
        # traer fragmentos a un "hola".
        library_context = (
            retrieve_library_context(
                db,
                question,
                vector=vector_chat,
                enable_v2_with_legacy_off=True,
                lexical_fallback=True,
                diagnostics=retrieval_diagnostics,
            )
            if company is None or _is_doctrine_question(question or "")
            else []
        )
        library_lines = [
            f"- Investment doctrine, not a company fact: {item['text']} "
            f"[knowledge_chunk:{item['id']}]" for item in library_context
        ]
        sources: list[dict] = [self._fill_internal_url(item) for item in library_context]
        proposed_actions: list[str] = []
        proposed_action_targets: list[ProposedActionTarget] = []

        if company:
            thesis = self._latest_thesis(db, company)
            withheld_reason = thesis_withheld_reason(db, thesis) if thesis else None
            sections = [] if withheld_reason else self._sections(db, thesis)
            facts = self._key_facts(db, company)
            claims = self._claims(db, company, thesis)
            news = self._recent_news(db, company)
            db_chunks = self._document_chunks(db, company, question)
            rag_chunks = self._rag_chunks(db, question, company, diagnostics=retrieval_diagnostics)
            # Notas, informes y tesis propias que el usuario subio con este
            # ticker: antes el chat de empresa no las leia nunca.
            seen_library = {item["id"] for item in library_context}
            own_documents = [
                item for item in company_library_context(db, company, question)
                if item["id"] not in seen_library
            ]
            sources.extend(self._fill_internal_url(item) for item in own_documents)
            own_document_lines = [
                (
                    f"- User's own document about {company.ticker} ({item['title']}), "
                    f"not official data: {' '.join(str(item['text']).split())[:700]} "
                    if _english()
                    else f"- Documento propio del usuario sobre {company.ticker} ({item['title']}), "
                    f"no es un dato oficial: {' '.join(str(item['text']).split())[:700]} "
                )
                + f"[knowledge_chunk:{item['id']}]"
                for item in own_documents
            ]
            evidence_suggestions = list(
                db.scalars(
                    select(EvidenceSuggestion)
                    .where(
                        EvidenceSuggestion.company_id == company.id,
                        EvidenceSuggestion.status == "pending",
                    )
                    .order_by(
                        desc(EvidenceSuggestion.confidence),
                        desc(EvidenceSuggestion.created_at),
                    )
                    .limit(6)
                ).all()
            )

            if thesis:
                sources.append(
                    self._source_entry(
                        "thesis_version",
                        thesis.id,
                        f"Tesis {company.ticker} v{thesis.version}",
                        ticker=company.ticker,
                        # El LLM ve este campo y lo copia en la respuesta:
                        # siempre la etiqueta en castellano, nunca el enum.
                        status=_THESIS_STATUS_ES.get(
                            (thesis.status or "").strip(), thesis.status
                        ),
                    )
                )
            for section in sections:
                sources.append(
                    self._source_entry(
                        "thesis_section",
                        section.id,
                        section.title,
                        ticker=company.ticker,
                        section_key=section.section_key,
                        confidence=_decimal_to_float(section.confidence),
                    )
                )
            for fact in facts:
                sources.append(
                    self._source_entry(
                        "financial_fact",
                        fact.id,
                        f"{_METRIC_LABELS_ES.get(fact.metric, fact.metric)} "
                        f"({_fmt_period_es(fact.period, fact.fiscal_year, fact.fiscal_quarter)})",
                        ticker=company.ticker,
                        metric=fact.metric,
                        fiscal_year=fact.fiscal_year,
                        value=_decimal_to_float(fact.value),
                        unit=fact.unit,
                        source_type=fact.source_type,
                        source_tier=source_tier_key(fact.source_type),
                        confidence=_decimal_to_float(fact.confidence),
                    )
                )
            for claim in claims:
                sources.append(
                    self._source_entry(
                        "claim",
                        claim.id,
                        _short(claim.statement, 120),
                        ticker=company.ticker,
                        status=claim.status,
                        materiality_score=claim.materiality_score,
                        confidence=_decimal_to_float(claim.confidence),
                    )
                )
                for evidence in claim.evidence[:2]:
                    sources.append(
                        self._source_entry(
                            "claim_evidence",
                            evidence.id,
                            _human_evidence_title(evidence.summary),
                            ticker=company.ticker,
                            claim_id=claim.id,
                            evidence_type=evidence.evidence_type,
                            document_id=evidence.document_id,
                            document_chunk_id=evidence.document_chunk_id,
                            source_tier=evidence.source_tier,
                            confidence=_decimal_to_float(evidence.confidence),
                        )
                    )
            for chunk, document, passage in db_chunks:
                sources.append(
                    self._source_entry(
                        "document_chunk",
                        chunk.id,
                        document.title,
                        document_id=document.id,
                        source_type=document.source_type,
                        source_tier=source_tier_key(document.source_type),
                        url=document.source_url,
                        # El pasaje que responde (hasta ~900 car.), no los
                        # 240 primeros caracteres del fragmento.
                        text=passage,
                    )
                )
            for chunk in rag_chunks:
                sources.append(
                    self._source_entry(
                        "rag_chunk",
                        chunk.get("point_id"),
                        chunk.get("title") or ("Indexed document fragment" if _english() else "Fragmento de documento indexado"),
                        document_id=chunk.get("document_id"),
                        knowledge_document_id=chunk.get("knowledge_document_id"),
                        collection_id=chunk.get("collection_id"),
                        page_number=chunk.get("page_number"),
                        chunk_index=chunk.get("chunk_index"),
                        entity_id=chunk.get("entity_id"),
                        source_type=chunk.get("source_type"),
                        source_tier=source_tier_key(chunk.get("source_type")),
                        score=chunk.get("score"),
                        url=chunk.get("url"),
                        text=_short(chunk.get("text", ""), 240),
                    )
                )
            latest_price = db.scalars(
                select(MarketPrice)
                .where(MarketPrice.company_id == company.id)
                .where(MarketPrice.date <= date.today())
                .order_by(desc(MarketPrice.date))
                .limit(1)
            ).first()
            price_line: str | None = None
            if latest_price is not None:
                # adj_close NULL = spot sin ajustar por splits/dividendos
                # (p. ej. intraday): se distingue de cierre diario y se
                # declara el proveedor. Fechas futuras excluidas: una barra
                # de manana no es cotizacion actual.
                adjusted = latest_price.adj_close is not None
                value = latest_price.adj_close if adjusted else latest_price.close
                kind = "cierre ajustado" if adjusted else "spot"
                # La unidad del precio la declara la fuente (quote_currency):
                # Londres cotiza en peniques (GBX) y rotular 4.200 peniques
                # como "GBP" inflaba x100 el precio visible. Sin unidad
                # verificable no se muestra cifra con una divisa supuesta
                # (misma regla que el bloque de watchlist).
                from app.services.price_units import listing_price

                listed = listing_price(
                    Decimal(str(value)),
                    quote_currency=latest_price.quote_currency,
                    company=company,
                )
                shown_value: Decimal | None = listed[0] if listed is not None else None
                shown_ccy: str | None = listed[1] if listed is not None else None
                if shown_value is not None:
                    price_line = (
                        f"{company.ticker} cotiza a "
                        f"{_price_display(shown_value, shown_ccy)} "
                        f"({kind} del {_fmt_date_es(latest_price.date.isoformat())}, "
                        f"fuente {latest_price.source})."
                    )
                    if _english():
                        from app.services.chat_company_en import price_line_en

                        price_line = price_line_en(
                            company.ticker, shown_value, shown_ccy, adjusted=adjusted,
                            day=latest_price.date.isoformat(), source=latest_price.source,
                        )
                else:
                    price_line = (
                        f"{company.ticker} tiene un precio guardado sin unidad verificable "
                        f"({kind} del {_fmt_date_es(latest_price.date.isoformat())}, "
                        f"fuente {latest_price.source}); no lo muestro con una divisa supuesta."
                    )
                    if _english():
                        price_line = (
                            f"{company.ticker} has a saved price without a verifiable unit "
                            f"(quote {kind} from {latest_price.date.isoformat()}, "
                            f"source {latest_price.source}); I will not show it with an assumed currency."
                        )
                sources.append(
                    self._source_entry(
                        "market_price",
                        latest_price.id,
                        (
                            f"{company.ticker} {_price_display(shown_value, shown_ccy)} "
                            f"({kind} {latest_price.date.isoformat()}, {latest_price.source})"
                            if shown_value is not None
                            else f"{company.ticker} precio sin unidad verificable "
                            f"({kind} {latest_price.date.isoformat()}, {latest_price.source})"
                        ),
                        date=latest_price.date.isoformat(),
                        text=price_line,
                        price=str(value),
                        currency=shown_ccy,
                        adjusted=adjusted,
                    )
                )
            # Cap canónica en solo lectura (A20): la misma selección que
            # ficha/watchlist/screener (reportado primero; reportado viejo
            # >30 días cede ante derivado más reciente). Antes ordenaba por
            # fiscal_year/created_at y el Cerebro enseñaba otra cifra.
            from app.services.derived_market_cap_service import canonical_cap_fact_readonly

            market_cap_fact = canonical_cap_fact_readonly(db, company)
            if market_cap_fact is not None:
                sources.append(
                    self._source_entry(
                        "financial_fact",
                        market_cap_fact.id,
                        f"{_METRIC_LABELS_ES['market_cap']} {market_cap_fact.period}",
                        ticker=company.ticker,
                        metric=market_cap_fact.metric,
                        value=_decimal_to_float(market_cap_fact.value),
                        unit=market_cap_fact.unit,
                        source_type=market_cap_fact.source_type,
                        source_tier=source_tier_key(market_cap_fact.source_type),
                        confidence=_decimal_to_float(market_cap_fact.confidence),
                    )
                )
            for event in news:
                sources.append(
                    self._source_entry(
                        "news_event",
                        event.id,
                        event.title,
                        ticker=company.ticker,
                        event_type=event.event_type,
                        materiality_score=event.materiality_score,
                        impact_direction=event.impact_direction,
                        requires_update=event.requires_update,
                    )
                )

            for retrieved in retrieved_memory:
                sources.append(
                    self._source_entry(
                        "memory_item",
                        retrieved.item.id,
                        _short(retrieved.item.content, 140),
                        memory_type=retrieved.item.memory_type,
                        importance=retrieved.item.importance,
                        score=retrieved.score,
                        reason=retrieved.reason,
                    )
                )
            en = _english()
            # Cada acción propuesta lleva su destino ejecutable junto a la
            # etiqueta: la página de tesis (generar), la ficha en la vista de
            # tesis (afirmaciones) o el feed de noticias del ticker. Ingerir
            # hechos SEC/FMP no tiene destino en la UI (es trabajo de
            # backoffice, no un formulario): se muestra como texto, sin botón.
            ticker_path = quote(company.ticker, safe="")
            if not thesis:
                label = (
                    f"Create the first thesis for {company.ticker}" if en
                    else f"Crear la primera tesis para {company.ticker}"
                )
                proposed_actions.append(label)
                proposed_action_targets.append(
                    ProposedActionTarget(label=label, href=f"/research/{ticker_path}/tesis")
                )
            if any(claim.status in {"unverified", "contradicted"} for claim in claims):
                label = (
                    "Review unverified or contradicted claims" if en
                    else "Revisar afirmaciones no verificadas o contradichas"
                )
                proposed_actions.append(label)
                proposed_action_targets.append(
                    ProposedActionTarget(label=label, href=f"/research/{ticker_path}?view=tesis")
                )
            if any(event.requires_update for event in news):
                label = (
                    "Review thesis changes from material news" if en
                    else "Revisar cambios de tesis por noticias materiales"
                )
                proposed_actions.append(label)
                proposed_action_targets.append(
                    ProposedActionTarget(label=label, href=f"/research/news?ticker={ticker_path}")
                )
            if not facts:
                if en:
                    proposed_actions.append(
                        "Ingest SEC/FMP financial facts before drawing quantitative conclusions"
                        if files_with_sec(company)
                        else f"Ingest financial facts from FMP or {company.ticker}'s reports "
                        "(the SEC does not cover that market) before drawing quantitative conclusions"
                    )
                else:
                    proposed_actions.append(
                        "Ingerir hechos financieros SEC/FMP antes de sacar conclusiones cuantitativas"
                        if files_with_sec(company)
                        else f"Ingerir hechos financieros de FMP o de los informes de {company.ticker} "
                        "(la SEC no cubre ese mercado) antes de sacar conclusiones cuantitativas"
                    )

            facts_text = (
                "\n".join(
                    f"- {fact.metric}: {_decimal_to_float(fact.value)} {fact.unit} "
                    f"({fact.period}, {source_tier_key(fact.source_type)}) "
                    f"[financial_fact:{fact.id}]"
                    for fact in facts[:5]
                )
                or _section_text("no_facts", en)
            )
            calculations_text = _section_text("no_new_calc" if facts else "calc_blocked", en)
            assumptions_text = (
                "\n".join(
                    f"- {_short(item.item.content, 180)} "
                    f"[memory_item:{item.item.id}]"
                    for item in retrieved_memory[:3]
                )
                or _section_text("no_memory", en)
            )
            claim_lines = [
                f"- [{claim.status}] {_short(claim.statement, 180)} "
                f"[claim:{claim.id}]"
                for claim in claims[:5]
                if claim.status != "supported"
            ]
            unverified_text = "\n".join(claim_lines) or _section_text("no_unverified", en)
            if en:
                from app.services.chat_company_en import thesis_section_text_en

                thesis_text = thesis_section_text_en(company.ticker, thesis, withheld_reason)
            else:
                thesis_text = (
                    f"{archived_thesis_notice(thesis, withheld_reason)} "
                    f"[thesis_version:{thesis.id}]"
                    if thesis and withheld_reason
                    else f"Tesis {company.ticker} v{thesis.version}: `{thesis.status}` con rating `{thesis.rating}`. "
                    f"Valor esperado={_decimal_to_float(thesis.expected_value)} frente a precio actual={_decimal_to_float(thesis.current_price)}. "
                    f"[thesis_version:{thesis.id}]"
                    if thesis
                    else f"Aun no hay tesis almacenada para {company.ticker}."
                )
            rag_evidence_lines = [
                f"- {_short(chunk.get('text', ''), 180)} "
                f"({chunk.get('source_type') or 'indexed'}) "
                f"[rag_chunk:{chunk.get('point_id')}]"
                for chunk in rag_chunks[:3]
                if chunk.get("point_id") and chunk.get("text")
            ] + library_lines
            db_evidence_lines = [
                f"- {_short(passage, 180)} ({document.source_type}) "
                f"[document_chunk:{chunk.id}]"
                for chunk, document, passage in db_chunks[:3]
            ]
            news_lines = [
                f"- {event.title} [{event.impact_direction}, materiality {event.materiality_score}] "
                f"[news_event:{event.id}]"
                for event in news[:3]
            ]
            contradiction_claims = [
                claim
                for claim in claims
                if claim.status in {"contradicted", "superseded", "stale"}
            ]
            contradictions_text = (
                "\n".join(
                    f"- [{claim.status}] {_short(claim.statement, 180)} "
                    f"[claim:{claim.id}]"
                    for claim in contradiction_claims
                )
                or _section_text("no_contradictions", en)
            )
            found_metrics = {fact.metric for fact in facts}
            missing_metrics = [
                metric for metric in KEY_FACT_METRICS if metric not in found_metrics
            ]
            insufficient_text = (
                _section_text("missing_inputs", en).format(metrics=", ".join(missing_metrics))
                if missing_metrics
                else _section_text("no_missing_inputs", en)
            )
            conclusion_text = _section_text(
                "review_thesis"
                if contradiction_claims or any(event.requires_update for event in news)
                else "keep_monitoring",
                en,
            )

            # La respuesta VISIBLE es prosa natural en castellano (pedido de
            # Nico 2026-10-17: "que sea lectura natural y en castellano"). El
            # volcado estructurado con citas no desaparece: sigue en
            # `sections`, que el frontend muestra plegado, y es el contexto
            # que verifica la sintesis LLM.
            margin_line = None
            if _COMPANY_CHEAP_RE.search(question or "") and not _PURCHASE_PICK_RE.search(
                question or ""
            ):
                margin_line = _company_margin_answer(db, company)
            answer = _natural_company_answer(
                company=company,
                facts=facts,
                thesis=thesis,
                news=news,
                missing_metrics=missing_metrics,
                claims=claims,
                contradiction_claims=contradiction_claims,
                price_line=price_line,
                memory_notes=[item.item.content for item in retrieved_memory[:3]],
                market_cap_fact=market_cap_fact,
                question=question,
                thesis_withheld=withheld_reason,
                margin_line=margin_line,
                thesis_drift_items=_thesis_drift_items(db, thesis, withheld_reason),
            )

            holding_sources, holding_lines, holding_citations = self._holding_context(db, company, read_positions=read_positions)
            sources.extend(holding_sources)
            if holding_lines:
                # El degradado también la ve: la prosa visible la lleva.
                answer = f"{answer}\n\n" + "\n".join(
                    re.sub(r" \[(?:position|risk_event):[^\]]+\]$", "", line).removeprefix("- ")
                    for line in holding_lines
                )
            sections = [
                {
                    "key": "facts",
                    "body": "\n".join([facts_text, *news_lines, *holding_lines]),
                    "citations": [
                        *(f"financial_fact:{fact.id}" for fact in facts[:5]),
                        *([f"financial_fact:{market_cap_fact.id}"] if market_cap_fact is not None else []),
                        # Las líneas de noticias van en el cuerpo con su
                        # [news_event:id]: sin la cita aquí, la síntesis
                        # rechazaba citarlas («outside baseline citations»)
                        # y la respuesta degradaba a la determinista.
                        *(f"news_event:{event.id}" for event in news[:3]),
                        *holding_citations,
                    ],
                },
                {
                    "key": "calculations",
                    "body": calculations_text,
                    "citations": [
                        f"financial_fact:{fact.id}" for fact in facts[:5]
                    ],
                },
                {
                    "key": "user_hypotheses",
                    "body": assumptions_text,
                    "citations": [
                        f"memory_item:{item.item.id}"
                        for item in retrieved_memory[:3]
                    ],
                },
                {
                    "key": "unverified_claims",
                    "body": unverified_text,
                    "citations": [
                        f"claim:{claim.id}"
                        for claim in claims[:5]
                        if claim.status != "supported"
                    ],
                },
                {
                    "key": "inferences",
                    "body": "\n".join(
                        [thesis_text, *db_evidence_lines, *rag_evidence_lines, *own_document_lines]
                    )
                    if (rag_evidence_lines or db_evidence_lines or own_document_lines)
                    else thesis_text,
                    "citations": [
                        *([f"thesis_version:{thesis.id}"] if thesis else []),
                        # Igual que noticias en facts: los pasajes de BD van
                        # en el cuerpo con [document_chunk:id] y su cita
                        # debe estar declarada para que la síntesis la acepte.
                        *[f"document_chunk:{chunk.id}" for chunk, _document, _passage in db_chunks[:3]],
                        *[f"knowledge_chunk:{item['id']}" for item in library_context],
                        *[f"knowledge_chunk:{item['id']}" for item in own_documents],
                        *[
                            f"rag_chunk:{chunk.get('point_id')}"
                            for chunk in rag_chunks[:3]
                            if chunk.get("point_id") and chunk.get("text")
                        ],
                    ],
                },
                {
                    "key": "contradictions",
                    "body": contradictions_text,
                    "citations": [
                        f"claim:{claim.id}" for claim in contradiction_claims
                    ],
                },
                {
                    "key": "insufficient_data",
                    "body": insufficient_text,
                    "citations": [],
                },
                {
                    "key": "conclusion",
                    "body": conclusion_text,
                    "citations": [
                        *[
                            f"claim:{claim.id}"
                            for claim in contradiction_claims
                        ],
                        *[
                            f"news_event:{event.id}"
                            for event in news
                            if event.requires_update
                        ],
                    ],
                },
            ]

            sources = _prune_sources(sources, sections, answer)
            # Los destinos se deduplican por etiqueta en el mismo orden que las
            # acciones: una etiqueta, un destino.
            deduped_actions = list(dict.fromkeys(proposed_actions))
            deduped_targets = _dedupe_targets_by_label(proposed_action_targets)
            response = ChatResponse(
                answer=answer,
                sections=sections,
                sources=sources,
                blocked=not thesis or not sources,
                proposed_actions=deduped_actions,
                proposed_action_targets=deduped_targets,
                evidence_suggestions=[
                    {
                        "id": suggestion.id,
                        "statement": suggestion.statement,
                        "relation": suggestion.relation,
                        "suggestion_type": suggestion.suggestion_type,
                        "confidence": float(suggestion.confidence),
                        "suggested_claim_id": suggestion.suggested_claim_id,
                        "document_chunk_id": suggestion.document_chunk_id,
                    }
                    for suggestion in evidence_suggestions
                ],
                prompt_version="source-aware-synthesis-v1",
                model="deterministic",
            )
            # Confianza del baseline determinista: sin ella los retornos que no
            # pasan por síntesis (plazo agotado, fast-path Jev) salían con
            # confidence=0 aunque la respuesta tuviera fuentes. La síntesis la
            # sobrescribe en el camino normal.
            response.confidence = ChatSynthesisService._baseline_confidence(response)
            _attach_retrieval_diagnostics(response, retrieval_diagnostics)
            return response

        portfolio_memories = [retrieved.item for retrieved in retrieved_memory]
        for item in portfolio_memories:
            sources.append(
                self._source_entry(
                    "memory_item",
                    item.id,
                    _short(item.content, 140),
                    memory_type=item.memory_type,
                    importance=item.importance,
                )
            )
        for session in recent_sessions:
            sources.append(
                self._source_entry(
                    "research_session",
                    session.id,
                    session.title,
                    status=session.status,
                    summary=_short(session.summary, 180),
                )
            )

        g = _general_texts()
        memory_lines = chr(10).join(f"- {_short(item.content, 180)}" for item in portfolio_memories[:5])
        answer = (
            g["answer_context"]
            + f"{memory_lines or g['answer_no_memory']}\n\n"
            + g["answer_no_claims"]
            + ("\n".join(library_lines) or g["answer_no_library"])
        )
        general_actions = list(g["actions"])
        general_response = ChatResponse(
            answer=answer,
            sections=[
                {
                    "key": "facts",
                    "body": g["facts"],
                    "citations": [
                        f"memory_item:{item.id}"
                        for item in portfolio_memories[:5]
                    ],
                },
                {
                    "key": "calculations",
                    "body": g["calculations"],
                    "citations": [],
                },
                {
                    "key": "user_hypotheses",
                    "body": g["user_hypotheses"],
                    "citations": [
                        f"memory_item:{item.id}"
                        for item in portfolio_memories[:5]
                    ],
                },
                {
                    "key": "unverified_claims",
                    "body": g["unverified_claims"],
                    "citations": [],
                },
                {
                    "key": "inferences",
                    "body": "\n".join(library_lines) or g["inferences"],
                    "citations": [f"knowledge_chunk:{item['id']}" for item in library_context],
                },
                {
                    "key": "contradictions",
                    "body": g["contradictions"],
                    "citations": [],
                },
                {
                    "key": "insufficient_data",
                    "body": g["insufficient_data"],
                    "citations": [],
                },
                {
                    "key": "conclusion",
                    "body": g["conclusion"],
                    "citations": [],
                },
            ],
            sources=sources,
            blocked=False,
            proposed_actions=general_actions,
            proposed_action_targets=_general_action_targets(general_actions),
            prompt_version="source-aware-synthesis-v1",
            model="deterministic",
        )
        # Misma confianza del baseline que en el camino de empresa (ver arriba).
        general_response.confidence = ChatSynthesisService._baseline_confidence(general_response)
        _attach_retrieval_diagnostics(general_response, retrieval_diagnostics)
        return general_response
