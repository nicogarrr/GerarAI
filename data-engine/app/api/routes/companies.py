import logging
import re
import threading
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, case, desc, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import safe_detail
from app.core.local_date import local_today
from app.core.tenancy import tenant_filters
from app.core.ui_errors import ui_error
from app.models import (
    CalculatedMetric,
    Company,
    CompanyKPI,
    CorporateAction,
    DecisionLesson,
    DividendRecord,
    FinancialFact,
    FundamentalDriver,
    InferredInput,
    ManagementPromise,
    ThesisVersion,
)
from app.schemas import (
    CalculatedMetricOut,
    CalculatedMetricsResponse,
    CompanyBasicsBatchOut,
    CompanyDividendRecordOut,
    CompanyDividendsOut,
    CompanyDividendUncertainOut,
    CompanyKPIOut,
    CompanyOut,
    CompanySearchItemOut,
    CompanySearchOut,
    CompanySnapshotOut,
    CompanySnapshotsBatchOut,
    CompanySnapshotsLeanBatchOut,
    FinancialFactOut,
    FinancialRefreshResponse,
    ThesisTickersOut,
)
from app.schemas.api import not_blank
from app.schemas.ttm import CompanyTtmOut
from app.services import market_change
from app.services.analyst_history_service import AnalystHistory, analyst_history_service
from app.services.analyst_targets_service import AnalystTargets, analyst_targets_service
from app.services.async_bridge import run_from_any_context
from app.services.company_changes_service import changes_since
from app.services.company_enrichment_service import CompanyEnrichmentService, fill_default_currency
from app.services.company_novelties_service import DEFAULT_DAYS, MAX_DAYS, novelties
from app.services.company_resolver import resolve_companies, resolve_company
from app.services.company_snapshot_service import CompanySnapshotService
from app.services.connectors.fmp import FMPClient
from app.services.connectors.fmp import client_for_tenant as fmp_client_for_tenant
from app.services.decision_learning_service import (
    DECISION_ERROR_TAXONOMY,
    DecisionLearningService,
)
from app.services.driver_assumption_service import (
    DriverAssumptionService,
    driver_assumption_payload,
)
from app.services.extended_quote_service import ExtendedQuote, extended_quote_service
from app.services.fact_source_links import attach_assumption_sources
from app.services.financial_ingestion_service import FinancialIngestionService
from app.services.financial_terminal_service import FinancialTerminalService
from app.services.fundamental_model_repository import FundamentalModelRepository
from app.services.fundamental_review_service import (
    DecisionJournalService,
    ExpectationRealityService,
)
from app.services.inferred_input_llm_service import (
    InferenceRejected,
    infer_input,
)
from app.services.inferred_input_llm_service import (
    QuotaExceeded as InferenceQuotaExceeded,
)
from app.services.inferred_input_service import (
    InferredInputError,
    InferredInputService,
)
from app.services.inferred_input_service import payload as inferred_input_payload
from app.services.key_stats_service import KeyStats, key_stats_service
from app.services.kpi_extraction_service import CompanyKPIRegistryService
from app.services.long_term_model_service import LongTermModelService
from app.services.management_credibility_service import ManagementCredibilityService
from app.services.metric_calculation_service import MetricCalculationService
from app.services.moat_durability_service import MoatDurabilityService
from app.services.moat_segment_notes_service import MoatSegmentNotesService
from app.services.moat_service import MoatService
from app.services.peer_analysis_service import PeerAnalysisService
from app.services.peer_comparison_service import PeerComparisonService
from app.services.red_team_service import RedTeamService
from app.services.shared_public_fundamentals import (
    shared_public_calculated_metrics,
    shared_public_facts,
)
from app.services.split_ingestion_service import SplitIngestionService
from app.services.ttm_service import build_company_ttm
from app.services.wacc_input_service import WaccInputService
from app.valuation.currency import canonical_currency_code, is_currency_code

logger = logging.getLogger(__name__)

router = APIRouter()


MAX_SNAPSHOT_BATCH_TICKERS = 50

# Tope de lotes /snapshots EN CURSO por proceso. Cada lote hidrata y serializa
# cientos de filas; bajo una tormenta de reintentos (8-17 lotes por render, N
# renders) encolarlos llena el heap del proceso unico y el OOM-killer lo mata
# (4-7 kills en una noche, prod 3-dic-2026). Un 503 + Retry-After rapido es mejor
# que un OOM kill: el front marca solo esas tarjetas como no leidas. Valor por
# defecto 4 [elegido, no medido]; SNAPSHOTS_MAX_INFLIGHT lo ajusta (vacio o
# invalido = defecto; nunca rompe Settings porque se lee como texto).
SNAPSHOTS_MAX_INFLIGHT_DEFAULT = 4
SNAPSHOTS_RETRY_AFTER_SECONDS = 2
_snapshots_inflight = 0
_snapshots_inflight_lock = threading.Lock()


def _snapshots_max_inflight() -> int:
    raw = getattr(get_settings(), "snapshots_max_inflight", None)
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return SNAPSHOTS_MAX_INFLIGHT_DEFAULT
    return value if value >= 1 else SNAPSHOTS_MAX_INFLIGHT_DEFAULT


def _snapshots_try_enter() -> bool:
    global _snapshots_inflight
    limit = _snapshots_max_inflight()
    with _snapshots_inflight_lock:
        if _snapshots_inflight >= limit:
            return False
        _snapshots_inflight += 1
        return True


def _snapshots_leave() -> None:
    global _snapshots_inflight
    with _snapshots_inflight_lock:
        _snapshots_inflight = max(_snapshots_inflight - 1, 0)
# Presupuesto total del endpoint de precios objetivo (Yahoo + prensa +
# fallback de listado): el front corta a 14 s.
ROUTE_BUDGET_SECONDS = 13.0


@router.get("/{ticker}/analyst-targets", response_model=AnalystTargets)
async def company_analyst_targets(
    ticker: str,
    press: bool = False,
    budget_ms: int | None = Query(default=None, ge=250, le=13_000),
    db: Session = Depends(get_db),
) -> AnalystTargets:
    """Per-firm analyst price targets (Yahoo Finance via yfinance, free and
    unofficial). Every row carries its source and date; a failed or empty
    source is reported as such, never filled in. Tickers without coverage on
    their bare line fall back to their reviewed listing (KRKNF -> PNG.V),
    declaring symbol and currency; a currency mismatch is never adopted.
    With press=1 (company page only) recent press notes complement Yahoo:
    deterministic extraction, each row attributed with outlet, link and the
    article's publication date; the aggregate consensus stays Yahoo's. One
    shared deadline covers Yahoo, both press passes AND the listing fallback,
    so the endpoint always answers before the frontend's 14 s cutoff."""
    import time as _time

    # Las listas (watchlist/cartera) abandonan la fila a los 6 s: su
    # presupuesto viaja en budget_ms y manda sobre el de la ficha
    # (13 s con prensa), para no retener conexión ni concurrencia de
    # Yahoo por una respuesta que ya nadie espera. Sin budget_ms, el
    # comportamiento de siempre.
    budget_seconds = ROUTE_BUDGET_SECONDS if budget_ms is None else min(
        ROUTE_BUDGET_SECONDS, budget_ms / 1000
    )
    deadline = _time.monotonic() + budget_seconds
    # Yahoo resuelve el ticker pelado en la linea US (IBG, BME, devolvia el
    # homonimo americano): se consulta el simbolo del LISTADO REAL de la
    # empresa guardada. Sin simbolo seguro, sin consenso; ticker desconocido
    # para la base: comportamiento anterior.
    query_symbol = ticker
    company = await run_in_threadpool(resolve_company, db, ticker)
    if company is not None:
        from app.services.propicks_price_service import yahoo_symbol

        query_symbol = yahoo_symbol(company) or ""
        if not query_symbol:
            return AnalystTargets(
                symbol=ticker.strip().upper(),
                status="empty",
                fetched_at=int(_time.time()),
                note="Sin simbolo seguro del listado: no se consulta el ticker pelado.",
                note_code="no_targets",
            )
    result = await analyst_targets_service.get(query_symbol, press=press, deadline=deadline)
    if result.status != "empty":
        return result
    # Listado revisado (mapa de fundamentales no oficiales): si Yahoo no
    # cubre el ticker OTC pero si el listado oficial, se usa ESE, con la
    # divisa declarada verificada contra el mapa — nunca se adopta un
    # consenso en otra divisa.
    from app.services.yahoo_fundamentals_service import REVIEWED_MAP

    entry = REVIEWED_MAP.get(ticker.strip().upper())
    if not entry:
        return result
    alt = await analyst_targets_service.get(entry["symbol"], press=press, deadline=deadline)
    if alt.status != "available" or (alt.currency or "").upper() != entry["currency"]:
        return result
    return alt.model_copy(
        update={
            "symbol": ticker.strip().upper(),
            "source": (
                f"Yahoo Finance (no oficial) - listado {entry['symbol']} "
                f"en {entry['currency']}, agregado de analistas"
            ),
        }
    )


@router.get("/{ticker}/analyst-history", response_model=AnalystHistory)
async def company_analyst_history(ticker: str) -> AnalystHistory:
    """How each analyst firm's past price targets fared for this ticker (Yahoo
    Finance via yfinance, free and unofficial): matured 6- and 12-month
    targets vs the realized close, absolute and peer-relative error,
    direction hit rate, Bayesian shrinkage and a minimum sample to rank.
    The consensus is the SIMPLE mean of live targets. Public market data
    only: no tenant data is read or returned here. No coverage -> status
    `empty` with its reason; a source failure -> `unavailable`."""
    return await analyst_history_service.get(ticker)


@router.get("/{ticker}/key-stats", response_model=KeyStats)
async def company_key_stats(ticker: str, db: Session = Depends(get_db)) -> KeyStats:
    """Datos clave de la ficha (rango 52 semanas, proximos resultados,
    ex-dividendo, beta). Fuentes gratuitas ya presentes; cada dato lleva su
    fuente y un dato sin fuente queda vacio, nunca estimado."""
    return await key_stats_service.get(db, ticker)


# Ventana del historial de la ficha. No es configurable: la UI lo declara
# como "ultimos 5 anos" y una empresa sin filas se sirve vacia, nunca rellena.
DIVIDEND_HISTORY_DAYS = 365 * 5
DIVIDEND_FREQUENCY_DAYS = 365


