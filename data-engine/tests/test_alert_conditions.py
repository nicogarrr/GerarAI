"""Alertas combinadas y por cruce de medias (tras ALERTAS_COMBINADAS_ENABLED).

Implementación propia sobre los cierres guardados: cruce solo en la sesión
en que ocurre, combinadas «todas»/«alguna» sin anidar, sin sesiones
suficientes no se juzga, y la misma evidencia (mismo cierre) no avisa dos
veces. Encendido por defecto desde 2026-12-15; con el flag apagado ni se crean ni se evalúan.
"""

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import app.services.alert_rule_service as rule_module
from app.api.routes.alerts import ManualAlertCreate, _require_compound_alerts_enabled
from app.models.entities import AlertRule, Base, Company, MarketPrice, ResearchAlert
from app.services.alert_conditions import (
    describe_condition,
    evaluate_condition,
    normalize_condition,
)
from app.services.alert_rule_service import AlertRuleService

CROSS_UP = {"kind": "ma_cross", "fast": 2, "slow": 3, "direction": "up"}
CROSS_DOWN = {"kind": "ma_cross", "fast": 2, "slow": 3, "direction": "down"}


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


@pytest.fixture
def flag_on(monkeypatch):
    settings = SimpleNamespace(
        alertas_combinadas_enabled=True,
        market_price_max_age_days=10,
        telegram_enabled=False,
        telegram_bot_token=None,
        telegram_chat_id=None,
    )
    monkeypatch.setattr(rule_module, "get_settings", lambda: settings)
    return settings


