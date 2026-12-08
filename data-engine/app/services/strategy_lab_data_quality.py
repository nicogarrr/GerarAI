"""Calidad de los datos de precios que usara el Laboratorio de estrategias.

Solo lectura: no escribe en BD, no corrige ni rellena nada. Cada cifra sale de
``market_prices`` / ``benchmark_prices`` y lleva su fuente y su fecha. Lo que no
se puede saber se declara (``sesgo_supervivencia``), no se oculta.

Dos vistas:

* ``universe_report``: agregados en SQL (barato) para todo el universo.
* ``ticker_report``: analisis de una serie (huecos, saltos, checksum).

El checksum (``series_checksum``) es la version de los datos: incluye los
VALORES de adj_close, no solo la ultima fecha, porque la serie ajustada se
reescribe cuando hay dividendos o splits.
"""
from __future__ import annotations

import hashlib
from collections.abc import Iterable
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Company, MarketPrice
from app.models.benchmark_price import BenchmarkPrice

# Un fin de semana mas un festivo deja 4 dias naturales entre barras; mas de 5
# es un hueco real de datos (no una pausa normal del mercado).
GAP_DAYS = 5
# Un cambio diario de adj_close de mas del 50% no se corrige: se avisa.
EXTREME_RETURN = Decimal("0.5")
MAX_EXAMPLES = 5
# Tramos de historia (sesiones) para describir el universo; no son un filtro.
HISTORY_BUCKETS = (252, 1260, 2520)
BENCHMARK_SYMBOL = "SPY"
CHECKSUM_VERSION = "adjclose-sha256-v1"

SURVIVORSHIP_WARNING = (
    "Sesgo de supervivencia: la baja del listado solo se registra con evidencia "
    "primaria, así que el universo actual puede omitir empresas que quebraron o "
    "dejaron de cotizar. Los resultados históricos pueden salir inflados."
)
POST_FILTER_WARNING = (
    "Excluir los valores sin ningún cierre es un filtro aplicado mirando el "
    "estado de hoy, no el del pasado."
)

Bar = tuple[date, Decimal | None, Decimal | None]  # (fecha, close, adj_close)


