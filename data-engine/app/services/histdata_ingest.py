"""Ingesta de barras M1 de HistData.com (descarga gratuita, uso personal).

Formato medido (SPXUSD M1 2025): CSV ``YYYYMMDD HHMMSS;O;H;L;C;0`` en EST fijo
(UTC-5, SIN horario de verano) y precios bid. No trae volumen. La descarga es
un GET a la pagina del par (token ``tk`` en el HTML) y un POST a ``/get.php``
con ese token y el Referer; HistData responde con un zip y, si no tiene el
fichero, con 0 bytes (caso medido de WTIUSD): eso es "sin datos", no un error
que se rellene.

Todo queda en el tenant que pide la ingesta y con ``source='histdata'``. No hay
cron ni flag: solo se ejecuta si alguien llama a ``ingest_histdata_year``.
"""
from __future__ import annotations

import csv
import io
import re
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.market_bar import MarketBar, MarketGap

SOURCE = "histdata"
INTERVAL = "1m"
# Pares de HistData que GerarAI ingiere, medidos o listados en su FAQ.
PAIRS = frozenset({"SPXUSD", "NSXUSD", "BCOUSD"})
_EST = timedelta(hours=5)  # UTC = hora del fichero + 5 h, sin DST
GAP_MIN_SECONDS = 300
_BASE = "https://www.histdata.com"
_TOKEN_RE = re.compile(r'name="tk" id="tk" value="([0-9a-f]{32})"')
_UA = {"User-Agent": "Mozilla/5.0"}

Fetcher = Callable[[str, int], bytes]


class HistDataError(RuntimeError):
    pass


@dataclass(frozen=True)
class Bar:
    ts_utc: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


@dataclass(frozen=True)
class Gap:
    start_utc: datetime
    end_utc: datetime
    seconds: int


def parse_m1_csv(text: str) -> list[Bar]:
    """Parsea el CSV de HistData a barras en UTC. Una fila mala aborta: no se descarta en silencio."""
    bars: list[Bar] = []
    for number, row in enumerate(csv.reader(io.StringIO(text), delimiter=";"), start=1):
        if not row:
            continue
        try:
            local = datetime.strptime(row[0], "%Y%m%d %H%M%S")
            o, h, low, c = (Decimal(x) for x in row[1:5])
        except (ValueError, ArithmeticError, IndexError) as exc:
            raise HistDataError(f"fila {number} ilegible: {row!r}") from exc
        bars.append(Bar((local + _EST).replace(tzinfo=UTC), o, h, low, c))
    return bars


def find_gaps(times: list[datetime], min_seconds: int = GAP_MIN_SECONDS) -> list[Gap]:
    """Intervalos entre marcas consecutivas MAYORES que ``min_seconds`` (300 s exactos no es hueco).

    Incluye cierres normales (fines de semana, festivos): dice que no hay dato, no por que.
    """
    gaps: list[Gap] = []
    for prev, cur in zip(times, times[1:], strict=False):
        seconds = int((cur - prev).total_seconds())
        if seconds > min_seconds:
            gaps.append(Gap(prev, cur, seconds))
    return gaps


def check_strictly_increasing(bars: list[Bar]) -> None:
    """Un fichero desordenado o con marcas repetidas no se ingiere: falla antes de tocar la base."""
    for prev, cur in zip(bars, bars[1:], strict=False):
        if cur.ts_utc <= prev.ts_utc:
            raise HistDataError(
                f"marcas no estrictamente crecientes: {prev.ts_utc.isoformat()} -> {cur.ts_utc.isoformat()}"
            )


def extract_csv(zip_bytes: bytes, pair: str, year: int) -> str:
    if not zip_bytes:
        raise HistDataError(f"HistData no tiene {pair} {year} (respuesta vacia)")
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            name = f"DAT_ASCII_{pair}_M1_{year}.csv"
            if name not in zf.namelist():
                raise HistDataError(f"el zip no trae {name}: {zf.namelist()}")
            return zf.read(name).decode("ascii")
    except zipfile.BadZipFile as exc:
        raise HistDataError(f"respuesta de HistData que no es un zip ({pair} {year})") from exc


