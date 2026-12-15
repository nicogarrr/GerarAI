"""Linaje y derechos por dato (entrega 1 de comparables Research OS).

Cada observación que se muestra o se exporta declara proveedor, conjunto,
clase de licencia, fechas (observación, publicación, descarga), frescura,
atribución y si el uso comercial y la redistribución están permitidos.

Reglas de veracidad:

- La clase de licencia sale de las notas ya verificadas en el repo
  (``app/providers/registry.py`` y la cabecera de cada conector), nunca de
  una suposición nueva. Lo no acreditado se declara como tal:
  ``plan_terms_unverified`` o ``unknown``, con uso comercial y
  redistribución en ``None`` (no consta), no en ``True``.
- La exportación es fail-closed: un campo cuyo origen es de uso personal,
  no comercial, de plan sin verificar o desconocido no se exporta cuando
  la guarda está activa (flag ``DATA_LINEAGE_V2``, encendido por defecto desde 2026-12-15
  porque bloquear campos cambia el contenido de la exportación anual;
  la superficie de lectura del linaje es visible sin flag).
- El nivel de precio distingue cotización de mercado, precio derivado de
  las operaciones del usuario, precio arrastrado de una sesión anterior y
  precio ausente. Un precio arrastrado no se presenta como cotización
  vigente y un precio ausente no se sustituye por cero ni por el coste.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

#: Techo de frescura de la capa de precios del panel de salud
#: (``source_freshness_watchdog`` / ``STALE_PRECIOS`` en el registro de
#: proveedores): a los 4 días sin escritura el precio se marca antiguo.
PRICE_STALE_AFTER_DAYS = 4

LICENSE_CLASSES = (
    "public_official",
    "open_attribution",
    "user_own",
    "personal_use_only",
    "noncommercial",
    "plan_terms_unverified",
    "unknown",
)

PRICE_LEVELS = ("market", "trade_average", "carried_forward", "missing")


@dataclass(frozen=True)
class LineageTerms:
    """Derechos declarados de una fuente. ``None`` = no consta en el repo."""

    provider: str
    dataset: str
    license_class: str
    attribution: str | None
    commercial_use_allowed: bool | None
    redistribution_allowed: bool | None

    @property
    def export_allowed(self) -> bool:
        """Solo se exporta lo público, lo abierto con atribución y lo propio."""
        return self.license_class in ("public_official", "open_attribution", "user_own")


def _terms(
    provider: str,
    dataset: str,
    license_class: str,
    attribution: str | None,
    commercial: bool | None,
    redistribution: bool | None,
) -> LineageTerms:
    return LineageTerms(provider, dataset, license_class, attribution, commercial, redistribution)


# Catálogo por clave de fuente tal como se persiste en ``source``.
# Fundamento de cada entrada (notas ya en el repo, no investigación nueva):
# - Yahoo: registro de proveedores, «sin API oficial; términos prohíben
#   scraping sin permiso» -> uso personal, sin redistribución.
# - stooq: registro, «la licencia prohíbe redistribuir sin consentimiento».
# - Finnhub: cabecera del conector, «licencia de uso PERSONAL... no
#   redistribuir fuera de ese perímetro».
# - FMP / Twelve Data / Alpha Vantage / Marketstack: registro, «según plan
#   contratado; verificar» -> plan sin verificar, fail-closed.
# - SEC EDGAR: filings públicos oficiales (política publicada de la SEC).
# - BCE: conector BdE, «Uso libre citando al BCE».
# - Banco de España: «CC BY 4.0 por conjunto citando la fuente» (el euríbor
#   de EMMI va segregado: redistribución comercial no acreditada).
# - Eurostat: cabecera del conector, reutilización comercial y no comercial
#   autorizada citando la fuente.
# - Tesoro de EE. UU.: cabecera del conector, datos públicos «free, without
#   restriction ... for non-commercial or commercial purposes».
# - GLEIF: registro, «datos CC0 1.0». ESMA FIRDS: «reproducción con
#   atribución a ESMA». AMF: registro, «reutilización no comercial».
_CATALOG: dict[str, LineageTerms] = {
    "yahoo": _terms("Yahoo Finance", "quotes", "personal_use_only", "Yahoo Finance", False, False),
    "yahoo_finance": _terms("Yahoo Finance", "quotes", "personal_use_only", "Yahoo Finance", False, False),
    "yahoo_finance_intraday": _terms(
        "Yahoo Finance", "quotes_intraday", "personal_use_only", "Yahoo Finance", False, False
    ),
    "yfinance": _terms("Yahoo Finance", "quotes", "personal_use_only", "Yahoo Finance", False, False),
    "stooq": _terms("stooq", "quotes", "personal_use_only", "stooq", False, False),
    "finnhub": _terms("Finnhub", "profiles_quotes", "personal_use_only", "Finnhub", False, False),
    "fmp": _terms("Financial Modeling Prep", "quotes_fundamentals", "plan_terms_unverified", None, None, None),
    "twelvedata": _terms("Twelve Data", "fx_quotes", "plan_terms_unverified", None, None, None),
    "alpha_vantage": _terms("Alpha Vantage", "quotes", "plan_terms_unverified", None, None, None),
    "marketstack": _terms("Marketstack", "quotes", "plan_terms_unverified", None, None, None),
    "sec_edgar": _terms("SEC EDGAR", "filings_xbrl", "public_official", "SEC EDGAR", True, True),
    "edgar": _terms("SEC EDGAR", "filings_xbrl", "public_official", "SEC EDGAR", True, True),
    "sec": _terms("SEC EDGAR", "filings_xbrl", "public_official", "SEC EDGAR", True, True),
    "ecb": _terms("Banco Central Europeo", "official_rates", "open_attribution", "Banco Central Europeo", True, True),
    "ecb_data": _terms(
        "Banco Central Europeo", "statistical_series", "open_attribution", "Banco Central Europeo", True, True
    ),
    "bde": _terms("Banco de España", "statistical_series", "open_attribution", "Fuente: Banco de España", True, True),
    "bde_euribor": _terms(
        "Banco de España (euríbor EMMI)", "euribor", "plan_terms_unverified", None, None, None
    ),
    "eurostat": _terms("Eurostat", "statistical_series", "open_attribution", "Eurostat", True, True),
    "treasury": _terms("US Department of the Treasury", "yield_curve", "public_official", "US Treasury", True, True),
    "treasury_csv": _terms(
        "US Department of the Treasury", "yield_curve", "public_official", "US Treasury", True, True
    ),
    "gleif": _terms("GLEIF", "lei_registry", "open_attribution", "GLEIF", True, True),
    "esma_firds": _terms("ESMA FIRDS", "instrument_reference", "open_attribution", "ESMA", True, True),
    "amf_vad": _terms("AMF", "short_positions", "noncommercial", "AMF", False, None),
    # Datos del propio usuario: extracto de su bróker, registro manual,
    # captura confirmada por él y el libro de operaciones reconstruido.
    "manual": _terms("Registro manual", "user_records", "user_own", None, True, True),
    "ibkr_flex": _terms("Extracto del bróker (IBKR Flex)", "broker_statement", "user_own", None, True, True),
    "ibkr": _terms("Extracto del bróker (IBKR)", "broker_statement", "user_own", None, True, True),
    "screenshot_confirmed": _terms("Captura confirmada por el usuario", "user_records", "user_own", None, True, True),
    "postgres_ledger": _terms("Libro de operaciones del usuario", "user_trades", "user_own", None, True, True),
}


def terms_for_source(source: str | None) -> LineageTerms:
    """Términos de una fuente persistida; desconocida = fail-closed."""
    key = (source or "").strip().lower()
    known = _CATALOG.get(key)
    if known is not None:
        return known
    return _terms(key or "unknown", "unknown", "unknown", None, None, None)


def _iso_day(value: date | datetime | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    return value.isoformat()


def _iso_moment(value: date | datetime | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return value.isoformat()


def freshness(
    observed_at: date | None,
    *,
    today: date,
    stale_after_days: int = PRICE_STALE_AFTER_DAYS,
) -> dict[str, Any]:
    """Frescura de una observación: vigente, antigua o ausente, con su edad."""
    if observed_at is None:
        return {"status": "missing", "age_days": None, "stale_after_days": stale_after_days}
    age = (today - observed_at).days
    return {
        "status": "stale" if age > stale_after_days else "fresh",
        "age_days": age,
        "stale_after_days": stale_after_days,
    }


def observation_lineage(
    source: str | None,
    *,
    dataset: str | None = None,
    observed_at: date | None = None,
    published_at: date | datetime | None = None,
    fetched_at: date | datetime | None = None,
    today: date,
    stale_after_days: int = PRICE_STALE_AFTER_DAYS,
) -> dict[str, Any]:
    """Linaje completo de una observación, listo para la API.

    ``published_at`` solo se rellena cuando la fuente lo declara; si no
    consta queda ``None`` (no se copia la fecha de observación).
    """
    terms = terms_for_source(source)
    return {
        "provider": terms.provider,
        "dataset": dataset or terms.dataset,
        "source": (source or "").strip().lower() or None,
        "license_class": terms.license_class,
        "observed_at": _iso_day(observed_at),
        "published_at": _iso_moment(published_at),
        "fetched_at": _iso_moment(fetched_at),
        "freshness": freshness(observed_at, today=today, stale_after_days=stale_after_days),
        "attribution": terms.attribution,
        "commercial_use_allowed": terms.commercial_use_allowed,
        "redistribution_allowed": terms.redistribution_allowed,
        "export_allowed": terms.export_allowed,
    }


def price_level(
    *,
    market_price: float,
    valuation_hold: bool,
    position_source: str | None,
    position_as_of: date | None,
    quote_date: date | None,
    today: date,
    stale_after_days: int = PRICE_STALE_AFTER_DAYS,
) -> tuple[str, str]:
    """Nivel de procedencia del precio de una posición y acción que lo resuelve.

    - ``missing``: valoración en suspenso o sin precio; la acción es revisar
      la suspensión o refrescar/importar, nunca rellenar con el coste.
    - ``trade_average``: sin cotización guardada, el libro de operaciones
      valora con el precio de las operaciones del usuario.
    - ``carried_forward``: hay precio, pero es de una sesión anterior a la
      fecha de valoración o supera el techo de frescura.
    - ``market``: cotización guardada vigente para la fecha de valoración.
    """
    if valuation_hold:
        return "missing", "verify_valuation_hold"
    if not market_price or market_price <= 0:
        return "missing", "refresh_quote"
    if quote_date is not None:
        if position_as_of is not None and quote_date < position_as_of:
            return "carried_forward", "refresh_quote"
        if (today - quote_date).days > stale_after_days:
            return "carried_forward", "refresh_quote"
        return "market", "none"
    if (position_source or "").strip().lower() == "postgres_ledger":
        return "trade_average", "refresh_quote"
    # Precio que llegó con el extracto o el registro del usuario: vigente
    # solo dentro del techo de frescura; después es un precio arrastrado.
    if position_as_of is None or (today - position_as_of).days > stale_after_days:
        return "carried_forward", "refresh_quote"
    return "market", "none"


def latest_quotes(db: Any, company_ids: list[int]) -> dict[int, Any]:
    """Última cotización guardada (``close > 0``) por empresa, en una consulta.

    Devuelve filas ``MarketPrice`` por ``company_id``; sin cotización
    guardada la empresa no aparece (ausente, no cero). Importes locales
    para que el resto del módulo siga siendo puro y testeable sin BD.
    """
    if not company_ids:
        return {}
    from sqlalchemy import func, select

    from app.models import MarketPrice

    latest = (
        select(MarketPrice.company_id, func.max(MarketPrice.date).label("day"))
        .where(MarketPrice.company_id.in_(company_ids), MarketPrice.close > 0)
        .group_by(MarketPrice.company_id)
        .subquery()
    )
    quotes: dict[int, Any] = {}
    for quote in db.scalars(
        select(MarketPrice).join(
            latest,
            (MarketPrice.company_id == latest.c.company_id)
            & (MarketPrice.date == latest.c.day),
        )
    ):
        current = quotes.get(quote.company_id)
        if current is None or (quote.updated_at, quote.id) > (current.updated_at, current.id):
            quotes[quote.company_id] = quote
    return quotes


def export_block_reason(terms: LineageTerms) -> str | None:
    """Motivo de bloqueo de exportación, o ``None`` si se puede exportar."""
    if terms.export_allowed:
        return None
    return {
        "personal_use_only": "personal_use_only",
        "noncommercial": "noncommercial",
        "plan_terms_unverified": "plan_terms_unverified",
        "unknown": "rights_unknown",
    }.get(terms.license_class, "rights_unknown")


def apply_export_guard(
    row: dict[str, Any],
    field_sources: dict[str, str | None],
    *,
    enforce: bool,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Aplica la guarda de derechos a los campos de una fila de exportación.

    Devuelve la fila (con los campos bloqueados a ``None`` solo si
    ``enforce``) y la lista de campos bloqueados con proveedor, clase de
    licencia y motivo. Sin ``enforce`` la fila pasa intacta pero el
    bloqueo se declara igual, para que la superficie lo pueda mostrar
    antes de activar el flag.
    """
    blocked: list[dict[str, Any]] = []
    guarded = dict(row)
    for field, source in field_sources.items():
        terms = terms_for_source(source)
        reason = export_block_reason(terms)
        if reason is None:
            continue
        blocked.append(
            {
                "field": field,
                "provider": terms.provider,
                "license_class": terms.license_class,
                "reason": reason,
            }
        )
        if enforce and field in guarded:
            guarded[field] = None
    return guarded, blocked
