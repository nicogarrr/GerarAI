"""GET /api/alerts/open-count: campana con severidad discriminada."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes.alerts import open_alerts_count
from app.models.entities import Base, ResearchAlert


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _alert(db, key, *, severity="medium", status="open", alert_type="price_above",
           snoozed_until=None, metadata=None):
    db.add(ResearchAlert(
        company_id=None, alert_type=alert_type, severity=severity,
        title=f"Alerta {key} con titular concreto y verificable",
        message="m", fingerprint=f"fp-{key}",
        channels=["in_app"], status=status, snoozed_until=snoozed_until,
        last_triggered_at=datetime.now(UTC),
        # Crítica/alta solo cuentan como tales con fuente verificable
        # (triaje 2026-12-14); el resto de severidades no la necesita.
        metadata_=metadata or {"source_url": f"https://example.com/{key}"},
    ))


def test_open_count_discrimina_severidad_y_excluye_ruido(db):
    now = datetime.now(UTC)
    _alert(db, "crit", severity="critical")
    _alert(db, "alta", severity="high")
    _alert(db, "media1", severity="medium")
    _alert(db, "media2", severity="medium")
    _alert(db, "rara", severity="desconocida")  # cuenta en info, no crítica
    _alert(db, "caducada", severity="low", status="snoozed",
           snoozed_until=now - timedelta(hours=1))
    # No cuentan: resuelta, reconocida, snooze activo/indefinido, interna.
    _alert(db, "resuelta", severity="critical", status="resolved")
    _alert(db, "reconocida", severity="critical", status="acknowledged")
    _alert(db, "silenciada", severity="critical", status="snoozed",
           snoozed_until=now + timedelta(hours=2))
    _alert(db, "indefinida", severity="critical", status="snoozed")
    _alert(db, "ops", severity="critical", alert_type="queue_stuck")
    _alert(db, "ops2", severity="critical",
           metadata={"audience": "internal_ops"})
    db.commit()

    result = open_alerts_count(db=db)

    assert result.open == 6
    assert result.critical == 1
    assert result.high == 1
    assert result.medium == 2
    assert result.low == 1
    assert result.info == 1


def test_open_count_sin_alertas_es_cero(db):
    result = open_alerts_count(db=db)
    assert result.open == 0
    assert result.critical == 0