def _company(db: Session) -> Company:
    company = Company(
        ticker="CRUZ", name="Cruce Co", exchange="NASDAQ", currency="USD",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _closes(db: Session, company: Company, values: list[str], *, end: date) -> None:
    for offset, value in enumerate(values):
        day = end - timedelta(days=len(values) - 1 - offset)
        db.add(MarketPrice(
            company_id=company.id, date=day, open=Decimal(value),
            high=Decimal(value), low=Decimal(value), close=Decimal(value),
            adj_close=Decimal(value), source="yfinance",
        ))
    db.commit()


# --- Condición pura -------------------------------------------------------

def test_cross_only_on_the_session_it_happens():
    # Ayer media2 = media3 = 10; hoy 15 > 13,33: cruce alcista hoy.
    assert evaluate_condition(CROSS_UP, [10, 10, 10, 10, 20])["matched"] is True
    # Al día siguiente sigue por encima, pero ya no hay cruce nuevo.
    assert evaluate_condition(CROSS_UP, [10, 10, 10, 20, 20])["matched"] is False
    assert evaluate_condition(CROSS_DOWN, [20, 20, 20, 20, 10])["matched"] is True


def test_insufficient_history_is_unknown_not_false():
    result = evaluate_condition(
        {"kind": "ma_cross", "fast": 20, "slow": 50, "direction": "up"},
        [10.0] * 30,
    )
    assert result["matched"] is None
    assert result["status"] == "insufficient_history"


def test_combined_all_and_any_with_unknowns():
    combined_all = normalize_condition({
        "kind": "combined", "logic": "all",
        "conditions": [{"kind": "price_below", "value": 25}, CROSS_UP],
    })
    assert evaluate_condition(combined_all, [10, 10, 10, 10, 20])["matched"] is True
    assert evaluate_condition(combined_all, [10, 10, 10, 10, 30])["matched"] is False

    combined_any = normalize_condition({
        "kind": "combined", "logic": "any",
        "conditions": [
            {"kind": "price_above", "value": 100},
            {"kind": "price_change", "operator": ">", "value": 50},
        ],
    })
    assert evaluate_condition(combined_any, [10, 20])["matched"] is True
    # Una falsa y otra sin datos: «alguna» aún no se puede descartar.
    unknown_any = normalize_condition({
        "kind": "combined", "logic": "any",
        "conditions": [
            {"kind": "price_above", "value": 100},
            {"kind": "ma_cross", "fast": 20, "slow": 50, "direction": "up"},
        ],
    })
    assert evaluate_condition(unknown_any, [10, 20])["matched"] is None


def test_validation_rejects_unjudgeable_conditions():
    with pytest.raises(ValueError):
        normalize_condition({"kind": "ma_cross", "fast": 50, "slow": 20, "direction": "up"})
    with pytest.raises(ValueError):
        normalize_condition({"kind": "combined", "logic": "all", "conditions": [CROSS_UP]})
    with pytest.raises(ValueError):
        normalize_condition({
            "kind": "combined", "logic": "all",
            "conditions": [CROSS_UP, {"kind": "combined", "logic": "any",
                                      "conditions": [CROSS_UP, CROSS_DOWN]}],
        })
    with pytest.raises(ValueError):
        normalize_condition({"kind": "price_below", "value": -1})
    # Duplicadas exactas se deduplican y dejan de contar como dos.
    with pytest.raises(ValueError):
        normalize_condition({
            "kind": "combined", "logic": "all", "conditions": [CROSS_UP, dict(CROSS_UP)],
        })


def test_describe_is_professional_spanish():
    assert describe_condition(CROSS_UP) == (
        "Cruce alcista: la media de 2 sesiones pasa sobre la de 3"
    )


# --- Motor ----------------------------------------------------------------

def test_flag_off_blocks_create_and_evaluate(db, monkeypatch):
    settings = SimpleNamespace(
        alertas_combinadas_enabled=False, market_price_max_age_days=10,
        telegram_enabled=False, telegram_bot_token=None, telegram_chat_id=None,
    )
    monkeypatch.setattr(rule_module, "get_settings", lambda: settings)
    import app.api.routes.alerts as alerts_route

    monkeypatch.setattr(alerts_route, "get_settings", lambda: settings)
    with pytest.raises(HTTPException) as excinfo:
        _require_compound_alerts_enabled("combined")
    assert excinfo.value.status_code == 404
    # Los tipos de siempre no se ven afectados.
    _require_compound_alerts_enabled("price_above")

    company = _company(db)
    _closes(db, company, ["10", "10", "10", "10", "20"], end=date.today())
    rule = AlertRuleService().create(
        db, company, rule_type="ma_cross", operator="==", value=1, spec=CROSS_UP,
    )
    result = AlertRuleService().evaluate(db, rule)
    assert result["status"] == "skipped_flag_off"
    assert db.query(ResearchAlert).count() == 0


def test_cross_alert_headline_source_and_no_duplicates(db, flag_on):
    company = _company(db)
    _closes(db, company, ["10", "10", "10", "10", "20"], end=date.today())
    service = AlertRuleService()
    rule = service.create(
        db, company, rule_type="ma_cross", operator="==", value=1,
        spec=CROSS_UP, cooldown_seconds=0,
    )
    # Crear la misma alerta otra vez reutiliza la fila: sin duplicados.
    again = service.create(
        db, company, rule_type="ma_cross", operator="==", value=1, spec=dict(CROSS_UP),
    )
    assert again.id == rule.id
    assert db.query(AlertRule).count() == 1
    assert rule.name.startswith("CRUZ: Cruce alcista")

    assert service.evaluate(db, rule)["status"] == "triggered"
    # Mismo cierre, cooldown a cero: la misma evidencia no avisa otra vez.
    service.evaluate(db, rule)
    alerts = db.query(ResearchAlert).all()
    assert len(alerts) == 1
    assert "Cruce alcista" in alerts[0].title
    assert "Fuente: yfinance" in alerts[0].message
    assert "Media de 2 sesiones" in alerts[0].message


def test_combined_alert_and_insufficient_history(db, flag_on):
    company = _company(db)
    _closes(db, company, ["10", "10", "10", "10", "20"], end=date.today())
    service = AlertRuleService()
    combined = service.create(
        db, company, rule_type="combined", operator="==", value=1,
        spec={
            "kind": "combined", "logic": "all",
            "conditions": [{"kind": "price_below", "value": 25}, CROSS_UP],
        },
    )
    assert service.evaluate(db, combined)["status"] == "triggered"

    long_cross = service.create(
        db, company, rule_type="ma_cross", operator="==", value=1,
        spec={"kind": "ma_cross", "fast": 20, "slow": 50, "direction": "up"},
    )
    result = service.evaluate(db, long_cross)
    assert result["status"] == "skipped_insufficient_history"
    assert result["matched"] is False


def test_stale_close_does_not_trigger(db, flag_on):
    company = _company(db)
    _closes(
        db, company, ["10", "10", "10", "10", "20"],
        end=date.today() - timedelta(days=60),
    )
    service = AlertRuleService()
    rule = service.create(
        db, company, rule_type="ma_cross", operator="==", value=1, spec=CROSS_UP,
    )
    result = service.evaluate(db, rule)
    assert result["status"] == "skipped_stale_observation"
    assert db.query(ResearchAlert).count() == 0


def test_api_payload_accepts_compound_spec():
    payload = ManualAlertCreate(
        ticker="CRUZ", alert_type="combined",
        spec={"kind": "combined", "logic": "any",
              "conditions": [CROSS_UP, {"kind": "price_above", "value": 30}]},
    )
    assert payload.spec["logic"] == "any"
