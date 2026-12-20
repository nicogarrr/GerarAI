"""Positivo nunca crítica (sinónimos/titular) y peso entre listados.

Auditoría 2026-12-15: positivas pintadas «Crítica» cuando el productor
declaraba la dirección con otro vocabulario («bullish», «favorable») o
el titular positivo no era de resultados/previsiones (aprobación,
contrato ganado, salto de beneficio); y la alerta de la mayor posición
no encabezaba si la posición colgaba de SAN y la alerta de SAN.MC.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes.alerts import _portfolio_weights, alert_inbox, list_alerts
from app.models.entities import Base, Company, Position, ResearchAlert
from app.services.alert_triage import TriageRow, triage

NOW = datetime(2026, 12, 15, 12, 30, tzinfo=UTC)


def _row(id_, headline, **over):
    base = dict(
        id=id_, severity="critical", status="open", alert_type="tracked_news",
        title=f"Noticia sobre NVDA: {headline}", company_id=id_, ticker=f"T{id_}",
        headline=headline, source_url=f"https://example.com/n{id_}",
        triggered_at=NOW - timedelta(hours=2), created_at=NOW - timedelta(hours=2),
    )
    base.update(over)
    return TriageRow(**base)


@pytest.mark.parametrize("direction", ["bullish", "favorable", "alcista", "positiva", "up"])
def test_direccion_positiva_con_sinonimos_nunca_critica(direction):
    rows = triage([_row(1, "Nvidia anuncia cambios en su consejo",
                        impact_direction=direction)], NOW)
    assert rows[0].effective_severity == "high"


@pytest.mark.parametrize("headline", [
    "FDA approves the new drug for wider patient use",
    "Nvidia wins a major contract with a cloud provider",
    "Nvidia profit surges on data center demand",
    "Nvidia gana un contrato marco con un proveedor cloud",
    "El beneficio de Nvidia crece con fuerza este trimestre",
    "La aprobación del fármaco llega antes de lo previsto",
])
def test_titular_positivo_sin_direccion_capa_a_alta(headline):
    rows = triage([_row(1, headline)], NOW)
    assert rows[0].effective_severity == "high"


@pytest.mark.parametrize("headline", [
    "FDA rejects the new drug application this week",
    "Nvidia loses a major contract with a cloud provider",
    "Nvidia profit falls on weaker data center demand",
    "Nvidia pierde un contrato marco con un proveedor",
])
def test_titular_adverso_sigue_critica(headline):
    rows = triage([_row(1, headline)], NOW)
    assert rows[0].effective_severity == "critical"


def test_cruce_automatico_positivo_no_critica_regla_usuario_si():
    rows = triage([
        _row(1, "Subida automática del precio esta sesión",
             alert_type="price_change", impact_direction="positive"),
        _row(2, "Precio por encima del nivel fijado por el usuario",
             alert_type="price_above", impact_direction="positive",
             user_rule=True),
    ], NOW)
    by_id = {r.id: r.effective_severity for r in rows}
    assert by_id == {1: "high", 2: "critical"}


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db, ticker):
    company = Company(ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD",
                      company_type="standard", valuation_model="standard_dcf")
    db.add(company)
    db.flush()
    return company


def _alert(db, company, key, severity, *, hours_ago=1, metadata=None,
           alert_type="price_above"):
    db.add(ResearchAlert(
        company_id=company.id, alert_type=alert_type, severity=severity,
        title=f"Alerta {key} con titular concreto y verificable",
        message="m", fingerprint=f"fp-{key}", channels=["in_app"],
        status="open",
        last_triggered_at=datetime.now(UTC) - timedelta(hours=hours_ago),
        metadata_={"source_url": f"https://example.com/{key}", **(metadata or {})},
    ))


def test_peso_cartera_entre_listados_san_y_san_mc(db):
    san = _company(db, "SAN")
    san_mc = _company(db, "SAN.MC")
    fuera = _company(db, "FUERA")
    otra = _company(db, "OTRA")
    db.add(Position(company_id=san.id, quantity=Decimal("10"),
                    market_value=Decimal("900"), market_value_base=Decimal("900")))
    db.add(Position(company_id=otra.id, quantity=Decimal("10"),
                    market_value=Decimal("100"), market_value_base=Decimal("100")))
    # Crítica primero; el peso de SAN.MC (90 % vía SAN) ordena entre altas.
    _alert(db, san_mc, "san-alta", "high", hours_ago=5)
    _alert(db, fuera, "fuera-crit", "critical", hours_ago=0)
    _alert(db, fuera, "fuera-alta", "high", hours_ago=1)
    db.commit()

    weights = _portfolio_weights(db)
    assert weights[san.id] == weights[san_mc.id] == 90.0

    page = alert_inbox(limit=15, offset=0, priority_only=True, db=db)
    assert [(item.ticker, item.severity) for item in page.items] == [
        ("FUERA", "critical"), ("SAN.MC", "high"), ("FUERA", "high"),
    ]
    assert page.items[1].metadata["portfolio_weight_pct"] == 90.0


def test_muestra_inicio_positiva_no_expulsa_critica_adversa(db):
    # 200 positivas «críticas» recientes llenaban el recorte de la
    # muestra y la crítica adversa (más antigua) ni entraba en Inicio.
    positiva = _company(db, "POS")
    adversa = _company(db, "ADV")
    for i in range(200):
        _alert(db, positiva, f"pos-{i}", "critical", hours_ago=0,
               alert_type="tracked_news",
               metadata={"impact_direction": "bullish",
                         "headline": f"Positiva número {i} supera previsiones"})
    _alert(db, adversa, "adv", "critical", hours_ago=48,
           alert_type="tracked_news",
           metadata={"impact_direction": "negative",
                     "headline": "Adversa recorta previsiones del año"})
    db.commit()

    items = list_alerts(limit=3, db=db)
    assert items[0].ticker == "ADV"
    assert items[0].severity == "critical"
    assert all(item.severity != "critical" for item in items[1:])
