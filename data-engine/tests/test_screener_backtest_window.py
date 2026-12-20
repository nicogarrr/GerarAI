from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import BenchmarkPrice, Company, FinancialFact, MarketPrice
from app.models.entities import Base
from app.services import screener_backtest_loader as loader
from app.services.screener_backtest import Criterion

TODAY = date(2026, 12, 19)


@pytest.mark.parametrize("years", [1, 2])
@pytest.mark.parametrize("has_benchmark", [False, True])
def test_requested_window_excludes_older_prices_but_keeps_pit_facts(monkeypatch, years, has_benchmark):
    class FixedDate(date):
        @classmethod
        def today(cls):
            return TODAY

    monkeypatch.setattr(loader, "date", FixedDate)
    cutoff = TODAY - timedelta(days=365 * years)
    filing = cutoff - timedelta(days=90)
    days = [
        day for i in range(365 * 4 + 1)
        if (day := TODAY - timedelta(days=i)).weekday() < 5
    ]
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.info["tenant_id"] = 1
        db.add(Company(id=1, ticker="AAA", name="Synthetic", exchange="NYSE", company_type="operating", valuation_model="dcf"))
        db.add_all(
            FinancialFact(company_id=1, tenant_id=1, metric="roic", value=0.3,
                          is_reported=True, source_type="sec", period=f"FY{i}", filed=published)
            for i, published in enumerate(
                sorted({filing, filing - timedelta(days=365), filing - timedelta(days=730),
                        filing + timedelta(days=365), filing + timedelta(days=730)})
            )
        )
        db.add_all(MarketPrice(company_id=1, date=day, close=100, adj_close=100) for day in days)
        if has_benchmark:
            db.add_all(BenchmarkPrice(symbol="SPY", date=day, close=100, adj_close=100) for day in days)
        db.commit()
        result = loader.run_screener_backtest_from_db(
            db, criteria=[Criterion("roic", ">=", 0.1)], ranking_metric="roic",
            rebalance="monthly", years=years,
        )
    assert result["estado"] == "ok"
    first = result["rebalanceos"][0]
    assert first["decision"] >= cutoff.isoformat()
    assert result["cobertura"]["desde"] == cutoff.isoformat()
    assert first["max_conocido_desde"] == filing.isoformat()
    assert result["inicio"] in {day.isoformat() for day in days if day >= cutoff}
    assert result["fin"] == max(days).isoformat()
    assert result["cobertura"]["sesiones_benchmark"] == (
        sum(day >= cutoff for day in days) if has_benchmark else 0
    )
