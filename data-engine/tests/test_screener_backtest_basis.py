from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import BenchmarkPrice, Company, FinancialFact, MarketPrice
from app.models.entities import Base
from app.services import screener_backtest_loader as loader
from app.services.screener_backtest import Criterion


@pytest.mark.parametrize(("stock_basis", "benchmark_basis", "comparable"), [
    ("adjusted", "adjusted", True), ("raw", "raw", True),
    ("adjusted", "raw", False), ("raw", "adjusted", False),
    ("adjusted", "mixed", False), ("mixed", "mixed", False),
    ("mixed", "adjusted", False),
    ("adjusted", None, False),
])
def test_excess_requires_uniform_price_basis(stock_basis, benchmark_basis, comparable):
    end = date.today()
    days = [end - timedelta(days=i) for i in range(365)
            if (end - timedelta(days=i)).weekday() < 5]

    missing_index = days.index(max(days))

    def adjusted(basis, index):
        return 50 if basis == "adjusted" or (basis == "mixed" and index != missing_index) else None

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.info["tenant_id"] = 1
        db.add(Company(id=1, ticker="AAA", name="Synthetic", exchange="NYSE",
                       company_type="operating", valuation_model="dcf"))
        db.add(FinancialFact(company_id=1, tenant_id=1, metric="roic", value=0.3,
                             is_reported=True, source_type="sec", period="FY",
                             filed=min(days) - timedelta(days=14)))
        db.add_all(MarketPrice(company_id=1, date=day, close=100, adj_close=adjusted(stock_basis, i))
                   for i, day in enumerate(days))
        if benchmark_basis:
            db.add_all(BenchmarkPrice(symbol="SPY", date=day, close=100,
                                      adj_close=adjusted(benchmark_basis, i))
                       for i, day in enumerate(days))
        db.commit()
        result = loader.run_screener_backtest_from_db(
            db, criteria=[Criterion("roic", ">=", 0.1)], ranking_metric="roic",
            rebalance="monthly", years=1, commission_bps=0, slippage_bps=0,
        )
    assert result["estado"] == "ok"
    if stock_basis == "mixed":
        assert result["neto"] is result["bruto"] is None
        assert all(point["neto"] is point["bruto"] is None for point in result["curva"])
    else:
        assert result["neto"]["retorno_total"] == pytest.approx(0)
    if benchmark_basis == "mixed":
        assert result["benchmark"] is None
        assert all(point["benchmark"] is None for point in result["curva"])
        assert result["series_no_verificables"]["benchmark"] == "mixed_price_basis"
    elif benchmark_basis:
        assert result["benchmark"]["retorno_total"] == pytest.approx(0)
    else:
        assert result["benchmark"] is None
    if comparable:
        assert result["exceso_cagr"] == pytest.approx(0)
        assert result["periodos_comparados"] > 0
    else:
        assert result["exceso_cagr"] is None
        assert result["periodos_comparados"] == result["periodos_ganados"] == 0
        if benchmark_basis:
            assert any("bases de precio" in notice for notice in result["avisos"])
