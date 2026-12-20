import logging
import unicodedata
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import desc, func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, selectinload
from starlette.concurrency import run_in_threadpool

from app.core.cache import (
    DCA_SCHEDULE_PREFIX,
    DCA_SCHEDULE_TTL,
    MARKET_DATA_PREFIX,
    MARKET_DATA_TTL,
    cached,
    invalidate_dca_cache,
    tenant_from_first_db_arg,
)
from app.core.database import get_db
from app.core.local_date import local_today
from app.core.tenancy import tenant_filters
from app.core.ui_errors import ui_error
from app.models import (
    Company,
    DcaAlertOverride,
    DcaSignalState,
    EarningsDate,
    FinancialFact,
    MarketPrice,
    WatchItem,
)
from app.schemas.api import (
    ThesisCoverageOut,
    WatchlistAttentionThesisOut,
    WatchlistItemOut,
    WatchlistMetricsOut,
    WatchlistMonitorOut,
)
from app.services.dca_on_add import (
    enqueue_dca_on_add,
    enqueue_market_data_on_add,
    is_news_preparing,
    is_preparing,
)
from app.services.earnings_dates_service import is_fresh
from app.services.fair_value_service import resolve_fair_values
from app.services.fundamentals_seed_service import enqueue_fundamentals_seed
from app.services.tracked_analysis import (
    enqueue_tracked_analysis,
    thesis_coverage,
    tracked_statuses,
)
from app.valuation.relative_rank import engine_peer_ratios, relative_ranks, value_ratio

logger = logging.getLogger(__name__)

router = APIRouter()


class WatchItemCreate(BaseModel):
    # Letras/cifras separadas por un solo «.» o «-» (BRK.B, BF-B, 0700.HK): «.»,
    # «-» o «A..B» se daban de alta y encolaban análisis y siembra de la SEC
    # para un símbolo que no existe.
    symbol: str = Field(
        min_length=1, max_length=20, pattern=r"^[A-Za-z0-9]+(?:[.\-][A-Za-z0-9]+)*$"
    )
    company: str | None = Field(default=None, max_length=255)
    # Omitted on upsert preserves the saved choice; new rows default to True.
    auto_analysis_enabled: bool | None = None

    @field_validator("company")
    @classmethod
    def _single_line_label(cls, value: str | None) -> str | None:
        # Un NUL hace fallar el INSERT en Postgres (500) y un salto de línea
        # rompe la fila del listado: la etiqueta es una sola línea de texto.
        if value is not None and any(
            unicodedata.category(char) in {"Cc", "Zl", "Zp"} for char in value
        ):
            raise ValueError("La etiqueta no puede llevar saltos de línea ni caracteres de control")
        return value


# Cache del monitor: 2 min por (tenant, lote ordenado, dia). El payload ya
# declara la fecha de cada cifra (last_close_date, fair_value_as_of), asi que
# servirlo 2 min no finge frescura; sin cache, un timeout del front tiraba
# el calculo entero y la siguiente carga recomputaba las mismas decenas de
# empresas hasta volver a agotar el tope (todo N/D en bucle).
WATCHLIST_MONITOR_CACHE_TTL = 120

# Sondas LATERAL del monitor (solo PG): una por empresa contra el indice
# unico (company_id, date), en vez de ventanas/escaneos sobre toda la
# historia. company_ids son ints leidos de la base, ligados como array.
# El minimo conserva la ventana ORM: su desempate anterior no es estable
# y cambiarlo alteraria low_52w_date cuando hay cierres empatados.
# nosemgrep: gerarai-tenant-raw-sql -- market_prices es global (sin tenant); ids ligados como array tipado.
_MONITOR_CIERRE_LATERAL_PG = """
    SELECT m.company_id, m.close, m.date, m.quote_currency
    FROM unnest(CAST(:ids AS integer[])) AS v(cid)
    CROSS JOIN LATERAL (
      SELECT company_id, close, date, quote_currency FROM market_prices
      WHERE company_id = v.cid AND close IS NOT NULL AND close > 0
      ORDER BY date DESC LIMIT 1) m
"""
_MONITOR_SESIONES_LATERAL_PG = """
    SELECT v.cid, (SELECT count(*) FROM market_prices
      WHERE company_id = v.cid AND close IS NOT NULL AND close > 0
        AND date >= :cutoff) AS n
    FROM unnest(CAST(:ids AS integer[])) AS v(cid)
"""


def _payload(item: WatchItem) -> dict:
    return {
        "id": item.id,
        "symbol": item.symbol,
        "company": item.company,
        "auto_analysis_enabled": item.auto_analysis_enabled,
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "updated_at": item.updated_at.isoformat() if item.updated_at else None,
    }


def _find_watch_item(db: Session, symbol: str) -> WatchItem | None:
    """Fila del tenant activo para ``symbol`` (ya normalizado en mayúsculas)."""
    return db.scalar(select(WatchItem).where(WatchItem.symbol == symbol))


@router.get("", response_model=list[WatchlistItemOut],
            response_model_exclude_unset=True)
def list_watchlist(db: Session = Depends(get_db)) -> list[dict]:
    """Watch items of the active tenant, most recently added first.

    Tenant scoping is applied implicitly by the session (see database.py):
    rows are only visible when their tenant_id matches the signed identity.
    """
    # Desempate por id: altas en el mismo instante (importaciones, dos
    # pestañas) no deben bailar entre páginas de un refresco a otro.
    items = db.scalars(
        select(WatchItem).order_by(desc(WatchItem.created_at), desc(WatchItem.id))
    ).all()
    states = tracked_statuses(db, [item.symbol for item in items])
    return [{**_payload(item), "analysis": states.get(item.symbol)} for item in items]


@router.post("", status_code=201)
def upsert_watch_item(
    payload: WatchItemCreate, db: Session = Depends(get_db)
) -> dict:
    """Add a symbol to the watchlist, or update its label if it exists."""
    # Solo se dan de alta empresas que existen (watchlist_ticker_validation):
    # un símbolo que el proveedor no conoce -> 422 sin fila ni trabajos
    # encolados; un alias (GOOGLE, BFIT con ISIN de Basic-Fit) se guarda con su
    # ticker canónico y, si ya está en la watchlist, se devuelve esa fila.
    from app.services.watchlist_ticker_validation import resolve_watch_symbol

    requested = payload.symbol.strip().upper()
    item = _find_watch_item(db, requested)
    symbol = requested
    if item is None:
        verdict = resolve_watch_symbol(db, requested)
        if verdict.status == "unknown":
            if verdict.suggestions:
                raise ui_error(
                    422, "watchlist_ticker_unknown_hint",
                    ticker=requested, suggestions=", ".join(verdict.suggestions),
                )
            raise ui_error(422, "watchlist_ticker_unknown", ticker=requested)
        symbol = verdict.ticker.strip().upper()
        if symbol != requested:
            item = _find_watch_item(db, symbol)
    created = item is None
    resume = item is not None and not item.auto_analysis_enabled and payload.auto_analysis_enabled is True
    if item is None:
        item = WatchItem(symbol=symbol, company=payload.company)
        db.add(item)
    elif payload.company is not None:
        item.company = payload.company
    if payload.auto_analysis_enabled is not None:
        item.auto_analysis_enabled = payload.auto_analysis_enabled
    try:
        db.commit()
    except IntegrityError:
        # Doble clic o dos pestañas: otra petición dio de alta el mismo
        # símbolo entre la lectura y el commit. La restricción única
        # (tenant, símbolo) lo para; respondemos con la fila existente en
        # vez de un 500.
        db.rollback()
        item = _find_watch_item(db, symbol)
        if item is None:
            raise
        created = False
        resume = not item.auto_analysis_enabled and payload.auto_analysis_enabled is True
        if payload.company is not None:
            item.company = payload.company
        if payload.auto_analysis_enabled is not None:
            item.auto_analysis_enabled = payload.auto_analysis_enabled
        db.commit()
    db.refresh(item)
    if created:
        # Ficha Company minima (global, idempotente, sin red ni divisa inventada): sin ella el simbolo queda fuera del
        # calendario de resultados (followed_companies parte de Company). Nunca rompe el alta.
        try:
            from app.services.company_enrichment_service import ensure_company_stub

            ensure_company_stub(db, symbol, enrich=False)
        except Exception:  # noqa: BLE001 - la ficha es best-effort; el worker de tesis la crea si falta
            db.rollback()
            logger.warning("watchlist: ficha minima de %s no creada", symbol, exc_info=True)
        db.refresh(item)
    if (created or resume) and item.auto_analysis_enabled:
        try:
            enqueue_tracked_analysis(db, symbol)
        except Exception:
            db.rollback()  # Following succeeds even if the analysis outbox fails.
    if created:
        # Los hechos son por tenant: siembra automatica para que la ficha no
        # salga vacia hasta pulsar «Refrescar SEC» (hallazgo del tester).
        enqueue_fundamentals_seed(db, symbol)
        # Señal DCA en segundo plano: la ficha no espera al barrido diario.
        enqueue_dca_on_add(db, [symbol])
        # Historial de precios y noticias del ticker, sin esperar a los barridos.
        enqueue_market_data_on_add(db, symbol)
    # Alta o cambio de ticker: el listado DCA cacheado incluye la watchlist.
    invalidate_dca_cache(db=db)
    if created:
        from app.services.product_metrics import emit_product_event

        emit_product_event(db, "watchlist_item_added")
    return _payload(item)


@router.get("/thesis-coverage", response_model=ThesisCoverageOut)
def watchlist_thesis_coverage(db: Session = Depends(get_db)) -> dict:
    """Cobertura de tesis de los valores seguidos: la metrica visible al entrar."""
    return thesis_coverage(db)


@router.delete("/{symbol}", status_code=204)
def delete_watch_item(symbol: str, db: Session = Depends(get_db)) -> None:
    item = _find_watch_item(db, symbol.strip().upper())
    if item is None:
        raise HTTPException(status_code=404, detail=ui_error(404, "ticker_not_in_watchlist").detail)
    db.delete(item)
    db.commit()
    invalidate_dca_cache(db=db)