def _valid(value: object) -> Decimal | None:
    """Precio utilizable: finito y > 0. NULL, 0 o no numerico no es un dato."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() and number > 0 else None


def series_checksum(points: Iterable[tuple[date, Decimal]]) -> str:
    """SHA-256 de ``fecha:adj_close`` (6 decimales) en orden de fecha."""
    digest = hashlib.sha256()
    for day, price in sorted(points, key=lambda p: p[0]):
        digest.update(f"{day.isoformat()}:{price:.6f}\n".encode())
    return digest.hexdigest()


def analyze_series(bars: Iterable[Bar]) -> dict:
    """Analiza una serie diaria. Puro: sin BD ni red."""
    ordered = sorted(bars, key=lambda b: b[0])
    points = [(d, p) for d, _c, a in ordered if (p := _valid(a)) is not None]
    gaps: list[dict] = []
    extremes: list[dict] = []
    gap_count = extreme_count = 0
    for (d0, p0), (d1, p1) in zip(points, points[1:], strict=False):
        days = (d1 - d0).days
        if days > GAP_DAYS:
            gap_count += 1
            gaps.append({"desde": d0.isoformat(), "hasta": d1.isoformat(), "dias": days})
        change = p1 / p0 - 1
        if abs(change) > EXTREME_RETURN:
            extreme_count += 1
            extremes.append({"fecha": d1.isoformat(), "cambio": float(round(change, 6))})
    gaps.sort(key=lambda g: (-g["dias"], g["desde"]))
    avisos: list[str] = []
    if not points:
        avisos.append("Sin ningún cierre ajustado utilizable.")
    if gap_count:
        avisos.append(f"{gap_count} huecos de más de {GAP_DAYS} días sin datos.")
    if extreme_count:
        avisos.append(
            f"{extreme_count} cambios diarios de más del {int(EXTREME_RETURN * 100)}% "
            "(pueden ser splits sin ajustar o datos erróneos); no se corrigen."
        )
    invalid = len(ordered) - len(points)
    if invalid:
        avisos.append(f"{invalid} filas sin adj_close utilizable (vacío o 0); se ignoran.")
    return {
        "filas": len(ordered),
        "filas_validas": len(points),
        "filas_sin_adj_close": invalid,
        "primera_fecha": points[0][0].isoformat() if points else None,
        "ultima_fecha": points[-1][0].isoformat() if points else None,
        "huecos": gap_count,
        "huecos_mayores": gaps[:MAX_EXAMPLES],
        "saltos_extremos": extreme_count,
        "saltos_ejemplos": extremes[:MAX_EXAMPLES],
        "checksum": series_checksum(points) if points else None,
        "checksum_version": CHECKSUM_VERSION,
        "estado": "AVISO" if avisos else "OK",
        "avisos": avisos,
    }


def _bucket_counts(sessions: list[int]) -> dict[str, int]:
    return {f">={n}": sum(1 for s in sessions if s >= n) for n in HISTORY_BUCKETS}


def universe_report(db: Session) -> dict:
    """Cobertura del universo con agregados SQL; sin leer series completas."""
    valid_adj = (MarketPrice.adj_close.is_not(None)) & (MarketPrice.adj_close > 0)
    valid_close = (MarketPrice.close.is_not(None)) & (MarketPrice.close > 0)
    per_company = {
        cid: (int(rows), int(adj), int(close), d0, d1)
        for cid, rows, adj, close, d0, d1 in db.execute(
            select(
                MarketPrice.company_id,
                func.count(),
                func.count().filter(valid_adj),
                func.count().filter(valid_close),
                func.min(MarketPrice.date).filter(valid_adj),
                func.max(MarketPrice.date).filter(valid_adj),
            ).group_by(MarketPrice.company_id)
        )
    }
    companies = db.execute(select(Company.id, Company.delisted_at)).all()
    without_close = [cid for cid, _ in companies if per_company.get(cid, (0, 0, 0))[2] == 0]
    with_adj = [per_company[cid] for cid, _ in companies if per_company.get(cid, (0, 0))[1] > 0]
    delisted_ids = [cid for cid, gone in companies if gone is not None]
    first = min((t[3] for t in with_adj if t[3]), default=None)
    last = max((t[4] for t in with_adj if t[4]), default=None)
    return {
        "fuente": "market_prices (yfinance y otras fuentes registradas por fila)",
        "empresas": len(companies),
        "sin_ningun_cierre": len(without_close),
        "con_adj_close": len(with_adj),
        "historia_sesiones": _bucket_counts([t[1] for t in with_adj]),
        "primera_fecha": first.isoformat() if first else None,
        "ultima_fecha": last.isoformat() if last else None,
        "deslistadas_registradas": len(delisted_ids),
        "deslistadas_con_datos": sum(1 for cid in delisted_ids if per_company.get(cid, (0, 0))[1] > 0),
        "benchmark": _benchmark_summary(db),
        "avisos": [SURVIVORSHIP_WARNING, POST_FILTER_WARNING],
        "sesgo_supervivencia": "NO_MEDIDO" if not delisted_ids else "PARCIAL",
    }


def _benchmark_summary(db: Session) -> dict:
    count, d0, d1 = db.execute(
        select(func.count(), func.min(BenchmarkPrice.date), func.max(BenchmarkPrice.date)).where(
            BenchmarkPrice.symbol == BENCHMARK_SYMBOL, BenchmarkPrice.adj_close > 0
        )
    ).one()
    return {
        "simbolo": BENCHMARK_SYMBOL,
        "fuente": "benchmark_prices",
        "filas_validas": int(count),
        "primera_fecha": d0.isoformat() if d0 else None,
        "ultima_fecha": d1.isoformat() if d1 else None,
    }


def ticker_report(db: Session, ticker: str) -> dict | None:
    """Informe de una serie; ``None`` si el simbolo no existe en ninguna tabla."""
    symbol = ticker.strip().upper()
    if symbol == BENCHMARK_SYMBOL:
        rows = db.execute(
            select(BenchmarkPrice.date, BenchmarkPrice.close, BenchmarkPrice.adj_close, BenchmarkPrice.source)
            .where(BenchmarkPrice.symbol == symbol)
        ).all()
        if not rows:
            return None
        source_name = "benchmark_prices"
    else:
        company = db.execute(select(Company.id).where(Company.ticker == symbol)).first()
        if company is None:
            return None
        rows = db.execute(
            select(MarketPrice.date, MarketPrice.close, MarketPrice.adj_close, MarketPrice.source)
            .where(MarketPrice.company_id == company[0])
        ).all()
        source_name = "market_prices"
    report = analyze_series((d, c, a) for d, c, a, _s in rows)
    report.update({
        "ticker": symbol,
        "fuente": source_name,
        "fuentes_por_fila": sorted({s for *_x, s in rows if s}),
    })
    return report
