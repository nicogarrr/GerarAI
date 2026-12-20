"""Cargador BD del backtest PIT del screener.

Traduce filas reales a las observaciones fechadas que exige el motor:

* Hecho crudo (``financial_facts``): ``known_at = filed``. Sin ``filed``
  no hay fecha de publicación demostrable y la fila se excluye contada;
  nunca se le asigna la fecha del periodo, que es justo el lookahead
  que este frente elimina.
* Métrica calculada (``calculated_metrics``): ``known_at`` es el
  ``filed`` más tardío de sus ``source_fact_ids`` — la métrica no era
  conocible hasta que se publicó su último ingrediente. Si algún
  ingrediente no tiene ``filed`` (o ya no existe), la fila se excluye.
* Precios (``market_prices``): ``adj_close`` cuando existe; si una
  empresa solo tiene ``close``, se usa y la base declarada pasa a
  ``close`` para todo el resultado (mezclar bases sin decirlo
  inflaría unas empresas frente a otras).
* Benchmark: ``benchmark_prices`` (SPY), ``adj_close`` si existe.
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import (
    BenchmarkPrice,
    CalculatedMetric,
    Company,
    FinancialFact,
    MarketPrice,
)
from app.services.screener_backtest import Criterion, Observation, run_screener_backtest

_EXCLUDED_SOURCE_TYPES = ("seed", "manual", "test", "dummy", "placeholder")


def run_screener_backtest_from_db(
    db: Session,
    *,
    criteria: list[Criterion],
    ranking_metric: str,
    ranking_direction: str = "desc",
    top_n: int = 10,
    rebalance: str = "quarterly",
    commission_bps: float = 5.0,
    slippage_bps: float = 10.0,
    years: int = 10,
    benchmark_symbol: str = "SPY",
) -> dict:
    if not 1 <= years <= 15:
        raise ValueError("years debe estar entre 1 y 15")
    metrics = sorted({c.metric for c in criteria} | {ranking_metric})
    since = date.today() - timedelta(days=365 * years)

    companies = {
        row.id: row.ticker
        for row in db.execute(select(Company.id, Company.ticker)).all()
    }
    observations: list[Observation] = []
    excluded_undated = 0

    fact_rows = db.execute(
        select(
            FinancialFact.company_id,
            FinancialFact.metric,
            FinancialFact.value,
            FinancialFact.filed,
            FinancialFact.period,
        ).where(
            FinancialFact.metric.in_(metrics),
            FinancialFact.is_reported.is_(True),
            FinancialFact.source_type.not_in(_EXCLUDED_SOURCE_TYPES),
            *tenant_filters(db, FinancialFact),
        )
    ).all()
    for company_id, metric, value, filed, _period in fact_rows:
        ticker = companies.get(company_id)
        if ticker is None:
            continue
        if filed is None:
            excluded_undated += 1
            continue
        observations.append(
            Observation(ticker, metric, float(value), filed, priority=1)
        )

    calc_rows = db.execute(
        select(
            CalculatedMetric.company_id,
            CalculatedMetric.metric,
            CalculatedMetric.value,
            CalculatedMetric.source_fact_ids,
        ).where(
            CalculatedMetric.metric.in_(metrics),
            CalculatedMetric.status == "ok",
            CalculatedMetric.value.is_not(None),
            *tenant_filters(db, CalculatedMetric),
        )
    ).all()
    source_ids = {
        int(fid)
        for _cid, _metric, _value, ids in calc_rows
        for fid in (ids or [])
        if str(fid).isdigit()
    }
    filed_by_id: dict[int, date | None] = {}
    if source_ids:
        filed_by_id = dict(
            db.execute(
                select(FinancialFact.id, FinancialFact.filed).where(
                    FinancialFact.id.in_(sorted(source_ids)),
                    *tenant_filters(db, FinancialFact),
                )
            ).all()
        )
    for company_id, metric, value, ids in calc_rows:
        ticker = companies.get(company_id)
        if ticker is None:
            continue
        filed_dates = [filed_by_id.get(int(fid)) for fid in (ids or []) if str(fid).isdigit()]
        if not filed_dates or any(filed is None for filed in filed_dates):
            excluded_undated += 1
            continue
        observations.append(
            Observation(
                ticker, metric, float(value), max(filed_dates), priority=2
            )
        )

    tickers_with_data = {obs.ticker for obs in observations}
    company_ids = [cid for cid, ticker in companies.items() if ticker in tickers_with_data]
    prices: dict[str, list[tuple[date, float]]] = {}
    stock_bases: set[str] = set()
    bases_by_ticker: dict[str, set[str]] = {}
    if company_ids:
        price_rows = db.execute(
            select(
                MarketPrice.company_id,
                MarketPrice.date,
                MarketPrice.close,
                MarketPrice.adj_close,
            )
            .where(
                MarketPrice.company_id.in_(company_ids),
                MarketPrice.date >= since,
                MarketPrice.close > 0,
            )
            .order_by(MarketPrice.company_id, MarketPrice.date)
        ).all()
        for company_id, day, close, adj_close in price_rows:
            ticker = companies[company_id]
            if adj_close is not None and float(adj_close) > 0:
                price = float(adj_close)
                basis = "adj_close"
            else:
                price = float(close)
                basis = "close"
            stock_bases.add(basis)
            bases_by_ticker.setdefault(ticker, set()).add(basis)
            prices.setdefault(ticker, []).append((day, price))

    bench_rows = db.execute(
        select(BenchmarkPrice.date, BenchmarkPrice.close, BenchmarkPrice.adj_close)
        .where(
            BenchmarkPrice.symbol == benchmark_symbol,
            BenchmarkPrice.date >= since,
            BenchmarkPrice.close > 0,
        )
        .order_by(BenchmarkPrice.date)
    ).all()
    benchmark: list[tuple[date, float]] = []
    benchmark_bases: set[str] = set()
    for day, close, adj_close in bench_rows:
        if adj_close is not None and float(adj_close) > 0:
            benchmark.append((day, float(adj_close)))
            benchmark_bases.add("adj_close")
        else:
            benchmark.append((day, float(close)))
            benchmark_bases.add("close")

    result = run_screener_backtest(
        criteria=criteria,
        ranking_metric=ranking_metric,
        ranking_direction=ranking_direction,
        top_n=top_n,
        rebalance=rebalance,
        observations=observations,
        prices=prices,
        benchmark=benchmark,
        benchmark_name=benchmark_symbol,
        commission_bps=commission_bps,
        slippage_bps=slippage_bps,
        price_basis="close" if "close" in stock_bases else "adj_close",
    )
    if result["benchmark"] is not None and (len(stock_bases) != 1 or stock_bases != benchmark_bases):
        result["exceso_cagr"] = None
        result["periodos_ganados"] = 0
        result["periodos_comparados"] = 0
        result["avisos"].append(
            f"No se compara la estrategia con {benchmark_symbol}: bases de precio "
            "distintas o no uniformes (cierres ajustados y sin ajustar)."
        )
    # Do not publish a return (or chart) that can jump solely because the
    # input switched price basis. Unselected tickers cannot affect the curve.
    if result["estado"] == "ok":
        mixed_strategy = any(
            len(bases_by_ticker.get(selection["ticker"], set())) > 1
            for row in result["rebalanceos"]
            for selection in row["seleccionadas"]
        )
        mixed_benchmark = result["benchmark"] is not None and len(benchmark_bases) > 1
        unavailable = {}
        if mixed_strategy:
            unavailable["strategy"] = "mixed_price_basis"
            for metric in ("neto", "bruto", "costes_totales", "rotacion_anual"):
                result[metric] = None
            for row in result["rebalanceos"]:
                row.pop("rotacion", None)
                row.pop("coste", None)
        if mixed_benchmark:
            unavailable["benchmark"] = "mixed_price_basis"
            result["benchmark"] = None
        if unavailable:
            result["series_no_verificables"] = unavailable
            for point in result["curva"]:
                if mixed_strategy:
                    point["neto"] = point["bruto"] = None
                if mixed_benchmark:
                    point["benchmark"] = None
    result["cobertura"] = {
        "metricas": metrics,
        "empresas_con_dato_fechado": len(tickers_with_data),
        "observaciones_fechadas": len(observations),
        "filas_excluidas_sin_fecha_publicacion": excluded_undated,
        "empresas_con_precios": len(prices),
        "sesiones_benchmark": len(benchmark),
        "desde": since.isoformat(),
    }
    if excluded_undated:
        result["avisos"].append(
            f"{excluded_undated} filas se excluyeron por no tener fecha de "
            "publicación demostrable (filed): usarlas habría sido lookahead."
        )
    return result