@router.get("/monitor", response_model=WatchlistMonitorOut)
def watchlist_monitor(
    tickers: str = Query(..., description="CSV de tickers, max 60"),
    db: Session = Depends(get_db),
) -> dict:
    """Datos densos por ticker para el monitor de watchlist.

    Solo datos propios o de fuentes publicas con trazabilidad: minimo de 52
    semanas y la rentabilidad 1M/1A desde ``market_prices`` (ingesta propia),
    proximo resultado desde
    la tabla ``earnings_dates`` que el job ``earnings_dates_refresh`` renueva
    dos veces al dia (Yahoo Finance + calendario publico de NASDAQ + filas
    manuales con su enlace) y comparacion con el valor justo UNICO
    (``fair_value_service``: tesis publicada o motor, con su procedencia en
    ``fair_value_source``/``_label``). Cualquier pieza sin dato va a ``None``;
    nunca se inventa.

    El monitor NO consulta NASDAQ en vivo: hacerlo ponia una espera de red de
    hasta 8 s (deadline del conector) en el TTFB de cada vista de watchlist
    cuando faltaba alguna fecha guardada. Una fecha aun sin refrescar aparece
    como "sin fecha" hasta el siguiente pase del job; cada fecha mostrada
    lleva su ``source_label`` y las automaticas sin renovar en 3 dias se
    ocultan (``is_fresh``), nunca se exhiben como vigentes.
    """
    # All monitor reads are synchronous ORM/valuation work. A sync endpoint
    # keeps them in FastAPI's worker pool instead of freezing the event loop.
    wanted = list(dict.fromkeys(t.strip().upper() for t in tickers.split(",") if t.strip()))[:60]
    if not wanted:
        return {"items": {}, "earnings_status": "stored"}
    # Hoy en Madrid (no el dia UTC del servidor): la ventana de 52 semanas y
    # la frescura de fechas se deciden con el dia del usuario. El dia va en
    # la clave de cache: al cambiar de dia se recalcula, nunca se sirve la
    # ventana de ayer como si fuera la de hoy. Lote ordenado: el mismo
    # conjunto en otro orden es la misma lectura y comparte cache.
    return _watchlist_monitor_payload(db, ",".join(sorted(wanted)), local_today().isoformat())


