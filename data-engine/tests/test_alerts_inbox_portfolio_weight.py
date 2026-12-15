"""Bandeja priorizada por peso en cartera (741 reglas, 534 valores).

Dentro de cada banda: primero empresas en cartera, después severidad
efectiva, después peso en posiciones y por último recencia. Sin
posiciones el orden es el anterior (severidad/recencia).
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes.alerts import _portfolio_weights, alert_inbox
from app.models.entities import Base, Company, Position, ResearchAlert


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db, ticker):
    company = Company(ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD")
    db.add(company)
    db.flush()
    return company


def _alert(db, company, key, severity, *, hours_ago=1):
    db.add(ResearchAlert(
        company_id=company.id, alert_type="price_above", severity=severity,
        title=f"Alerta {key} con titular concreto y verificable",
        message="m", fingerprint=f"fp-{key}", channels=["in_app"],
        status="open",
        last_triggered_at=datetime.now(UTC) - timedelta(hours=hours_ago),
        metadata_={"source_url": f"https://example.com/{key}"},
    ))


def _position(db, company, value_base, *, quantity="10", hold=None):
    db.add(Position(
        company_id=company.id, quantity=Decimal(quantity),
        market_value=Decimal(value_base),
        market_value_base=Decimal(value_base),
        valuation_hold_reason=hold,
    ))


def test_inbox_prioriza_cartera_severidad_y_peso(db):
    grande = _company(db, "GRANDE")   # 75 % de las posiciones
    chica = _company(db, "CHICA")     # 25 %
    fuera = _company(db, "FUERA")     # sin posición
    _position(db, grande, "750")
    _position(db, chica, "250")
    # Crítica sin posición y más reciente: no encabeza sobre la cartera.
    _alert(db, fuera, "fuera-crit", "critical", hours_ago=0)
    # Alta de la mayor posición antes que crítica de la posición chica:
    # dentro de cartera manda severidad, así que la crítica chica va
    # antes que la alta grande; ambas antes que la crítica sin posición.
    _alert(db, grande, "grande-alta", "high", hours_ago=2)
    _alert(db, chica, "chica-crit", "critical", hours_ago=3)
    # A igual severidad en cartera manda el peso, no la recencia.
    _alert(db, chica, "chica-alta", "high", hours_ago=0)
    db.commit()

    page = alert_inbox(limit=15, offset=0, priority_only=True, db=db)

    assert [item.ticker for item in page.items] == [
        "CHICA", "GRANDE", "CHICA", "FUERA",
    ]
    weights = [item.metadata.get("portfolio_weight_pct") for item in page.items]
    assert weights == [25.0, 75.0, 25.0, None]


def test_sin_posiciones_orden_anterior(db):
    a = _company(db, "AAA")
    b = _company(db, "BBB")
    _alert(db, a, "a-alta", "high", hours_ago=0)
    _alert(db, b, "b-crit", "critical", hours_ago=5)
    db.commit()

    page = alert_inbox(limit=15, offset=0, priority_only=True, db=db)

    assert [item.ticker for item in page.items] == ["BBB", "AAA"]
    assert all(
        "portfolio_weight_pct" not in item.metadata for item in page.items
    )


def test_peso_excluye_suspenso_y_cantidad_cero(db):
    viva = _company(db, "VIVA")
    suspenso = _company(db, "SUSP")
    cero = _company(db, "CERO")
    _position(db, viva, "100")
    _position(db, suspenso, "900", hold="split sin precio verificado")
    _position(db, cero, "900", quantity="0")
    db.commit()

    assert _portfolio_weights(db) == {viva.id: 100.0}
