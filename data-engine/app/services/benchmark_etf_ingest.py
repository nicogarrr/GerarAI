"""ETFs diarios y T-bill 3m en benchmark_prices, 0 EUR, uso personal.

Para el Strategy Lab: EFA, EEM, VNQ, TLT, IEF, GLD y DBC (cierre y cierre
ajustado por dividendos y splits) y la serie de liquidez DTB3 (rendimiento
del T-bill a 3 meses, en % anual, sin ajustar).

Fuentes y licencia (cada fila lleva su fuente):
- ``tiingo_eod``: Tiingo plan Starter gratis, SOLO uso personal o interno.
  Exige la clave BYOK del tenant (provider ``tiingo``); sin clave no se
  llama a nadie ni se cae a clave de plataforma.
- ``tiingo_eod_csv``: mismos datos cargados desde un CSV que baja el usuario.
- ``yfinance``: Yahoo, la misma fuente sin clave que ya alimenta SPY y los
  ETFs de la tira de noticias en esta tabla. Es el respaldo cuando el tenant
  no tiene clave Tiingo: sin el, los 7 ETF quedaban bloqueados y el panel
  juzgaba sesiones de hace 13 dias. Uso personal, sin licencia de display;
  cada fila declara su fuente y Tiingo (BYOK) sigue mandando si hay clave.
- ``fred_dtb3_pct_annual``: FRED, ``fredgraph.csv`` publico sin clave. Los
  dias ``.`` (sin dato) se descartan y se cuentan; no se inventa ni se
  rellena ningun valor.

``benchmark_prices`` es una tabla global (sin tenant_id) y SPY sigue en su
ingesta de Yahoo: aqui SPY no se toca. Estos datos son de uso personal: no
se sirven a otros tenants. Sin escritura si falla una validacion (todo o
nada). DTB3 no necesita clave ni tenant: su actor diario
(``ingest_dtb3_daily``, programado en el scheduler) la mantiene al dia.
Los ETFs Tiingo tambien van programados a diario, pero solo para los
tenants con clave BYOK guardada (``tenants_con_clave_tiingo``): sin clave
no se llama a Tiingo ni se cae a una clave de plataforma, y la pagina de
Estrategia declara ese motivo en vez de enseñar series viejas como si
fueran de hoy. Antes los ETFs solo entraban si alguien encolaba el actor
a mano, y el panel se quedaba 13 dias atras sin que nadie lo dijera.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.benchmark_price import BenchmarkPrice
from app.models.entities import TenantProviderSettings
from app.services.provider_catalog import DATA_PROVIDER_CATALOG
from app.services.tenant_provider_settings_service import resolve_provider_key

ETF_SYMBOLS: tuple[str, ...] = ("EFA", "EEM", "VNQ", "TLT", "IEF", "GLD", "DBC")
TBILL_SYMBOL = "DTB3"
ALLOWED_SYMBOLS = frozenset((*ETF_SYMBOLS, TBILL_SYMBOL))

SOURCE_TIINGO = "tiingo_eod"
SOURCE_TIINGO_CSV = "tiingo_eod_csv"
SOURCE_FRED = "fred_dtb3_pct_annual"
SOURCE_YAHOO = "yfinance"
LICENSE = {
    SOURCE_TIINGO: "Tiingo Starter gratis: solo uso personal/interno",
    SOURCE_TIINGO_CSV: "Tiingo Starter gratis: solo uso personal/interno",
    SOURCE_FRED: "FRED: uso personal, sin clave",
    SOURCE_YAHOO: "Yahoo (yfinance): uso personal, sin clave, sin licencia de display",
}

FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
DEFAULT_START = date(1990, 1, 1)
OVERLAP_DAYS = 7  # releer unos dias ya guardados: Tiingo corrige cierres recientes
GAP_DAYS = 6  # un hueco mayor de 6 dias naturales se declara
_TIMEOUT = 30.0


class EmptySeriesError(RuntimeError):
    """La fuente respondio 200 pero sin ninguna fila para el simbolo."""

    def __init__(self, symbol: str) -> None:
        super().__init__(f"{symbol}: la fuente devolvio una serie vacia")


@dataclass(frozen=True, slots=True)
class BenchRow:
    symbol: str
    day: date
    close: Decimal
    adj_close: Decimal | None


def _dec(value: object, what: str) -> Decimal:
    try:
        out = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{what}: valor no numerico") from exc
    if not out.is_finite():
        raise ValueError(f"{what}: valor no finito")
    return out


def _validate(rows: Iterable[BenchRow], *, today: date) -> dict[str, list[BenchRow]]:
    """Agrupa por simbolo y valida TODO antes de tocar la base."""
    by_symbol: dict[str, list[BenchRow]] = {}
    seen: set[tuple[str, date]] = set()
    for row in rows:
        if row.symbol not in ALLOWED_SYMBOLS:
            raise ValueError(f"simbolo no permitido: {row.symbol}")
        if row.day > today:
            raise ValueError(f"{row.symbol} {row.day}: fecha futura")
        if (row.symbol, row.day) in seen:
            raise ValueError(f"{row.symbol} {row.day}: fecha duplicada")
        seen.add((row.symbol, row.day))
        if row.symbol == TBILL_SYMBOL:
            # Un rendimiento puede ser 0 o negativo en teoria; no se exige >0.
            if row.adj_close is not None:
                raise ValueError(f"{row.symbol} {row.day}: DTB3 no lleva adj_close")
        else:
            if row.close <= 0:
                raise ValueError(f"{row.symbol} {row.day}: cierre no positivo")
            if row.adj_close is None or row.adj_close <= 0:
                raise ValueError(f"{row.symbol} {row.day}: adj_close ausente o no positivo")
        by_symbol.setdefault(row.symbol, []).append(row)
    return by_symbol


def _series_report(symbol: str, source: str, rows: list[BenchRow], written: int) -> dict[str, Any]:
    days = sorted(r.day for r in rows)
    gaps = [
        (a.isoformat(), b.isoformat())
        for a, b in zip(days, days[1:], strict=False)
        if (b - a).days > GAP_DAYS
    ]
    return {
        "symbol": symbol,
        "source": source,
        "license": LICENSE[source],
        "rows_received": len(rows),
        "rows_written": written,
        "first_date": days[0].isoformat() if days else None,
        "last_date": days[-1].isoformat() if days else None,
        "gaps_over_6_days": len(gaps),
        "gap_ranges": gaps[:20],
    }


def upsert_rows(
    db: Session,
    rows: Iterable[BenchRow],
    *,
    source: str,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Upsert por (symbol, date), atomico. Devuelve un informe por serie."""
    if source not in LICENSE:
        raise ValueError(f"fuente desconocida: {source}")
    by_symbol = _validate(rows, today=today or date.today())
    try:
        reports: list[dict[str, Any]] = []
        for symbol, items in sorted(by_symbol.items()):
            existing = {
                r.date: r
                for r in db.scalars(
                    select(BenchmarkPrice).where(
                        BenchmarkPrice.symbol == symbol,
                        BenchmarkPrice.date.in_([i.day for i in items]),
                    )
                )
            }
            written = 0
            for item in items:
                row = existing.get(item.day)
                if row is None:
                    db.add(
                        BenchmarkPrice(
                            symbol=symbol,
                            date=item.day,
                            close=item.close,
                            adj_close=item.adj_close,
                            source=source,
                        )
                    )
                    written += 1
                elif (
                    row.close != item.close
                    or row.adj_close != item.adj_close
                    or row.source != source
                ):
                    row.close = item.close
                    row.adj_close = item.adj_close
                    row.source = source
                    written += 1
            reports.append(_series_report(symbol, source, items, written))
        db.commit()
        return reports
    except Exception:
        db.rollback()
        raise