@cached(
    prefix=f"{MARKET_DATA_PREFIX}:watchlist_monitor",
    ttl=WATCHLIST_MONITOR_CACHE_TTL,
    category="market_data",
    extract_tenant=tenant_from_first_db_arg,
    # Un payload degradado (comparables o resultados caídos, resto
    # servido) no se fija en caché: la siguiente lectura recalcula la
    # pieza caída en vez de servir el hueco como fresco 120 s.
    cache_if=lambda payload: not (isinstance(payload, dict) and payload.get("_degraded")),
)
def _watchlist_monitor_payload(db: Session, tickers_csv: str, today_iso: str) -> dict:
    """Payload del monitor, cacheado en Redis con singleflight.

    Antes cada carga recalculaba el lote entero (ventanas de precios, valor
    justo y comparables) sin cache: con ~47 empresas y el backend cargado
    pasaba del tope del front, el cliente abortaba, el resultado se tiraba
    y la siguiente carga repetia el mismo calculo hasta el mismo timeout.
    Con cache, el calculo que termina en el backend —aunque el cliente ya
    haya abortado— queda guardado y la siguiente lectura lo sirve al
    instante; las peticiones concurrentes del mismo lote comparten un solo
    calculo (singleflight del decorador). Sin Redis o sin tenant conocido,
    fail-open: se calcula como antes y nunca se comparte clave entre
    tenants (el valor justo de tesis es por tenant).
    """
    wanted = tickers_csv.split(",") if tickers_csv else []
    today = date.fromisoformat(today_iso)
    cutoff = today - timedelta(days=365)

    companies = db.scalars(select(Company).where(Company.ticker.in_(wanted))).all()
    company_ids = [company.id for company in companies]
    valid_price = (MarketPrice.company_id.in_(company_ids),
                   MarketPrice.close.isnot(None), MarketPrice.close > 0)

    def ranked_prices(order, *, recent=False):
        ranked = select(
            MarketPrice.id,
            func.row_number().over(partition_by=MarketPrice.company_id, order_by=order).label("rank"),
        ).where(*valid_price)
        if recent:
            ranked = ranked.where(MarketPrice.date >= cutoff)
        ranked = ranked.subquery()
        return {row.company_id: row for row in db.scalars(
            select(MarketPrice).join(ranked, MarketPrice.id == ranked.c.id)
            .where(ranked.c.rank == 1)
        ).all()}

    if db.get_bind().dialect.name == "postgresql" and company_ids:
        # Sondas LATERAL (constantes junto a _payload): medido en lab
        # (60 empresas, 4,9M precios) closes 65 -> 0,5 ms, counts 39 -> 4 ms;
        # minimo sin cambios, mismo numero constante de consultas.
        closes = {
            row.company_id: row
            for row in db.execute(sa.text(_MONITOR_CIERRE_LATERAL_PG), {"ids": company_ids}).all()
        }
        counts = {
            row.cid: row.n
            for row in db.execute(
                sa.text(_MONITOR_SESIONES_LATERAL_PG), {"ids": company_ids, "cutoff": cutoff}
            ).all()
        }
    else:
        # Constant query count: do not fetch one year's session IDs per company.
        counts = dict(db.execute(
            select(MarketPrice.company_id, func.count(MarketPrice.id))
            .where(*valid_price, MarketPrice.date >= cutoff)
            .group_by(MarketPrice.company_id)
        ).all())
    lows = ranked_prices(MarketPrice.close.asc(), recent=True)
    # Split efectivo dentro de las 52 semanas: los cierres anteriores estan en
    # la base vieja (un contrasplit 1:10 dejaba el minimo diez veces abajo).
    # Solo cuentan los cierres desde el ultimo split; consulta extra solo para
    # las pocas companias con split en la ventana. Los mismos eventos sirven
    # para no publicar una rentabilidad con bases de acciones distintas.
    from app.services.split_adjustment import split_events_by_company

    split_events = split_events_by_company(db, company_ids)
    split_cutoffs = {
        company_id: max(recent)
        for company_id, events in split_events.items()
        if (recent := [day for day, _ratio in events if cutoff < day <= today])
    }
    if split_cutoffs:
        # One bounded window per split company, enforced in SQL. The old loop
        # issued two queries per company, even though all windows are known.
        since = sa.case(split_cutoffs, value=MarketPrice.company_id)
        split_prices = (
            MarketPrice.company_id.in_(list(split_cutoffs)),
            MarketPrice.close.isnot(None), MarketPrice.close > 0,
            MarketPrice.date >= since,
        )
        split_counts = dict(db.execute(
            select(MarketPrice.company_id, func.count(MarketPrice.id))
            .where(*split_prices).group_by(MarketPrice.company_id)
        ).all())
        ranked = select(
            MarketPrice.id,
            func.row_number().over(
                partition_by=MarketPrice.company_id,
                order_by=(MarketPrice.close.asc(), MarketPrice.date.asc()),
            ).label("rank"),
        ).where(*split_prices).subquery()
        split_lows = {row.company_id: row for row in db.scalars(
            select(MarketPrice).join(ranked, MarketPrice.id == ranked.c.id)
            .where(ranked.c.rank == 1)
        ).all()}
        for company_id in split_cutoffs:
            counts[company_id] = split_counts.get(company_id, 0)
            if company_id in split_lows:
                lows[company_id] = split_lows[company_id]
            else:
                lows.pop(company_id, None)
    if db.get_bind().dialect.name != "postgresql" or not company_ids:
        closes = ranked_prices(MarketPrice.date.desc())
    # Máximo de 52 semanas y cierres base de 1M/1A en UNA sola consulta: la
    # página pide el monitor en lote y no puede permitirse una lectura por
    # símbolo. Cada rama es un row_number por empresa contra el índice único
    # (company_id, date). Los cierres base deben caer cerca del corte (10/14
    # días): una serie con un hueco de meses no publica como «1M» un tramo de
    # otro periodo.
    cutoff_1m = today - timedelta(days=30)
    base_slack = {"1m": 10, "1y": 14}
    history_branches: list[sa.Select[int, str, Decimal, date, str | None]] = []
    if company_ids:
        for horizon, anchor in (("1m", cutoff_1m), ("1y", cutoff)):
            ranked_history = select(
                MarketPrice.company_id.label("company_id"),
                sa.literal(horizon).label("horizon"),
                MarketPrice.close.label("close"),
                MarketPrice.date.label("day"),
                MarketPrice.quote_currency.label("quote_currency"),
                func.row_number().over(
                    partition_by=MarketPrice.company_id,
                    order_by=MarketPrice.date.desc(),
                ).label("rank"),
            ).where(
                MarketPrice.company_id.in_(company_ids),
                MarketPrice.close.isnot(None), MarketPrice.close > 0,
                MarketPrice.date <= anchor,
                MarketPrice.date >= anchor - timedelta(days=base_slack[horizon]),
            ).subquery()
            history_branches.append(
                select(
                    ranked_history.c.company_id, ranked_history.c.horizon,
                    ranked_history.c.close, ranked_history.c.day,
                    ranked_history.c.quote_currency,
                ).where(ranked_history.c.rank == 1)
            )
        # Mismo corte por split que el mínimo: un contrasplit deja los cierres
        # anteriores en otra base de acciones y el máximo saldría inflado.
        high_start = (
            sa.case(split_cutoffs, value=MarketPrice.company_id, else_=cutoff)
            if split_cutoffs else cutoff
        )
        ranked_high = select(
            MarketPrice.company_id.label("company_id"),
            sa.literal("high").label("horizon"),
            MarketPrice.close.label("close"),
            MarketPrice.date.label("day"),
            MarketPrice.quote_currency.label("quote_currency"),
            func.row_number().over(
                partition_by=MarketPrice.company_id,
                order_by=(MarketPrice.close.desc(), MarketPrice.date.asc()),
            ).label("rank"),
        ).where(
            MarketPrice.company_id.in_(company_ids),
            MarketPrice.close.isnot(None), MarketPrice.close > 0,
            MarketPrice.date >= high_start, MarketPrice.date <= today,
        ).subquery()
        history_branches.append(
            select(
                ranked_high.c.company_id, ranked_high.c.horizon,
                ranked_high.c.close, ranked_high.c.day,
                ranked_high.c.quote_currency,
            ).where(ranked_high.c.rank == 1)
        )
    highs: dict[int, tuple[float, date]] = {}
    base_closes: dict[tuple[int, str], tuple[float, date, str | None]] = {}
    for company_id, horizon, close, day, quote_currency in (
        db.execute(sa.union_all(*history_branches)).all() if history_branches else []
    ):
        if horizon == "high":
            highs[company_id] = (float(close), day)
        else:
            base_closes[(company_id, horizon)] = (float(close), day, quote_currency)

    def period_return(company_id: int, last, horizon: str) -> float | None:
        """Rentabilidad por cierres propios, o None si las bases no son comparables."""
        base = base_closes.get((company_id, horizon))
        if last is None or base is None:
            return None
        base_close, base_day, base_unit = base
        # Misma unidad de cotización en los dos extremos (GBp ≠ GBP); con una
        # divisa sin declarar en alguno, el cociente no es verificable.
        if not base_unit or not base_unit.strip() or last.quote_currency != base_unit:
            return None
        # Split entre el cierre base y hoy: la base está en otra escala de
        # acciones. Se publica N/D, no un porcentaje fabricado.
        if any(base_day < effective <= today for effective, _ratio in split_events.get(company_id, ())):
            return None
        current = float(last.close)
        if current <= 0 or base_close <= 0:
            return None
        return round((current / base_close - 1) * 100, 2)

    # Valor justo ÚNICO (tesis o motor, misma precedencia que inicio y screener).
    fair_values = resolve_fair_values(db, companies)

    from app.services.price_units import close_in_company_currency
    from app.valuation.currency import normalize_currency

    items: dict[str, dict] = {}
    # Valor justo / precio de cada ticker pedido: su puesto frente al resto
    # (app/valuation/relative_rank.py) sustituye al «infravalorada/sobrevalorada».
    target_ratios: dict[str, float | None] = {}
    for company in companies:
        ticker = str(company.ticker).upper()
        low_row = lows.get(company.id)
        last_close = closes.get(company.id)
        reading = fair_values[company.id]
        fair_value = reading["value"]
        price = float(last_close.close) if last_close is not None else None
        side = None
        fair_ratio = None
        if fair_value is not None and last_close is not None and fair_value > 0:
            # El valor justo va en la divisa de la empresa y el cierre en la
            # de la cotizacion: Londres guarda peniques (2.650 GBp frente a
            # 30 £ salia siempre «sobrevalorada»). Sin tipo de cambio, sin juicio.
            comparable = close_in_company_currency(
                db, Decimal(str(last_close.close)), quote_currency=last_close.quote_currency,
                company=company, on=last_close.date,
            )
            if comparable is not None:
                # Ficha en subunidad («GBX»): el cierre queda en peniques y el
                # valor justo va en libras (precio del modelo en divisa principal).
                comparable = comparable / Decimal(normalize_currency(company.currency)[1])
                ratio = value_ratio(fair_value, float(comparable))
                fair_ratio = ratio
                # Fuera de la banda de cordura 0,2x-5x (la misma que pinta la
                # fila) la cifra es orientación, no juicio fiable: sin lado
                # sobre/infravalorada y sin puesto relativo que la presente
                # como la más barata/cara. La cifra y su motivo siguen en la
                # fila con el badge de fuera de banda. Caducada tampoco da
                # lado ni puesto: la tarjeta ya le negaba el margen actual
                # y la cabecera la contaba como juicio vigente. El lado solo
                # existe para valor publicable; el orientativo conserva su
                # puesto relativo etiquetado como inferido en la fila.
                if ratio is not None and 0.2 <= ratio <= 5.0 and not reading.get("stale"):
                    if reading["publishable"]:
                        side = "infravalorada" if float(comparable) < fair_value else "sobrevalorada"
                    target_ratios[ticker] = ratio
                else:
                    target_ratios[ticker] = None
        high_row = highs.get(company.id)
        items[ticker] = {
            "low_52w": float(low_row.close) if low_row is not None else None,
            "low_52w_date": low_row.date.isoformat() if low_row is not None else None,
            "low_52w_sessions": counts.get(company.id, 0),
            "high_52w": high_row[0] if high_row is not None else None,
            "high_52w_date": high_row[1].isoformat() if high_row is not None else None,
            "last_close": price,
            "last_close_date": last_close.date.isoformat() if last_close is not None else None,
            "change_1m_pct": period_return(company.id, last_close, "1m"),
            "change_1y_pct": period_return(company.id, last_close, "1y"),
            "fair_value": fair_value,
            "fair_value_thesis_version": reading["thesis_version"],
            "fair_value_source": reading["source"],
            "fair_value_label": reading["label"],
            "fair_value_as_of": reading["as_of"],
            "fair_value_publishable": reading["publishable"],
            # Por que no hay cifra (p. ej. «faltan revenue, shares_diluted, fcf»);
            # None cuando hay valor justo.
            "fair_value_reason": reading.get("reason"),
            "fair_value_stale": bool(reading.get("stale")),
            "fair_value_ratio": fair_ratio,
            "fair_value_currency": reading.get("currency"),
            "valuation_side": side,
            "valuation_rank": None,
            "currency": company.currency,
            "next_earnings_date": None,
            "next_earnings_source": None,
            "next_earnings_confirmed": None,
        }

    # Todo ticker pedido sale en la respuesta, tambien sin fila Company
    # (altas heredadas o simbolo cualificado que no casa con el ticker
    # canonico): omitirlo lo convertia en un «sin respuesta del monitor»
    # permanente en el front aunque el monitor hubiera respondido entero,
    # sin rescate posible (nunca hubo lectura buena que rescatar). Sale
    # como sin valoracion CON su motivo, y sus resultados guardados (si
    # los hay) se rellenan abajo igual que los de cualquier empresa.
    for ticker in wanted:
        if ticker not in items:
            items[ticker] = {
                "low_52w": None,
                "low_52w_date": None,
                "low_52w_sessions": 0,
                "high_52w": None,
                "high_52w_date": None,
                "last_close": None,
                "last_close_date": None,
                "change_1m_pct": None,
                "change_1y_pct": None,
                "fair_value": None,
                "fair_value_thesis_version": None,
                "fair_value_source": None,
                "fair_value_label": "Sin valor justo",
                "fair_value_as_of": None,
                "fair_value_publishable": False,
                "fair_value_reason": "no_company_record",
                "fair_value_stale": False,
                "fair_value_ratio": None,
                "fair_value_currency": None,
                "valuation_side": None,
                "valuation_rank": None,
                "currency": None,
                "next_earnings_date": None,
                "next_earnings_source": None,
                "next_earnings_confirmed": None,
            }

    degraded = False
    if any(ratio is not None for ratio in target_ratios.values()):
        try:
            peers = engine_peer_ratios(db)
        except SQLAlchemyError:
            # Un fallo transitorio al leer comparables no puede servirse
            # como lectura fresca sin puestos: ese payload degradado
            # quedaba cacheado 120 s y la cabecera caía (p. ej. 26/55 ->
            # 21/55, un lote entero) entre refrescos. Se reintenta una vez
            # tras rollback; si persiste, degrada SOLO el puesto relativo
            # (pieza secundaria: queda None declarado) y el lote sirve
            # valor justo, rangos y resultados igual, marcado _degraded
            # para que la caché no lo fije como fresco. Antes el fallo
            # tiraba el lote entero de 12 y el front declaraba «sin
            # respuesta del monitor» para empresas cuyo valor justo ya
            # estaba calculado.
            db.rollback()
            try:
                peers = engine_peer_ratios(db)
            except SQLAlchemyError:
                db.rollback()
                peers = None
                degraded = True
        if peers is not None:
            for ticker, rank in relative_ranks(target_ratios, peers).items():
                items[ticker]["valuation_rank"] = rank

    # Proximos resultados: SOLO la tabla refrescada por el job (Yahoo/NASDAQ/
    # manual). Sin llamada en vivo: ver el docstring. earnings_status pasa a
    # describir el modo de servicio; el front solo lo usa para avisar cuando el
    # calendario en vivo fallaba ("unavailable"/"partial"), casos que ya no
    # existen en esta ruta (el cliente lo sigue emitiendo si la peticion falla).
    earnings_status = "stored"
    try:
        stored = db.execute(
            select(EarningsDate)
            .where(EarningsDate.ticker.in_(list(items) or [""]), EarningsDate.event_date >= today)
            .order_by(EarningsDate.event_date)
        ).scalars().all()
    except SQLAlchemyError:
        # Misma degradación por pieza: sin fechas de resultados el lote
        # sigue sirviendo valoración y rangos, con earnings_status
        # «unavailable» declarado y sin fijar el hueco en caché.
        db.rollback()
        stored = []
        earnings_status = "unavailable"
        degraded = True
    for row in stored:
        target = items.get(row.ticker)
        if not is_fresh(row):
            continue  # fecha automatica sin renovar: no se muestra
        if target is not None and target["next_earnings_date"] is None:
            target["next_earnings_date"] = row.event_date.isoformat()
            target["next_earnings_source"] = row.source_label
            target["next_earnings_confirmed"] = row.confirmed
    payload: dict[str, object] = {"items": items, "earnings_status": earnings_status}
    if degraded:
        payload["_degraded"] = True
    return payload



