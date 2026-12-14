"""Briefings de sesión: calendario con festivos, opt-in, flag y lectura acotada."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.models import (
    Company,
    MarketPrice,
    NewsEvent,
    Position,
    ResearchAlert,
    SessionBriefingPreference,
    Tenant,
    ThesisChange,
    ThesisVersion,
    ThesisWatchEvent,
    ThesisWatchItem,
    WatchItem,
)
from app.models.entities import Base
from app.services.market_calendar import session_bounds
from app.services.outbound_alerts import event_type
from app.services.quiet_hours import defer_seconds
from app.services.session_briefings import (
    due_slots,
    emit_session_briefings,
    preference_state,
    reading_allowed,
    set_preference,
)

NY = ZoneInfo("America/New_York")


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("SESSION_BRIEFINGS_ENABLED", "true")
    get_settings.cache_clear()
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Tenant(id=1, external_id="t-brief", name="t"))
        session.commit()
        session.info.update(tenant_id=1, user_id="u-1")
        yield session
    get_settings.cache_clear()


def _opt_in(db):
    db.add(SessionBriefingPreference(tenant_id=1, user_id="u-1", enabled=True))
    db.commit()


def _company(db, ticker, *, held=False, watched=False):
    company = Company(
        ticker=ticker, name=f"{ticker} SA", exchange="NYSE", currency="USD",
        company_type="research_candidate", valuation_model="unassigned",
    )
    db.add(company)
    db.flush()
    if held:
        db.add(Position(
            tenant_id=1, company_id=company.id, quantity=1, average_cost=1,
            market_price=1, market_value=1, as_of=date(2026, 11, 1),
        ))
    if watched:
        db.add(WatchItem(tenant_id=1, symbol=ticker, company=ticker))
    db.commit()
    return company


def _prices(db, company_id, pairs):
    for day, close in pairs:
        db.add(MarketPrice(
            company_id=company_id, date=day, close=close, source="yfinance",
        ))
    db.commit()


def _alerts(db):
    return db.scalars(select(ResearchAlert).where(
        ResearchAlert.alert_type == "session_briefing",
    )).all()


def test_flag_defaults_off(monkeypatch):
    monkeypatch.delenv("SESSION_BRIEFINGS_ENABLED", raising=False)
    get_settings.cache_clear()
    assert Settings(_env_file=None).session_briefings_enabled is False


def test_holiday_has_no_session_slot_and_monday_holiday_keeps_the_weekly():
    # Viernes 4 de julio de 2025, en la ventana en la que un viernes normal
    # estaría en preapertura: la NYSE no abre.
    july4 = datetime(2025, 7, 4, 9, 0, tzinfo=NY)
    assert session_bounds("XNYS", july4.date()) is None
    assert due_slots("XNYS", july4) == []
    # Lunes de Martin Luther King 2026: sin sesión, pero el resumen semanal sí.
    mlk = datetime(2026, 1, 19, 8, 0, tzinfo=NY)
    assert session_bounds("XNYS", mlk.date()) is None
    assert due_slots("XNYS", mlk) == ["weekly"]
    # Medio día: el cierre es a las 13:00, no a las 16:00.
    _, early = session_bounds("XNYS", date(2025, 11, 28))
    assert "close" in due_slots("XNYS", early + timedelta(minutes=10))
    assert due_slots("XNYS", datetime(2025, 11, 28, 16, 30, tzinfo=NY)) == []


def test_slots_follow_the_real_open_and_a_normal_monday_is_weekly_only():
    opened, _closed = session_bounds("XNYS", date(2026, 11, 3))
    assert due_slots("XNYS", opened - timedelta(minutes=30)) == ["pre_open"]
    monday = datetime(2026, 11, 2, 8, 0, tzinfo=NY)
    assert due_slots("XNYS", monday) == ["weekly"]
    # Madrid abre el 4 de julio; un usuario de esa bolsa sí tiene preapertura.
    madrid_open, _ = session_bounds("XMAD", date(2025, 7, 4))
    assert "pre_open" in due_slots("XMAD", madrid_open - timedelta(minutes=20))


def test_disabled_flag_emits_nothing_and_skips_the_model(db):
    monkeypatch_off = pytest.MonkeyPatch()
    monkeypatch_off.setenv("SESSION_BRIEFINGS_ENABLED", "false")
    get_settings.cache_clear()
    _opt_in(db)
    _company(db, "AAPL", held=True)
    calls = []
    now = datetime(2026, 11, 2, 8, 0, tzinfo=NY)
    stats = emit_session_briefings(db, now=now, completer=lambda prompt, tenant: calls.append(prompt))
    assert stats["enabled"] is False and stats["created"] == 0 and calls == []
    assert _alerts(db) == []
    monkeypatch_off.undo()
    get_settings.cache_clear()


def test_opt_in_required(db):
    _company(db, "AAPL", held=True)
    now = datetime(2026, 11, 2, 8, 0, tzinfo=NY)
    stats = emit_session_briefings(db, now=now, completer=lambda *_: "no")
    assert stats["opted_in"] is False and stats["created"] == 0 and stats["llm_calls"] == 0
    assert preference_state(db) == {"available": True, "enabled": False}


def test_pre_open_uses_dated_sources_and_does_not_invent_a_zero(db):
    _opt_in(db)
    aapl = _company(db, "AAPL", held=True)
    msft = _company(db, "MSFT", watched=True)
    _prices(db, aapl.id, [(date(2026, 10, 30), 100), (date(2026, 11, 2), 110)])
    db.add(NewsEvent(
        tenant_id=1, company_id=aapl.id, title="AAPL encarga más obleas",
        source="Reuters", url="https://example.com/aapl",
        date=datetime(2026, 11, 2, 15, tzinfo=UTC),
    ))
    db.add(ThesisChange(
        tenant_id=1, company_id=aapl.id, summary="El margen se estrecha",
        change_type="update", created_at=datetime(2026, 11, 2, 12, tzinfo=UTC),
    ))
    version = ThesisVersion(
        tenant_id=1, company_id=aapl.id, thesis_markdown="m", executive_summary="e",
    )
    db.add(version)
    db.flush()
    item = ThesisWatchItem(
        tenant_id=1, company_id=aapl.id, thesis_version_id=version.id,
        watch_key="prod", label="Producción", source_quote="cita",
    )
    db.add(item)
    db.flush()
    db.add(ThesisWatchEvent(
        tenant_id=1, company_id=aapl.id, watch_item_id=item.id,
        evidence_identity="e1", quote="La producción superó el plan",
        source_url="https://example.com/hito",
        created_at=datetime(2026, 11, 2, 18, tzinfo=UTC),
    ))
    db.commit()
    opened, _closed = session_bounds("XNYS", date(2026, 11, 3))
    calls = []
    stats = emit_session_briefings(
        db, now=opened - timedelta(minutes=20),
        completer=lambda prompt, tenant: calls.append((prompt, tenant)) or "no debería llamarse",
    )
    assert stats["created"] == 1 and stats["llm_calls"] == 0 and stats["errors"] == [] and calls == []
    alert = _alerts(db)[0]
    assert alert.severity == "low"
    assert alert.channels == ["in_app"]
    assert "AAPL +10,00 %" in alert.message
    assert "2 nov 2026" in alert.message
    assert "yfinance" in alert.message
    assert "OFICIAL" in alert.message
    assert "Reuters" in alert.message
    assert "https://example.com/aapl" in alert.message
    assert "El margen se estrecha" in alert.message
    assert "La producción superó el plan" in alert.message
    assert "https://example.com/hito" in alert.message
    assert f"{msft.ticker}: SIN_DATOS" in alert.message
    assert "no 0" in alert.message
    assert "+0,00 %" not in alert.message
    assert event_type(db, alert) == "daily_digest"
    quiet = SimpleNamespace(
        alert_quiet_hours_start="23:00", alert_quiet_hours_end="08:00",
        alert_quiet_hours_timezone="Europe/Madrid",
    )
    night = datetime(2026, 11, 2, 22, 30, tzinfo=UTC)
    assert defer_seconds(quiet, "telegram", alert.severity, now=night)
    assert defer_seconds(quiet, "push", alert.severity, now=night)
    assert defer_seconds(quiet, "in_app", alert.severity, now=night) is None
    again = emit_session_briefings(db, now=opened - timedelta(minutes=10), completer=lambda *_: "x")
    assert again["created"] == 0 and again["existing"] == 1
    assert len(_alerts(db)) == 1


def test_other_exchange_holiday_is_not_a_move(db):
    """El 26 de diciembre Nueva York abre y Madrid no. El valor de Madrid no lleva un %."""
    _opt_in(db)
    aapl = _company(db, "AAPL", held=True)
    san = _company(db, "SAN.MC", held=True)
    _prices(db, aapl.id, [(date(2025, 12, 23), 100), (date(2025, 12, 24), 101)])
    _prices(db, san.id, [(date(2025, 12, 23), 4), (date(2025, 12, 24), 5)])
    opened, _closed = session_bounds("XNYS", date(2025, 12, 26))
    emit_session_briefings(db, now=opened - timedelta(minutes=20), completer=lambda *_: None)
    message = _alerts(db)[0].message
    assert "AAPL +1,00 %" in message
    assert "SAN.MC: SIN_DATOS" in message
    assert "XMAD no tiene sesión" in message
    assert "SAN.MC +25" not in message


def test_weekly_reading_is_cached_by_not_calling_twice_and_rejects_new_numbers(db):
    _opt_in(db)
    aapl = _company(db, "AAPL", held=True)
    _prices(db, aapl.id, [(date(2026, 10, 30), 100), (date(2026, 11, 2), 110)])
    calls = []

    def completer(prompt, tenant):
        calls.append(prompt)
        if len(calls) == 1:
            return "AAPL se fue a un +99,00 % que nadie publicó."
        return "no"

    now = datetime(2026, 11, 2, 8, 0, tzinfo=NY)
    first = emit_session_briefings(db, now=now, completer=completer)
    assert first["created"] == 1 and first["llm_calls"] == 1 and len(calls) == 1
    alert = _alerts(db)[0]
    assert "99" not in alert.message
    assert "INFERIDO" not in alert.message
    assert alert.metadata_["generation"] == "plantilla"
    assert "+10,00 %" in alert.message

    def accepted(prompt, tenant):
        calls.append(prompt)
        return "La variación citada ya está en el cierre, sin cifras nuevas."

    # Otra semana no: el mismo lunes no vuelve a llamar.
    # 8:10 sigue antes de la preapertura (8:15): no abre otra ranura.
    second = emit_session_briefings(db, now=now + timedelta(minutes=10), completer=accepted)
    assert second["created"] == 0 and second["llm_calls"] == 0 and len(calls) == 1

    # Semana siguiente, con un cierre reciente: la lectura que no inventa cifras sí se añade.
    _prices(db, aapl.id, [(date(2026, 11, 5), 110), (date(2026, 11, 6), 112)])
    later = datetime(2026, 11, 9, 8, 0, tzinfo=NY)
    third = emit_session_briefings(db, now=later, completer=accepted)
    assert third["created"] == 1 and third["llm_calls"] == 1
    written = [row for row in _alerts(db) if "9 nov 2026" in row.title][0]
    assert "INFERIDO" in written.message
    assert written.metadata_["generation"] == "inferido"
    assert "99" not in written.message


def test_reading_rejects_unknown_percent_and_url():
    packet = "AAPL +10,00 % fuente https://example.com/aapl"
    assert reading_allowed("Sin cifras nuevas.", packet)
    assert not reading_allowed("Subió un +99,00 %.", packet)
    assert not reading_allowed("Ver https://example.com/otro", packet)
    assert not reading_allowed("", packet)


def test_preference_is_ignored_while_the_flag_is_off(db, monkeypatch):
    assert set_preference(db, True) == {"available": True, "enabled": True}
    monkeypatch.setenv("SESSION_BRIEFINGS_ENABLED", "false")
    get_settings.cache_clear()
    assert set_preference(db, False) == {"available": False, "enabled": False}
    monkeypatch.setenv("SESSION_BRIEFINGS_ENABLED", "true")
    get_settings.cache_clear()
    # El apagado del flag no borró el opt-in.
    assert preference_state(db) == {"available": True, "enabled": True}


def test_scheduler_registers_the_job_only_when_the_flag_is_on(monkeypatch):
    from app.workers import scheduler as sched

    seen: list[str] = []
    monkeypatch.setattr(sched, "_register", lambda *args, **kwargs: seen.append(kwargs["job_id"]))
    monkeypatch.setenv("SESSION_BRIEFINGS_ENABLED", "false")
    get_settings.cache_clear()
    sched.build_scheduler(background=True)
    assert "session_briefings" not in seen
    seen.clear()
    monkeypatch.setenv("SESSION_BRIEFINGS_ENABLED", "true")
    get_settings.cache_clear()
    sched.build_scheduler(background=True)
    assert seen.count("session_briefings") == 1


def test_actor_is_on_the_alert_queue():
    from app.workers import dramatiq_app
    from app.workers.queue_taxonomy import ACTOR_CLASS, MANTENIMIENTO

    actor = dramatiq_app.dispatch_session_briefings
    assert actor.queue_name == dramatiq_app.ALERT_QUEUE_NAME == "alerts"
    assert ACTOR_CLASS["dispatch_session_briefings"] == MANTENIMIENTO