def parse_csv(text: str) -> list[BenchRow]:
    """CSV ``symbol,date,close,adj_close`` (fecha ISO). Todo o nada."""
    reader = csv.DictReader(io.StringIO(text))
    need = {"symbol", "date", "close", "adj_close"}
    if reader.fieldnames is None or not need <= {f.strip() for f in reader.fieldnames}:
        raise ValueError("cabecera esperada: symbol,date,close,adj_close")
    out: list[BenchRow] = []
    for n, rec in enumerate(reader, start=2):
        symbol = (rec["symbol"] or "").strip().upper()
        try:
            day = date.fromisoformat((rec["date"] or "").strip())
        except ValueError as exc:
            raise ValueError(f"linea {n}: fecha invalida") from exc
        adj_raw = (rec["adj_close"] or "").strip()
        out.append(
            BenchRow(
                symbol,
                day,
                _dec(rec["close"], f"linea {n} close"),
                _dec(adj_raw, f"linea {n} adj_close") if adj_raw else None,
            )
        )
    if not out:
        raise ValueError("CSV sin filas")
    return out


def load_csv(db: Session, text: str, *, today: date | None = None) -> list[dict[str, Any]]:
    """Carga inicial desde un CSV que baja el usuario (sin datos en el repo)."""
    return upsert_rows(db, parse_csv(text), source=SOURCE_TIINGO_CSV, today=today)