def _company_dividends(db: Session, company: Company) -> CompanyDividendsOut:
    """Filas DividendRecord del tenant y la empresa, sin llamar a proveedores."""
    from app.services.dividend_records import resolve_yahoo_events

    as_of = local_today()
    desde = as_of - timedelta(days=DIVIDEND_HISTORY_DAYS)
    filters = (
        DividendRecord.company_id == company.id,
        DividendRecord.ex_date >= desde,
        DividendRecord.ex_date <= as_of,
    )
    rows = list(
        db.scalars(
            select(DividendRecord)
            .where(*filters, *tenant_filters(db, DividendRecord))
            .order_by(DividendRecord.ex_date.desc(), DividendRecord.id.desc())
            .execution_options(yield_per=128)
        )
    )
    if not rows:
        # Los dividendos declarados son un dato público: un tenant nuevo no
        # debe ver «sin historial» mientras otro workspace ya lo ingirió. Se
        # lee en solo lectura el último historial disponible de la empresa.
        rows = list(
            db.scalars(
                # nosemgrep: gerarai-tenant-include-all-in-api -- fallback de solo lectura al historial publico de dividendos ya ingerido por otro workspace.
                select(DividendRecord)
                .where(*filters)
                .order_by(DividendRecord.ex_date.desc(), DividendRecord.id.desc())
                .execution_options(include_all_tenants=True, yield_per=128)
            )
        )
    usable, uncertain = resolve_yahoo_events(rows)
    records = sorted(
        (
            CompanyDividendRecordOut(
                ex_date=row.ex_date,
                pay_date=row.pay_date,
                amount=float(row.amount),
                currency=row.currency,
                source=row.source,
            )
            for row in usable
        ),
        key=lambda item: item.ex_date,
        reverse=True,
    )
    # Frecuencia SOLO si el historial guardado cubre 12 meses completos; un
    # alta reciente no permite inferirla y se declara como cobertura
    # insuficiente en vez de contar pagos parciales.
    ex_dates = sorted({row.ex_date for row in usable})
    cutoff = as_of - timedelta(days=DIVIDEND_FREQUENCY_DAYS)
    if not ex_dates:
        frequency_basis: Literal["trailing_12m", "insufficient_coverage", "no_records"] = "no_records"
        frequency_per_year = None
    elif ex_dates[0] > cutoff:
        frequency_basis = "insufficient_coverage"
        frequency_per_year = None
    else:
        frequency_basis = "trailing_12m"
        frequency_per_year = sum(1 for day in ex_dates if day > cutoff)
    fetched = [row.fetched_at for row in rows if row.fetched_at is not None]
    return CompanyDividendsOut(
        ticker=company.ticker,
        company_name=company.name,
        as_of=as_of,
        desde=desde,
        hasta=as_of,
        count=len(records),
        records=records,
        uncertain=[
            CompanyDividendUncertainOut(
                ex_date=group.ex_date,
                currency=group.currency,
                amounts=[float(amount) for amount in group.amounts],
            )
            for group in sorted(uncertain, key=lambda item: item.ex_date, reverse=True)
        ],
        frequency_per_year=frequency_per_year,
        frequency_basis=frequency_basis,
        last_fetched_at=max(fetched) if fetched else None,
    )


@router.get("/{ticker}/dividends", response_model=CompanyDividendsOut)
def company_dividends(ticker: str, db: Session = Depends(get_db)) -> CompanyDividendsOut:
    """Historial de dividendos declarados de la empresa para el tenant activo.

    Solo lee ``dividend_records`` ya ingeridas (Yahoo/FMP) y acota por tenant.
    Una empresa del maestro sin filas devuelve 200 con ``count=0``; un ticker
    fuera del maestro, 404. Los grupos Yahoo con varios importes para la misma
    fecha se excluyen y se declaran en ``uncertain``, sin consolidarlos.
    """
    company = resolve_company(db, ticker)
    if company is None:
        raise HTTPException(
            status_code=404,
            detail=ui_error(404, "company_not_found_ticker", ticker=ticker).detail,
        )
    return _company_dividends(db, company)


@router.get("/{ticker}/extended-quote", response_model=ExtendedQuote)
async def company_extended_quote(ticker: str, db: Session = Depends(get_db)) -> ExtendedQuote:
    """Yahoo intraday/extended hours. With the market closed, `change` and
    `change_percent` stay null (no live reference) and the day variation comes
    from official closes in our DB as `close_change*` (last close vs previous
    session). Any DB failure leaves those fields null; the quote still works."""
    quote = await extended_quote_service.get(ticker)
    if quote.status == "unavailable":
        # Emisor sin cotizacion en su listado OTC pero con listado revisado
        # (KRKNF -> PNG.V, TSXV, CAD): se usa ESE listado, declarando simbolo y
        # divisa; nunca se mezcla con cierres USD de la BD (sin close_change).
        from app.services.yahoo_fundamentals_service import REVIEWED_MAP

        entry = REVIEWED_MAP.get(ticker.strip().upper())
        if entry:
            alt = await extended_quote_service.get(entry["symbol"])
            if alt.status != "unavailable" and alt.price is not None and (alt.currency or "").upper() == entry["currency"]:
                return alt.model_copy(
                    update={
                        "ticker": ticker.strip().upper(),
                        "source": f"Yahoo Finance (no oficial) - listado {entry['symbol']} en {entry['currency']}, retraso posible, orientativo",
                    }
                )
    # Precio BYOK (Alpaca/Twelve con la clave del tenant): solo en su
    # sesion, sin cache compartida ni redistribucion; sustituye el de
    # Yahoo solo si es mas fresco y declara fuente/feed y hora. Sin
    # clave propia no se llama a nadie.
    try:
        tenant_id = db.info.get("tenant_id")
    except Exception:  # noqa: BLE001 - sin sesion de tenant no hay BYOK
        tenant_id = None
    if isinstance(tenant_id, int):
        try:
            from app.services.byok_quote_service import fetch_byok_quote, overlay_byok_quote

            byok = await fetch_byok_quote(db, tenant_id, ticker)
            if byok is not None:
                quote = overlay_byok_quote(quote, byok, now=int(time.time()))
        except Exception:  # noqa: BLE001 - el BYOK no tumba la cotizacion
            logger.warning("byok quote unavailable for %s", ticker, exc_info=True)
    if quote.session == "cerrado" and quote.price is not None:
        try:
            def _close_change() -> dict | None:
                company = resolve_company(db, ticker)
                return market_change.ticker_close_change(db, company.id) if company else None

            info = await run_in_threadpool(_close_change)
        except Exception:  # noqa: BLE001 - the quote must not depend on the DB
            logger.warning("extended-quote close change unavailable for %s", ticker, exc_info=True)
            info = None
        if info:
            from app.valuation.currency import normalize_currency

            source_currency, source_divisor = normalize_currency(info.get("currency"))
            quote_currency, quote_divisor = normalize_currency(quote.currency)
            if not source_currency or (quote_currency and source_currency != quote_currency):
                return quote
            quote.close_change = info["change"] * quote_divisor / source_divisor if quote_currency else None
            quote.close_change_percent = info["change_percent"]
            quote.close_change_date = info["date"]
            quote.close_change_previous_date = info["previous_date"]
    return quote



def _record_snapshots_timing(
    response: Response | None, n_tickers: int, resolve_s: float, build_s: float
) -> None:
    """Observabilidad pura: Server-Timing + una linea de log por lote.

    Mide el tiempo DENTRO de la ruta (resolver tickers, build_many); no incluye
    cola del threadpool, serializacion de la respuesta ni red. Nunca cambia el
    cuerpo y nunca rompe la peticion.
    """
    try:
        if response is not None:
            response.headers["Server-Timing"] = (
                f"resolve;dur={resolve_s * 1000:.1f}, build;dur={build_s * 1000:.1f}"
            )
        logger.info(
            "snapshots batch: tickers=%d resolve_ms=%.1f build_ms=%.1f",
            n_tickers, resolve_s * 1000, build_s * 1000,
        )
    except Exception:  # noqa: BLE001 - observabilidad: jamas rompe la peticion
        logger.debug("snapshots timing failed", exc_info=True)


def _enter_snapshots_batch(tickers: str) -> list[str]:
    """Tickers unicos en mayuscula (orden de llegada) y entrada al limitador.

    400 si pasa del tope por llamada; 503 con Retry-After si ya hay
    SNAPSHOTS_MAX_INFLIGHT lotes en curso. Quien tenga exito DEBE llamar a
    _snapshots_leave() en un finally.
    """
    requested: list[str] = []
    seen: set[str] = set()
    for raw in tickers.split(","):
        normalized = raw.strip().upper()
        if normalized and normalized not in seen:
            seen.add(normalized)
            requested.append(normalized)
    if len(requested) > MAX_SNAPSHOT_BATCH_TICKERS:
        raise HTTPException(
            status_code=400,
            detail=f"Maximo {MAX_SNAPSHOT_BATCH_TICKERS} tickers por llamada",
        )
    if not _snapshots_try_enter():
        raise HTTPException(
            status_code=503,
            detail="Servidor ocupado con otros lotes de snapshots; reintenta en unos segundos",
            headers={"Retry-After": str(SNAPSHOTS_RETRY_AFTER_SECONDS)},
        )
    return requested


@router.get("/snapshots", response_model=CompanySnapshotsBatchOut)
def company_snapshots_batch(
    tickers: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
    response: Response = None,  # type: ignore[assignment]  # FastAPI lo inyecta; None en llamadas directas
) -> CompanySnapshotsBatchOut:
    """Snapshots de varias empresas en UNA llamada (indice de research).

    Sustituye el fan-out de ~40 GET /{ticker}/snapshot por visita del
    indice: la resolucion de tickers va en 1-2 queries IN (politica de
    alias de sufijos de resolve_company) y las del snapshot agregadas por
    IN(company_ids) (~13 para todo el lote, no 5 por empresa). Limites
    honestos: maximo MAX_SNAPSHOT_BATCH_TICKERS tickers por llamada (400
    por encima); los tickers sin company en el registro vuelven en
    ``missing`` y NUNCA se fabrican snapshots vacios para ellos.
    """
    requested = _enter_snapshots_batch(tickers)
    try:
        started = time.perf_counter()
        companies, missing = resolve_companies(db, requested)
        resolved = time.perf_counter()
        snapshots = CompanySnapshotService().build_many(db, companies)
        built = time.perf_counter()
        result = CompanySnapshotsBatchOut(
            snapshots={company.ticker: snapshots[company.id] for company in companies},
            missing=missing,
        )
        _record_snapshots_timing(response, len(requested), resolved - started, built - resolved)
        return result
    finally:
        _snapshots_leave()


