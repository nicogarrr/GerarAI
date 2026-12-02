"""Tests for pre_revenue maturity guard and >=50B megacap peer size guard."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company, FinancialFact, PeerRelationship
from app.models.entities import Base
from app.services.peer_comparison_service import (
    MEGACAP_THRESHOLD_USD,
    PeerComparisonService,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def _company(
    db: Session,
    ticker: str,
    *,
    industry: str = "Aerospace & Defense",
    sector: str = "Industrials",
    company_type: str = "mature",
    valuation_model: str = "standard_dcf",
    tags: tuple[str, ...] = (),
    cap: Decimal | None = None,
) -> Company:
    company = Company(
        ticker=ticker,
        name=f"{ticker} Corp",
        exchange="NYSE",
        currency="USD",
        sector=sector,
        industry=industry,
        company_type=company_type,
        valuation_model=valuation_model,
        special_sources=[],
        special_risks=[],
        factor_tags=list(tags),
        domicile_country="US",
    )
    db.add(company)
    db.flush()
    if cap is not None:
        db.add(
            FinancialFact(
                tenant_id=1,
                company_id=company.id,
                metric="market_cap",
                period="FY2025",
                fiscal_year=2025,
                value=cap,
                unit="USD",
                source_type="peer_test",
            )
        )
    return company


def test_pre_revenue_auto_selection_never_mixes_with_mature_companies(db):
    target = _company(
        db,
        "ASTS",
        company_type="pre_revenue",
        valuation_model="pre_revenue",
        tags=("space", "pre_revenue"),
        cap=Decimal("4000000000"),
    )
    _company(db, "MAT1", company_type="mature", valuation_model="standard_dcf", cap=Decimal("5000000000"))
    _company(db, "MAT2", company_type="mature", valuation_model="standard_dcf", cap=Decimal("5000000000"))
    _company(db, "PR1", company_type="pre_revenue", valuation_model="pre_revenue", cap=Decimal("3500000000"))
    _company(db, "PR2", company_type="pre_revenue", valuation_model="pre_revenue", cap=Decimal("4200000000"))
    _company(db, "PR3", company_type="research_candidate", valuation_model="pre_revenue", cap=Decimal("3900000000"))
    curated = _company(db, "CUR", company_type="mature", valuation_model="standard_dcf", cap=Decimal("4000000000"))
    db.add(PeerRelationship(company_id=target.id, peer_company_id=curated.id, selected=True, score=Decimal("1")))
    db.commit()

    peers, _, _ = PeerComparisonService()._find_peers(db, target, limit=8)
    tickers = [p.ticker for p in peers]
    assert "CUR" in tickers
    assert "PR1" in tickers and "PR2" in tickers and "PR3" in tickers
    assert "MAT1" not in tickers and "MAT2" not in tickers


def test_mature_auto_selection_excludes_pre_revenue_companies(db):
    target = _company(db, "LMT", company_type="mature", valuation_model="standard_dcf", cap=Decimal("10000000000"))
    _company(db, "PRX", company_type="pre_revenue", valuation_model="pre_revenue", cap=Decimal("9000000000"))
    _company(db, "M1", cap=Decimal("9500000000"))
    _company(db, "M2", cap=Decimal("11000000000"))
    _company(db, "M3", cap=Decimal("12000000000"))
    db.commit()

    peers, _, _ = PeerComparisonService()._find_peers(db, target, limit=8)
    tickers = [p.ticker for p in peers]
    assert "PRX" not in tickers
    assert {"M1", "M2", "M3"} <= set(tickers)


def test_megacap_filters_out_microcaps_below_one_fiftieth_when_enough_large_peers(db):
    target_cap = MEGACAP_THRESHOLD_USD * Decimal("10")  # 500B USD -> cutoff 10B USD
    target = _company(db, "MEGA", industry="Semiconductors", sector="Technology", cap=target_cap)
    _company(db, "LG1", industry="Semiconductors", sector="Technology", cap=Decimal("150000000000"))
    _company(db, "LG2", industry="Semiconductors", sector="Technology", cap=Decimal("80000000000"))
    _company(db, "LG3", industry="Semiconductors", sector="Technology", cap=Decimal("20000000000"))
    _company(db, "MICRO", industry="Semiconductors", sector="Technology", cap=Decimal("500000000"))
    _company(db, "NOCAP", industry="Semiconductors", sector="Technology", cap=None)
    db.commit()

    peers, _, _ = PeerComparisonService()._find_peers(db, target, limit=8)
    tickers = [p.ticker for p in peers]
    assert tickers == ["LG1", "LG2", "LG3"]
    assert "MICRO" not in tickers
    assert "NOCAP" not in tickers