def fetch_tiingo(symbol: str, token: str, start: date) -> list[BenchRow]:
    spec = DATA_PROVIDER_CATALOG["tiingo"]
    resp = httpx.get(
        f"{spec.base_url}/tiingo/daily/{symbol}/prices",
        params={"startDate": start.isoformat(), "format": "json", spec.auth_param: token},
        timeout=_TIMEOUT,
    )
    if resp.status_code != 200:
        # Nunca se incluye la URL (lleva la clave) ni el cuerpo en el error.
        raise RuntimeError(f"tiingo {symbol}: HTTP {resp.status_code}")
    out: list[BenchRow] = []
    for rec in resp.json():
        out.append(
            BenchRow(
                symbol,
                datetime.fromisoformat(str(rec["date"]).replace("Z", "+00:00")).date(),
                _dec(rec["close"], f"{symbol} close"),
                _dec(rec["adjClose"], f"{symbol} adjClose"),
            )
        )
    return out


def parse_fred_csv(text: str, symbol: str = TBILL_SYMBOL) -> tuple[list[BenchRow], int]:
    """Filas validas y numero de dias sin dato (``.``) descartados."""
    rows: list[BenchRow] = []
    missing = 0
    for rec in csv.DictReader(io.StringIO(text)):
        raw = (rec.get(symbol) or "").strip()
        if raw in ("", "."):
            missing += 1
            continue
        day_raw = rec.get("observation_date") or rec.get("DATE") or ""
        rows.append(BenchRow(symbol, date.fromisoformat(day_raw), _dec(raw, symbol), None))
    return rows, missing


def fetch_fred_dtb3(start: date) -> tuple[list[BenchRow], int]:
    resp = httpx.get(
        FRED_URL,
        params={"id": TBILL_SYMBOL, "cosd": start.isoformat()},
        timeout=_TIMEOUT,
        follow_redirects=True,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"fred {TBILL_SYMBOL}: HTTP {resp.status_code}")
    return parse_fred_csv(resp.text)


def _start_for(db: Session, symbol: str) -> date:
    last = db.scalar(select(func.max(BenchmarkPrice.date)).where(BenchmarkPrice.symbol == symbol))
    return DEFAULT_START if last is None else last - timedelta(days=OVERLAP_DAYS)


def ingest_dtb3(
    db: Session,
    *,
    fred_fetcher: Callable[[date], tuple[list[BenchRow], int]] = fetch_fred_dtb3,
    today: date | None = None,
) -> dict[str, Any]:
    """Solo DTB3 (FRED publico, sin clave ni tenant): la serie de liquidez.

    Separada de los ETFs para poder programarla a diario sin exigir la
    clave BYOK de Tiingo: sin ella el panel del Strategy Lab no corre.
    Serie vacia = error declarado, nunca un ok silencioso.
    """
    rows, missing = fred_fetcher(_start_for(db, TBILL_SYMBOL))
    if not rows:
        raise EmptySeriesError(TBILL_SYMBOL)
    reports = upsert_rows(db, rows, source=SOURCE_FRED, today=today)
    for rep in reports:
        rep["days_without_value"] = missing
    return {"status": "ok", "series": reports, "errors": []}


def tenants_con_clave_tiingo(db: Session) -> list[int]:
    """Tenants con clave Tiingo guardada (sin descifrarla ni exponerla).

    El scheduler diario de ETFs solo encola para ellos: encolar para
    todos haria fallar a diario a quien no tiene clave y taparia el
    motivo real de unas series rezagadas.
    """
    return list(db.scalars(
        select(TenantProviderSettings.tenant_id)
        .where(TenantProviderSettings.provider_id == "tiingo",
               TenantProviderSettings.api_key_ciphertext.isnot(None))
        .order_by(TenantProviderSettings.tenant_id)
        # Sin contexto de tenant (scheduler): lectura global explicita,
        # como tenant_contexts; solo salen ids, nunca claves.
        .execution_options(include_all_tenants=True)
    ))