@router.get("/snapshots/lean", response_model=CompanySnapshotsLeanBatchOut)
def company_snapshots_lean_batch(
    tickers: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
) -> CompanySnapshotsLeanBatchOut:
    """Como /snapshots pero SOLO tesis, valoracion y modelo (clasificar).

    No calcula ni devuelve counts, research_health ni recent_changes: no se
    envian como 0, simplemente no existen en esta respuesta. Mismo tope de
    tickers y mismo limitador de lotes que /snapshots. Para ordenar por
    cobertura (research_health) o pintar tarjetas usa /snapshots.
    """
    requested = _enter_snapshots_batch(tickers)
    try:
        companies, missing = resolve_companies(db, requested)
        lean = CompanySnapshotService().build_lean_many(db, companies)
        return CompanySnapshotsLeanBatchOut(
            snapshots={company.ticker: lean[company.id] for company in companies},
            missing=missing,
        )
    finally:
        _snapshots_leave()


@router.get("/thesis-tickers", response_model=ThesisTickersOut)
def thesis_tickers(db: Session = Depends(get_db)) -> ThesisTickersOut:
    """Tickers con tesis en UNA query DISTINCT (orden del indice de research).

    El indice ordena tesis > cartera > watchlist > resto; pedir un snapshot
    por empresa solo para saber si tiene tesis eran ~13 queries agregadas
    por lote de 50 en fan-out paralelo. La semantica replica la seleccion
    del snapshot (cualquier ThesisVersion de la company, sin filtro de
    estado), asi el bucket y la tarjeta nunca discrepan.
    """
    rows = db.scalars(
        select(Company.ticker)
        .where(
            Company.id.in_(
                select(ThesisVersion.company_id)
                .where(*tenant_filters(db, ThesisVersion))
                .distinct()
            )
        )
        .order_by(Company.ticker)
    ).all()
    return ThesisTickersOut(tickers=list(rows))


@router.get("/{ticker}/kpi-registry", response_model=list[CompanyKPIOut])
def company_kpi_registry(
    ticker: str, db: Session = Depends(get_db)
) -> list[CompanyKPI]:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return list(
        db.scalars(
            select(CompanyKPI)
            .where(CompanyKPI.company_id == company.id, CompanyKPI.active.is_(True))
            .order_by(CompanyKPI.required.desc(), CompanyKPI.metric_key)
        ).all()
    )


@router.post("/{ticker}/kpi-registry/sync", response_model=list[CompanyKPIOut])
def sync_company_kpi_registry(
    ticker: str, db: Session = Depends(get_db)
) -> list[CompanyKPI]:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return CompanyKPIRegistryService().sync(db, company)


class CompanyEnsureRequest(BaseModel):
    ticker: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9]+(?:[.\-][A-Za-z0-9]+)*$")
    name: str | None = Field(default=None, max_length=255)
    exchange: str | None = Field(default=None, max_length=50)
    currency: str | None = Field(default=None, min_length=3, max_length=10)
    sector: str | None = Field(default=None, max_length=120)
    industry: str | None = Field(default=None, max_length=160)
    domicile_country: str | None = Field(default=None, max_length=120)


class DecisionJournalCreate(BaseModel):
    decision: Literal["buy", "hold", "trim", "sell", "watch", "avoid"]
    rationale: Annotated[str, not_blank(5)] = Field(min_length=5, max_length=5000)
    # Cada condicion es una frase corta; sin tope por item se guardaban 100k caracteres.
    what_must_be_true: list[Annotated[str, Field(max_length=1000)]] = Field(
        default_factory=list, max_length=30
    )
    # Riesgos asumidos y condiciones que invalidarían la decisión: se
    # congelan al decidir para poder contrastar el resultado después.
    risks: list[Annotated[str, Field(max_length=1000)]] = Field(
        default_factory=list, max_length=30
    )
    invalidation_conditions: list[Annotated[str, Field(max_length=1000)]] = Field(
        default_factory=list, max_length=30
    )
    # Operacion real (compra/venta de IBKR o manual) que ejecuto la decision.
    transaction_id: int | None = Field(default=None, ge=1)
    filing_alert_id: int | None = Field(default=None, ge=1, strict=True)


class DecisionJournalOutcome(BaseModel):
    """Resultado al revisar una decisión contra su hipótesis registrada."""

    verdict: Literal["confirmed", "refuted", "mixed", "inconclusive"]
    note: Annotated[str, not_blank(5)] = Field(min_length=5, max_length=5000)


class DecisionJournalTradeLink(BaseModel):
    """Enlaza una entrada del diario a una operacion; null la desenlaza."""

    transaction_id: int | None = Field(default=None, ge=1)


class DriverAssumptionCreate(BaseModel):
    driver_key: Annotated[str, not_blank()] = Field(min_length=1, max_length=160)
    fiscal_year: int = Field(ge=1900, le=2200)
    scenario: Literal["bear", "base", "bull"] = "base"
    value: Decimal
    source: Annotated[str, not_blank()] = Field(min_length=1, max_length=240)
    user_override: bool = True
    confidence: Decimal = Field(default=Decimal("1"), ge=0, le=1)
    rationale: Annotated[str, not_blank()] = Field(min_length=1, max_length=5000)


class InferredInputCreate(BaseModel):
    """Input INFERIDO: base explicita ("dado X, inferimos Y") + URLs https."""

    input_key: Literal["fcf_margin", "wacc", "terminal_growth"]
    value: Decimal
    base: str = Field(min_length=20, max_length=5000)
    source_urls: list[str] = Field(min_length=1, max_length=10)
    origin: Literal["llm", "user"] = "llm"


class DecisionLessonUpdate(BaseModel):
    taxonomy: Literal[
        "overestimating_TAM",
        "underestimating_dilution",
        "extrapolating_peak_margin",
        "ignoring_balance_sheet",
        "management_trust_error",
        "valuation_anchoring",
        "position_sizing_error",
        "selling_too_early",
        "ignoring_cyclicality",
        "thesis_drift",
    ]
    cause: Annotated[str, not_blank(3)] = Field(min_length=3, max_length=5000)
    error: Annotated[str, not_blank(3)] = Field(min_length=3, max_length=5000)
    lesson: Annotated[str, not_blank(3)] = Field(min_length=3, max_length=5000)
    future_application: Annotated[str, not_blank(3)] = Field(min_length=3, max_length=5000)


class DecisionLessonAction(BaseModel):
    action: Literal["approve", "reject"]


class ManagementPromiseCreate(BaseModel):
    promise: Annotated[str, not_blank(3)] = Field(min_length=3, max_length=5000)
    promise_date: date
    expected_period: Annotated[str, not_blank()] = Field(min_length=1, max_length=80)
    metric: str | None = Field(default=None, max_length=160)
    operator: Literal[">", ">=", "<", "<=", "=="] | None = None
    target_value: Decimal | None = None
    unit: str | None = Field(default=None, max_length=40)
    source_document_id: int | None = None


class ManagementExplanationUpdate(BaseModel):
    explanation: Annotated[str, not_blank(3)] = Field(min_length=3, max_length=5000)


def _trust_client_identity() -> bool:
    """La ficha de empresa es global (sin tenant): la ven todos los usuarios.

    En produccion nombre, bolsa, divisa, sector, industria y domicilio salen del
    proveedor (CompanyEnrichmentService), nunca del cuerpo de la peticion: si no,
    el primer usuario que asegura un ticker nuevo fijaba para todos su divisa
    (con la que se valoran las posiciones de los demas) o su bolsa. La UI solo
    manda el ticker. En local/test se aceptan para sembrar datos sin proveedor
    (E2E y semillas).
    """
    return not get_settings().is_production


def _client_currency(raw: str | None) -> str:
    """Divisa del cliente (solo local/test) lista para guardar, o "" si no vale.

    Sin ``.upper()`` a secas: ``GBp`` son peniques y ``GBP`` libras. Un texto
    que no es ISO 4217 ni subunidad («NaN», «XYZ») cuenta como no enviado y
    ``fill_default_currency`` pone la del listado."""
    if raw and is_currency_code(raw):
        return canonical_currency_code(raw)
    return ""


@router.post("/ensure", response_model=CompanyOut)
def ensure_company(payload: CompanyEnsureRequest, db: Session = Depends(get_db)) -> Company:
    ticker = payload.ticker.strip().upper()
    if not _trust_client_identity():
        payload = CompanyEnsureRequest(ticker=payload.ticker)
    company = db.scalar(select(Company).where(Company.ticker == ticker))
    if company is None:
        company = Company(
            ticker=ticker,
            name=(payload.name or ticker).strip(),
            exchange=(payload.exchange or "UNKNOWN").strip().upper(),
            currency=_client_currency(payload.currency),
            sector=(payload.sector or "Unknown").strip(),
            industry=(payload.industry or "Unknown").strip(),
            domicile_country=(
                payload.domicile_country.strip() if payload.domicile_country else None
            ),
            company_type="research_candidate",
            valuation_model="unassigned",
            special_sources=[],
            special_risks=[],
            factor_tags=[],
        )
        db.add(company)
        # Los callers (crear alerta, Propicks) suelen mandar solo el ticker;
        # sin esto la ficha queda con nombre/sector "Unknown" para siempre.
        # Enriquecemos desde Finnhub (best-effort: si falla, queda el stub).
        try:
            CompanyEnrichmentService().enrich(db, company)
        except Exception:  # noqa: BLE001 - el ensure nunca debe fallar por esto
            logger.warning("enrich fallo para %s", ticker, exc_info=True)
        fill_default_currency(company)
    else:
        if payload.name and company.name == company.ticker:
            company.name = payload.name.strip()
        if payload.exchange and company.exchange == "UNKNOWN":
            company.exchange = payload.exchange.strip().upper()
        if payload.sector and company.sector == "Unknown":
            company.sector = payload.sector.strip()
        if payload.industry and company.industry == "Unknown":
            company.industry = payload.industry.strip()
        if payload.domicile_country and not company.domicile_country:
            company.domicile_country = payload.domicile_country.strip()
        # La ficha ya existia con identidad en placeholder (p.ej. sector
        # "Unknown"): un ensure posterior es tambien oportunidad de
        # clasificarla, no solo el barrido manual. Best-effort (1 llamada
        # Finnhub por ensure afectado; si falla, queda como estaba).
        if CompanyEnrichmentService.needs_enrichment(company):
            try:
                # Enfriamiento: una ficha inenriquecible (industria no
                # mapeada) no llama a Finnhub en cada ensure, para siempre.
                CompanyEnrichmentService().enrich(db, company, respect_cooldown=True)
            except Exception:  # noqa: BLE001 - el ensure nunca debe fallar por esto
                logger.warning("enrich fallo para %s", ticker, exc_info=True)
    db.commit()
    db.refresh(company)
    return company


