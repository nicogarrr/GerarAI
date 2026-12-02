"""Solo tests: el fallback compartido de insider_signal solo lee Form 4/5 P/S no derivados; y la etiqueta push."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.core.database  # noqa: F401 - registra los listeners de tenant
from app.models import PushPreference, ResearchAlert
from app.models.entities import Base, InsiderFiling, InsiderTransaction, Tenant
from app.services import notification_service
from app.services.outbound_alerts import dispatch_pending
from app.services.ticker_ownership_signals import insider_signal

DONOR, READER = 1, 2
AS_OF = date(2026, 10, 1)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as s:
        s.add_all([Tenant(id=DONOR, external_id="donor"), Tenant(id=READER, external_id="reader")])
        s.commit()
        yield s
    engine.dispose()


def _tx(db, *, name, code="S", form="4", derivative=False, shares=100.0):
    db.info["tenant_id"] = DONOR
    filing = InsiderFiling(
        accession_number=f"acc-{name}", form=form, issuer_cik="0000000001", issuer_ticker="UBER",
        filing_date="2026-09-01", parser_version="test",
    )
    db.add(filing)
    db.flush()
    db.add(InsiderTransaction(
        fingerprint=f"fp-{name}", filing_id=filing.id, accession_number=filing.accession_number,
        form=form, issuer_ticker="UBER", insider=name, role="Director", code=code, shares=shares,
        price=10.0, value=shares * 10.0, tx_date="2026-09-01", is_derivative=derivative,
        rule_10b5_1=False,
    ))
    db.commit()


def _as_reader(db):
    db.info["tenant_id"] = READER
    return insider_signal(db, "UBER", as_of=AS_OF)


def test_fallback_shares_open_market_buys_and_sells_of_another_tenant(db):
    _tx(db, name="BUYER", code="P", shares=10)
    _tx(db, name="SELLER", code="S", shares=20)
    signal = _as_reader(db)
    assert (signal["buys"]["trades"], signal["sells"]["trades"]) == (1, 1)


@pytest.mark.parametrize("code", ["A", "G", "M", "F"])
def test_fallback_ignores_non_open_market_codes_of_another_tenant(db, code):
    _tx(db, name="AWARD", code=code)
    assert _as_reader(db)["status"] == "sin_datos"


def test_fallback_ignores_form_3_of_another_tenant(db):
    _tx(db, name="INITIAL", code="P", form="3")
    assert _as_reader(db)["status"] == "sin_datos"


@pytest.mark.parametrize("form", ["4", "4/A", "5", "5/A"])
def test_fallback_accepts_form_4_and_5_variants(db, form):
    _tx(db, name=f"F{form.replace('/', '')}", code="P", form=form)
    assert _as_reader(db)["buys"]["trades"] == 1


def test_fallback_ignores_derivative_transactions_of_another_tenant(db):
    _tx(db, name="OPTION", code="S", derivative=True)
    assert _as_reader(db)["status"] == "sin_datos"


def test_fallback_counts_only_valid_rows_next_to_invalid_ones(db):
    _tx(db, name="OKBUY", code="P", shares=10)
    _tx(db, name="AWARD", code="A", shares=999)
    _tx(db, name="GIFT", code="G", shares=999)
    _tx(db, name="INITIAL", code="S", form="3", shares=999)
    signal = _as_reader(db)
    assert (signal["buys"]["trades"], signal["sells"]["trades"]) == (1, 0)
    assert signal["buys"]["shares"] == 10.0


# --- etiqueta push --------------------------------------------------------------------------------


def test_dispatch_pending_marks_push_in_channels_before_dispatch(db, monkeypatch):
    db.info.update(tenant_id=DONOR, user_id="owner")
    seen: list[list[str]] = []
    monkeypatch.setattr(
        notification_service.NotificationService, "dispatch",
        lambda self, db_, alert: seen.append(list(alert.channels)),
    )
    monkeypatch.setattr(notification_service, "get_settings", lambda: SimpleNamespace())
    db.add(PushPreference(tenant_id=DONOR, user_id="owner", event_type="daily_digest", enabled=True,
                          enabled_at=datetime.now(UTC) - timedelta(minutes=5)))
    db.add(ResearchAlert(tenant_id=DONOR, alert_type="daily_digest", title="T", message="M",
                         fingerprint="d1", channels=["in_app"], created_at=datetime.now(UTC)))
    db.commit()
    assert dispatch_pending(db)["redispatched"] == 1
    assert seen == [["in_app", "push"]]
