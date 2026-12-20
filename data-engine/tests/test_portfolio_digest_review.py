"""The authenticated digest projects evidence without creating or delivering alerts."""
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.api.routes.portfolio_moves import moves
from app.models import AlertDelivery, MarketPrice, PortfolioMoveDigest, Position, ResearchAlert, Tenant
from app.services.daily_digest_alerts import last_session_date
from app.services.filing_intelligence import analyze_document
from app.services.portfolio_moves_service import build_digest
from tests.test_filing_intelligence_thesis import db, document, fact, thesis  # noqa: F401

END = datetime(2026, 10, 2, 5, 15, tzinfo=UTC)
START = END - timedelta(days=7)
RULE = [{"metric": "metrica:roic", "operator": "<", "threshold": 0.08}]


@pytest.fixture(autouse=True)
def freeze_review_clock(monkeypatch):
    from app.services import portfolio_digest_review

    monkeypatch.setattr(portfolio_digest_review, "_review_now", lambda: END)


def _digest(db, tenant, company):
    row = PortfolioMoveDigest(
        tenant_id=tenant, digest_date=date(2026, 10, 1), version="synthetic",
        input_hash="test-only", generated_at=END, coverage="parcial",
        items=[{"company_id": company, "ticker": "THFI", "price_source": "yfinance",
                "status": "sin datos", "date": "2026-10-01"}],
    )
    db.add(row)
    db.flush()
    return row


def _crossed(db):
    thesis(db, RULE)
    db.add(Position(tenant_id=db.info["tenant_id"], company_id=db.info["company_id"], quantity=1))
    source = document(db, number=45)
    reported = fact(db, "roic", 0.06, year=2026, doc_id=source.id)
    analyze_document(db, source)
    alert = db.scalar(select(ResearchAlert))
    alert.last_triggered_at = END - timedelta(hours=2)
    db.commit()
    return source, reported, alert


def test_real_crossing_is_a_read_only_digest_with_source_and_separate_dates(db):
    tenant = db.info["tenant_id"]
    source, _, alert = _crossed(db)
    digest = _digest(db, tenant, db.info["company_id"])
    db.commit()
    result = moves(db)
    assert result["items"] == digest.items
    assert result["coverage"] == "parcial"
    assert result["thesis_review"] == {
        "window_start": START.isoformat(), "window_end": END.isoformat(), "window_days": 7,
        "has_more": False, "scan_limited": False,
        "items": [{
            "alert_id": alert.id, "ticker": "THFI", "triggered_at": "2026-10-02T03:15:00+00:00",
            "reason": "official_filing_threshold_crossed", "metric": "roic",
            "observed": 0.06, "operator": "<", "threshold": 0.08, "unit": "ratio", "period": "FY2026",
            "source": {"url": source.source_url, "type": "SEC", "published_at": "2026-10-01T00:00:00+00:00"},
        }],
    }
    assert moves(db)["thesis_review"] == result["thesis_review"]
    assert len(db.scalars(select(ResearchAlert)).all()) == 1
    assert [row.channel for row in db.scalars(select(AlertDelivery))] == ["in_app"]


@pytest.mark.parametrize("case", ["old", "future", "acked", "snoozed", "query", "foreign_url", "tombstone", "no_holding"])
def test_prototype_omits_ineligible_or_unverifiable_alerts(db, case):
    source, _, alert = _crossed(db)
    _digest(db, db.info["tenant_id"], db.info["company_id"])
    if case == "old":
        alert.last_triggered_at = START
    elif case == "future":
        alert.last_triggered_at = END + timedelta(seconds=1)
    elif case == "acked":
        alert.status = "acknowledged"
    elif case == "snoozed":
        alert.snoozed_until = END + timedelta(hours=1)
    elif case == "query":
        source.source_url += "?token=synthetic-secret"
        alert.metadata_ = {**alert.metadata_, "source_url": source.source_url}
    elif case == "foreign_url":
        alert.metadata_ = {**alert.metadata_, "source_url": "https://example.test/different-document"}
    elif case == "tombstone":
        source.retention_tombstoned_at = END
    else:
        db.scalar(select(Position)).quantity = 0
    db.commit()
    assert moves(db)["thesis_review"]["items"] == []


def test_same_symbol_in_two_tenants_cannot_reuse_another_accounts_alert_or_fact(db):
    _, _, alert = _crossed(db)
    first = db.info.pop("tenant_id")
    company = db.info["company_id"]
    second = Tenant(external_id="other-digest-owner", name="Other")
    db.add(second)
    db.flush()
    _digest(db, first, company)
    _digest(db, second.id, company)
    db.add(Position(tenant_id=second.id, company_id=company, quantity=1))
    # Even an alert scoped to the current account cannot select another account's evidence.
    db.add(ResearchAlert(tenant_id=second.id, company_id=company, title="Synthetic", message="Synthetic",
                        fingerprint="foreign-evidence", severity="high", status="open",
                        alert_type="thesis_invalidation_filing", last_triggered_at=alert.last_triggered_at,
                        metadata_=alert.metadata_))
    db.commit()
    db.info["tenant_id"] = second.id
    assert moves(db)["thesis_review"]["items"] == []
    db.info["tenant_id"] = first
    assert [r["alert_id"] for r in moves(db)["thesis_review"]["items"]] == [alert.id]


