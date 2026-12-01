"""PATCH /api/alerts/rules/{id}: errores, canales, activa y target (huecos de #6176).

Auth real con firma ligada y servicio real, como test_alerts_rules_crud_route.
"""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models.entities import AlertRule, Company
from app.services.alert_rule_service import AlertRuleService
from tests.auth_helpers import auth_settings, signed_request

SECRET = "alerts-patch-gaps-secret"


def _company(db, ticker, **overrides):
    fields = dict(
        ticker=ticker, name="Patch Co", exchange="NASDAQ", currency="USD",
        sector="Tech", industry="Software", company_type="standard",
        valuation_model="standard_dcf", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    fields.update(overrides)
    company = Company(**fields)
    db.add(company)
    db.flush()
    return company


@pytest.fixture()
def world(monkeypatch):
    init_db()
    monkeypatch.setattr(
        auth_module, "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET, app_env="test"),
    )
    suffix = uuid4().hex[:8]
    client = TestClient(main.app, raise_server_exceptions=False)

    def call(method, path, json_body=None):
        return signed_request(
            client, SECRET, f"a-{suffix}", f"user-a-{suffix}", method, path, json_body=json_body,
        )

    ticker = f"PG{suffix[:4].upper()}"
    with SessionLocal() as db:
        _company(db, ticker)
        db.commit()

    def create(value=150, alert_type="price_above", operator=">", tk=None):
        res = call("POST", "/api/alerts", json_body={
            "ticker": tk or ticker, "alert_type": alert_type, "operator": operator, "value": value,
        })
        assert res.status_code == 201, res.text
        return res.json()

    def patch(rule_id, body):
        return call("PATCH", f"/api/alerts/rules/{rule_id}", json_body=body)

    return call, create, patch, suffix, ticker


# --- errores ------------------------------------------------------------------

def test_company_of_the_rule_missing_is_404(world, monkeypatch):
    _, create, patch, _, _ = world
    rule = create()
    original = Session.get

    def fake_get(self, entity, ident, *a, **k):
        if entity is Company:
            return None
        return original(self, entity, ident, *a, **k)

    monkeypatch.setattr(Session, "get", fake_get)
    res = patch(rule["id"], {"value": 160})
    assert res.status_code == 404
    assert res.json()["detail"] == "Company not found"


def test_unrecognized_symbol_is_422_and_rule_is_unchanged(world):
    call, create, patch, suffix, _ = world
    stub = f"ST{suffix[:4].upper()}"
    with SessionLocal() as db:
        _company(db, stub, name=stub, exchange="UNKNOWN", company_type="research_candidate")
        db.commit()
    rule = create()
    res = patch(rule["id"], {"ticker": stub})
    assert res.status_code == 422, res.text
    after = call("GET", "/api/alerts/rules").json()
    assert [(r["company_id"], r["condition"]["value"]) for r in after] == [
        (rule["company_id"], 150)
    ]


def test_missing_threshold_is_422(world):
    _, create, patch, _, _ = world
    rule = create()
    with SessionLocal() as db:
        row = db.get(AlertRule, rule["id"])
        row.condition = {"operator": ">"}
        db.commit()
    res = patch(rule["id"], {"operator": ">="})
    assert res.status_code == 422
    assert res.json()["detail"] == "El umbral de la alerta es obligatorio"


def test_explicit_null_value_keeps_the_stored_threshold(world):
    _, create, patch, _, _ = world
    rule = create(175)
    res = patch(rule["id"], {"value": None, "operator": ">="})
    assert res.status_code == 200, res.text
    assert res.json()["condition"] == {"operator": ">=", "value": 175}


@pytest.mark.parametrize("bad", ["nan", "inf", "-Infinity", "NaN"])
def test_non_finite_threshold_is_422_and_not_saved(world, bad):
    call, create, patch, _, _ = world
    rule = create()
    res = patch(rule["id"], {"value": bad})
    assert res.status_code == 422, res.text
    assert call("GET", "/api/alerts/rules").json()[0]["condition"]["value"] == 150


def test_editing_into_an_existing_rule_is_409_and_keeps_both(world):
    call, create, patch, _, _ = world
    first = create(150)
    second = create(160)
    res = patch(second["id"], {"value": 150})
    assert res.status_code == 409, res.text
    values = {r["id"]: r["condition"]["value"] for r in call("GET", "/api/alerts/rules").json()}
    assert values == {first["id"]: 150, second["id"]: 160}


def test_unsupported_channel_is_422_and_not_saved(world):
    call, create, patch, _, _ = world
    rule = create()
    res = patch(rule["id"], {"channels": ["sms"]})
    assert res.status_code == 422, res.text
    assert call("GET", "/api/alerts/rules").json()[0]["channels"] == rule["channels"]


def test_service_rejects_an_unsupported_channel(world):
    _, create, _, _, ticker = world
    rule = create()
    with SessionLocal() as db:
        row = db.get(AlertRule, rule["id"])
        company = db.get(Company, row.company_id)
        with pytest.raises(ValueError, match="Unsupported alert channel: 'sms'"):
            AlertRuleService().update(
                db, row, company=company, rule_type="price_above", operator=">",
                value=150, channels=["in_app", "sms"], active=True,
            )


# --- canales: la app siempre va, sin duplicados, y omitidos se conservan ---------

def test_channels_always_include_in_app_without_duplicates(world):
    _, create, patch, _, _ = world
    rule = create()
    assert patch(rule["id"], {"channels": ["telegram"]}).json()["channels"] == ["in_app", "telegram"]
    assert patch(rule["id"], {"channels": ["telegram", "in_app", "telegram"]}).json()["channels"] == [
        "in_app", "telegram",
    ]
    assert patch(rule["id"], {"channels": []}).json()["channels"] == ["in_app"]


def test_omitted_channels_keep_the_rule_channels(world):
    _, create, patch, _, _ = world
    rule = create()
    patch(rule["id"], {"channels": ["telegram"]})
    res = patch(rule["id"], {"value": 151})
    assert res.json()["channels"] == ["in_app", "telegram"]


# --- active -----------------------------------------------------------------------

def test_active_flag_is_set_kept_and_restored(world):
    call, create, patch, _, _ = world
    rule = create()
    assert patch(rule["id"], {"active": False}).json()["active"] is False
    # Omitido: se conserva el estado de la regla (no se reactiva en silencio).
    assert patch(rule["id"], {"value": 151}).json()["active"] is False
    assert patch(rule["id"], {"active": True}).json()["active"] is True
    # Y una regla desactivada por DELETE tampoco se reactiva al editarla.
    call("DELETE", f"/api/alerts/rules/{rule['id']}")
    assert patch(rule["id"], {"value": 152}).json()["active"] is False


# --- target al cambiar el tipo --------------------------------------------------------

@pytest.mark.parametrize(
    ("alert_type", "operator", "value", "kind"),
    [
        ("price_below", "<", 90, "market_price"),
        ("price_change", ">=", 5, "price_change_percent"),
        ("news", ">", 0, "news_event"),
        ("earnings", ">", 0, "earnings_run"),
    ],
)
def test_changing_the_type_updates_the_target(world, alert_type, operator, value, kind):
    _, create, patch, _, _ = world
    rule = create()
    assert rule["target"] == {"kind": "market_price"}
    res = patch(rule["id"], {"alert_type": alert_type, "operator": operator, "value": value})
    assert res.status_code == 200, res.text
    assert res.json()["target"] == {"kind": kind}
    assert res.json()["rule_type"] == alert_type


# --- umbral no finito: las dos capas, cada una por separado ----------------------------

def test_update_model_rejects_a_non_finite_value():
    from pydantic import ValidationError

    from app.api.routes.alerts import AlertRuleUpdate

    for bad in ("nan", "inf", "-Infinity"):
        with pytest.raises(ValidationError, match="finite number"):
            AlertRuleUpdate(value=bad)
    assert AlertRuleUpdate(value="12.5").value == "12.5"
    assert AlertRuleUpdate(value=None).value is None


def test_service_rejects_a_non_finite_threshold(world):
    _, create, _, _, _ = world
    rule = create()
    with SessionLocal() as db:
        row = db.get(AlertRule, rule["id"])
        company = db.get(Company, row.company_id)
        with pytest.raises(ValueError, match="finite number"):
            AlertRuleService().update(
                db, row, company=company, rule_type="price_above", operator=">",
                value="nan", channels=["in_app"], active=True,
            )
