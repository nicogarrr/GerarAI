"""#6297 (solo tests): tesis compartida en reglas de tesis y canales/usuario del despacho por email."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import AlertDelivery, EmailPreference, ResearchAlert
from app.models.entities import Base, Company, MarketPrice, Tenant, ThesisVersion
from app.services import email_alerts, notification_service
from app.services.outbound_alerts import dispatch_pending
from app.services.thesis_invalidation_rules import (
    CHANGE_SINCE_THESIS_PCT,
    MARGIN_OF_SAFETY_PCT,
    observe,
)

# --- reglas de tesis: lectura por thesis_version_id entre tenants ---------------------------------


@pytest.fixture()
def world():
    engine = create_engine(
        "sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        s.add_all([Tenant(external_id="donor", name="D"), Tenant(external_id="reader", name="R")])
        s.add(Company(
            ticker="SHR", name="Shr", exchange="NASDAQ", currency="USD", sector="T", industry="T",
            company_type="holding", valuation_model="dcf", special_sources=[], special_risks=[],
            factor_tags=[],
        ))
        s.commit()
        ids = {t.external_id: t.id for t in s.scalars(select(Tenant))}
        cid = s.scalar(select(Company.id))
        px = Decimal("80")
        s.add(MarketPrice(company_id=cid, date=date.today(), open=px, high=px, low=px, close=px,
                          adj_close=px, quote_currency="USD", source="test"))
        s.commit()
    yield engine, ids["donor"], ids["reader"], cid
    engine.dispose()


def _donor_thesis(engine, donor, cid, status, version=1) -> int:
    with Session(engine) as s:
        s.info["tenant_id"] = donor
        t = ThesisVersion(
            company_id=cid, version=version, status=status, thesis_markdown="# t",
            executive_summary="s", rating="buy", current_price=Decimal("100"),
            expected_value=Decimal("200"),
        )
        s.add(t)
        s.commit()
        return t.id


def _rule(cid, thesis_id, metric):
    from app.models.entities import AlertRule

    return AlertRule(
        company_id=cid, name="r", rule_type="thesis_invalidation",
        target={"kind": "thesis_metric", "metric": metric, "thesis_version_id": thesis_id},
    )


def _observe_as(engine, tenant, rule):
    with Session(engine) as s:
        s.info["tenant_id"] = tenant
        return observe(s, rule)


@pytest.mark.parametrize("metric", [MARGIN_OF_SAFETY_PCT, CHANGE_SINCE_THESIS_PCT])
def test_other_tenant_published_thesis_is_readable_by_version_id(world, metric):
    engine, donor, reader, cid = world
    tid = _donor_thesis(engine, donor, cid, "published")
    value, info = _observe_as(engine, reader, _rule(cid, tid, metric))
    assert value is not None
    assert info.get("status") != "missing"


@pytest.mark.parametrize("status", ["draft", "final", "archived"])
@pytest.mark.parametrize("metric", [MARGIN_OF_SAFETY_PCT, CHANGE_SINCE_THESIS_PCT])
def test_other_tenant_non_published_thesis_is_never_read(world, status, metric):
    engine, donor, reader, cid = world
    tid = _donor_thesis(engine, donor, cid, status)
    value, info = _observe_as(engine, reader, _rule(cid, tid, metric))
    assert value is None
    assert info["status"] == "missing" and info["missing"] == "tesis"


def test_the_donor_still_reads_its_own_unpublished_thesis(world):
    engine, donor, _reader, cid = world
    tid = _donor_thesis(engine, donor, cid, "draft")
    value, info = _observe_as(engine, donor, _rule(cid, tid, MARGIN_OF_SAFETY_PCT))
    assert value is not None and info.get("status") != "missing"


def test_unknown_thesis_id_is_missing_for_any_session(world):
    engine, donor, reader, cid = world
    for tenant in (reader, None):
        _v, info = _observe_as(engine, tenant, _rule(cid, 99999, MARGIN_OF_SAFETY_PCT))
        assert info["missing"] == "tesis"


def test_session_without_tenant_does_not_take_the_shared_branch(world, monkeypatch):
    """Sin tenant en la sesion no se pide la lectura compartida (include_all_tenants)."""
    engine, donor, _reader, cid = world
    tid = _donor_thesis(engine, donor, cid, "draft")
    seen = []
    with Session(engine) as s:
        orig_get = s.get

        def spy(entity, ident, **kw):
            seen.append(bool(kw.get("execution_options")))
            return orig_get(entity, ident, **kw)

        monkeypatch.setattr(s, "get", spy)
        value, _info = observe(s, _rule(cid, 99999, MARGIN_OF_SAFETY_PCT))
    assert value is None
    assert seen == [False]
    del tid


# --- despacho por email: usuario de sesion y etiqueta de canal ------------------------------------


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        s.add(Tenant(id=1, external_id="owner"))
        s.commit()
        s.info.update(tenant_id=1, user_id="owner")
        yield s
    engine.dispose()


def _alert(db, kind="daily_digest", created=None):
    row = ResearchAlert(
        tenant_id=1, alert_type=kind, title="T", message="M", fingerprint=f"{kind}-{created}",
        channels=["in_app"], created_at=created or datetime.now(UTC),
    )
    db.add(row)
    db.commit()
    return row


def _smtp(monkeypatch, sent):
    monkeypatch.setattr(
        notification_service, "get_settings",
        lambda: SimpleNamespace(
            smtp_host="smtp.example.com", smtp_port=587, smtp_from="a@gerarai.app", smtp_timeout_seconds=10,
            smtp_ssl=False, smtp_starttls=True, smtp_username="u", smtp_password="p", alert_email_to="",
            telegram_enabled=True, telegram_bot_token="tok", telegram_chat_id="1",
        ),
    )
    monkeypatch.setattr(
        notification_service, "send_email",
        lambda settings, content, *, to=None, **kw: sent.append(to) or {"status": "delivered", "error": None},
    )
    monkeypatch.setattr(
        notification_service.NotificationService, "_dispatch_telegram",
        lambda self, settings, payload: self._result("delivered"),
    )
    email_alerts.clear_binding_cache()


def _email_pref(db, user, kind="daily_digest", at=None):
    db.add(EmailPreference(tenant_id=1, user_id=user, event_type=kind, enabled=True,
                           enabled_at=at or datetime.now(UTC) - timedelta(minutes=5)))
    db.commit()


def test_email_preference_of_another_user_of_the_same_tenant_does_not_count(db, monkeypatch):
    sent: list = []
    _smtp(monkeypatch, sent)
    email_alerts.sync_binding(db, 1, "other-user", "other@example.com")
    _email_pref(db, "other-user")
    row = _alert(db)
    stats = dispatch_pending(db)
    assert stats == {"candidates": 0, "redispatched": 0, "errors": []}
    assert sent == []
    db.refresh(row)
    assert row.channels == ["in_app"]


def test_own_email_preference_is_not_hidden_by_another_users(db, monkeypatch):
    sent: list = []
    _smtp(monkeypatch, sent)
    email_alerts.sync_binding(db, 1, "other-user", "other@example.com")
    email_alerts.sync_binding(db, 1, "owner", "owner@example.com")
    _email_pref(db, "other-user", "earnings")
    _email_pref(db, "owner", "daily_digest")
    _alert(db, "daily_digest")
    stats = dispatch_pending(db)
    assert stats == {"candidates": 1, "redispatched": 1, "errors": []}
    assert sent == [["owner@example.com"]]


def test_matched_channels_email_label_is_recorded_exactly_once_and_in_order(db, monkeypatch):
    sent: list = []
    _smtp(monkeypatch, sent)
    email_alerts.sync_binding(db, 1, "owner", "owner@example.com")
    _email_pref(db, "owner", "daily_digest")
    row = _alert(db)
    row.channels = ["in_app", "email"]  # ya marcado: no se duplica
    db.commit()
    assert dispatch_pending(db)["redispatched"] == 1
    db.refresh(row)
    assert row.channels == ["in_app", "email"]
    assert db.scalar(select(AlertDelivery).where(
        AlertDelivery.alert_id == row.id, AlertDelivery.channel == "email")) is not None


def test_email_only_user_gets_the_email_label_and_no_other_channel(db, monkeypatch):
    sent: list = []
    _smtp(monkeypatch, sent)
    email_alerts.sync_binding(db, 1, "owner", "owner@example.com")
    _email_pref(db, "owner", "daily_digest")
    row = _alert(db)
    assert dispatch_pending(db)["redispatched"] == 1
    db.refresh(row)
    assert row.channels == ["in_app", "email"]


def test_user_with_telegram_and_email_records_both_labels(db, monkeypatch):
    from app.api.routes.alerts import TelegramSubscriptionIn, set_telegram_subscription
    from app.models.entities import TelegramChatBinding

    sent: list = []
    _smtp(monkeypatch, sent)
    email_alerts.sync_binding(db, 1, "owner", "owner@example.com")
    db.add(TelegramChatBinding(user_id="owner", chat_id="12345"))
    db.commit()
    set_telegram_subscription("daily_digest", TelegramSubscriptionIn(enabled=True, chat_id="12345"), db)
    _email_pref(db, "owner", "daily_digest")
    row = _alert(db)
    assert dispatch_pending(db)["redispatched"] == 1
    db.refresh(row)
    assert row.channels == ["in_app", "telegram", "email"]


# --- _resolve_thesis_for_rules: solo publicadas ajenas -------------------------------------------


def _donor_thesis_rules(engine, donor, cid, status, version, threshold):
    with Session(engine) as s:
        s.info["tenant_id"] = donor
        t = ThesisVersion(
            company_id=cid, version=version, status=status, thesis_markdown="# t",
            executive_summary="s", rating="buy", current_price=Decimal("100"),
            expected_value=Decimal("200"),
            invalidation_rules=[{"metric": "precio", "operator": "<", "threshold": threshold,
                                 "description": f"r{threshold}"}],
        )
        s.add(t)
        s.commit()
        return t.id


def _resolve_as(engine, tenant, cid):
    from app.services.thesis_invalidation_rules import _resolve_thesis_for_rules

    with Session(engine) as s:
        s.info["tenant_id"] = tenant
        t = _resolve_thesis_for_rules(s, cid)
        return None if t is None else (t.id, t.status)


@pytest.mark.parametrize("status", ["draft", "final", "archived"])
def test_reader_never_resolves_a_non_published_thesis_of_another_tenant(world, status):
    engine, donor, reader, cid = world
    _donor_thesis_rules(engine, donor, cid, status, 1, 50)
    assert _resolve_as(engine, reader, cid) is None


def test_reader_resolves_the_published_one_even_when_a_newer_draft_exists(world):
    engine, donor, reader, cid = world
    pub = _donor_thesis_rules(engine, donor, cid, "published", 1, 50)
    _donor_thesis_rules(engine, donor, cid, "draft", 2, 10)
    assert _resolve_as(engine, reader, cid) == (pub, "published")


def test_sync_for_the_reader_creates_rules_only_from_the_published_thesis(world):
    from app.models.entities import AlertRule
    from app.services.thesis_invalidation_rules import sync_thesis_rules

    engine, donor, reader, cid = world
    _donor_thesis_rules(engine, donor, cid, "published", 1, 50)
    _donor_thesis_rules(engine, donor, cid, "draft", 2, 10)
    with Session(engine) as s:
        s.info["tenant_id"] = reader
        company = s.get(Company, cid)
        sync_thesis_rules(s, company)
        s.commit()
        rules = s.scalars(select(AlertRule)).all()
        assert [r.condition["value"] for r in rules] == [50]
        assert all(r.tenant_id == reader for r in rules)


def test_reader_gets_no_rules_from_a_foreign_draft_only(world):
    from app.models.entities import AlertRule
    from app.services.thesis_invalidation_rules import sync_thesis_rules

    engine, donor, reader, cid = world
    _donor_thesis_rules(engine, donor, cid, "draft", 1, 10)
    with Session(engine) as s:
        s.info["tenant_id"] = reader
        sync_thesis_rules(s, s.get(Company, cid))
        s.commit()
        assert s.scalars(select(AlertRule)).all() == []


def test_dispatch_pending_marks_channels_before_handing_off_to_the_dispatcher(db, monkeypatch):
    """El despacho (NotificationService) ya añade etiquetas por su cuenta: la marca previa de
    dispatch_pending debe existir por si el despacho falla antes de añadirlas."""
    seen: list[list[str]] = []
    monkeypatch.setattr(
        notification_service.NotificationService, "dispatch",
        lambda self, db_, alert: seen.append(list(alert.channels)),
    )
    email_alerts.clear_binding_cache()
    email_alerts.sync_binding(db, 1, "owner", "owner@example.com")
    _email_pref(db, "owner", "daily_digest")
    _alert(db)
    assert dispatch_pending(db)["redispatched"] == 1
    assert seen == [["in_app", "email"]]
