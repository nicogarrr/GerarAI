"""EUR/USD 1min y XAU/USD 1h de Twelve Data (plan Basic gratis) en market_bars.

Licencia (leida en twelvedata.com/pricing, /terms y la ayuda "Commercial and
personal usage"): el plan Basic es SOLO de uso personal o interno. Los terminos
permiten guardar los datos para uso interno, prohiben redistribuirlos y exigen
borrarlos en 30 dias si se cierra la cuenta. Por eso las filas viven en el
tenant de la clave BYOK y nunca se sirven a otro. Sin clave del tenant
(provider ``twelvedata``) no se llama a nadie.

Limites del plan Basic (pricing): 8 creditos/min y 800/dia (reset a las 00:00
UTC); /time_series cuesta 1 credito por simbolo. Medido: 5000 barras por
llamada, paginando hacia atras con ``end_date``; la historia se corta sola
(404 "Data not found"): con ``end_date`` ya puesto es el inicio de la serie; en la
primera pagina es "sin datos / sin acceso" y cuenta como error, nunca como ok.

Las marcas se piden con ``timezone=UTC``. La ultima barra, aun en formacion,
no se guarda. Los huecos (cierres de mercado incluidos) van a market_gaps con
el umbral de 5 intervalos; nunca se rellena un valor. Sin cron ni flag.
"""

from __future__ import annotations

import csv
import io
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.market_bar import MarketBar, MarketGap
from app.services.histdata_ingest import Bar, find_gaps
from app.services.data_source_health import get_data_source_registry
from app.services.provider_catalog import DATA_PROVIDER_CATALOG
from app.services.tenant_provider_settings_service import resolve_provider_key

SOURCE = "twelvedata"
LICENSE = "Twelve Data Basic gratis: solo uso personal/interno; borrar a los 30 dias de cancelar"
PAGE_SIZE = 5000
SECONDS_BETWEEN_CALLS = 7.6  # 8 creditos/min
# Tope POR EJECUCION, no por dia: no hay contador persistido (sin migracion). Con 300 caben
# dos ejecuciones por dia UTC (2 x 300 = 600 < 800 creditos). Un tercer disparo el mismo
# dia puede toparse con el limite diario: Twelve Data contesta 429 y la serie queda en error.
DEFAULT_MAX_CALLS = 300
GAP_INTERVALS = 5


@dataclass(frozen=True, slots=True)
class SeriesSpec:
    symbol: str  # simbolo guardado en market_bars
    td_symbol: str
    td_interval: str
    interval: str  # valor de market_bars.interval
    seconds: int


SERIES: dict[str, SeriesSpec] = {
    "EURUSD": SeriesSpec("EURUSD", "EUR/USD", "1min", "1m", 60),
    "XAUUSD": SeriesSpec("XAUUSD", "XAU/USD", "1h", "1h", 3600),
}

Page = list[dict[str, str]]
PageFetcher = Callable[[SeriesSpec, str, datetime | None], Page]


class TwelveDataError(RuntimeError):
    pass


class Pacer:
    """Espaciado GLOBAL entre llamadas (8 creditos/min son por cuenta, no por serie)."""

    def __init__(self, sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic) -> None:
        self._sleep = sleep
        self._clock = clock
        self._last: float | None = None

    def wait(self) -> None:
        if self._last is not None:
            pending = SECONDS_BETWEEN_CALLS - (self._clock() - self._last)
            if pending > 0:
                self._sleep(pending)
        self._last = self._clock()


def _dec(value: object, what: str) -> Decimal:
    try:
        out = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise TwelveDataError(f"{what}: valor no numerico") from exc
    if not out.is_finite() or out <= 0:
        raise TwelveDataError(f"{what}: valor no positivo")
    return out