class IdentityVerificationRequest(BaseModel):
    ticker: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9]+(?:[.\-][A-Za-z0-9]+)*$")


class IdentityVerificationResponse(BaseModel):
    ticker: str
    verified: bool
    already_in_master: bool = False
    reasons: list[str] = []
    sec: dict | None = None
    provider: dict | None = None
    company: CompanyOut | None = None


def _homonym_conflict(db: Session, ticker: str, verified_name: str) -> str | None:
    """Homónimo con otra identidad en el maestro -> motivo de rechazo, o None.

    La doble coincidencia SEC+proveedor solo contrasta el símbolo en EE. UU.;
    sin ancla al emisor esperado confirmaría ALM como Almonty aunque el
    usuario busque Almirall (ALM.MC). Si el maestro ya conoce el ticker base
    (con o sin sufijo de mercado) con un nombre INCOMPATIBLE, el símbolo es
    ambiguo y no se verifica nada automáticamente.
    """
    from app.services.company_identity_verification import names_compatible

    candidates = list(
        db.scalars(
            select(Company).where(
                (Company.ticker == ticker)
                | Company.ticker.like(
                    f"{ticker.replace('%', '\\%').replace('_', '\\_')}.%",
                    escape="\\",
                )
            )
        ).all()
    )
    for company in candidates:
        if not names_compatible(company.name, verified_name):
            return (
                f"ticker_ambiguo: el maestro conoce {company.ticker} "
                f"«{company.name}», que no coincide con la identidad SEC/proveedor"
            )
    return None


async def _identity_lookup(ticker: str) -> tuple[dict | None, dict | None, str | None]:
    """Las dos lecturas externas (SEC company_tickers, Finnhub profile2).

    Sin efectos secundarios. Devuelve (entrada SEC, perfil proveedor, error de
    proveedor); cualquier fuente caída deja su evidencia en None (fail closed).
    """
    from app.services.connectors.finnhub import FinnhubClient
    from app.services.connectors.sec import SECClient

    entry = None
    try:
        mapping = await SECClient().ticker_map()
        for item in mapping.values():
            if isinstance(item, dict) and str(item.get("ticker", "")).upper() == ticker:
                entry = item
                break
    except Exception:  # noqa: BLE001 - la SEC caída no puede verificar: fail closed
        logger.warning("identity-verification: SEC no disponible para %s", ticker, exc_info=True)
    profile = None
    error = None
    finnhub = FinnhubClient()
    if not finnhub.configured():
        error = "proveedor_no_configurado"
    else:
        try:
            profile = await finnhub.profile(ticker)
        except Exception:  # noqa: BLE001 - proveedor caído: fail closed
            error = "proveedor_no_disponible"
            logger.warning("identity-verification: Finnhub no disponible para %s", ticker, exc_info=True)
    return entry, profile, error


def _identity_verdict(db: Session, ticker: str) -> tuple[IdentityVerificationResponse, Company | None]:
    """Veredicto de doble coincidencia + homónimos. SOLO LECTURA: nunca escribe.

    Devuelve (respuesta, compañía existente o None). La creación queda para
    el POST explícito.
    """
    from app.services.company_identity_verification import compare_identities

    existing = resolve_company(db, ticker)
    if existing is not None:
        return (
            IdentityVerificationResponse(
                ticker=ticker, verified=True, already_in_master=True,
                reasons=["ya_en_maestro: la ficha ya existía"],
                company=CompanyOut.model_validate(existing),
            ),
            existing,
        )

    sec_entry, provider_profile, provider_error = run_from_any_context(_identity_lookup(ticker))
    verdict = compare_identities(ticker, sec_entry, provider_profile)
    reasons = list(verdict.reasons)
    if provider_error and provider_profile is None:
        reasons = [provider_error if r.startswith("proveedor_sin_perfil") else r for r in reasons]

    if verdict.verified and verdict.sec is not None:
        conflict = _homonym_conflict(db, ticker, verdict.sec["name"])
        if conflict is not None:
            reasons.append(conflict)
            return (
                IdentityVerificationResponse(
                    ticker=ticker, verified=False, reasons=reasons,
                    sec=verdict.sec, provider=verdict.provider,
                ),
                None,
            )

    return (
        IdentityVerificationResponse(
            ticker=ticker, verified=verdict.verified, reasons=reasons,
            sec=verdict.sec, provider=verdict.provider,
        ),
        None,
    )


