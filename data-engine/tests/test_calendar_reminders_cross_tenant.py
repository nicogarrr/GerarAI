"""Recordatorios de calendario (resultados y macro) entre tenants.

Los tests de cada servicio son de un solo tenant: aqui dos tenants siguen el
mismo ticker / reciben el mismo evento macro y la emision de uno nunca
suprime ni contamina la del otro (alertas, entregas e idioma guardado).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.models import AlertDelivery, Company, EarningsDate, ResearchAlert, Tenant, WatchItem
from app.models.entities import Base
from app.services import earnings_reminders as er
from app.services import macro_reminders as mr

NOW = datetime(2026, 11, 2, 7, 0, tzinfo=UTC)  # lunes
TODAY = NOW.date()

CPI = {
    "kind": "cpi",
    "date": "2026-11-10",
    "start_date": "2026-11-10",
    "time_et": "08:30",
    "title": "IPC de EE. UU. (inflación)",
    "detail": None,
    "source": "BLS",
    "source_url": "https://www.bls.gov/schedule/news_release/",
    "label": "OFICIAL",
}
CPI_NOW = datetime(2026, 11, 9, 14, 0, tzinfo=UTC)  # dentro de la ventana 24h


@pytest.fixture
def engine(monkeypatch):
    monkeypatch.setenv("EARNINGS_ALERTS_ENABLED", "true")
    monkeypatch.setenv("EARNINGS_ALERT_CHANNELS", "in_app,email")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("SMTP_FROM", "alertas@example.test")
    monkeypatch.setenv("ALERT_EMAIL_TO", "ops@example.test")
    get_settings.cache_clear()
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    with Session(eng) as session:
        session.add_all(
            [
                Tenant(id=1, external_id="cal-a", name="a"),
                Tenant(id=2, external_id="cal-b", name="b"),
            ]
        )
        session.commit()
    yield eng
    eng.dispose()
    get_settings.cache_clear()


def _tenant_session(engine, tenant_id: int) -> Session:
    session = Session(engine)
    session.info.update(tenant_id=tenant_id, user_id=f"u-{tenant_id}")
    return session


def _watch_both(engine, ticker: str) -> None:
    """Los dos tenants siguen el MISMO ticker (una Company, dos WatchItems).

    Cada WatchItem se escribe desde la sesion de SU tenant: el guard de
    escritura rechaza (con razon) filas de otro tenant en la sesion.
    """
    with _tenant_session(engine, 1) as s1:
        s1.add(
            Company(
                ticker=ticker,
                name=f"{ticker} Inc",
                exchange="NYSE",
                currency="USD",
                company_type="research_candidate",
                valuation_model="unassigned",
            )
        )
        s1.add(WatchItem(symbol=ticker, company=ticker, tenant_id=1))
        s1.commit()
    with _tenant_session(engine, 2) as s2:
        s2.add(WatchItem(symbol=ticker, company=ticker, tenant_id=2))
        s2.commit()


def _earnings_row(engine, ticker: str, days: int) -> None:
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        session.add(
            EarningsDate(
                ticker=ticker,
                event_date=TODAY + timedelta(days=days),
                session=None,
                confirmed=True,
                source="yahoo",
                source_label="Yahoo Finance (calendarEvents)",
                source_url="https://finance.yahoo.com/quote/X",
                fetched_at=NOW,
            )
        )
        session.commit()


def _global_alerts(session: Session, alert_type: str) -> list[ResearchAlert]:
    """Foto global sin criteria de tenant: lo que hay realmente en la tabla."""
    return list(
        session.scalars(
            select(ResearchAlert)
            .where(ResearchAlert.alert_type == alert_type)
            .execution_options(include_all_tenants=True)
        ).all()
    )


def test_recordatorios_resultados_no_se_suprimen_ni_cruzan_entre_tenants(engine, monkeypatch):
    import app.services.notification_service as ns

    # Sin red: el envio real queda fuera del test.
    monkeypatch.setattr(ns, "send_email", lambda settings, content: {"status": "delivered", "error": None})
    _watch_both(engine, "XCAL")
    _earnings_row(engine, "XCAL", 1)

    with _tenant_session(engine, 1) as s1:
        out1 = er.emit_earnings_reminders(s1, now=NOW)
    assert out1["created"] == 1

    # El tenant 2 emite DESPUES: su aviso no puede quedar suprimido por la
    # huella del tenant 1 (mismo ticker, misma fecha, misma ventana).
    with _tenant_session(engine, 2) as s2:
        out2 = er.emit_earnings_reminders(s2, now=NOW)
    assert out2["created"] == 1, "el aviso del tenant 2 quedo suprimido por el del tenant 1"

    with _tenant_session(engine, 1) as s1:
        alerts = _global_alerts(s1, "earnings_reminder")
        assert len(alerts) == 2
        assert {a.tenant_id for a in alerts} == {1, 2}
        deliveries = list(s1.scalars(select(AlertDelivery).execution_options(include_all_tenants=True)).all())
        assert {d.tenant_id for d in deliveries} == {1, 2}
        # La sesion del tenant 1, sin trucos, solo ve lo suyo.
        propias = list(
            s1.scalars(select(ResearchAlert).where(ResearchAlert.alert_type == "earnings_reminder")).all()
        )
        assert {a.tenant_id for a in propias} == {1}


def test_recordatorios_macro_no_se_suprimen_ni_cruzan_entre_tenants(engine):
    with _tenant_session(engine, 1) as s1:
        out1 = mr.emit_macro_reminders(s1, [CPI], now=CPI_NOW)
    assert out1["created"] == 1

    with _tenant_session(engine, 2) as s2:
        out2 = mr.emit_macro_reminders(s2, [CPI], now=CPI_NOW)
    assert out2["created"] == 1, "el recordatorio del tenant 2 quedo suprimido por el del tenant 1"

    with _tenant_session(engine, 2) as s2:
        alerts = _global_alerts(s2, "macro_event")
        assert len(alerts) == 2
        assert {a.tenant_id for a in alerts} == {1, 2}
        propias = list(
            s2.scalars(select(ResearchAlert).where(ResearchAlert.alert_type == "macro_event")).all()
        )
        assert {a.tenant_id for a in propias} == {2}


def test_idioma_guardado_no_se_cruza_entre_tenants(engine, monkeypatch):
    """Preferencia de idioma (Ajustes): la del tenant 1 no contamina al 2."""
    monkeypatch.setenv("I18N_GENERATION_ENABLED", "true")
    get_settings.cache_clear()
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        session.get(Tenant, 1).metadata_ = {"language": "en"}
        session.commit()

    with _tenant_session(engine, 1) as s1:
        out1 = mr.emit_macro_reminders(s1, [CPI], now=CPI_NOW)
    with _tenant_session(engine, 2) as s2:
        out2 = mr.emit_macro_reminders(s2, [CPI], now=CPI_NOW)
    assert out1["created"] == 1 and out2["created"] == 1

    with _tenant_session(engine, 1) as s1:
        alerts = _global_alerts(s1, "macro_event")
        by_tenant = {a.tenant_id: a for a in alerts}
        assert by_tenant[1].metadata_.get("language") == "en"
        assert by_tenant[1].title == "US CPI (inflation): in about 24 h"
        # Tenant 2 sin preferencia: espanol de siempre, sin rastro del ingles del 1.
        assert "language" not in by_tenant[2].metadata_
        assert "IPC" in by_tenant[2].title
