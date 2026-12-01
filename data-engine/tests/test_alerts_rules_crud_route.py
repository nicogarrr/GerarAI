"""Contrato HTTP del CRUD de reglas de alerta: POST /api/alerts, PATCH y DELETE
/api/alerts/rules/{id} con auth real (firma ligada), servicio real, sin mock.

GET /rules ya tiene cobertura HTTP (test_alerts_rules_legacy_rows); el alta y
la baja solo se ejercitaban a nivel de servicio/handler directo. La edicion
(PATCH) comparte las validaciones del alta y no puede tocar una regla de otra
cuenta ni cambiar de tenant.
"""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models.entities import AlertRule, Company
from tests.auth_helpers import auth_settings, signed_request

SECRET = "alerts-rules-crud-secret"


@pytest.fixture()
def world(monkeypatch):
    init_db()
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET, app_env="test"),
    )
    suffix = uuid4().hex[:8]
    client = TestClient(main.app, raise_server_exceptions=False)

    def call(tenant, method, path, json_body=None, params=None):
        return signed_request(
            client, SECRET, f"{tenant}-{suffix}", f"user-{tenant}-{suffix}",
            method, path, json_body=json_body, params=params,
        )

    ticker = f"CR{suffix[:4].upper()}"
    with SessionLocal() as db:
        db.add(Company(
            ticker=ticker, name="Crud Co", exchange="NASDAQ", currency="USD",
            sector="Tech", industry="Software", company_type="standard",
            valuation_model="standard_dcf", special_sources=[], special_risks=[],
            factor_tags=[],
        ))
        db.commit()
    return call, suffix, ticker


def test_crear_regla_201_contrato_alertruleout(world):
    call, suffix, ticker = world
    res = call("a", "POST", "/api/alerts", json_body={
        "ticker": ticker, "alert_type": "price_above", "operator": ">", "value": 150,
    })
    assert res.status_code == 201, res.text
    payload = res.json()
    assert payload["rule_type"] == "price_above"
    assert payload["active"] is True
    assert payload["condition"]["value"] == 150
    assert payload["trigger_count"] == 0
    # Aparece en el listado del tenant.
    rules = call("a", "GET", "/api/alerts/rules").json()
    assert [r["id"] for r in rules] == [payload["id"]]


def test_crear_regla_ticker_desconocido_404(world):
    call, suffix, ticker = world
    res = call("a", "POST", "/api/alerts", json_body={
        "ticker": f"NOPE{suffix[:4].upper()}", "alert_type": "price_above",
        "operator": ">", "value": 150,
    })
    assert res.status_code == 404


def test_crear_regla_sin_firma_403(world):
    call, suffix, ticker = world
    client = TestClient(main.app, raise_server_exceptions=False)
    res = client.post("/api/alerts", json={
        "ticker": ticker, "alert_type": "price_above", "operator": ">", "value": 150,
    })
    assert res.status_code == 403
    with SessionLocal() as db:
        # Ninguna regla creada para el ticker de esta prueba.
        assert db.scalars(
            select(AlertRule).join(Company, AlertRule.company_id == Company.id).where(
                Company.ticker == ticker
            )
        ).all() == []


def test_borrar_regla_la_desactiva(world):
    call, suffix, ticker = world
    rule_id = call("a", "POST", "/api/alerts", json_body={
        "ticker": ticker, "alert_type": "price_below", "operator": "<", "value": 90,
    }).json()["id"]

    res = call("a", "DELETE", f"/api/alerts/rules/{rule_id}")
    assert res.status_code == 200, res.text
    assert res.json()["active"] is False
    activas = call("a", "GET", "/api/alerts/rules", params={"active": "true"}).json()
    assert [r["id"] for r in activas] == []
    inactivas = call("a", "GET", "/api/alerts/rules", params={"active": "false"}).json()
    assert [r["id"] for r in inactivas] == [rule_id]


def test_borrar_regla_inexistente_404(world):
    call, suffix, ticker = world
    assert call("a", "DELETE", "/api/alerts/rules/99999999").status_code == 404


def test_borrar_regla_de_otro_tenant_404(world):
    call, suffix, ticker = world
    rule_id = call("a", "POST", "/api/alerts", json_body={
        "ticker": ticker, "alert_type": "price_above", "operator": ">", "value": 150,
    }).json()["id"]

    assert call("b", "DELETE", f"/api/alerts/rules/{rule_id}").status_code == 404
    # Sigue activa para su dueno.
    activas = call("a", "GET", "/api/alerts/rules", params={"active": "true"}).json()
    assert [r["id"] for r in activas] == [rule_id]


def test_editar_regla_actualiza_campos_y_nombre(world):
    call, suffix, ticker = world
    creada = call("a", "POST", "/api/alerts", json_body={
        "ticker": ticker, "alert_type": "price_above", "operator": ">", "value": 150,
    }).json()

    res = call("a", "PATCH", f"/api/alerts/rules/{creada['id']}", json_body={
        "alert_type": "price_below", "operator": "<", "value": 90,
    })
    assert res.status_code == 200, res.text
    payload = res.json()
    assert payload["id"] == creada["id"]
    assert payload["rule_type"] == "price_below"
    assert payload["condition"] == {"operator": "<", "value": 90}
    assert payload["target"] == {"kind": "market_price"}
    # El nombre se reconstruye con el mismo formato que el alta: es lo que
    # muestran la tarjeta de la regla y el aviso disparado.
    assert payload["name"] == f"{ticker}: price_below < 90.0"
    assert payload["active"] is True
    assert payload["company_id"] == creada["company_id"]