def test_more_than_three_alerts_yields_the_most_recent_first(db):
    _, _, alert = _crossed(db)
    _digest(db, db.info["tenant_id"], db.info["company_id"])
    for idx in range(4):
        db.add(ResearchAlert(tenant_id=alert.tenant_id, company_id=alert.company_id, title="Synthetic",
                            message="Synthetic", fingerprint=f"additional-{idx}", severity="high", status="open",
                            alert_type=alert.alert_type, last_triggered_at=END - timedelta(minutes=idx),
                            metadata_=alert.metadata_))
    db.commit()
    review = moves(db)["thesis_review"]
    assert review["has_more"] is True and review["scan_limited"] is False
    assert [row["triggered_at"] for row in review["items"]] == [
        (END - timedelta(minutes=idx)).isoformat() for idx in range(3)
    ]


def test_actual_asgi_requires_identity_and_projects_only_the_signed_tenant(monkeypatch):
    from uuid import uuid4

    from fastapi.testclient import TestClient

    import main
    from app.core import auth as auth_module
    from app.core.database import SessionLocal, init_db
    from app.models import Company
    from tests.auth_helpers import auth_settings, signed_request

    secret = "portfolio-digest-test-only-key"
    monkeypatch.setattr(auth_module, "get_settings", lambda: auth_settings(strict=True, secret=secret))
    init_db()
    key = uuid4().hex[:8]
    with SessionLocal() as session:
        own = Tenant(external_id=f"first-{key}", name="Own")
        other = Tenant(external_id=f"second-{key}", name="Other")
        company = Company(ticker="THFI", name="Test", exchange="NASDAQ", currency="USD",
                          company_type="holding", valuation_model="unassigned")
        session.add_all([own, other, company])
        session.flush()
        own_id, other_id, company_id = own.id, other.id, company.id
        own_ext, other_ext = own.external_id, other.external_id
        _digest(session, own_id, company_id)
        _digest(session, other_id, company_id)
        session.add(Position(tenant_id=other_id, company_id=company_id, quantity=1))
        session.commit()
        session.info.update(tenant_id=own_id, company_id=company_id)
        source, _, alert = _crossed(session)
        expected_alert, expected_source = alert.id, source.source_url

    client = TestClient(main.app)
    route = "/api/portfolio/moves"
    assert client.get(route).status_code == 401
    own_response = signed_request(client, secret, own_ext, "fixture-owner", "GET", route)
    other_response = signed_request(client, secret, other_ext, "fixture-other", "GET", route)
    assert own_response.status_code == other_response.status_code == 200
    items = own_response.json()["thesis_review"]["items"]
    assert [(item["alert_id"], item["source"]["url"]) for item in items] == [(expected_alert, expected_source)]
    assert other_response.json()["thesis_review"]["items"] == []


@pytest.mark.parametrize("missed_weekday_refresh", [False, True])
def test_pending_filing_survives_weekend_and_a_missed_refresh(db, monkeypatch, missed_weekday_refresh):
    from app.services import portfolio_digest_review

    _, _, alert = _crossed(db)
    company = db.info["company_id"]
    db.add_all([
        MarketPrice(company_id=company, date=date(2026, 10, 1), close=10, adj_close=10, source="yfinance"),
        MarketPrice(company_id=company, date=date(2026, 10, 2), close=11, adj_close=11, source="yfinance"),
    ])
    alert.last_triggered_at = datetime(2026, 10, 4, 12, tzinfo=UTC)
    db.commit()
    saturday = datetime(2026, 10, 3, 5, 15, tzinfo=UTC)
    monday = datetime(2026, 10, 5, 5, 15, tzinfo=UTC)
    digest = build_digest(db, last_session_date(saturday.date()), saturday)
    if not missed_weekday_refresh:
        for refresh in (saturday + timedelta(days=1), monday):
            assert build_digest(db, last_session_date(refresh.date()), refresh).id == digest.id
        now = monday
    else:
        # No fresh snapshot after Saturday, including a missed Monday. The
        # item is older than 24h but still lies in the explicit review window.
        now = monday + timedelta(days=1)
        assert alert.last_triggered_at <= now - timedelta(days=1)
    monkeypatch.setattr(portfolio_digest_review, "_review_now", lambda: now)
    result = moves(db)
    assert result["date"] == "2026-10-02"
    assert result["thesis_review"]["window_end"] == now.isoformat()
    assert [item["alert_id"] for item in result["thesis_review"]["items"]] == [alert.id]
    assert not (saturday - timedelta(days=1) < alert.last_triggered_at <= saturday)
    db.delete(digest)
    db.commit()
    without_close = moves(db)
    assert without_close["status"] == "sin datos" and "date" not in without_close
    assert [item["alert_id"] for item in without_close["thesis_review"]["items"]] == [alert.id]