def parse_values(values: Page, spec: SeriesSpec, *, now: datetime) -> list[Bar]:
    """Barras validas en UTC y ordenadas. Una fila mala aborta; la barra en formacion se descarta."""
    bars: list[Bar] = []
    for n, rec in enumerate(values, start=1):
        try:
            ts = datetime.strptime(rec["datetime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
            o, h, low, c = (_dec(rec[k], f"fila {n} {k}") for k in ("open", "high", "low", "close"))
        except (KeyError, ValueError) as exc:
            raise TwelveDataError(f"fila {n} ilegible") from exc
        if not (low <= o <= h and low <= c <= h):
            raise TwelveDataError(f"fila {n}: OHLC incoherente")
        if ts + timedelta(seconds=spec.seconds) > now:
            continue  # barra aun abierta
        bars.append(Bar(ts, o, h, low, c))
    bars.sort(key=lambda b: b.ts_utc)
    for prev, cur in zip(bars, bars[1:], strict=False):
        if cur.ts_utc == prev.ts_utc:
            raise TwelveDataError(f"marca duplicada: {cur.ts_utc.isoformat()}")
    return bars


def fetch_page(spec: SeriesSpec, key: str, end: datetime | None) -> Page:
    """Una pagina de 5000 barras (1 credito). Lista vacia = no hay mas historia."""
    params: dict[str, Any] = {
        "symbol": spec.td_symbol,
        "interval": spec.td_interval,
        "outputsize": PAGE_SIZE,
        "timezone": "UTC",
        "order": "ASC",
    }
    if end is not None:
        params["end_date"] = end.strftime("%Y-%m-%d %H:%M:%S")
    # La clave va en cabecera (twelvedata.com/auth.md), nunca en la URL: httpx registra la URL en INFO.
    resp = httpx.get(
        f"{DATA_PROVIDER_CATALOG['twelvedata'].base_url}/time_series",
        params=params,
        headers={DATA_PROVIDER_CATALOG["twelvedata"].auth_param: f"apikey {key}"},
        timeout=30.0,
    )
    if resp.status_code != 200:
        raise TwelveDataError(f"twelvedata {spec.symbol}: HTTP {resp.status_code}")  # sin URL: lleva la clave
    body = resp.json()
    if body.get("status") == "error" or "values" not in body:
        if body.get("code") == 404:
            return []
        raise TwelveDataError(f"twelvedata {spec.symbol}: error {body.get('code')}")
    return list(body["values"])


def _naive_utc(ts: datetime) -> datetime:
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


def _replace_window(db: Session, tenant_id: int, spec: SeriesSpec, bars: list[Bar]) -> int:
    """Sustituye barras y huecos de la serie en el rango de ``bars`` (y su frontera). Hace commit."""
    lo, hi = bars[0].ts_utc, bars[-1].ts_utc
    series = {"tenant_id": tenant_id, "symbol": spec.symbol, "source": SOURCE, "interval": spec.interval}
    in_series = (
        MarketBar.tenant_id == tenant_id,
        MarketBar.symbol == spec.symbol,
        MarketBar.source == SOURCE,
        MarketBar.interval == spec.interval,
    )
    try:
        prev_ts = db.scalar(select(func.max(MarketBar.ts_utc)).where(*in_series, MarketBar.ts_utc < lo))
        next_ts = db.scalar(select(func.min(MarketBar.ts_utc)).where(*in_series, MarketBar.ts_utc > hi))
        times = [_naive_utc(t) for t in (prev_ts, *(b.ts_utc for b in bars), next_ts) if t is not None]
        gaps = find_gaps(times, GAP_INTERVALS * spec.seconds)
        gap_lo = prev_ts if prev_ts is not None else lo
        db.execute(
            delete(MarketBar).where(*in_series, MarketBar.ts_utc >= lo, MarketBar.ts_utc <= hi),
            execution_options={"synchronize_session": False},
        )
        db.execute(
            delete(MarketGap).where(
                MarketGap.tenant_id == tenant_id,
                MarketGap.symbol == spec.symbol,
                MarketGap.source == SOURCE,
                MarketGap.interval == spec.interval,
                MarketGap.gap_start_utc >= gap_lo,
                MarketGap.gap_start_utc <= hi,
            ),
            execution_options={"synchronize_session": False},
        )
        db.bulk_insert_mappings(
            MarketBar.__mapper__,
            [{**series, "ts_utc": b.ts_utc, "open": b.open, "high": b.high, "low": b.low, "close": b.close} for b in bars],
        )
        db.bulk_insert_mappings(
            MarketGap.__mapper__,
            [{**series, "gap_start_utc": g.start_utc, "gap_end_utc": g.end_utc, "seconds": g.seconds} for g in gaps],
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return len(bars)


def backfill_series(
    db: Session,
    tenant_id: int,
    series_key: str,
    key: str,
    *,
    max_calls: int = DEFAULT_MAX_CALLS,
    fetch: PageFetcher | None = None,
    sleep: Callable[[float], None] = time.sleep,
    now: datetime | None = None,
    pacer: Pacer | None = None,
) -> dict[str, Any]:
    """Pagina hacia atras desde la ultima barra hasta alcanzar lo ya guardado, el inicio de la historia o el tope de llamadas."""
    if series_key not in SERIES:
        raise TwelveDataError(f"serie no soportada: {series_key}")
    if max_calls < 1:
        raise TwelveDataError("max_calls debe ser >= 1")
    spec = SERIES[series_key]
    pace = pacer or Pacer(sleep)
    fetcher = fetch or (lambda s, k, e: fetch_page(s, k, e))
    clock = now or datetime.now(UTC)
    in_series = (
        MarketBar.tenant_id == tenant_id,
        MarketBar.symbol == spec.symbol,
        MarketBar.source == SOURCE,
        MarketBar.interval == spec.interval,
    )
    stored_max = db.scalar(select(func.max(MarketBar.ts_utc)).where(*in_series))
    stored_max = _naive_utc(stored_max) if stored_max is not None else None
    end: datetime | None = None
    calls = written = 0
    stop = "budget"
    first: datetime | None = None
    last: datetime | None = None
    while calls < max_calls:
        pace.wait()
        page = fetcher(spec, key, end)
        calls += 1
        if not page:
            # Primera pagina vacia (404 / sin valores) NO es inicio de historia: es sin datos o sin acceso.
            stop = "start_of_history" if end is not None else "no_data"
            break
        bars = parse_values(page, spec, now=clock)
        if not bars:
            stop = "start_of_history" if end is not None else "no_closed_bars"
            break
        written += _replace_window(db, tenant_id, spec, bars)
        first = bars[0].ts_utc if first is None or bars[0].ts_utc < first else first
        last = bars[-1].ts_utc if last is None or bars[-1].ts_utc > last else last
        if end is not None and bars[0].ts_utc >= end:
            # end_date es inclusivo: pedir desde la primera barra y recibir solo esa
            # barra es haber llegado al inicio. Otra cosa es una pagina repetida.
            only_edge = len(bars) == 1 and bars[0].ts_utc == end
            stop = "start_of_history" if only_edge else "no_progress"
            break
        end = bars[0].ts_utc
        if stored_max is not None and bars[0].ts_utc <= stored_max:
            stop = "caught_up"
            break
    gaps = db.scalar(
        select(func.count()).select_from(MarketGap).where(
            MarketGap.tenant_id == tenant_id,
            MarketGap.symbol == spec.symbol,
            MarketGap.source == SOURCE,
            MarketGap.interval == spec.interval,
        )
    )
    return {
        "symbol": spec.symbol,
        "source": SOURCE,
        "license": LICENSE,
        "interval": spec.interval,
        "calls_used": calls,
        "bars_written": written,
        "first_utc": first.isoformat() if first else None,
        "last_utc": last.isoformat() if last else None,
        "gaps_in_series": int(gaps or 0),
        "gap_threshold_seconds": GAP_INTERVALS * spec.seconds,
        "stopped": stop,
    }


def ingest_twelvedata_fx(
    db: Session,
    tenant_id: int,
    *,
    max_calls: int = DEFAULT_MAX_CALLS,
    fetch: PageFetcher | None = None,
    sleep: Callable[[float], None] = time.sleep,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Las dos series con la clave BYOK del tenant. El tope (por ejecucion) se reparte entre ellas."""
    key, _ns = resolve_provider_key(db, tenant_id, "twelvedata")
    if key is None:
        return {"status": "failed", "series": [], "errors": [{"symbol": "ALL", "error": "sin clave BYOK twelvedata del tenant: no se llama"}]}
    series: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    pace = Pacer(sleep)  # un solo espaciado para las dos series
    remaining = max_calls
    for series_key in SERIES:
        if remaining < 1:
            errors.append({"symbol": series_key, "error": "sin presupuesto de llamadas"})
            continue
        try:
            rep = backfill_series(db, tenant_id, series_key, key, max_calls=remaining, fetch=fetch, sleep=sleep, now=now, pacer=pace)
            remaining -= rep["calls_used"]
            if rep["stopped"] in ("no_data", "no_closed_bars"):
                errors.append({"symbol": series_key, "error": f"sin datos ({rep['stopped']}): no es inicio de historia"})
            else:
                series.append(rep)
        except Exception as exc:  # noqa: BLE001 - una serie rota no tumba a la otra
            db.rollback()
            errors.append({"symbol": series_key, "error": type(exc).__name__})
    status = "ok" if series and not errors else ("partial" if series else "failed")
    # Salud de la fuente: sin esto una caida de Twelve Data (429 de cuota,
    # clave muerta) solo vivia en el retorno de esta ejecucion y el panel
    # de fuentes la seguia mostrando como nunca sondeada.
    registry = get_data_source_registry()
    if status == "failed":
        registry.record_failure("twelvedata", f"ingesta FX sin series: {errors[0]['error'] if errors else 'sin detalle'}")
    else:
        registry.record_success("twelvedata")
    return {"status": status, "series": series, "errors": errors}


def load_csv(db: Session, tenant_id: int, series_key: str, text: str, *, now: datetime | None = None) -> dict[str, Any]:
    """Carga inicial desde un CSV ``datetime,open,high,low,close`` (UTC) que baja el usuario."""
    if series_key not in SERIES:
        raise TwelveDataError(f"serie no soportada: {series_key}")
    spec = SERIES[series_key]
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None or not {"datetime", "open", "high", "low", "close"} <= set(reader.fieldnames):
        raise TwelveDataError("cabecera esperada: datetime,open,high,low,close")
    bars = parse_values(list(reader), spec, now=now or datetime.now(UTC))
    if not bars:
        raise TwelveDataError("CSV sin barras cerradas")
    written = _replace_window(db, tenant_id, spec, bars)
    return {"symbol": spec.symbol, "source": SOURCE, "license": LICENSE, "bars_written": written, "first_utc": bars[0].ts_utc.isoformat(), "last_utc": bars[-1].ts_utc.isoformat()}


if __name__ == "__main__":  # pragma: no cover - carga manual desde CSV
    import argparse
    import json
    from pathlib import Path

    from app.core.database import SessionLocal

    parser = argparse.ArgumentParser(description="Carga inicial Twelve Data desde CSV (uso personal)")
    parser.add_argument("tenant_id", type=int)
    parser.add_argument("series", choices=sorted(SERIES))
    parser.add_argument("csv_path")
    args = parser.parse_args()
    with SessionLocal() as session:
        print(json.dumps(load_csv(session, args.tenant_id, args.series, Path(args.csv_path).read_text()), indent=2))
