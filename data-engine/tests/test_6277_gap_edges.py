"""Edge tests for #6277 (tests only): CSV escaping, promo noise cap by connector, megacap guard."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import Company, FinancialFact
from app.models.entities import Base, Tenant
from app.services.news_relevance import PROMOTIONAL_NOISE_MAX_MATERIALITY
from app.services.news_service import NewsService
from app.services.peer_comparison_service import (
    MEGACAP_THRESHOLD_USD,
    MIN_PEER_SAMPLE,
    PeerComparisonService,
)
from app.services.tax_advisor_export import _csv_safe, build_advisor_csv

# ---------------------------------------------------------------- CSV


@pytest.mark.parametrize("text", ["-texto", "-abc", "--1", "-12.5x", "-1,5", "-", "- 12", "-.5", "-12."])
def test_csv_safe_escapes_non_numeric_text_starting_with_minus(text):
    assert _csv_safe(text) == f"'{text}"


@pytest.mark.parametrize("text", ["=1+1", "+EVIL", "@SUM(A1)", "\tx", "\rx"])
def test_csv_safe_escapes_every_formula_prefix(text):
    assert _csv_safe(text) == f"'{text}"


@pytest.mark.parametrize("text", ["-12.5", "-0", "-45.25", "-1000"])
def test_csv_safe_keeps_plain_negative_numbers(text):
    assert _csv_safe(text) == text
    assert _csv_safe(float(text)) == str(float(text))


@pytest.mark.parametrize("text", ["12.5", "abc", "1-2", "x=1"])
def test_csv_safe_leaves_ordinary_text_untouched(text):
    assert _csv_safe(text) == text


def test_csv_escapes_minus_text_but_keeps_negative_number_in_cells():
    csv_text = build_advisor_csv(
        {
            "summary": {"base_currency": "EUR", "total_dividends_base": -12.5, "method": "fifo"},
            "filing": {"available": True, "casillas": {"available": False, "unavailable_reason": "-texto"}},
            "realized": [{"ticker": "-ABC", "currency": "EUR", "gain_base": -3.5}],
            "dividends": [],
        },
        None,
        2026,
    )
    assert "'-texto" in csv_text
    assert "'-ABC" in csv_text
    assert ";-12.5\n" in csv_text
    assert "gp_base_eur=-3.5;" in csv_text
    assert "';-12.5" not in csv_text and "'-12.5" not in csv_text


# ---------------------------------------------------------------- news


def _news_db():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    db = sessionmaker(engine)()
    db.add(Tenant(id=1, external_id="t"))
    db.add(
        Company(
            ticker="AAPL", name="Apple Inc.", exchange="NASDAQ", currency="USD",
            sector="Technology", industry="Consumer Electronics", company_type="mature",
            valuation_model="standard_dcf", special_sources=[], special_risks=[], factor_tags=[],
        )
    )
    db.commit()
    return engine, db


def _service(monkeypatch, score: int):
    svc = NewsService()
    monkeypatch.setattr(
        svc.materiality,
        "assess_news",
        lambda *_a, **_k: SimpleNamespace(
            event_type="earnings_guidance", materiality_score=score, impact_direction="positive",
            affected_assumptions=[], requires_update=True, source_policy="secondary",
            source_tier="tier_2", source_trust_score=0.7, portfolio_weight=0.0,
            model_route="default", reasons=[],
        ),
    )
    monkeypatch.setattr(svc.thesis_graph, "assess_impact", lambda *_a, **_k: None)
    monkeypatch.setattr(svc.reviews, "create_from_news", lambda *_a, **_k: None)
    monkeypatch.setattr(svc.claim_intelligence, "scan_text", lambda *_a, **_k: None)
    return svc


def _analyze(svc, db, *, connector: str, headline: str):
    return svc._analyze_news(
        db,
        text="Apple Inc. Apple Inc. Apple Inc. announces results.",
        source="Wire",
        url=f"https://example.test/{connector}/{abs(hash(headline))}",
        ticker="AAPL",
        published_at=datetime.now(UTC),
        connector=connector,
        source_headline=headline,
    )


PROMO = "Top 3 Stocks to Buy Now: Apple Leads the List"


@pytest.mark.parametrize("connector", ["sec", "ir"])
def test_sec_and_ir_headline_with_promotional_pattern_is_not_capped(monkeypatch, connector):
    engine, db = _news_db()
    res = _analyze(_service(monkeypatch, 8), db, connector=connector, headline=PROMO)
    assert res.materiality_score == 8
    assert res.requires_update is True
    db.close()
    engine.dispose()


def test_cap_constant_is_two():
    assert PROMOTIONAL_NOISE_MAX_MATERIALITY == 2


@pytest.mark.parametrize("connector", ["rss", "finnhub"])
@pytest.mark.parametrize("score,expected", [(8, 2), (3, 2), (2, 2), (1, 1)])
def test_promotional_noise_caps_at_exactly_two_for_other_connectors(
    monkeypatch, connector, score, expected
):
    engine, db = _news_db()
    res = _analyze(_service(monkeypatch, score), db, connector=connector, headline=PROMO)
    assert res.materiality_score == expected
    assert res.requires_update is False
    db.close()
    engine.dispose()


# ---------------------------------------------------------------- peers


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def _peer(db: Session, ticker: str, cap: Decimal | None) -> Company:
    company = Company(
        ticker=ticker, name=f"{ticker} Corp", exchange="NYSE", currency="USD",
        sector="Technology", industry="Semiconductors", company_type="mature",
        valuation_model="standard_dcf", special_sources=[], special_risks=[], factor_tags=[],
        domicile_country="US",
    )
    db.add(company)
    db.flush()
    if cap is not None:
        db.add(FinancialFact(
            tenant_id=1, company_id=company.id, metric="market_cap", period="FY2025",
            fiscal_year=2025, value=cap, unit="USD", source_type="peer_test",
        ))
    return company


def test_megacap_with_fewer_than_min_sample_large_peers_keeps_unfiltered_list(db):
    assert MIN_PEER_SAMPLE == 3
    target = _peer(db, "MEGA", MEGACAP_THRESHOLD_USD * Decimal("10"))  # cutoff 10B
    _peer(db, "LG1", Decimal("150000000000"))
    _peer(db, "LG2", Decimal("80000000000"))  # solo 2 grandes (< MIN_PEER_SAMPLE)
    _peer(db, "MICRO", Decimal("500000000"))
    _peer(db, "NOCAP", None)
    db.commit()
    tickers = {p.ticker for p in PeerComparisonService()._find_peers(db, target, limit=8)[0]}
    assert {"LG1", "LG2", "MICRO"} <= tickers


def test_megacap_with_exactly_min_sample_large_peers_filters(db):
    target = _peer(db, "MEGA", MEGACAP_THRESHOLD_USD * Decimal("10"))
    _peer(db, "LG1", Decimal("150000000000"))
    _peer(db, "LG2", Decimal("80000000000"))
    _peer(db, "LG3", Decimal("10000000000"))  # justo en el corte (cap >= cutoff)
    _peer(db, "MICRO", Decimal("500000000"))
    db.commit()
    tickers = [p.ticker for p in PeerComparisonService()._find_peers(db, target, limit=8)[0]]
    assert sorted(tickers) == ["LG1", "LG2", "LG3"]