# Antigüedad máxima del ejercicio que da el PER de la watchlist (regla «per-antiguedad-v2»): 18 meses de calendario
# desde su cierre. El informe anual siguiente se publica a los 2-4 meses del cierre (10-K: 60-90 días; ESEF/UE: 4
# meses), así que pasados 18 meses ese informe lleva al menos ~2 meses publicado y el dato de la base está viejo.
# v1 contaba 548 días y nombraba la diferencia de MES DE CALENDARIO: un cierre 2025-07-31 leído el 2027-01-31 (549
# días, justo 18 meses) salía «hace 18 meses, más de 18», y un cierre 2025-03-15 leído el 2026-11-11 decía «hace 20
# meses» con 19 cumplidos. v2 cuenta MESES COMPLETOS con la misma regla para el corte y para el texto.
PER_MAX_ANNUAL_AGE_MONTHS = 18


def _today() -> date:
    """Fecha de hoy en Madrid (punto único para que los tests la fijen)."""
    return local_today()


def _whole_months_and_days(start: date, end: date) -> tuple[int, int]:
    """Meses completos de calendario entre ``start`` y ``end`` y los días que sobran (``end`` >= ``start``).

    Un mes se cumple el mismo día del mes siguiente; si ese día no existe, el último del mes (31-ene → 28/29-feb).
    """
    months = (end.year - start.year) * 12 + end.month - start.month
    if _add_months(start, months) > end:
        months -= 1
    return months, (end - _add_months(start, months)).days


def _add_months(day: date, months: int) -> date:
    """``day`` + ``months`` meses de calendario; sin ese día en el mes destino, su último día."""
    import calendar

    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def _stale_annual_reason(eps_row: FinancialFact, today: date) -> str | None:
    """Motivo de N/D si el ejercicio del BPA cerró hace más de ``PER_MAX_ANNUAL_AGE_MONTHS`` meses; si no, ``None``."""
    from app.services.ttm_service import _period_end

    end = _period_end(eps_row)
    if end is None or today <= end:
        return None
    months, days = _whole_months_and_days(end, today)
    if (months, days) <= (PER_MAX_ANNUAL_AGE_MONTHS, 0):
        return None
    if months == PER_MAX_ANNUAL_AGE_MONTHS:
        age = f"hace {months} meses y {days} {'día' if days == 1 else 'días'}"
    else:
        age = f"hace {months} meses"
    return (f"el último {eps_row.metric} anual es FY{eps_row.fiscal_year} (cierre {end.isoformat()}, {age}, "
            f"más de {PER_MAX_ANNUAL_AGE_MONTHS}): falta en la base el informe anual más reciente y un PER sobre "
            "ese ejercicio no es el actual")

def _canonical_ttm_per(
    db: Session, company: Company, price_row: MarketPrice | None, today: date,
) -> tuple[float | None, str | None, bool, float | None, float | None]:
    """PER canónico de la ficha en la watchlist (A15-4): último cierre /
    BPA diluido TTM de los hechos canónicos (``compute_company_ttm``, la
    misma fórmula que alimenta el PER de Vistazo), con cierre y
    procedencia en la cadena de fuente.

    Devuelve ``(per, fuente, bloqueado, eps, cierre)``: eps/cierre son el
    denominador/numerador usados (A18, recomputo con precio vivo en listas). ``bloqueado=True`` = hay BPA TTM
    vigente y la respuesta es N/D con motivo (pérdidas, cierre anterior a
    un split): no se cae al FY, que sería un PER de otro periodo compitiendo
    con el canónico. Sin BPA TTM vigente (sin 4 trimestres, viejo, otra
    divisa, sin cierre convertible) devuelve ``(None, None, False)`` y la
    ruta sigue con el respaldo FY de siempre, etiquetado «· FY» en la UI.
    Solo se leen los hechos de ``eps_diluted``: el TTM completo de la ficha
    por fila de watchlist sería N lecturas pesadas contra el pool.
    """
    if price_row is None:
        return None, None, False, None, None
    from decimal import Decimal

    from app.services.price_units import close_in_company_currency
    from app.services.screener_fundamentals import _unit_currency
    from app.services.split_adjustment import split_after_price, split_events_by_company
    from app.services.ttm_service import compute_company_ttm
    from app.valuation.currency import normalize_currency

    facts = db.execute(
        select(FinancialFact).options(selectinload(FinancialFact.source))
        .where(FinancialFact.company_id == company.id,
               FinancialFact.metric == "eps_diluted",
               FinancialFact.value.isnot(None))
    ).scalars().all()
    if not facts:
        return None, None, False, None, None
    split_events = split_events_by_company(db, [company.id]).get(company.id, [])
    eps = compute_company_ttm(facts, split_events, today).get("eps_diluted")
    if eps is None or eps.basis != "TTM" or eps.value is None or eps.period_end is None:
        return None, None, False, None, None
    # BPA TTM viejo: no es el actual; el respaldo FY aplica su propia
    # regla de antigüedad (per-antiguedad-v2) y decide.
    if today > eps.period_end and _whole_months_and_days(eps.period_end, today) > (PER_MAX_ANNUAL_AGE_MONTHS, 0):
        return None, None, False, None, None
    if eps.value <= 0:
        return None, (
            f"PER: N/D: eps_diluted TTM (cierre {eps.period_end.isoformat()}) = "
            f"{float(eps.value):g}: sin beneficio no hay PER"
        ), True, None, None
    eps_ccy = _unit_currency(eps.unit)
    list_ccy, company_divisor = normalize_currency(company.currency)
    if eps_ccy and list_ccy and eps_ccy != list_ccy:
        return None, None, False, None, None
    if split_after_price(split_events, price_row.date, today):
        return None, (
            f"PER: N/D: el último cierre ({price_row.date.isoformat()}) es "
            "anterior a un split ya efectivo y no se sabe si ya viene ajustado"
        ), True, None, None
    close = close_in_company_currency(
        db, Decimal(str(price_row.close)), quote_currency=price_row.quote_currency,
        company=company, on=price_row.date,
    )
    if close is None:
        return None, None, False, None, None
    # ADR (A19): el cierre es por ADR (N ordinarias) y el BPA del filing es
    # por ordinaria, la misma base que ya usan screener/Cerebro/motores
    # (screener_fundamentals divide el precio entre el ratio). Sin dividir,
    # ficha y watchlist enseñaban un PER N veces el del screener para el
    # mismo emisor (BABA x8, TSM x5, TM x10). Marcado ADR sin ratio válido:
    # N/D con motivo, nunca el múltiplo inflado. El eps devuelto va por
    # acción COTIZADA (ordinaria x ratio) para que el recomputo con precio
    # vivo de la lista (precio ADR / per_eps) dé el mismo PER.
    from app.valuation.engines.base import adr_ratio, is_adr_without_ratio

    if is_adr_without_ratio(company):
        return None, (
            "PER: N/D: ADR sin ratio válido (ordinarias por ADR): el cierre "
            "es por ADR y el BPA por ordinaria, sin el ratio el PER sale "
            "inflado por ese factor"
        ), True, None, None
    ratio = adr_ratio(company) or 1.0
    listed_close = float(close / Decimal(company_divisor))
    per = listed_close / (float(eps.value) * ratio)
    source = (
        f"PER: cierre {price_row.date.isoformat()} / eps_diluted TTM "
        f"(cierre {eps.period_end.isoformat()}, {eps.provenance})"
    )
    if ratio != 1.0:
        source += f"; 1 ADR = {ratio:g} ordinarias, BPA por ADR"
    return per, source, True, float(eps.value) * ratio, listed_close


def _live_per_eps(eps: float | None, price_row: MarketPrice | None, company: Company) -> float | None:
    """EPS expuesto para recomputar el PER con el precio VIVO de la fila.

    El precio vivo llega en la divisa (y subunidad) del listado, mientras
    que ``eps`` esta en la divisa de la compania: si el cierre tuvo que
    convertirse por FX (SHEL.L en GBp con EPS en USD) o la subunidad
    difiere (GBp frente a GBP), dividir precio vivo entre este EPS mezcla
    divisas y fabrica el ratio en silencio (auditoria ronda 9 sobre
    #8143). Solo se expone sin conversion: misma divisa principal y mismo
    divisor; en caso contrario None y la lista ensena el PER del cierre
    fechado, que si esta convertido correctamente.
    """
    if eps is None or price_row is None:
        return None
    from app.valuation.currency import normalize_currency

    quote_major, quote_divisor = normalize_currency(price_row.quote_currency)
    company_major, company_divisor = normalize_currency(company.currency)
    if not quote_major or quote_major != company_major or quote_divisor != company_divisor:
        return None
    return eps

@router.get("/metrics/{symbol}", response_model=WatchlistMetricsOut)
def watchlist_metrics(symbol: str, db: Session = Depends(get_db)) -> dict:
    # Medido en producción (2026-12-15): 5-9 s por ticker y la lista los pide
    # todos en paralelo en cada carga, sin caché: decenas de hilos del
    # threadpool y conexiones del pool repitiendo las mismas consultas de
    # capitalización/PER, que solo cambian con el cierre diario. El payload
    # va cacheado en Redis 5 min por tenant y símbolo con el singleflight
    # existente (un cálculo por clave; el resto relee), y declara su fecha
    # (market_cap_as_of / per_price_date), así que servirlo 5 min no finge
    # frescura. Sin Redis o sin tenant, fail-open: se calcula como antes.
    return _watchlist_metrics_payload(db, symbol.upper())