def http_fetch(pair: str, year: int, *, pause_seconds: float = 3.0) -> bytes:
    """Descarga el zip anual de un par. Dos peticiones con pausa entre ellas."""
    page = f"{_BASE}/download-free-forex-historical-data/?/ascii/1-minute-bar-quotes/{pair.lower()}/{year}"
    with httpx.Client(headers=_UA, timeout=120, follow_redirects=True) as client:
        response = client.get(page)
        response.raise_for_status()
        match = _TOKEN_RE.search(response.text)
        if not match:
            raise HistDataError("HistData cambio la pagina: no encuentro el token tk")
        time.sleep(pause_seconds)
        data = {
            "tk": match.group(1),
            "date": str(year),
            "datemonth": str(year),
            "platform": "ASCII",
            "timeframe": "M1",
            "fxpair": pair,
        }
        post = client.post(f"{_BASE}/get.php", data=data, headers={"Referer": page})
        post.raise_for_status()
        return post.content


def ingest_histdata_year(
    db: Session, tenant_id: int, pair: str, year: int, *, fetch: Fetcher | None = None
) -> dict[str, int | str]:
    """Reemplaza las barras y huecos de ``pair`` en ``year`` para el tenant. Idempotente."""
    if pair not in PAIRS:
        raise HistDataError(f"par no soportado: {pair}")
    zip_bytes = (fetch or http_fetch)(pair, year)
    bars = parse_m1_csv(extract_csv(zip_bytes, pair, year))
    if not bars:
        raise HistDataError(f"{pair} {year}: fichero sin filas")
    check_strictly_increasing(bars)
    lo, hi = bars[0].ts_utc, bars[-1].ts_utc
    series = {"tenant_id": tenant_id, "symbol": pair, "source": SOURCE, "interval": INTERVAL}
    in_series = (
        MarketBar.tenant_id == tenant_id,
        MarketBar.symbol == pair,
        MarketBar.source == SOURCE,
        MarketBar.interval == INTERVAL,
    )
    try:
        # Las barras vecinas ya ingeridas (otro ano) cierran los huecos de frontera:
        # 31-dic -> 1-ene no pertenece a ningun fichero y, sin esto, no existiria.
        prev_ts = db.scalar(select(func.max(MarketBar.ts_utc)).where(*in_series, MarketBar.ts_utc < lo))
        next_ts = db.scalar(select(func.min(MarketBar.ts_utc)).where(*in_series, MarketBar.ts_utc > hi))
        times = [t for t in (prev_ts, *(b.ts_utc for b in bars), next_ts) if t is not None]
        gaps = find_gaps([t if t.tzinfo else t.replace(tzinfo=UTC) for t in times])
        gap_lo = prev_ts if prev_ts is not None else lo
        db.execute(delete(MarketBar).where(*in_series, MarketBar.ts_utc >= lo, MarketBar.ts_utc <= hi))
        db.execute(
            delete(MarketGap).where(
                MarketGap.tenant_id == tenant_id,
                MarketGap.symbol == pair,
                MarketGap.source == SOURCE,
                MarketGap.interval == INTERVAL,
                MarketGap.gap_start_utc >= gap_lo,
                MarketGap.gap_start_utc <= hi,
            )
        )
        db.bulk_insert_mappings(
            MarketBar.__mapper__,
            [
                {**series, "ts_utc": b.ts_utc, "open": b.open, "high": b.high, "low": b.low, "close": b.close}
                for b in bars
            ],
        )
        db.bulk_insert_mappings(
            MarketGap.__mapper__,
            [
                {**series, "gap_start_utc": g.start_utc, "gap_end_utc": g.end_utc, "seconds": g.seconds}
                for g in gaps
            ],
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {
        "pair": pair,
        "year": year,
        "bars": len(bars),
        "gaps": len(gaps),
        "first_utc": lo.isoformat(),
        "last_utc": hi.isoformat(),
    }
