"""F374 revisado 2026-12-16: mismo hecho, un solo aviso abierto.

Antes cada vencimiento del cooldown creaba un hecho abierto nuevo
aunque la evidencia fuera el mismo cierre diario (2.201 hechos
abiertos con 729 reglas automáticas). Ahora la huella es por
evidencia: el mismo cierre se refresca sin re-entregar ni crear otro
hecho; un cierre nuevo sí genera aviso nuevo.
"""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, ResearchAlert
from app.services.alert_rule_service import AlertRuleService
from tests.test_alert_rule_service import _company, _price


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def test_retrigger_same_close_does_not_create_new_alert(db):
    company = _company(db)
    _price(db, company, day=date.today() - timedelta(days=1), close="210")
    service = AlertRuleService()
    rule = service.create(db, company, rule_type="price_above", operator=">", value=200)

    assert service.evaluate(db, rule)["status"] == "triggered"
    # Inside cooldown: no second alert.
    assert service.evaluate(db, rule)["cooldown_active"] is True
    assert db.query(ResearchAlert).count() == 1

    # Cooldown vencido pero MISMA evidencia (mismo cierre): se refresca
    # el hecho existente, no nace otro hecho abierto.
    rule.last_triggered_at = datetime.now(UTC) - timedelta(seconds=rule.cooldown_seconds + 5)
    db.commit()
    assert service.evaluate(db, rule)["status"] == "triggered"
    assert db.query(ResearchAlert).count() == 1
    assert rule.trigger_count == 2

    # Cierre nuevo = evidencia nueva: aviso nuevo.
    _price(db, company, day=date.today(), close="215")
    rule.last_triggered_at = datetime.now(UTC) - timedelta(seconds=rule.cooldown_seconds + 5)
    db.commit()
    assert service.evaluate(db, rule)["status"] == "triggered"
    assert db.query(ResearchAlert).count() == 2
    assert rule.trigger_count == 3