@cached(
    prefix=f"{MARKET_DATA_PREFIX}:watchlist_metrics",
    ttl=MARKET_DATA_TTL,
    category="market_data",
    extract_tenant=tenant_from_first_db_arg,
)
def _watchlist_metrics_payload(db: Session, symbol: str) -> dict:
    """Market cap y PER de respaldo para emisoras sin cobertura del
    proveedor US (QA AENA/ASML): market_cap del proveedor o derivado
    (precio x acciones, servicio derived_market_cap) y PER canónico =
    ultimo cierre / BPA diluido TTM (el mismo BPA que la ficha, A15-4),
    con respaldo cierre / EPS diluido del ultimo ejercicio anual cuando
    no hay TTM vigente. Nulo honesto cuando no hay base: nunca se
    fabrica el numero.
    """
    from datetime import timedelta

    company = db.scalar(select(Company).where(Company.ticker == symbol.upper()))
    if company is None:
        return {"market_cap": None, "per": None, "currency": None, "sources": []}

    today = _today()
    sources: list[str] = []

    # Capitalización canónica única (A18): la misma lectura que la ficha
    # (key-stats); antes la watchlist prefería Finnhub en línea US y la
    # ficha Yahoo, y la misma empresa enseñaba dos cifras.
    from app.services.derived_market_cap_service import canonical_market_cap

    cap = canonical_market_cap(db, company)
    market_cap = cap["value"] if cap is not None else None
    if cap is not None:
        sources.append(f"Capitalización: {cap['source']}")
    # Divisa/fecha/fuente PROPIAS del hecho de capitalización (A19): la
    # lista formateaba el cap con la divisa del listado y sin fecha, así
    # que un hecho en USD (backfill Finnhub, unit USD siempre) de una
    # emisora EUR se rotulaba en euros y un cap de hace meses parecía
    # vigente; la ficha ya enseñaba fuente y fecha y descartaba el hecho
    # si la divisa no era la del listado.
    cap_fields = {
        "market_cap_currency": cap["currency"] if cap is not None else None,
        "market_cap_source": cap["source"] if cap is not None else None,
        "market_cap_as_of": cap["as_of"] if cap is not None else None,
        "market_cap_derived": bool(cap["derived"]) if cap is not None else None,
    }

    price_row = db.execute(
        select(MarketPrice)
        .where(MarketPrice.company_id == company.id,
               MarketPrice.date >= today - timedelta(days=7),
               MarketPrice.close.isnot(None), MarketPrice.close > 0)
        .order_by(desc(MarketPrice.date)).limit(1)
    ).scalar_one_or_none()
    # PER canónico TTM primero (A15-4): la watchlist enseñaba el PER de
    # Finnhub o cierre/BPA FY mientras la ficha enseña precio/BPA TTM
    # canónico — dos PER distintos para la misma empresa según la pantalla.
    ttm_per, ttm_source, ttm_decided, ttm_eps, ttm_close = _canonical_ttm_per(db, company, price_row, today)
    if ttm_decided:
        if ttm_source:
            sources.append(ttm_source)
        return {**cap_fields, "market_cap": market_cap, "per": ttm_per,
                "currency": company.currency, "sources": sources,
                "per_eps": _live_per_eps(ttm_eps, price_row, company), "per_price": ttm_close,
                "per_price_date": price_row.date.isoformat() if price_row else None,
                "per_kind": "ttm" if ttm_per is not None else None}
    eps_candidates = db.execute(
        select(FinancialFact).options(selectinload(FinancialFact.source))
        .where(FinancialFact.company_id == company.id,
               FinancialFact.metric.in_(["eps_diluted", "eps_basic"]),
               FinancialFact.fiscal_quarter == "FY",
               FinancialFact.value.isnot(None))
        .order_by(desc(FinancialFact.fiscal_year), desc(FinancialFact.created_at))
    ).scalars().all()
    from app.services.esef_fact_quarantine import fact_quarantine_reason
    from app.services.reviewed_eps_adjustments import is_reviewed_eps_adjustment, select_watchlist_eps

    eps_row = select_watchlist_eps(eps_candidates)

    if eps_row is not None and (reason := fact_quarantine_reason(eps_row)):
        sources.append(f"PER: N/D: {reason}")
        return {**cap_fields, "market_cap": market_cap, "per": None,
                "currency": company.currency, "sources": sources}
    # Regla «per-antiguedad-v2»: un BPA anual cuyo ejercicio cerró hace más de 18 meses no es «el último
    # ejercicio»: el informe siguiente ya debería estar publicado y falta en la base (ERF.PA con el PER sobre
    # FY2024 en nov-2026; ASTS citando FY2021). N/D con el motivo, nunca el ratio viejo como si fuera actual.
    if eps_row is not None and (stale := _stale_annual_reason(eps_row, today)):
        sources.append(f"PER: N/D: {stale}")
        return {**cap_fields, "market_cap": market_cap, "per": None,
                "currency": company.currency, "sources": sources}
    # Regla «per-ultimo-ejercicio-v1»: el PER es del ÚLTIMO ejercicio, no del último con beneficio. Filtrar
    # EPS > 0 hacía que una empresa en pérdidas tomara el último año positivo (ABCL: PER 23,8 con el BPA de
    # 2022 tras tres años de pérdidas). Con pérdidas, N/D con la cifra.
    if eps_row is not None and float(eps_row.value) <= 0:
        sources.append(f"PER: N/D: {eps_row.metric} FY{eps_row.fiscal_year} = {float(eps_row.value):g} "
                       f"({eps_row.source_type}): sin beneficio no hay PER")
        return {**cap_fields, "market_cap": market_cap, "per": None,
                "currency": company.currency, "sources": sources}
    per = None
    fy_eps = fy_close = None
    if price_row is not None and eps_row is not None:
        # Divisa del EPS vs divisa del listado: el cierre almacenado es el
        # del listado de la Company (market_close_sync pide yahoo_symbol), y
        # mezclar un EPS en EUR con un cierre en USD fabrica el ratio (caso
        # real: PER de ASML 56x por cruzar ADR USD con EPS ESEF EUR). Misma
        # regla que el screener (_unit_currency): sin coincidencia, N/D.
        from app.services.screener_fundamentals import _unit_currency
        from app.services.split_adjustment import (
            fact_split_factor,
            split_after_price,
            split_events_by_company,
        )
        from app.valuation.currency import normalize_currency

        eps_ccy = _unit_currency(eps_row.unit)
        # Ficha en subunidad (TSCO.L en «GBX» / «GBp»): se compara la divisa
        # principal y el cierre se pasa a ella mas abajo («GBp».upper() era
        # GBP con el cierre en peniques: PER x100; «GBX» daba N/D).
        list_ccy, company_divisor = normalize_currency(company.currency)
        if eps_ccy and list_ccy and eps_ccy != list_ccy:
            sources.append(
                f"PER: N/D: EPS {eps_row.metric} FY{eps_row.fiscal_year} en "
                f"{eps_ccy} y cierre del listado en {list_ccy}: mezclar "
                "divisas fabrica el ratio")
            return {**cap_fields, "market_cap": market_cap, "per": None,
                    "currency": company.currency, "sources": sources}

        # El cierre es de hoy: EPS en acciones actuales o el PER sale
        # inflado por el factor de cualquier split posterior al ejercicio.
        # Un 10-K publicado tras el split ya viene reexpresado: regla unica
        # fact_split_factor (consciente del `filed`), hasta la fecha del cierre.
        split_events = split_events_by_company(db, [company.id]).get(company.id, [])
        # Cierre anterior a un split ya efectivo: base desconocida (vieja o ya
        # ajustada por el proveedor): PER N/D, como la valoracion (#3227).
        if split_after_price(split_events, price_row.date, today):
            sources.append(
                f"PER: N/D: el último cierre ({price_row.date.isoformat()}) es "
                "anterior a un split ya efectivo y no se sabe si ya viene ajustado")
            return {**cap_fields, "market_cap": market_cap, "per": None,
                    "currency": company.currency, "sources": sources}
        split_factor = fact_split_factor(
            split_events,
            period=eps_row.period,
            filed=eps_row.filed,
            cutoff=price_row.date,
        )
        # Cierre cotizado en otra divisa que las cuentas (SHEL.L en GBp con
        # EPS en USD): FX point-in-time a la divisa de la compania; sin tipo,
        # PER N/D (nunca peniques divididos por un EPS en dolares).
        from decimal import Decimal

        from app.services.price_units import close_in_company_currency

        close = close_in_company_currency(
            db, Decimal(str(price_row.close)), quote_currency=price_row.quote_currency,
            company=company, on=price_row.date,
        )
        if close is None:
            sources.append(
                f"PER: N/D: cierre en {price_row.quote_currency} sin tipo de cambio "
                f"a {company.currency} para {price_row.date.isoformat()}")
            return {**cap_fields, "market_cap": market_cap, "per": None,
                    "currency": company.currency, "sources": sources}
        # ADR (A19): misma regla que el TTM canónico y el screener: cierre
        # por ADR contra BPA por ordinaria exige el ratio; sin ratio válido
        # N/D con motivo. fy_eps va por acción cotizada (x ratio) para el
        # recomputo con precio vivo.
        from app.valuation.engines.base import adr_ratio, is_adr_without_ratio

        if is_adr_without_ratio(company):
            sources.append(
                "PER: N/D: ADR sin ratio válido (ordinarias por ADR): el "
                "cierre es por ADR y el BPA por ordinaria, sin el ratio el "
                "PER sale inflado por ese factor")
            return {**cap_fields, "market_cap": market_cap, "per": None,
                    "currency": company.currency, "sources": sources}
        ratio = adr_ratio(company) or 1.0
        fy_close = float(close / Decimal(company_divisor))
        fy_eps = float(eps_row.value) / float(split_factor) * ratio
        per = fy_close / fy_eps
        source = (f"PER: cierre {price_row.date.isoformat()} / "
                  f"{eps_row.metric} FY{eps_row.fiscal_year} ({eps_row.source_type})")
        if ratio != 1.0:
            source += f"; 1 ADR = {ratio:g} ordinarias, BPA por ADR"
        if split_factor != 1:
            source += (", EPS ajustado por split acumulado x"
                  f"{format(split_factor.normalize(), "f")}")
        if is_reviewed_eps_adjustment(eps_row):
            source += "; dato ajustado, PDF anual revisado: " + eps_row.source.source_url
        sources.append(source)

    return {**cap_fields, "market_cap": market_cap, "per": per,
            "currency": company.currency, "sources": sources,
            "per_eps": _live_per_eps(fy_eps, price_row, company), "per_price": fy_close,
            "per_price_date": price_row.date.isoformat() if per is not None and price_row else None,
            "per_kind": "fy" if per is not None else None}