def tenant_tiene_clave_tiingo(db: Session, tenant_id: int | None) -> bool:
    """Si este tenant tiene clave Tiingo guardada (solo presencia)."""
    if tenant_id is None:
        return False
    return db.scalar(
        select(TenantProviderSettings.id)
        .where(TenantProviderSettings.tenant_id == tenant_id,
               TenantProviderSettings.provider_id == "tiingo",
               TenantProviderSettings.api_key_ciphertext.isnot(None))
        .limit(1)
    ) is not None


def ingest_etfs_yahoo(
    db: Session,
    *,
    fetcher: Callable[..., dict[str, list[Any]]] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Los 7 ETF desde Yahoo (sin clave), misma via que SPY en esta tabla.

    Periodo segun el rezago: si alguna serie falta o va >30 dias por detras
    se pide ``max`` y la serie entera queda de una sola fuente (mezclar
    adj_close de Tiingo y Yahoo dentro de la misma serie crearia un salto
    ficticio en la frontera); al dia, ``1mo`` basta para las sesiones nuevas.
    Serie sin barras validas = error declarado por simbolo, nunca ok mudo.
    """
    if fetcher is None:
        from app.services.propicks_price_service import fetch_history_yfinance

        fetcher = fetch_history_yfinance
    today = today or date.today()
    ultimas = {
        sym: db.scalar(select(func.max(BenchmarkPrice.date)).where(BenchmarkPrice.symbol == sym))
        for sym in ETF_SYMBOLS
    }
    rezagada = any(u is None or (today - u).days > 30 for u in ultimas.values())
    history = fetcher(list(ETF_SYMBOLS), period="max" if rezagada else "1mo")
    series: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for symbol in ETF_SYMBOLS:
        try:
            rows = [
                BenchRow(symbol, bar.day, _dec(bar.close, f"{symbol} close"),
                         _dec(bar.adj_close, f"{symbol} adj_close"))
                for bar in (history.get(symbol) or [])
                if bar.day <= today
            ]
            if not rows:
                raise EmptySeriesError(symbol)
            series += upsert_rows(db, rows, source=SOURCE_YAHOO, today=today)
        except Exception as exc:  # noqa: BLE001 - una serie rota no tumba a las demas
            db.rollback()
            errors.append({"symbol": symbol, "error": type(exc).__name__})
    return {"series": series, "errors": errors}


def ingest_benchmark_series(
    db: Session,
    tenant_id: int,
    *,
    tiingo_fetcher: Callable[[str, str, date], list[BenchRow]] = fetch_tiingo,
    fred_fetcher: Callable[[date], tuple[list[BenchRow], int]] = fetch_fred_dtb3,
    yahoo_fetcher: Callable[..., dict[str, list[Any]]] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """ETFs + DTB3. Con clave BYOK manda Tiingo; sin clave, Yahoo (sin clave).

    Antes sin clave no se llamaba a nadie y los 7 ETF envejecian bloqueados
    aunque SPY entraba a diario de Yahoo en la misma tabla.
    """
    series: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    key, _ns = resolve_provider_key(db, tenant_id, "tiingo")
    if key is None:
        yahoo = ingest_etfs_yahoo(db, fetcher=yahoo_fetcher, today=today)
        series += yahoo["series"]
        errors += yahoo["errors"]
    else:
        for symbol in ETF_SYMBOLS:
            try:
                rows = tiingo_fetcher(symbol, key, _start_for(db, symbol))
                if not rows:
                    # 200 con lista vacia: ni "ok" ni serie vacia silenciosa.
                    raise EmptySeriesError(symbol)
                series += upsert_rows(db, rows, source=SOURCE_TIINGO, today=today)
            except Exception as exc:  # noqa: BLE001 - una serie rota no tumba a las demas
                db.rollback()
                errors.append({"symbol": symbol, "error": type(exc).__name__})
    try:
        series += ingest_dtb3(db, fred_fetcher=fred_fetcher, today=today)["series"]
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        errors.append({"symbol": TBILL_SYMBOL, "error": type(exc).__name__})
    status = "ok" if series and not errors else ("partial" if series else "failed")
    return {"status": status, "series": series, "errors": errors}


if __name__ == "__main__":  # pragma: no cover - carga manual desde CSV
    import argparse
    import json
    from pathlib import Path

    from app.core.database import SessionLocal

    parser = argparse.ArgumentParser(description="Carga inicial ETFs desde CSV (uso personal)")
    parser.add_argument("csv_path")
    args = parser.parse_args()
    with SessionLocal() as session:
        print(json.dumps(load_csv(session, Path(args.csv_path).read_text()), indent=2))
