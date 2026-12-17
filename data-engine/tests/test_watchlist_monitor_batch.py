"""Monitor batching preserves values while query count stays constant."""
from datetime import date, timedelta

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.api.routes import watchlist
from app.models.entities import Base, Company, FundamentalModelVersion, MarketPrice, ThesisVersion


def test_monitor_twenty_companies_has_constant_query_count():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    today = date.today()
    for index in range(20):
        company = Company(ticker=f"BATCH{index}", name="Batch", exchange="NYSE", currency="USD",
                          company_type="listed", valuation_model="dcf")
        db.add(company)
        db.flush()
        db.add(ThesisVersion(company_id=company.id, version=1, status="published",
                             expected_value=150, thesis_markdown="t", executive_summary="s",
                             valuation_basis={"value_currency": "USD", "value_per_share_basis": "ordinary_share"}))
        db.add(ThesisVersion(company_id=company.id, version=2, status="draft",
                             expected_value=900, thesis_markdown="t", executive_summary="s"))
        db.add(FundamentalModelVersion(
            company_id=company.id, version=1, engine_version="test", algorithm_version="test",
            framework_key="dcf", horizon_years=10, status="ok", publishable=True,
            input_fingerprint="input", forecast_fingerprint="forecast",
            market_snapshot_fingerprint="market", valuation_snapshot_fingerprint="valuation",
        ))
        for days, price in ((400, 1), (20, 80), (1, 100), (0, 110)):
            db.add(MarketPrice(company_id=company.id, date=today-timedelta(days=days), close=price))
    db.commit()
    statements = []
    event.listen(engine, "before_cursor_execute", lambda *a: statements.append(a[2]))
    result = watchlist.watchlist_monitor(
        tickers=','.join(f"BATCH{i}" for i in range(20)), db=db)
    # 9 consultas anteriores + 4 GROUP BY de frescura: financial_facts,
    # news_events, documents y market_prices (cierre oficial). Las cuatro
    # son batch, sin N+1. Se conserva igualdad con 1 y 20 empresas.
    # +1: comparables del puesto relativo (una consulta para todo el universo).
    # +1: máximo 52s y cierres base 1M/1A (una sola consulta con UNION ALL).
    assert len(statements) == 15
    assert len(result["items"]) == 20
    for row in result["items"].values():
        assert row["low_52w"] == 80
        assert row["low_52w_date"] == (today-timedelta(days=20)).isoformat()
        assert row["low_52w_sessions"] == 3
        assert row["last_close"] == 110
        assert row["last_close_date"] == today.isoformat()
        assert row["fair_value"] == 150
        assert row["fair_value_thesis_version"] == 1
        assert row["valuation_side"] == "infravalorada"
    statements.clear()
    watchlist.watchlist_monitor(tickers="BATCH0", db=db)
    assert len(statements) == 15
    db.close()


def test_latest_published_inferred_thesis_is_not_replaced_by_older_fair_value():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    company = Company(ticker="INFERRED", name="Inferred", exchange="NYSE", currency="USD",
                      company_type="listed", valuation_model="dcf")
    db.add(company)
    db.flush()
    for version, basis in ((1, {}), (2, {"inferred_inputs_used": ["margin"]})):
        db.add(ThesisVersion(company_id=company.id, version=version, status="published",
                             expected_value=150, valuation_basis=basis,
                             thesis_markdown="t", executive_summary="s"))
    db.commit()
    out = watchlist.watchlist_monitor(tickers="INFERRED", db=db)
    row = out["items"]["INFERRED"]
    assert row["fair_value"] is None
    assert row["fair_value_thesis_version"] is None
    assert row["low_52w"] is None
    assert row["low_52w_sessions"] == 0
    db.close()