# --- Senales DCA por niveles (watchlist + cartera) -------------------------



class DcaZoneOut(BaseModel):
    level: int
    key: str
    label: str
    zone: str
    color: str
    fg: str


class DcaSignalStateOut(BaseModel):
    level: int
    previous_level: int | None = None
    key: str
    label: str
    zone: str
    color: str
    fg: str
    status: str
    period: str
    signal_date: date
    close: float
    # "live": el nivel del periodo en formacion se calculo con el precio
    # actual descrito en live_*; close/signal_date siguen siendo el cierre.
    close_kind: str = "close"
    live_price: float | None = None
    live_session: str | None = None
    live_at: datetime | None = None
    currency: str | None = None
    currency_label: str | None = None
    metrics: dict[str, float | str | int | None] = Field(default_factory=dict)
    level_prices: dict[str, float | None] = Field(default_factory=dict)
    params_version: str
    data_source: str
    evaluated_at: datetime
    last_alerted_level: int | None = None
    last_alerted_period: str | None = None
    # Dias desde el ultimo cierre usado. Si supera DCA_MAX_DATA_AGE_DAYS el
    # nivel guardado ya no es actual (la evaluacion lo omite por datos viejos).
    data_age_days: int | None = None
    stale: bool = False
    # True cuando el nivel guardado lo calculo una formula distinta de la
    # vigente (cuenta como desactualizado aunque el cierre sea de hoy).
    params_outdated: bool = False


class DcaHitRateCellOut(BaseModel):
    horizon_months: int
    months: int
    pct_higher: float | None = None
    avg_return: float | None = None


class DcaHitRateRowOut(BaseModel):
    key: str
    label: str
    levels: list[int]
    signal_months: int
    color: str | None = None
    cells: list[DcaHitRateCellOut]


class DcaZoneVisitOut(BaseModel):
    start: str
    end: str
    months: int


class DcaZoneVisitsOut(BaseModel):
    available: bool = False
    reason: str | None = None
    levels: list[int] = Field(default_factory=list)
    months_completed: int = 0
    first_period: str | None = None
    last_period: str | None = None
    completed_visits: int = 0
    excluded_gap_visits: int = 0
    avg_months: float | None = None
    max_months: int | None = None
    visits: list[DcaZoneVisitOut] = Field(default_factory=list)
    open_visit_months: int | None = None
    params_version: str | None = None


class DcaHitRatesOut(BaseModel):
    symbol: str
    available: bool
    preparing: bool = False
    reason: str | None = None
    months_completed: int = 0
    first_period: str | None = None
    last_period: str | None = None
    horizons: list[int] = Field(default_factory=list)
    params_version: str | None = None
    evaluated_at: datetime | None = None
    rows: list[DcaHitRateRowOut] = Field(default_factory=list)
    zone_visits: DcaZoneVisitsOut | None = None
    disclaimer: str = "Histórico, hipotético. No es asesoramiento."


class DcaBacktestPlanOut(BaseModel):
    key: str
    label: str
    invested: float
    deployed: float
    cash_left: float
    shares: float
    avg_cost: float | None = None
    final_value: float
    multiple: float | None = None
    irr: float | None = None
    max_drawdown: float
    worst_unrealized: float
    buys: int
    irr_vs_plain: float | None = None
    value_vs_plain: float | None = None
    shares_per_money_vs_plain: float | None = None


class DcaBacktestLevelOut(BaseModel):
    level: int
    label: str
    color: str
    months: int


class DcaBacktestOut(BaseModel):
    symbol: str
    available: bool
    reason: str | None = None
    params_version: str | None = None
    currency: str | None = None
    currency_label: str | None = None
    data_source: str | None = None
    first_signal: str | None = None
    last_signal: str | None = None
    first_buy: date | None = None
    last_buy: date | None = None
    valued_at_period: str | None = None
    valued_at_date: date | None = None
    valued_month_complete: bool | None = None
    final_price: float | None = None
    months: int = 0
    base_amount: float = 100.0
    plans: list[DcaBacktestPlanOut] = Field(default_factory=list)
    levels: list[DcaBacktestLevelOut] = Field(default_factory=list)
    hit_rates: DcaHitRatesOut | None = None
    disclaimer: str = "Histórico, hipotético. No es asesoramiento."


class DcaSignalItemOut(BaseModel):
    symbol: str
    company_name: str | None = None
    sources: list[str]
    in_watchlist: bool
    in_portfolio: bool
    min_level_override: int | None = None
    effective_min_level: int
    alerts_on: bool
    state: DcaSignalStateOut | None = None
    # Por que no hay nivel: never_run | job_failed | skipped (con motivo).
    evaluation_status: str = "never_run"
    evaluation_reason: str | None = None


class DcaRunOut(BaseModel):
    status: str  # ok | error | running | interrupted
    trigger: str  # scheduler | manual
    started_at: datetime
    finished_at: datetime | None = None
    tracked: int
    evaluated: int
    skipped: int
    errors: int
    alerted: int
    error: str | None = None
    skipped_detail: list[dict] = Field(default_factory=list)
    errors_detail: list[dict] = Field(default_factory=list)


class DcaSignalsOut(BaseModel):
    alerts_enabled: bool
    # False = la evaluacion diaria (DCA_EVALUATION_ENABLED) esta apagada en el
    # servidor: ningun ticker tendra nivel salvo con «Evaluar ahora».
    evaluation_enabled: bool = True
    global_min_level: int
    directional_policy: bool = False
    up_min_level: int | None = None
    down_max_level: int | None = None
    trims_enabled: bool
    channels: list[str]
    email_configured: bool
    signal_months: int | None = None
    zones: list[DcaZoneOut]
    items: list[DcaSignalItemOut]
    # Ultima ejecucion de la evaluacion; null = nunca se ha ejecutado.
    last_run: DcaRunOut | None = None


class DcaMinLevelIn(BaseModel):
    # null = usar el global; 0 = avisos apagados para este ticker; 1-4 = minimo.
    min_level: int | None = Field(default=None, ge=0, le=4)


class DcaMinLevelOut(BaseModel):
    symbol: str
    min_level_override: int | None
    effective_min_level: int


class DcaEvaluateOut(BaseModel):
    tracked: int
    evaluated: int
    alerted: list[dict]
    skipped: list[dict]
    errors: list[dict]
    alerts_enabled: bool
    params_version: str
    requested: int = 0
    pending_remaining: int = 0
    cooldown_seconds: int = 300


def _dca_staleness(signal_date: date | None, today: date | None = None) -> tuple[int | None, bool]:
    """(dias desde el ultimo cierre, desactualizado) con el mismo limite que el job."""
    from zoneinfo import ZoneInfo

    from app.core.config import get_settings

    if signal_date is None:
        return None, False
    today = today or datetime.now(ZoneInfo("America/New_York")).date()
    age = max((today - signal_date).days, 0)
    return age, age > int(get_settings().dca_max_data_age_days)


def _dca_state_payload(state: DcaSignalState, *, today: date | None = None) -> dict:
    from app.services.dca_alert_copy import currency_label
    from app.services.dca_signal_engine import DEFAULT_PARAMS, ZONES

    zone = ZONES.get(state.level, ZONES[1])
    data_age_days, stale = _dca_staleness(state.signal_date, today)
    # Desactualizado tambien por FORMULA: un nivel calculado con una version
    # anterior (p. ej. estados nico-v1 persistidos tras el cambio a nico-v2)
    # no es actual aunque el cierre sea de hoy. La cola manual ya la recoge
    # como pendiente (pending_symbols); el listado ahora tambien lo declara.
    params_outdated = state.params_version != DEFAULT_PARAMS.version
    stale = stale or params_outdated
    return {
        "level": state.level,
        "previous_level": state.previous_level,
        "key": zone["key"],
        "label": zone["label"],
        "zone": zone["zone"],
        "color": zone["color"],
        "fg": zone["fg"],
        "status": state.status,
        "period": state.period,
        "signal_date": state.signal_date,
        "close": float(state.close),
        "close_kind": state.close_kind,
        "live_price": float(state.live_price) if state.live_price is not None else None,
        "live_session": state.live_session,
        "live_at": state.live_at,
        "currency": state.currency,
        "currency_label": currency_label(state.currency),
        "metrics": state.metrics or {},
        "level_prices": state.level_prices or {},
        "params_version": state.params_version,
        "params_outdated": params_outdated,
        "data_source": state.data_source,
        "evaluated_at": state.evaluated_at,
        "last_alerted_level": state.last_alerted_level,
        "last_alerted_period": state.last_alerted_period,
        "data_age_days": data_age_days,
        "stale": stale,
    }