def test_editar_solo_el_umbral_conserva_tipo_y_operador(world):
    call, suffix, ticker = world
    creada = call("a", "POST", "/api/alerts", json_body={
        "ticker": ticker, "alert_type": "price_above", "operator": ">", "value": 150,
    }).json()

    res = call("a", "PATCH", f"/api/alerts/rules/{creada['id']}", json_body={"value": 175.5})
    assert res.status_code == 200, res.text
    assert res.json()["condition"] == {"operator": ">", "value": 175.5}
    assert res.json()["rule_type"] == "price_above"


def test_editar_regla_de_otro_tenant_404_y_no_la_modifica(world):
    call, suffix, ticker = world
    creada = call("a", "POST", "/api/alerts", json_body={
        "ticker": ticker, "alert_type": "price_above", "operator": ">", "value": 150,
    }).json()

    res = call("b", "PATCH", f"/api/alerts/rules/{creada['id']}", json_body={"value": 1})
    assert res.status_code == 404
    # Nada cambio para su dueno.
    reglas = call("a", "GET", "/api/alerts/rules").json()
    assert [(r["id"], r["condition"]["value"]) for r in reglas] == [(creada["id"], 150)]


def test_editar_regla_ajena_no_cambia_de_compania_ni_de_tenant(world):
    call, suffix, ticker = world
    creada = call("a", "POST", "/api/alerts", json_body={
        "ticker": ticker, "alert_type": "price_above", "operator": ">", "value": 150,
    }).json()

    # tenant_id/company_id no forman parte del contrato editable: aunque un
    # cliente los mande, la regla sigue siendo de la misma compania y cuenta.
    res = call("b", "PATCH", f"/api/alerts/rules/{creada['id']}", json_body={
        "company_id": 1, "tenant_id": 1, "value": 1,
    })
    assert res.status_code == 404
    with SessionLocal() as db:
        fila = db.get(AlertRule, creada["id"])
        assert fila is not None
        assert fila.company_id == creada["company_id"]
        assert fila.condition["value"] == 150


@pytest.mark.parametrize(
    ("cuerpo", "detalle"),
    [
        ({"alert_type": "price_above", "value": 10},
         "El operador no coincide con la dirección de la alerta"),
        ({"value": 0}, "El precio de la alerta debe ser mayor que 0"),
        ({"value": "abc"}, "debe ser un número"),
    ],
)
def test_editar_regla_validacion_422_sin_guardar(world, cuerpo, detalle):
    call, suffix, ticker = world
    creada = call("a", "POST", "/api/alerts", json_body={
        "ticker": ticker, "alert_type": "price_below", "operator": "<", "value": 90,
    }).json()

    res = call("a", "PATCH", f"/api/alerts/rules/{creada['id']}", json_body=cuerpo)
    assert res.status_code == 422, res.text
    assert detalle in res.json()["detail"]
    reglas = call("a", "GET", "/api/alerts/rules").json()
    assert reglas[0]["condition"] == {"operator": "<", "value": 90}


def test_editar_regla_silenciada_y_reactivada(world):
    call, suffix, ticker = world
    creada = call("a", "POST", "/api/alerts", json_body={
        "ticker": ticker, "alert_type": "price_above", "operator": ">", "value": 150,
    }).json()

    hasta = "2099-01-01T00:00:00+00:00"
    res = call("a", "PATCH", f"/api/alerts/rules/{creada['id']}", json_body={"snoozed_until": hasta})
    assert res.status_code == 200, res.text
    assert res.json()["metadata"]["snoozed_until"] == hasta

    # null explicito quita el silencio; ausente no lo toca.
    assert call("a", "PATCH", f"/api/alerts/rules/{creada['id']}", json_body={"value": 151}) \
        .json()["metadata"]["snoozed_until"] == hasta
    res = call("a", "PATCH", f"/api/alerts/rules/{creada['id']}", json_body={"snoozed_until": None})
    assert res.status_code == 200, res.text
    assert "snoozed_until" not in res.json()["metadata"]


def test_silencio_en_el_pasado_422(world):
    call, suffix, ticker = world
    creada = call("a", "POST", "/api/alerts", json_body={
        "ticker": ticker, "alert_type": "price_above", "operator": ">", "value": 150,
    }).json()

    res = call("a", "PATCH", f"/api/alerts/rules/{creada['id']}", json_body={
        "snoozed_until": "2020-01-01T00:00:00+00:00",
    })
    assert res.status_code == 422
    assert "futuro" in res.json()["detail"]


def test_editar_ticker_de_la_misma_cuenta_mueve_la_regla(world):
    call, suffix, ticker = world
    otro = f"ED{suffix[:4].upper()}"
    with SessionLocal() as db:
        db.add(Company(
            ticker=otro, name="Edit Co", exchange="NASDAQ", currency="USD",
            sector="Tech", industry="Software", company_type="standard",
            valuation_model="standard_dcf", special_sources=[], special_risks=[],
            factor_tags=[],
        ))
        db.commit()
    creada = call("a", "POST", "/api/alerts", json_body={
        "ticker": ticker, "alert_type": "price_above", "operator": ">", "value": 150,
    }).json()

    res = call("a", "PATCH", f"/api/alerts/rules/{creada['id']}", json_body={"ticker": otro})
    assert res.status_code == 200, res.text
    assert res.json()["company_id"] != creada["company_id"]
    assert res.json()["metadata"]["ticker"] == otro
    assert res.json()["name"].startswith(f"{otro}: ")


def test_editar_regla_con_ticker_desconocido_404(world):
    call, suffix, ticker = world
    creada = call("a", "POST", "/api/alerts", json_body={
        "ticker": ticker, "alert_type": "price_above", "operator": ">", "value": 150,
    }).json()

    res = call("a", "PATCH", f"/api/alerts/rules/{creada['id']}", json_body={
        "ticker": f"NOPE{suffix[:4].upper()}",
    })
    assert res.status_code == 404