@router.get("/identity-verification", response_model=IdentityVerificationResponse)
def get_identity_verification(
    ticker: Annotated[str, Query(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9]+(?:[.\-][A-Za-z0-9]+)*$")],
    db: Session = Depends(get_db),
) -> IdentityVerificationResponse:
    """Veredicto de identidad de un ticker fuera del maestro. SOLO LECTURA.

    Lo usa el render de /research/<ticker>: una petición GET de página jamás
    crea una ficha; la creación exige el POST (acción explícita del usuario).
    """
    response, _ = _identity_verdict(db, ticker.strip().upper())
    return response


def _enrich_unnamed_card(
    db: Session, company: Company, ticker: str
) -> IdentityVerificationResponse | None:
    """Da identidad real a una ficha stub (name == ticker) con doble coincidencia.

    Repite la comprobación completa (la de `_identity_verdict` no corrió: la
    ficha ya existía): SEC + proveedor coinciden, y ningún homónimo CON
    identidad en el maestro la contradice (otras fichas stub name == ticker
    no aportan evidencia, igual que en `card_name_carries_identity`). Solo
    escribe nombre (razón social SEC) y CIK; la bolsa queda como está para
    que el contraste de nombre del refresco SEC siga corriendo (fail closed).
    Sin doble coincidencia, con conflicto, o con las fuentes caídas: None y
    no se escribe nada.
    """
    from app.services.company_identity_verification import (
        compare_identities,
        is_us_exchange,
        name_carries_identity,
        names_compatible,
    )

    if name_carries_identity(getattr(company, "name", None), company.ticker):
        return None  # ficha con nombre: nada que enriquecer
    exchange = (company.exchange or "").strip().upper()
    if exchange != "UNKNOWN" and not is_us_exchange(company.exchange):
        # Stub con bolsa no-US ya conocida (p.ej. BME): enriquecerla con el
        # emisor SEC por pura coincidencia de ticker sería un falso aceptado.
        return None
    existing_cik = str(company.cik).zfill(10) if company.cik else None
    sec_entry, provider_profile, _error = run_from_any_context(_identity_lookup(ticker))
    verdict = compare_identities(ticker, sec_entry, provider_profile)
    if not verdict.verified or verdict.sec is None:
        return None
    if existing_cik is not None and existing_cik != str(verdict.sec["cik"]).zfill(10):
        return None  # conflicto de CIK: identidad ambigua, no escribir
    candidates = list(
        db.scalars(
            select(Company).where(
                (Company.ticker == ticker)
                | Company.ticker.like(
                    f"{ticker.replace('%', '\\%').replace('_', '\\_')}.%",
                    escape="\\",
                )
            )
        ).all()
    )
    for other in candidates:
        if other.id == company.id or not name_carries_identity(other.name, other.ticker):
            continue
        if not names_compatible(other.name, verdict.sec["name"]):
            return None  # homónimo con otra identidad en el maestro
    company.name = verdict.sec["name"].strip() or company.name
    if not company.cik:
        company.cik = str(verdict.sec["cik"]).zfill(10)
    provenance = "identity:sec+finnhub"
    sources = list(company.special_sources or [])
    if provenance not in sources:
        sources.append(provenance)
        company.special_sources = sources
    db.commit()
    db.refresh(company)
    return IdentityVerificationResponse(
        ticker=ticker, verified=True, already_in_master=True,
        reasons=["ficha_sin_nombre_enriquecida: doble coincidencia SEC+proveedor"],
        sec=verdict.sec, provider=verdict.provider,
        company=CompanyOut.model_validate(company),
    )


@router.post("/verify-identity", response_model=IdentityVerificationResponse)
def verify_identity(payload: IdentityVerificationRequest, db: Session = Depends(get_db)) -> IdentityVerificationResponse:
    """Crea la ficha stub SOLO con doble coincidencia SEC + proveedor verificada.

    Repite la comprobación completa (nunca confía en una verificación previa):
    ticker exacto y razón social compatible en SEC y proveedor, bolsa de
    EE. UU. y divisa declaradas por el proveedor, y sin homónimo con otra
    identidad en el maestro. La ficha creada lleva la procedencia etiquetada
    («identity:sec+finnhub»). Sin doble coincidencia no crea nada.
    """
    from app.services.company_identity_verification import compare_identities  # noqa: F401 - documenta la regla

    ticker = payload.ticker.strip().upper()
    response, existing = _identity_verdict(db, ticker)
    if not response.verified:
        return response
    if existing is not None:
        # Ficha ya en el maestro pero SIN nombre (alta masiva name == ticker:
        # 50 de las 208 UNKNOWN de prod, 3-dic-2026): la misma doble
        # coincidencia que crea fichas puede darle identidad real. Sin ella
        # la ficha no es elegible para SEC ni contrastable; con ella pasa a
        # tener razón social oficial y CIK, con la procedencia etiquetada.
        # Ficha con nombre: comportamiento de siempre, no se toca nada.
        enriched = _enrich_unnamed_card(db, existing, ticker)
        return enriched if enriched is not None else response

    # Doble coincidencia verificada: la identidad se crea con procedencia
    # etiquetada. Nombre = razón social SEC (registro oficial); bolsa, divisa
    # y país salen SIEMPRE de la evidencia del proveedor (sin valores por
    # defecto: el comparador ya rechazó el veredicto si faltan).
    assert response.sec is not None and response.provider is not None
    company = Company(
        ticker=ticker,
        name=response.sec["name"].strip() or response.provider["name"].strip(),
        exchange=response.provider["exchange"].strip().upper(),
        currency=response.provider["currency"].strip().upper(),
        sector="Unknown",
        industry="Unknown",
        cik=str(response.sec["cik"]).zfill(10),
        domicile_country=response.provider["country"] or None,
        company_type="research_candidate",
        valuation_model="unassigned",
        special_sources=["identity:sec+finnhub"],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    try:
        db.commit()
    except IntegrityError:
        # Doble clic en «Abrir ficha»: dos POST pasan la comprobación a la vez y
        # el segundo choca con el UNIQUE de ticker. La ficha ya existe: se
        # responde igual que si hubiera estado en el maestro (idempotente).
        db.rollback()
        winner = resolve_company(db, ticker)
        if winner is None:
            raise
        return IdentityVerificationResponse(
            ticker=ticker, verified=True, already_in_master=True,
            reasons=["ya_en_maestro: la ficha ya existía"],
            company=CompanyOut.model_validate(winner),
        )
    db.refresh(company)
    response.company = CompanyOut.model_validate(company)
    return response


@router.get("", response_model=list[CompanyOut])
def list_companies(
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: Session = Depends(get_db),
) -> list[Company]:
    return list(
        db.scalars(select(Company).order_by(Company.ticker).limit(limit).offset(offset)).all()
    )


MAX_BASICS_BATCH_TICKERS = 100
_COMPANY_SEARCH_DEFAULT_LIMIT = 15
# Tope del barrido aproximado: acota el coste por consulta aunque el master
# crezca; el orden por ticker lo hace determinista.
_COMPANY_SEARCH_FUZZY_SCAN_CAP = 20000


def _like_escape(term: str) -> str:
    """Escapa los comodines LIKE para que la busqueda sea siempre literal."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _fuzzy_company_matches(db: Session, term: str, limit: int) -> list[Company]:
    """Respaldo de erratas de /search: candidatas del master a una o dos letras.

    Solo se llama cuando la búsqueda literal no devuelve NADA, así nunca
    desplaza coincidencias literales. La política de umbrales (≥ 5 letras,
    distancia 1 hasta 7 letras y 2 desde 8) es la misma del Cerebro
    (app.services.company_names): una sola definición de «errata pequeña».
    """
    from app.services.company_names import ranked_name_matches

    candidates = db.scalars(
        select(Company).order_by(Company.ticker).limit(_COMPANY_SEARCH_FUZZY_SCAN_CAP)
    ).all()
    return ranked_name_matches(term, candidates, max_results=limit)


@router.get("/search", response_model=CompanySearchOut)
def search_companies(
    q: Annotated[str, Query(min_length=1, max_length=120)],
    limit: Annotated[int, Query(ge=1, le=25)] = _COMPANY_SEARCH_DEFAULT_LIMIT,
    db: Session = Depends(get_db),
) -> CompanySearchOut:
    """Busqueda de empresas en el master propio (ticker, nombre e ISIN).

    Primera fuente del buscador de la app: no consume la cuota del
    proveedor externo (60 req/min en plan free, compartida por toda la
    app) y devuelve los tickers CANONICOS del master. Orden: ticker o
    ISIN exacto, prefijo de ticker/ISIN, prefijo de nombre, parcial
    literal y parcial por palabras en cualquier orden («santander
    banco» encuentra «BANCO SANTANDER»: antes el LIKE de la frase entera
    no devolvía nada). El ISIN se busca tal como se copia de un extracto
    (con espacios o guiones, en minúsculas) y por prefijo desde 8
    caracteres con algún dígito, para no confundirlo con un ticker.
    Sin ninguna coincidencia literal hay un respaldo tolerante a erratas
    (caso real 2026-11-19: «Antrophic» no devolvía nada y la app solo
    ofrecía «Abrir la ficha de ANTROPHIC», una ficha vacía, el mismo día
    de la IPO de Anthropic).
    """
    term = q.strip()
    escaped = _like_escape(term)
    contains = f"%{escaped}%"
    prefix = f"{escaped}%"
    compact = re.sub(r"[\s-]+", "", term).upper()
    isin_exact = bool(re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", compact))
    isin_prefix = (
        not isin_exact
        and 8 <= len(compact) < 12
        and bool(re.fullmatch(r"[A-Z]{2}[A-Z0-9]+", compact))
        and any(ch.isdigit() for ch in compact)
    )
    tokens = [t for t in term.split() if t]
    token_match = (
        and_(
            *(
                or_(
                    Company.ticker.ilike(f"%{_like_escape(t)}%", escape="\\"),
                    Company.name.ilike(f"%{_like_escape(t)}%", escape="\\"),
                )
                for t in tokens
            )
        )
        if len(tokens) >= 2
        else None
    )
    literal_match = or_(
        Company.ticker.ilike(contains, escape="\\"),
        Company.name.ilike(contains, escape="\\"),
    )
    conditions = [literal_match]
    if token_match is not None:
        conditions.append(token_match)
    if isin_exact:
        conditions.append(Company.isin == compact)
    elif isin_prefix:
        conditions.append(Company.isin.ilike(f"{compact}%", escape="\\"))
    rank = case(
        (Company.ticker == term.upper(), 0),
        *([(Company.isin == compact, 0)] if isin_exact else []),
        (Company.ticker.ilike(prefix, escape="\\"), 1),
        *([(Company.isin.ilike(f"{compact}%", escape="\\"), 1)] if isin_prefix else []),
        (Company.name.ilike(prefix, escape="\\"), 2),
        (literal_match, 3),
        else_=4,
    )
    rows = list(
        db.scalars(
            select(Company)
            .where(or_(*conditions))
            .order_by(rank, Company.ticker)
            .limit(limit)
        ).all()
    )
    if not rows:
        rows = _fuzzy_company_matches(db, term, limit)
    return CompanySearchOut(
        results=[
            CompanySearchItemOut(
                ticker=c.ticker, name=c.name, exchange=c.exchange,
                currency=c.currency, isin=c.isin,
            )
            for c in rows
        ]
    )


@router.get("/basics", response_model=CompanyBasicsBatchOut)
def companies_basics_batch(
    tickers: Annotated[str, Query(min_length=1)],
    db: Session = Depends(get_db),
) -> CompanyBasicsBatchOut:
    """Basics (ticker/nombre/bolsa/divisa) de varias empresas en UNA llamada.

    Sustituye el fan-out de GET /{ticker} por simbolo de la watchlist
    (20+ round trips por carga de pagina; medido 2026-10-30: oleada de 16
    resolviendo en ~0,9 s desde el front). La resolucion va por ticker
    con la MISMA funcion del endpoint individual (resolve_company), asi
    la politica de alias (SAN.MC -> SAN) no puede divergir entre ambos;
    los exactos se leen juntos y los alias conservan el resolver individual.
    Todo va en una sola peticion HTTP. ``items`` va keyed por ticker PEDIDO (normalizado), no por el
    canonico, para que el caller no reimplemente la resolucion.
    """
    requested: list[str] = []
    seen: set[str] = set()
    for raw in tickers.split(","):
        normalized = raw.strip().upper()
        if normalized and normalized not in seen:
            seen.add(normalized)
            requested.append(normalized)
    if len(requested) > MAX_BASICS_BATCH_TICKERS:
        raise HTTPException(
            status_code=400,
            detail=f"Maximo {MAX_BASICS_BATCH_TICKERS} tickers por llamada",
        )
    # Exact matches always win in resolve_company. Batch only this unambiguous
    # phase; unresolved aliases keep that resolver's complete FIGI/listing policy.
    exact = {
        company.ticker: company
        for company in db.scalars(select(Company).where(Company.ticker.in_(requested)))
    } if requested else {}
    items: dict[str, CompanySearchItemOut] = {}
    missing: list[str] = []
    for ticker in requested:
        company = exact.get(ticker)
        if company is None:
            company = resolve_company(db, ticker)
        if company is None:
            missing.append(ticker)
        else:
            items[ticker] = CompanySearchItemOut(
                ticker=company.ticker,
                name=company.name,
                exchange=company.exchange,
                currency=company.currency,
                isin=company.isin,
            )
    return CompanyBasicsBatchOut(items=items, missing=missing)


@router.get("/{ticker}", response_model=CompanyOut)
def get_company(ticker: str, db: Session = Depends(get_db)) -> Company:

    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return company


@router.get("/{ticker}/red-flags")
def company_red_flags(ticker: str, db: Session = Depends(get_db)) -> dict:
    """Red flags contables deterministas (checklist Nico 7-dic-2026): formula,
    inputs con fuente y huecos declarados (sin_datos), nunca un 0 inventado.
    Solo lectura de FinancialFact, sin LLM."""
    from app.services.red_flags_service import compute_red_flags

    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return compute_red_flags(db, company)


@router.get("/{ticker}/data-depth")
def company_data_depth(ticker: str, db: Session = Depends(get_db)) -> dict:
    """Ejercicios, precios y transcripciones realmente guardados (medido, n/d con motivo)."""
    from app.services.data_depth_service import data_depth

    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return data_depth(db, company)


@router.get("/{ticker}/facts", response_model=list[FinancialFactOut])
def list_financial_facts(
    ticker: str,
    metric: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[FinancialFact]:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")

    query = (
        select(FinancialFact)
        .where(FinancialFact.company_id == company.id)
        # El frontend enlaza cada cifra a su fuente: una sola query extra para
        # todos los documentos en vez de un lazy load por hecho.
        .options(selectinload(FinancialFact.source))
    )
    if metric:
        query = query.where(FinancialFact.metric == metric)
    query = query.order_by(
        FinancialFact.fiscal_year.desc().nullslast(),
        desc(FinancialFact.created_at),
    ).limit(limit)
    rows = list(db.scalars(query).all())
    if not rows:
        rows = shared_public_facts(
            db,
            company.id,
            metric=metric,
            order_by=(
                FinancialFact.fiscal_year.desc().nullslast(),
                desc(FinancialFact.created_at),
            ),
            limit=limit,
            load_source=True,
        )
    return rows


@router.get("/{ticker}/financial-terminal")
def financial_terminal(
    ticker: str,
    metrics: str | None = None,
    years: int = Query(default=10, ge=1, le=20),
    periodicity: Literal["all", "annual", "quarterly"] = "all",
    db: Session = Depends(get_db),
) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    requested = (
        [item.strip() for item in metrics.split(",") if item.strip()]
        if metrics
        else None
    )
    return FinancialTerminalService().build(
        db,
        company,
        metrics=requested,
        years=years,
        periodicity=periodicity,
    )


@router.get("/{ticker}/ttm", response_model=CompanyTtmOut)
def company_ttm(ticker: str, db: Session = Depends(get_db)) -> dict:
    """Fundamentales actuales en TTM (últimos 4 trimestres), con respaldo FY.

    Flujos = suma de los 4 últimos trimestres consecutivos (Q4 = FY − 9M si no
    hay 10-Q del cuarto); balance = último trimestre. Cada métrica dice su base
    (TTM / FY / Q / SIN_DATOS) y su procedencia (OFICIAL / INFERIDO).
    """
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return build_company_ttm(db, company)


class CompanySplitEventOut(BaseModel):
    """Un split registrado (`CorporateAction`): misma forma que `CompanySplitEvent` del frontend."""

    id: int
    action_type: str
    effective_date: str | None = None
    ratio: float | None = None
    description: str
    applied: bool
    source: str


class CompanySplitsOut(BaseModel):
    """Forma de GET /api/companies/{ticker}/splits.

    Sin `response_model` el esquema OpenAPI no llevaba cuerpo de respuesta
    y el contrato frontend-backend (contract-drift) marcaba cada campo que
    el frontend tipa a mano en `CompanySplitsData`.
    """

    ticker: str
    as_of: str
    count: int
    events: list[CompanySplitEventOut]
    source: str


class CompanySplitsRefreshOut(BaseModel):
    """Resultado de POST .../splits/refresh (`SplitIngestionService.sync_company`).

    `source`, `skipped` y `fetched_at` solo llegan con `status` "ok";
    `error` solo con `no_safe_symbol` / `unavailable`.
    """

    ticker: str
    status: str
    source: str | None = None
    error: str | None = None
    inserted: int
    existing: int
    skipped: dict[str, int] | None = None
    fetched_at: str | None = None


@router.get("/{ticker}/splits", response_model=CompanySplitsOut)
def list_company_splits(ticker: str, db: Session = Depends(get_db)) -> CompanySplitsOut:
    """Splits (y reverse splits) registrados de la empresa.

    Lee las `CorporateAction` persistidas, la misma fuente que usa el
    ajuste por splits de PER y TTM. Sin filas, `events` sale vacío y
    `count` 0: un split que no está registrado no se adivina. La ingesta
    es `POST .../splits/refresh`.
    """
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    rows = db.scalars(
        select(CorporateAction)
        .where(
            CorporateAction.company_id == company.id,
            CorporateAction.action_type.in_(["split", "reverse_split"]),
            *tenant_filters(db, CorporateAction),
        )
        .order_by(CorporateAction.effective_date)
    ).all()
    return CompanySplitsOut(
        ticker=company.ticker,
        as_of=datetime.now(UTC).isoformat(),
        count=len(rows),
        events=[
            CompanySplitEventOut(
                id=row.id,
                action_type=row.action_type,
                effective_date=row.effective_date.isoformat()
                if row.effective_date
                else None,
                ratio=float(row.ratio) if row.ratio is not None else None,
                description=row.description or "",
                applied=row.applied,
                source=row.source,
            )
            for row in rows
        ],
        source="corporate_actions",
    )


@router.post("/{ticker}/splits/refresh", response_model=CompanySplitsRefreshOut)
async def refresh_company_splits(ticker: str, db: Session = Depends(get_db)) -> CompanySplitsRefreshOut:
    """Ingiere los splits declarados de la empresa (Yahoo, fallback FMP).

    Reusa `SplitIngestionService.sync_company`, el mismo servicio que el
    sync de cartera (`POST /corporate-actions/splits/sync`) pero para un
    solo ticker. Las filas llegan SIN APLICAR, con procedencia; aplicarlas
    es explícito vía `/corporate-actions/{id}/apply` tras verificar contra
    el aviso del emisor. Sin símbolo seguro o sin respuesta del proveedor
    el resultado trae `status` (`no_safe_symbol` / `unavailable`) e
    `inserted: 0`, nunca un 500.
    """
    def _refresh() -> dict:
        company = resolve_company(db, ticker)
        if not company:
            raise HTTPException(status_code=404, detail="Company not found")
        return run_from_any_context(
            SplitIngestionService().sync_company(db, ticker=ticker)
        )

    return CompanySplitsRefreshOut.model_validate(await run_in_threadpool(_refresh))


@router.get("/{ticker}/metrics/calculated", response_model=CalculatedMetricsResponse)
def list_calculated_metrics(
    ticker: str,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    db: Session = Depends(get_db),
) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")

    metrics = list(
        db.scalars(
            select(CalculatedMetric)
            .where(CalculatedMetric.company_id == company.id)
            .order_by(
                CalculatedMetric.fiscal_year.desc().nullslast(),
                desc(CalculatedMetric.created_at),
            )
            .limit(limit)
        ).all()
    )
    if not metrics:
        metrics = shared_public_calculated_metrics(
            db,
            company.id,
            order_by=(
                CalculatedMetric.fiscal_year.desc().nullslast(),
                desc(CalculatedMetric.created_at),
            ),
            limit=limit,
        )
    return {
        "ticker": company.ticker,
        "status": "persisted" if metrics else "not_generated",
        "metrics": [
            CalculatedMetricOut(
                id=result.id,
                company_id=company.id,
                metric=result.metric,
                value=result.value,
                unit=result.unit,
                period=result.period,
                fiscal_year=result.fiscal_year,
                fiscal_quarter=result.fiscal_quarter,
                status=result.status,
                definition_version=result.definition_version,
                formula=result.formula,
                numerator=result.numerator,
                denominator=result.denominator,
                source_fact_ids=result.source_fact_ids,
                calculation_trace=result.calculation_trace,
                confidence=result.confidence,
            )
            for result in metrics
        ],
    }


@router.post("/{ticker}/metrics/refresh", response_model=CalculatedMetricsResponse)
def refresh_calculated_metrics(
    ticker: str,
    db: Session = Depends(get_db),
) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    metrics = MetricCalculationService().calculate_all(db, company, persist=True)
    return {
        "ticker": company.ticker,
        "status": "calculated",
        "metrics": [
            CalculatedMetricOut(
                id=result.id,
                company_id=company.id,
                metric=result.metric,
                value=result.value,
                unit=result.unit,
                period=result.period,
                fiscal_year=result.fiscal_year,
                fiscal_quarter=result.fiscal_quarter,
                status=result.status,
                definition_version=result.definition_version,
                formula=result.formula,
                numerator=result.numerator,
                denominator=result.denominator,
                source_fact_ids=result.source_fact_ids,
                calculation_trace=result.calculation_trace,
                confidence=result.confidence,
            )
            for result in metrics
        ],
    }


@router.get("/{ticker}/changes-since")
def company_changes_since(
    ticker: str,
    since: datetime = Query(..., description="ISO 8601: ultima visita del usuario"),
    db: Session = Depends(get_db),
) -> dict:
    """Documentos, hechos y cambios de tesis creados despues de ``since``."""
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return changes_since(db, company.id, since)


@router.get("/{ticker}/novedades")
def company_novelties(
    ticker: str,
    days: int = Query(DEFAULT_DAYS, ge=1, le=MAX_DAYS, description="Ventana en dias (1-30)"),
    db: Session = Depends(get_db),
) -> dict:
    """Top 10 novedades guardadas de la ventana, con nivel de evidencia determinista."""
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return novelties(db, company, days=days)


@router.get("/{ticker}/long-term-model")
def long_term_model(
    ticker: str,
    db: Session = Depends(get_db),
) -> dict:
    """Return the source-aware 5–10 year fundamental model for a company."""
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    payload = FundamentalModelRepository().latest_payload(db, company)
    if not payload:
        return {
            "ticker": company.ticker,
            "status": "not_generated",
            "publishable": False,
        }
    return attach_assumption_sources(db, company.id, payload)


@router.post("/{ticker}/long-term-model/generate")
def generate_long_term_model(
    ticker: str,
    horizon: int = Query(default=5, ge=5, le=10),
    db: Session = Depends(get_db),
) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return LongTermModelService().build(db, company, horizon=horizon)


@router.get("/{ticker}/driver-assumptions")
def list_driver_assumptions(
    ticker: str,
    driver_key: str | None = None,
    scenario: Literal["bear", "base", "bull"] | None = None,
    db: Session = Depends(get_db),
) -> list[dict]:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    versions = DriverAssumptionService().list(
        db, company, driver_key=driver_key, scenario=scenario
    )
    driver_keys = {
        driver.id: driver.driver_key
        for driver in db.scalars(
            select(FundamentalDriver).where(
                FundamentalDriver.id.in_({version.driver_id for version in versions})
            )
        ).all()
    } if versions else {}
    return [
        driver_assumption_payload(
            version, driver_key=driver_keys.get(version.driver_id)
        )
        for version in versions
    ]


@router.post("/{ticker}/driver-assumptions", status_code=201)
def create_driver_assumption(
    ticker: str,
    payload: DriverAssumptionCreate,
    horizon: int = Query(default=5, ge=5, le=10),
    db: Session = Depends(get_db),
) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    try:
        version = DriverAssumptionService().create(
            db,
            company,
            driver_key=payload.driver_key,
            fiscal_year=payload.fiscal_year,
            scenario=payload.scenario,
            value=payload.value,
            source=payload.source,
            user_override=payload.user_override,
            confidence=payload.confidence,
            rationale=payload.rationale,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    model = LongTermModelService().build(db, company, horizon=horizon)
    return {
        "assumption": driver_assumption_payload(version, driver_key=payload.driver_key),
        "model_version": model.get("persistence"),
    }


@router.get("/{ticker}/inferred-inputs")
def list_inferred_inputs(ticker: str, db: Session = Depends(get_db)) -> list[dict]:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    tenant_id = db.info.get("tenant_id")
    if tenant_id is None:
        return []
    rows = db.scalars(
        select(InferredInput)
        .where(InferredInput.tenant_id == tenant_id, InferredInput.company_id == company.id)
        .order_by(desc(InferredInput.id))
        .limit(50)
    ).all()
    return [inferred_input_payload(row) for row in rows]


@router.post("/{ticker}/inferred-inputs", status_code=201)
def create_inferred_input(
    ticker: str,
    payload: InferredInputCreate,
    db: Session = Depends(get_db),
) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    company_id = company.id
    db.commit()  # Close reads before acquiring the tenant/company-pair write lock.
    try:
        row = InferredInputService().create_guarded(
            db,
            company_id,
            input_key=payload.input_key,
            value=payload.value,
            base=payload.base,
            source_urls=payload.source_urls,
            origin=payload.origin,
        )
    except InferredInputError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return inferred_input_payload(row)


class InferredInputLLMRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input_key: Literal["fcf_margin", "wacc", "terminal_growth"] = "fcf_margin"


@router.post("/{ticker}/inferred-inputs/llm", status_code=201)
async def create_inferred_input_llm(
    ticker: str,
    payload: InferredInputLLMRequest,
    db: Session = Depends(get_db),
) -> dict:
    """Estima FCF, WACC o crecimiento terminal desde extractos ingeridos. Guarda INFERIDO."""

    def _infer() -> dict:
        try:
            return inferred_input_payload(
                run_from_any_context(infer_input(db, ticker, input_key=payload.input_key))
            )
        except InferenceQuotaExceeded as exc:
            db.rollback()
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        except InferenceRejected as exc:
            db.rollback()
            status = {"empresa_no_encontrada": 404, "llm_deshabilitado": 503, "presupuesto_agotado": 503}.get(
                exc.reason, 422
            )
            detail = "N/D: sin extractos ingeridos con URL https para esta empresa" if exc.reason == "sin_fuentes" else (
                f"Inferencia rechazada: {exc.reason}"
            )
            raise HTTPException(status_code=status, detail=detail) from exc

    # SQLAlchemy y el LLM son sincronos: todo corre en un hilo del pool y la
    # corutina del servicio puentea con run_from_any_context. Inline en el
    # "async def", la inferencia bloqueaba el event loop del proceso.
    return await run_in_threadpool(_infer)


@router.get("/{ticker}/snapshot", response_model=CompanySnapshotOut)
def company_snapshot(
    ticker: str,
    db: Session = Depends(get_db),
) -> CompanySnapshotOut:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return CompanySnapshotService().build(db, company)


@router.post("/{ticker}/snapshot/refresh", response_model=CompanySnapshotOut)
def refresh_company_snapshot(
    ticker: str,
    horizon: int = Query(default=5, ge=5, le=10),
    db: Session = Depends(get_db),
) -> CompanySnapshotOut:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    MetricCalculationService().calculate_all(db, company, persist=True)
    LongTermModelService().build(db, company, horizon=horizon)
    MoatService().assess(db, company, persist=True)
    return CompanySnapshotService().build(db, company)


@router.get("/{ticker}/decision-journal")
def decision_journal(ticker: str, db: Session = Depends(get_db)) -> list[dict]:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    from app.services.journal_trade_link import journal_entries_payload

    return journal_entries_payload(db, company, DecisionJournalService().list(db, company))


@router.get("/{ticker}/decision-journal/trades")
def decision_journal_trades(ticker: str, db: Session = Depends(get_db)) -> list[dict]:
    """Compras y ventas del ticker que se pueden enlazar a una entrada del diario."""
    from app.services.journal_trade_link import journal_trades

    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return journal_trades(db, company)


@router.put("/{ticker}/decision-journal/{entry_id}/transaction")
def link_decision_journal_trade(
    ticker: str,
    entry_id: int,
    payload: DecisionJournalTradeLink,
    db: Session = Depends(get_db),
) -> dict:
    from app.services.journal_trade_link import journal_entry_payload

    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    try:
        entry = DecisionJournalService().link_transaction(
            db, company, entry_id, payload.transaction_id
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return journal_entry_payload(db, entry)


@router.post("/{ticker}/decision-journal", status_code=201)
def create_decision_journal_entry(
    ticker: str,
    payload: DecisionJournalCreate,
    db: Session = Depends(get_db),
) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    from app.services.journal_trade_link import journal_entry_payload

    try:
        entry = DecisionJournalService().create(
            db,
            company,
            decision=payload.decision,
            rationale=payload.rationale,
            what_must_be_true=[item.strip() for item in payload.what_must_be_true if item.strip()],
            transaction_id=payload.transaction_id,
            risks=payload.risks,
            invalidation_conditions=payload.invalidation_conditions,
            filing_alert_id=payload.filing_alert_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    from app.services.product_metrics import emit_product_event

    kind = {
        "buy": "ampliar",
        "hold": "mantener",
        "trim": "reducir",
        "sell": "salir",
        "watch": "vigilar",
        "avoid": "evitar",
    }[payload.decision]
    emit_product_event(db, "decision_saved", {"kind": kind})
    return journal_entry_payload(db, entry)


@router.put("/{ticker}/decision-journal/{entry_id}/outcome")
def record_decision_journal_outcome(
    ticker: str,
    entry_id: int,
    payload: DecisionJournalOutcome,
    db: Session = Depends(get_db),
) -> dict:
    """Cierra/revisa una decisión con su resultado; el historial se conserva."""
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    from app.services.journal_trade_link import journal_entry_payload

    try:
        entry = DecisionJournalService().record_outcome(
            db, company, entry_id, verdict=payload.verdict, note=payload.note
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return journal_entry_payload(db, entry)


@router.get("/{ticker}/decision-lessons/taxonomy")
def decision_lesson_taxonomy(ticker: str, db: Session = Depends(get_db)) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return {"taxonomy": sorted(DECISION_ERROR_TAXONOMY)}


@router.get("/{ticker}/decision-lessons")
def decision_lessons(ticker: str, db: Session = Depends(get_db)) -> list[dict]:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return [
        DecisionLearningService.payload(item)
        for item in DecisionLearningService.list(db, company)
    ]


@router.post("/{ticker}/decision-lessons/propose")
def propose_decision_lessons(
    ticker: str, db: Session = Depends(get_db)
) -> list[dict]:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return [
        DecisionLearningService.payload(item)
        for item in DecisionLearningService().propose_from_reviews(db, company)
    ]


@router.put("/{ticker}/decision-lessons/{lesson_id}")
def update_decision_lesson(
    ticker: str,
    lesson_id: int,
    payload: DecisionLessonUpdate,
    db: Session = Depends(get_db),
) -> dict:
    company = resolve_company(db, ticker)
    lesson = db.get(DecisionLesson, lesson_id)
    if not company or not lesson or lesson.company_id != company.id:
        raise HTTPException(status_code=404, detail="Decision lesson not found")
    try:
        item = DecisionLearningService().update(
            db,
            lesson,
            taxonomy=payload.taxonomy,
            cause=payload.cause,
            error=payload.error,
            lesson_text=payload.lesson,
            future_application=payload.future_application,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return DecisionLearningService.payload(item)


@router.post("/{ticker}/decision-lessons/{lesson_id}/action")
def decide_decision_lesson(
    ticker: str,
    lesson_id: int,
    payload: DecisionLessonAction,
    db: Session = Depends(get_db),
) -> dict:
    company = resolve_company(db, ticker)
    lesson = db.get(DecisionLesson, lesson_id)
    if not company or not lesson or lesson.company_id != company.id:
        raise HTTPException(status_code=404, detail="Decision lesson not found")
    try:
        item = DecisionLearningService().decide(
            db,
            lesson,
            action=payload.action,
            actor=str(db.info.get("user_id") or "local-user"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return DecisionLearningService.payload(item)


@router.get("/{ticker}/management-credibility")
def management_credibility(ticker: str, db: Session = Depends(get_db)) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return ManagementCredibilityService().dashboard(db, company)


@router.post("/{ticker}/management-credibility/promises", status_code=201)
def register_management_promise(
    ticker: str,
    payload: ManagementPromiseCreate,
    db: Session = Depends(get_db),
) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    try:
        row = ManagementCredibilityService().register(
            db, company, **payload.model_dump()
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ManagementCredibilityService.payload(row)


@router.post("/{ticker}/management-credibility/import-call-claims")
def import_management_call_claims(
    ticker: str, db: Session = Depends(get_db)
) -> list[dict]:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return [
        ManagementCredibilityService.payload(row)
        for row in ManagementCredibilityService().import_call_claims(db, company)
    ]


@router.post("/{ticker}/management-credibility/reconcile")
def reconcile_management_promises(
    ticker: str, db: Session = Depends(get_db)
) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    ManagementCredibilityService().reconcile(db, company)
    return ManagementCredibilityService().dashboard(db, company)


@router.put("/{ticker}/management-credibility/promises/{promise_id}/explanation")
def update_management_explanation(
    ticker: str,
    promise_id: int,
    payload: ManagementExplanationUpdate,
    db: Session = Depends(get_db),
) -> dict:
    company = resolve_company(db, ticker)
    promise = db.get(ManagementPromise, promise_id)
    if not company or not promise or promise.company_id != company.id:
        raise HTTPException(status_code=404, detail="Management promise not found")
    row = ManagementCredibilityService().set_explanation(
        db, promise, payload.explanation
    )
    return ManagementCredibilityService.payload(row)


@router.get("/{ticker}/expectation-reality")
def expectation_reality(ticker: str, db: Session = Depends(get_db)) -> list[dict]:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return [_expectation_payload(item) for item in ExpectationRealityService().list(db, company)]


@router.post("/{ticker}/expectation-reality/review")
def review_expectation_reality(
    ticker: str,
    db: Session = Depends(get_db),
) -> list[dict]:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return [_expectation_payload(item) for item in ExpectationRealityService().review(db, company)]


def _expectation_payload(item) -> dict:
    return {
        "id": item.id,
        "model_version_id": item.model_version_id,
        "forecast_id": item.forecast_id,
        "actual_fact_id": item.actual_fact_id,
        "actual_metric_id": item.actual_metric_id,
        "actual_source_type": item.actual_source_type,
        "semantics": item.semantics,
        "fiscal_year": item.fiscal_year,
        "metric": item.metric,
        "expected_value": item.expected_value,
        "actual_value": item.actual_value,
        "variance": item.variance,
        "variance_percent": item.variance_percent,
        "status": item.status,
        "reviewed_at": item.reviewed_at,
        "trace": item.trace,
    }


@router.get("/{ticker}/peers/comparison")
def peer_comparison(
    ticker: str,
    limit: int = Query(default=8, ge=1, le=20),
    metrics: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")

    # Sin métricas explícitas manda el modelo sectorial del servicio
    # (un banco no se compara por margen bruto/FCF: SAN salía vacío).
    metric_names = [item.strip() for item in metrics.split(",") if item.strip()] if metrics else None
    # GET solo lectura: nunca persiste. Recalcular y guardar metricas va por POST.
    return PeerComparisonService().compare(
        db,
        company,
        limit=limit,
        metrics=metric_names,
        refresh=False,
    )


@router.post("/{ticker}/peers/comparison/refresh")
def refresh_peer_comparison(
    ticker: str,
    limit: int = Query(default=8, ge=1, le=20),
    metrics: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")

    # Sin métricas explícitas manda el modelo sectorial del servicio
    # (un banco no se compara por margen bruto/FCF: SAN salía vacío).
    metric_names = [item.strip() for item in metrics.split(",") if item.strip()] if metrics else None
    return PeerComparisonService().compare(
        db,
        company,
        limit=limit,
        metrics=metric_names,
        refresh=True,
    )


@router.get("/{ticker}/peers/analysis")
def peer_analysis(
    ticker: str,
    limit: int = Query(default=8, ge=1, le=20),
    db: Session = Depends(get_db),
) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return PeerAnalysisService().analyze(db, company, limit=limit)


@router.get("/{ticker}/moat")
def moat_assessment(
    ticker: str,
    db: Session = Depends(get_db),
) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return MoatService().read(db, company)


@router.get("/{ticker}/moat/durability")
def moat_durability(
    ticker: str,
    db: Session = Depends(get_db),
) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return MoatDurabilityService().durability(db, company)


@router.get("/{ticker}/moat/segment-notes")
def moat_segment_notes(
    ticker: str,
    db: Session = Depends(get_db),
) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return MoatSegmentNotesService().segment_notes(db, company)


@router.post("/{ticker}/moat/refresh")
def refresh_moat_assessment(
    ticker: str,
    db: Session = Depends(get_db),
) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return MoatService().assess(db, company, persist=True)


@router.post("/{ticker}/red-team")
def run_red_team(ticker: str, db: Session = Depends(get_db)) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    run = RedTeamService().run(db, company)
    return _red_team_payload(run)


@router.get("/{ticker}/red-team/latest")
def latest_red_team(ticker: str, db: Session = Depends(get_db)) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    run = RedTeamService().latest(db, company)
    if not run:
        raise HTTPException(status_code=404, detail="No red-team run found")
    return _red_team_payload(run)


def _red_team_payload(run) -> dict:
    return {
        "id": run.id,
        "company_id": run.company_id,
        "thesis_version_id": run.thesis_version_id,
        "status": run.status,
        "score": run.score,
        "strongest_bear_case": run.strongest_bear_case,
        "findings": run.findings,
        "broken_assumptions": run.broken_assumptions,
        "missing_risks": run.missing_risks,
        "falsification_tests": run.falsification_tests,
        "model": run.model,
        "prompt_version": run.prompt_version,
        "trace": run.trace,
        "created_at": run.created_at,
    }


@router.post("/{ticker}/refresh/fmp", response_model=FinancialRefreshResponse)
async def refresh_fmp_financials(ticker: str, db: Session = Depends(get_db)) -> dict:
    # Resolve + ingesta son trabajo sincrono (sqlalchemy, parseo, escrituras):
    # corren en un hilo del pool; la corutina del servicio puentea con
    # run_from_any_context. Inline bloqueaban el event loop del proceso.
    def _refresh() -> dict:
        company = resolve_company(db, ticker)
        if not company:
            raise HTTPException(status_code=404, detail="Company not found")

        try:
            # BYOK pieza 6d: si la request lleva tenant y ese tenant tiene
            # clave propia de FMP, la ingesta se paga con su cuota; si no,
            # cliente global de siempre.
            tenant_id = db.info.get("tenant_id")
            client = (
                fmp_client_for_tenant(db, tenant_id)
                if isinstance(tenant_id, int)
                else FMPClient()
            )
            return run_from_any_context(
                FinancialIngestionService().refresh_from_fmp(
                    db=db,
                    company=company,
                    client=client,
                )
            )
        except RuntimeError as exc:
            # El RuntimeError envuelve el texto del error de httpx, que lleva la
            # URL completa con la api key del proveedor en la query.
            raise HTTPException(status_code=424, detail=safe_detail(exc, 424)) from exc
        except httpx.HTTPStatusError as exc:
            # Sanitize: httpx exception text embeds the full request URL,
            # which carries the FMP api key - never log or return it.
            status = exc.response.status_code
            if status == 402:
                # El plan gratuito de FMP no cubre mercados fuera de US ni
                # algunos endpoints; mensaje accionable en vez de un error crudo.
                raise HTTPException(
                    status_code=424,
                    detail=ui_error(424, "fmp_plan_market_uncovered").detail,
                ) from None
            raise HTTPException(
                status_code=424,
                detail=f"FMP request failed with HTTP {status}",
            ) from None

    return await run_in_threadpool(_refresh)


@router.post("/{ticker}/refresh/sec", response_model=FinancialRefreshResponse)
async def refresh_sec_financials(ticker: str, db: Session = Depends(get_db)) -> dict:
    def _refresh() -> dict:
        company = resolve_company(db, ticker)
        if not company:
            raise HTTPException(status_code=404, detail="Company not found")
        try:
            service = FinancialIngestionService()
            result = run_from_any_context(service.refresh_from_sec(db=db, company=company))
        except RuntimeError as exc:
            # El RuntimeError envuelve el texto del error de httpx, que lleva la
            # URL completa con la api key del proveedor en la query.
            raise HTTPException(status_code=424, detail=safe_detail(exc, 424)) from exc
        # Completa el contrato FinancialRefreshResponse (la via SEC solo importa
        # hechos, no statements; el resumen se calcula aqui para no meter queries
        # extra en el servicio).
        result["statements_imported"] = 0
        result["latest_periods"] = service.latest_periods(db, company)
        result["valuation_input_ready"] = service.valuation_input_ready(db, company)
        return result

    return await run_in_threadpool(_refresh)


@router.post("/{ticker}/refresh/esef", response_model=FinancialRefreshResponse)
async def refresh_esef_financials(ticker: str, db: Session = Depends(get_db)) -> dict:
    """Fundamentales IFRS anuales desde el snapshot ESEF local (IBEX reviewed)."""

    def _refresh() -> dict:
        company = resolve_company(db, ticker)
        if not company:
            raise HTTPException(status_code=404, detail="Company not found")
        try:
            service = FinancialIngestionService()
            # refresh_from_esef es una corutina sin awaits internos: la
            # lectura del snapshot y las escrituras son sincronas.
            result = run_from_any_context(service.refresh_from_esef(db=db, company=company))
        except RuntimeError as exc:
            # El RuntimeError envuelve el texto del error de httpx, que lleva la
            # URL completa con la api key del proveedor en la query.
            raise HTTPException(status_code=424, detail=safe_detail(exc, 424)) from exc
        result["statements_imported"] = 0
        return result

    return await run_in_threadpool(_refresh)


@router.post("/{ticker}/refresh/yahoo-fundamentals", response_model=FinancialRefreshResponse)
async def refresh_yahoo_fundamentals(ticker: str, db: Session = Depends(get_db)) -> dict:
    """Fundamentales anuales NO oficiales (Yahoo) para emisores sin SEC/ESEF del mapa revisado."""

    def _refresh() -> dict:
        from app.services.yahoo_fundamentals_service import refresh_from_yahoo

        company = resolve_company(db, ticker)
        if not company:
            raise HTTPException(status_code=404, detail="Company not found")
        try:
            result = refresh_from_yahoo(db, company)
        except RuntimeError as exc:
            raise HTTPException(status_code=424, detail=safe_detail(exc, 424)) from exc
        service = FinancialIngestionService()
        result["latest_periods"] = service.latest_periods(db, company)
        result["valuation_input_ready"] = service.valuation_input_ready(db, company)
        result["statements_imported"] = 0
        return result

    return await run_in_threadpool(_refresh)


@router.post("/{ticker}/refresh/wacc")
async def refresh_wacc_inputs(
    ticker: str, db: Session = Depends(get_db)
) -> dict:
    def _refresh() -> dict:
        company = resolve_company(db, ticker)
        if not company:
            raise HTTPException(status_code=404, detail="Company not found")
        try:
            return run_from_any_context(WaccInputService().refresh(db, company))
        except RuntimeError as exc:
            # El RuntimeError envuelve el texto del error de httpx, que lleva la
            # URL completa con la api key del proveedor en la query.
            raise HTTPException(status_code=424, detail=safe_detail(exc, 424)) from exc

    return await run_in_threadpool(_refresh)


@router.get("/{ticker}/share-capital")
def company_share_capital(ticker: str, db: Session = Depends(get_db)) -> dict:
    from app.services.share_capital_service import build_share_capital

    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail=ui_error(404, "company_not_found").detail)
    return build_share_capital(db, company)


@router.get("/{ticker}/management-alignment")
def company_management_alignment(ticker: str, db: Session = Depends(get_db)) -> dict:
    from app.services.management_alignment import read_alignment
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail=ui_error(404, "company_not_found").detail)
    data = read_alignment(db, company)
    if data["status"] == "pendiente":
        from app.workers.dramatiq_app import coalesced_send, recompute_management_alignment
        try:
            # EV-5011: el actor exige tenant_id Y user_id (_session); sin user_id
            # el job moria con ValueError tras encolarse. Sin ambos, no se encola.
            tenant_id, user_id = db.info.get("tenant_id"), db.info.get("user_id")
            if tenant_id is None or not user_id:
                raise ValueError("falta tenant_id o user_id en la sesion")
            coalesced_send(recompute_management_alignment, tenant_id=tenant_id, user_id=user_id, company_id=company.id)
        except Exception:
            logger.warning("No se pudo encolar alineación %s", ticker, exc_info=True)
            data["reason"] += " No se ha podido encolar el cálculo; el job periódico volverá a intentarlo."
    return data