@cached(
    prefix=f"{DCA_SCHEDULE_PREFIX}:signals_payload",
    ttl=DCA_SCHEDULE_TTL,
    category="dca_schedule",
    extract_tenant=tenant_from_first_db_arg,
)
def _dca_signals_payload(db: Session) -> dict:
    """Payload de GET /watchlist/dca-signals con cache Redis de 5 min por tenant.

    Se invalida por eventos ORM al tocar watchlist, posiciones, overrides,
    politica o estados DCA, y de forma explicita al terminar cada evaluacion.
    """
    from app.core.config import get_settings
    from app.services import dca_signal_service as dca
    from app.services.dca_signal_engine import DEFAULT_PARAMS, ZONES
    from app.services.email_delivery import smtp_configured

    settings = get_settings()
    tracked = dca.tracked_symbols(db)
    per_ticker = dca.overrides(db)
    from app.services.dca_alert_settings_service import effective_policy
    policy = effective_policy(db)
    states = {
        row.symbol.upper(): row
        for row in db.scalars(select(DcaSignalState).where(*tenant_filters(db, DcaSignalState)))
    }
    from app.services import dca_run_log

    run = dca_run_log.run_payload(dca_run_log.latest_run(db))
    items = []
    for symbol, item in tracked.items():
        override = per_ticker.get(symbol)
        effective = policy.up_min_level if policy else dca.effective_min_level(override, settings)
        state = states.get(symbol)
        items.append({
            "symbol": symbol,
            "company_name": item.company.name if item.company is not None else None,
            "sources": item.sources,
            "in_watchlist": "watchlist" in item.sources,
            "in_portfolio": "portfolio" in item.sources,
            "min_level_override": override,
            "effective_min_level": effective,
            "alerts_on": bool(settings.dca_alerts_enabled) and (effective > 0 or (policy is not None and policy.down_max_level > 0)),
            "state": _dca_state_payload(state) if state is not None else None,
            "evaluation_status": (ev := dca_run_log.item_evaluation(symbol, state is not None, run))["status"],
            "evaluation_reason": ev["reason"],
        })
    return {
        "alerts_enabled": bool(settings.dca_alerts_enabled),
        "evaluation_enabled": bool(settings.dca_evaluation_enabled),
        "global_min_level": policy.up_min_level if policy else int(settings.dca_alert_min_level),
        "directional_policy": policy is not None,
        "up_min_level": policy.up_min_level if policy else None,
        "down_max_level": policy.down_max_level if policy else None,
        "trims_enabled": bool(settings.dca_alert_trims),
        "channels": dca.alert_channels(settings),
        "email_configured": smtp_configured(settings),
        "signal_months": getattr(DEFAULT_PARAMS, "sma_months", None),
        "zones": [{"level": level, **zone} for level, zone in ZONES.items()],
        "items": items,
        "last_run": run,
    }


@router.get("/dca-signals", response_model=DcaSignalsOut)
def list_dca_signals(db: Session = Depends(get_db)) -> dict:
    """Nivel DCA actual de cada ticker de watchlist + cartera y su minimo de aviso."""
    return _dca_signals_payload(db)


class WatchlistNew13fItemOut(BaseModel):
    ticker: str
    status: str
    reason: str | None = None
    period: str | None = None
    new_positions: dict | None = None


class WatchlistNew13fOut(BaseModel):
    items: list[WatchlistNew13fItemOut]


@router.get("/new-13f", response_model=WatchlistNew13fOut)
def watchlist_new_13f(db: Session = Depends(get_db)) -> dict:
    """Nuevas posiciones institucionales (13F) de cada empresa de la watchlist
    del tenant firmado: cuantas son nuevas este trimestre y las mayores.
    Lectura de datos ya guardados (sin red). Sin snapshot -> sin_datos con
    motivo; nunca se inventa una lista."""
    from app.services.institutional_holders import institutional_holders_many

    watch_items = list(
        db.scalars(
            select(WatchItem).where(*tenant_filters(db, WatchItem)).order_by(WatchItem.symbol)
        )
    )
    results = institutional_holders_many(db, [item.symbol for item in watch_items])
    items = []
    for item in watch_items:
        result = results.get(item.symbol.strip().upper())
        if result is None:
            items.append({"ticker": item.symbol, "status": "sin_datos", "reason": "empresa_desconocida",
                          "period": None, "new_positions": None})
            continue
        items.append({"ticker": result["ticker"], "status": result.get("status", "sin_datos"),
                      "reason": result.get("reason"), "period": result.get("period"),
                      "new_positions": result.get("new_positions")})
    return {"items": items}


@router.put("/{symbol}/dca-alert-min-level", response_model=DcaMinLevelOut)
def set_dca_alert_min_level(symbol: str, payload: DcaMinLevelIn, db: Session = Depends(get_db)) -> dict:
    """Ajusta el nivel minimo de aviso DCA de un ticker (null = global, 0 = apagado)."""
    from app.core.config import get_settings
    from app.services import dca_signal_service as dca
    from app.services.dca_alert_settings_service import effective_policy
    policy = effective_policy(db)
    key = symbol.strip().upper()
    if key not in dca.tracked_symbols(db):
        raise HTTPException(status_code=404, detail=ui_error(404, "ticker_not_in_watchlist_or_portfolio").detail)
    row = db.scalar(
        select(DcaAlertOverride).where(DcaAlertOverride.symbol == key, *tenant_filters(db, DcaAlertOverride))
    )
    if payload.min_level is None:
        if row is not None:
            db.delete(row)
    elif row is None:
        db.add(DcaAlertOverride(tenant_id=db.info.get("tenant_id"), symbol=key, min_level=payload.min_level))
    else:
        row.min_level = payload.min_level
    db.commit()
    invalidate_dca_cache(db=db)
    return {
        "symbol": key,
        "min_level_override": payload.min_level,
        "effective_min_level": (policy.up_min_level if policy else dca.effective_min_level(payload.min_level, get_settings())),
    }


class DcaAcceptedOut(BaseModel):
    run_id: int
    status: str = "running"
    requested: int
    pending_remaining: int
    cooldown_seconds: int = 300


class DcaManualStatusOut(BaseModel):
    run_id: int
    status: str
    summary: DcaEvaluateOut | None = None
    error: str | None = None


@router.post("/dca-signals/evaluate-async", status_code=202, response_model=DcaAcceptedOut)
def enqueue_manual_dca(db: Session = Depends(get_db)) -> dict:
    import redis

    from app.models import DcaEvaluationRun
    from app.services import dca_manual, dca_manual_job, dca_run_log
    from app.workers.dramatiq_app import evaluate_manual_dca
    tenant_id, user_id = db.info.get("tenant_id"), db.info.get("user_id")
    if tenant_id is None or not user_id:
        raise HTTPException(status_code=401, detail=ui_error(401, "account_identity_required_bg").detail)
    client = dca_manual_job.redis_client()
    token = None
    row = None
    sent = False
    enqueue_attempted = False
    try:
        try:
            token, wait = dca_manual.acquire_manual_gate(client, str(tenant_id))
        except redis.RedisError as exc:
            raise HTTPException(status_code=503, detail=ui_error(409, "single_run_unavailable").detail) from exc
        if token is None:
            if wait == -1:
                raise HTTPException(status_code=409, detail=ui_error(409, "dca_evaluation_in_progress").detail)
            raise HTTPException(status_code=429, detail=f"Espera {wait} s antes de otra tanda.", headers={"Retry-After": str(wait)})
        pending = dca_manual.pending_symbols(db)
        requested = pending[:dca_manual.MAX_SYMBOLS]
        remaining = max(0, len(pending) - len(requested))
        # Unlike best-effort historical logs, this receipt is REQUIRED before enqueue.
        row = DcaEvaluationRun(tenant_id=tenant_id, trigger="manual", status="queued",
            started_at=datetime.now(UTC), detail={"requested_symbols": requested, "pending_remaining": remaining})
        db.add(row)
        db.commit()
        # A transport error can occur after broker acceptance. Keep the lease
        # on ambiguous delivery so a possibly running worker never overlaps.
        enqueue_attempted = True
        evaluate_manual_dca.send(row.id, token, tenant_id, user_id)
        sent = True
        return {"run_id": row.id, "requested": len(requested), "pending_remaining": remaining}
    except HTTPException:
        raise
    except Exception as exc:
        db.rollback()
        if row is not None:
            dca_run_log.finish_run(db, row, error="No se pudo confirmar el envío al worker.")
        raise HTTPException(status_code=503, detail=ui_error(409, "run_confirmation_failed").detail) from exc
    finally:
        try:
            if token is not None and not sent and not enqueue_attempted:
                dca_manual.release_manual_gate(client, str(tenant_id), token)
        finally:
            client.close()


@router.get("/dca-signals/manual-runs/{run_id}", response_model=DcaManualStatusOut)
def manual_dca_status(run_id: int, db: Session = Depends(get_db)) -> dict:
    from app.models import DcaEvaluationRun
    from app.services.dca_run_log import run_payload
    row = db.scalar(select(DcaEvaluationRun).where(DcaEvaluationRun.id == run_id,
        DcaEvaluationRun.trigger == "manual", *tenant_filters(db, DcaEvaluationRun)))
    if row is None:
        raise HTTPException(status_code=404, detail=ui_error(404, "run_not_found").detail)
    payload = run_payload(row) or {}
    return {"run_id": row.id, "status": "running" if row.status == "queued" and datetime.now(UTC) - (row.started_at if row.started_at.tzinfo else row.started_at.replace(tzinfo=UTC)) < timedelta(minutes=40) else ("interrupted" if row.status == "queued" else payload.get("status", "interrupted")),
        "summary": (row.detail or {}).get("summary"), "error": payload.get("error")}


class NewsPreparingOut(BaseModel):
    symbol: str
    preparing: bool = False


@router.get("/news-preparing/{symbol}", response_model=NewsPreparingOut)
def news_preparing(symbol: str, db: Session = Depends(get_db)) -> dict:
    """¿Se están pidiendo ahora las noticias de este ticker recién añadido?

    La ficha lo pregunta solo cuando no tiene noticias que enseñar: con una
    petición pendiente dice «preparando» y se recarga sola; sin ella, su vacío
    de siempre.
    """
    key = symbol.strip().upper()
    return {"symbol": key, "preparing": is_news_preparing(db, key)}


