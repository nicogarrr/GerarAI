"""El feed del inversor oculta los tipos operativos aunque la fila sea antigua.

Las filas anteriores a ``metadata.audience`` no llevan la marca: solo
INTERNAL_ALERT_TYPES las esconde. Un test por tipo, para que quitar uno de la
lista no pase desapercibido.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes.alerts import INTERNAL_ALERT_TYPES, list_alerts
from app.models.entities import Base, ResearchAlert

TYPES = [
    "typesafe_credit_exhausted", "queue_stuck", "source_freshness",
    "source_health", "db_connection", "queue_deadletter_growth",
]


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session
    engine.dispose()


def _alert(alert_type: str, metadata=None) -> ResearchAlert:
    return ResearchAlert(
        company_id=None, alert_type=alert_type, severity="high", title=f"t-{alert_type}",
        message="m", fingerprint=f"fp-{alert_type}", channels=["in_app"], status="open",
        metadata_=metadata or {},
    )


def _titles(db) -> set[str]:
    return {a.title for a in list_alerts(ticker=None, status=None, include_snoozed=True, limit=100, db=db)}


def test_the_internal_type_list_is_exactly_the_six_operational_types():
    assert frozenset(TYPES) == INTERNAL_ALERT_TYPES


@pytest.mark.parametrize("alert_type", TYPES)
def test_legacy_row_without_audience_is_hidden_by_type(db, alert_type):
    db.add_all([_alert(alert_type), _alert("price_above")])
    db.commit()
    assert _titles(db) == {"t-price_above"}


@pytest.mark.parametrize("alert_type", TYPES)
def test_each_internal_type_hidden_alongside_all_the_others_and_a_visible_one(db, alert_type):
    # Con las demas presentes, la lista sigue ocultando justo este tipo.
    db.add_all([_alert(t) for t in TYPES] + [_alert("price_above"), _alert("earnings")])
    db.commit()
    assert _titles(db) == {"t-price_above", "t-earnings"}


def test_new_row_with_internal_audience_is_hidden_even_for_a_regular_type(db):
    db.add_all([_alert("price_above", {"audience": "internal_ops"}), _alert("price_below", {"audience": "investor"})])
    db.commit()
    assert _titles(db) == {"t-price_below"}