@router.get("/dca-signals/{symbol}/hit-rates", response_model=DcaHitRatesOut)
def dca_hit_rates(symbol: str, db: Session = Depends(get_db)) -> dict:
    """"¿Cuántas veces estaba más arriba?" por nivel (3/6/12/24/36 meses).

    Sale de la ultima evaluacion guardada (misma serie y parametros que el
    veredicto); sin evaluacion previa se declara no disponible, no se inventa.
    """
    from app.services.dca_signal_engine import ZONES

    key = symbol.strip().upper()
    state = db.scalar(
        select(DcaSignalState).where(DcaSignalState.symbol == key, *tenant_filters(db, DcaSignalState))
    )
    if state is None:
        if is_preparing(db, key):
            # Recién añadido: la evaluación al añadir está en cola o en curso.
            return {"symbol": key, "available": False, "preparing": True,
                    "reason": "Preparando la señal DCA: se está evaluando en segundo plano"}
        raise HTTPException(status_code=404, detail=ui_error(422, "ticker_without_dca_signal").detail)
    data = state.hit_rates or {}
    if not data.get("rows"):
        return {"symbol": key, "available": False, "reason": "Aún sin histórico calculado: se rellena en la próxima evaluación"}
    colors = {zone["key"]: zone["color"] for zone in ZONES.values()}
    rows = [{**row, "color": colors.get(row.get("key"), "#94A3B8")} for row in data["rows"]]
    return {
        "symbol": key,
        "available": True,
        "months_completed": data.get("months_completed", 0),
        "first_period": data.get("first_period"),
        "last_period": data.get("last_period"),
        "horizons": data.get("horizons", []),
        "params_version": data.get("params_version"),
        "evaluated_at": state.evaluated_at,
        "rows": rows,
        "zone_visits": data.get("zone_visits"),
    }


_DCA_UNVERIFIED_LISTING = "No se puede verificar el mercado de este valor"
_PERIOD_RE = r"^\d{4}-(0[1-9]|1[0-2])$"


@router.get("/dca-signals/{symbol}/backtest", response_model=DcaBacktestOut)
def dca_backtest(
    symbol: str,
    start: str | None = Query(None, pattern=_PERIOD_RE, description="Primer mes con señal (YYYY-MM)"),
    end: str | None = Query(None, pattern=_PERIOD_RE, description="Último mes con señal (YYYY-MM)"),
    base: float = Query(100.0, gt=0, le=1_000_000, description="Aportación base mensual"),
    db: Session = Depends(get_db),
) -> dict:
    """Backtest DCA plano vs DCA por niveles (Fórmula Nico v1) para cualquier ticker.

    Sin look-ahead: veredicto con datos hasta el cierre de cada mes y compra al
    primer cierre del mes siguiente. Usa la misma serie que la señal diaria
    (Yahoo, cierre ajustado si existe y sin la barra del día en curso).
    """
    from app.services import dca_signal_service as svc
    from app.services.dca_alert_copy import currency_label
    from app.services.dca_backtest import backtest_dca
    from app.services.dca_signal_engine import ZONES

    key = symbol.strip().upper()
    if not key or len(key) > 24:
        raise HTTPException(status_code=422, detail=ui_error(400, "ticker_invalid").detail)
    if start and end and start > end:
        raise HTTPException(status_code=422, detail=ui_error(400, "start_after_end").detail)
    company = db.scalar(select(Company).where(Company.ticker == key))
    yahoo = svc.resolve_dca_yahoo_symbol(key, company)
    if yahoo is None:
        return {"symbol": key, "available": False, "reason": _DCA_UNVERIFIED_LISTING}
    try:
        fetched = svc.fetch_yahoo_history_cached(yahoo)
    except Exception as exc:  # proveedor caido o ticker desconocido: se dice, no se inventa
        raise HTTPException(status_code=502, detail=ui_error(502, "history_download_failed", key=key).detail) from exc
    from zoneinfo import ZoneInfo

    now = datetime.now(UTC)
    rows = svc.settled_rows(fetched.rows, now)
    bars, _factor = svc.build_bars(rows)
    if not bars:
        return {"symbol": key, "available": False, "reason": "Sin histórico de precios para este ticker"}
    # «Hoy» en Nueva York, como la señal diaria y ``settled_rows``: con la fecha
    # del servidor (UTC), entre las 00:00 UTC del día 1 y la medianoche de NY el
    # mes anterior se daba por cerrado sin su último cierre.
    today = now.astimezone(ZoneInfo("America/New_York")).date()
    result = backtest_dca(bars, start=start, end=end, base_amount=base, today=today)
    currency = fetched.currency or (company.currency if company is not None else None)
    out: dict = {
        "symbol": key,
        "currency": currency,
        "currency_label": currency_label(currency),
        "data_source": "yfinance",
        **result,
    }
    hits = result.get("hit_rates")
    if hits:
        colors = {zone["key"]: zone["color"] for zone in ZONES.values()}
        out["hit_rates"] = {
            "symbol": key,
            "available": bool(hits.get("rows")),
            **hits,
            "rows": [{**row, "color": colors.get(row.get("key"), "#94A3B8")} for row in hits.get("rows", [])],
        }
    return out


@router.get("/attention-thesis", response_model=WatchlistAttentionThesisOut)
def home_attention_thesis(db: Session = Depends(get_db)) -> dict:
    """Unresolved thesis changes for this tenant's watchlist and open holdings,
    plus published theses whose scheduled review is overdue (same inbox, one
    item per company; see docs/REVISION_PROGRAMADA_TESIS.md)."""
    from app.services.home_attention_service import pending_thesis_changes
    from app.services.thesis_review_due_service import due_thesis_reviews, merge_attention_items

    # One extra row lets the UI state that this bounded inbox is truncated.
    changes = pending_thesis_changes(db, limit=100, per_company=True)
    due = due_thesis_reviews(db, limit=100)
    items = merge_attention_items(changes, due, limit=100)
    return {"items": items[:99], "truncated": len(items) > 99}


@router.get("/dca-signals/{symbol}/card")
async def dca_watch_card(symbol: str, db: Session = Depends(get_db)) -> dict:
    """Tarjeta DCA de la watchlist: nivel por semana/mes/trimestre/año, meses en zona,
    riesgo, «¿por qué?» y movimiento desde el último cambio de nivel.

    Misma serie que la señal diaria (Yahoo, cierre ajustado, sin la barra del día
    en curso) y mismo motor; la señal oficial es la mensual. El periodo en
    formación usa el precio actual (premercado/sesión/post) cuando hay uno
    fiable, siempre etiquetado como precio actual y nunca como cierre. La
    señal oficial, el estado guardado y los avisos incorporan ese precio
    actual en el periodo en formación (close_kind="live"), sin persistirlo
    como cierre: close y signal_date siguen siendo el cierre asentado.
    """
    from zoneinfo import ZoneInfo

    from app.services import dca_signal_service as svc
    from app.services.dca_alert_copy import currency_label
    from app.services.dca_watch_card import (
        build_watch_card,
        usable_current_price,
        watch_card_in_quote_units,
    )
    from app.services.extended_quote_service import extended_quote_service

    key = symbol.strip().upper()
    if not key or len(key) > 24:
        raise HTTPException(status_code=422, detail=ui_error(400, "ticker_invalid").detail)

    company = db.scalar(select(Company).where(Company.ticker == key))
    yahoo = svc.resolve_dca_yahoo_symbol(key, company)
    if yahoo is None:
        return {"symbol": key, "available": False, "reason": _DCA_UNVERIFIED_LISTING, "timeframes": []}

    def _load_history():
        # A17: descarga Yahoo del historico "max" en cache miss +
        # build_bars, tramo sincrono de red/CPU. En el handler async
        # bloqueaba el event loop del unico proceso uvicorn durante toda
        # la descarga; la cache de 10 min solo lo evitaba en caliente.
        # Sin acceso a BD en el hilo: la sesion no cambia de hilo.
        try:
            fetched = svc.fetch_yahoo_history_cached(yahoo)
        except Exception as exc:  # proveedor caido o ticker desconocido: se dice, no se inventa
            raise HTTPException(status_code=502, detail=ui_error(502, "history_download_failed", key=key).detail) from exc
        now = datetime.now(UTC)
        settled = svc.settled_rows(fetched.rows, now)
        bars, factor = svc.build_bars(settled)
        return fetched, now, bars, factor, {row.day: row.close for row in settled}

    fetched, now, bars, factor, raw_closes = await run_in_threadpool(_load_history)
    if not bars:
        return {"symbol": key, "available": False, "reason": "Sin histórico de precios para este ticker", "timeframes": []}
    today = now.astimezone(ZoneInfo("America/New_York")).date()
    _age, stale = _dca_staleness(bars[-1].day, today)
    pre_revenue = (getattr(company, "valuation_model", "") or "") == "pre_revenue"
    currency = fetched.currency or (company.currency if company is not None else None)
    # Precio actual etiquetado (premercado/sesión/post) para el periodo en
    # formación. El servicio de cotización nunca lanza: en error devuelve
    # status="unavailable" y la tarjeta sigue con cierres, declarándolo.
    quote = await extended_quote_service.get(yahoo)
    last_settled_close = bars[-1].close * factor  # unidad real de cotización
    live_price, live_reason = usable_current_price(
        status=quote.status,
        session=quote.session,
        price_session=quote.price_session,
        price=quote.price,
        timestamp=quote.timestamp,
        quote_currency=quote.currency,
        history_currency=currency,
        last_settled_close=last_settled_close,
        today=today,
    )
    current_price = live_price / factor if live_price is not None and factor > 0 else None
    live_block = (
        {
            "used": True,
            "price": live_price,
            "session": quote.price_session or quote.session,
            "timestamp": quote.timestamp,
            "currency": quote.currency or currency,
            "source": quote.source,
        }
        if live_price is not None
        else {"used": False, "reason": live_reason}
    )
    fair_value = None
    if company is not None and not stale:
        try:
            from app.services.fair_value_service import resolve_fair_values

            fair_value = resolve_fair_values(db, [company], today=today).get(int(company.id))
        except Exception as exc:  # noqa: BLE001 - mismo fallback técnico que usa la evaluación
            logger.warning("DCA card: fair value unavailable (%s)", type(exc).__name__)
    card = build_watch_card(bars, today=today, pre_revenue=pre_revenue, stale=stale,
                            current_price=current_price, live=live_block,
                            fair_value=fair_value, settled_price=last_settled_close,
                            live_price=live_price, currency=currency)
    return {"symbol": key, "currency": currency, "currency_label": currency_label(currency),
            "data_source": "yfinance",
            **watch_card_in_quote_units(card, factor=factor, raw_closes=raw_closes)}
