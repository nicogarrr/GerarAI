"""Bateria: push/web-notifications entre tenants a nivel de ruta.

Rutas cubiertas (alerts.py): POST /push/subscriptions (registrar dispositivo),
POST /push/subscriptions/remove, PUT /push/preferences/{event_type},
GET /push/status.

Escenario nuclear: el MISMO endpoint de push lo registran A y B. Cada tenant
debe recibir SU suscripcion (la unicidad es por tenant+endpoint_hash, no
global), el borrado de B no toca el dispositivo de A, y B no puede activar
preferencias con los dispositivos de A (la puerta es devices_for del propio
tenant). El estado de B no ve ni dispositivos ni preferencias de A.

init_db no limpia la base entre tests (medido en la bateria de importadores):
las aserciones comparan snapshots GLOBALES (include_all_tenants) antes y
despues, no solo la fila del propio test, para que ningun residuo enmascare
un toque cruzado.

Mutantes nombrados muertos (verificados aplicandolos):
- M1: select del registro sin `PushSubscription.tenant_id == tenant` -> B
  choca con la fila de A y recibe 403 device_belongs_to_other: sonda 1 roja.
- M2: select del remove sin filtros de tenant/usuario -> B borra el
  dispositivo de A: sonda 2 roja.
- M3: devices_for sin filtro de tenant (mismo user_id en A y B) -> B ve el
  dispositivo que ese usuario registro en A y activa la preferencia: sonda 3
  roja.
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import main
from app.api.routes import alerts as alerts_module
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import PushPreference, PushSubscription
from tests.auth_helpers import auth_settings, signed_request
from tests.test_cross_tenant_probes import _no_network

SECRET = "push-xtenant-secret-with-at-least-32-chars!!"

_PUSH_SETTINGS = SimpleNamespace(
    web_push_enabled=True,
    vapid_public_key="BTestPublicKey1234567890abcdef",
    vapid_private_key="test-private-key",
    vapid_subject="mailto:test@example.com",
)


@pytest.fixture()
def world(monkeypatch):
    _no_network(monkeypatch)
    init_db()
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET, app_env="test"),
    )
    from app.workers import dramatiq_app

    monkeypatch.setattr(dramatiq_app.broker, "enqueue", lambda message, delay=None: message)
    suffix = uuid4().hex[:8]
    client = TestClient(main.app)

    def call(tenant: str, method: str, path: str, json_body=None, user: str | None = None):
        return signed_request(
            client,
            SECRET,
            f"{tenant}-{suffix}",
            user or f"user-{tenant}-{suffix}",
            method,
            path,
            json_body=json_body,
        )

    # Materializar los tenants ANTES de sustituir get_settings de alerts:
    # otras rutas del modulo pueden necesitar el Settings real.
    for who in ("a", "b"):
        assert call(who, "GET", "/api/alerts/rules").status_code == 200

    monkeypatch.setattr(alerts_module, "get_settings", lambda: _PUSH_SETTINGS)

    with SessionLocal() as db:
        from app.models import Tenant

        ids = {
            "tenant_a": db.query(Tenant).filter(Tenant.external_id == f"a-{suffix}").one().id,
            "tenant_b": db.query(Tenant).filter(Tenant.external_id == f"b-{suffix}").one().id,
        }
    return call, ids, suffix


def _endpoint(suffix: str, who: str) -> str:
    return f"https://fcm.googleapis.com/fcm/send/{who}-{suffix}-endpoint-id"


def _sub_payload(suffix: str, who: str, key: str = "claveA") -> dict:
    return {
        "endpoint": _endpoint(suffix, who),
        "keys": {"p256dh": f"p256dh-{key}-{suffix}-0123456789", "auth": f"auth-{key}-{suffix}"},
        "user_agent": "sonda-cross-tenant",
    }


def _snapshot(model) -> dict:
    """Todas las filas del modelo (bypass de tenant), id -> tupla de estado."""
    db = SessionLocal()
    try:
        rows = db.scalars(select(model).execution_options(include_all_tenants=True)).all()
        return {r.id: tuple(getattr(r, c.name) for c in r.__table__.columns if c.name != "id") for r in rows}
    finally:
        db.close()


# 1. El MISMO endpoint lo registran A y B: cada uno recibe su fila. Control:
# un segundo usuario DEL MISMO tenant A si recibe 403 (la puerta existe; el
# 201 de B es aislamiento, no una puerta rota).
def test_mismo_endpoint_cada_tenant_su_suscripcion(world):
    call, ids, suffix = world
    payload = _sub_payload(suffix, "shared")
    res_a = call("a", "POST", "/api/alerts/push/subscriptions", json_body=payload)
    assert res_a.status_code == 201, res_a.text
    antes = _snapshot(PushSubscription)

    res_b = call("b", "POST", "/api/alerts/push/subscriptions", json_body=payload)
    assert res_b.status_code == 201, res_b.text
    despues = _snapshot(PushSubscription)
    nuevas = set(despues) - set(antes)
    assert len(nuevas) == 1  # solo una fila nueva: la de B
    assert all(despues[k] == antes[k] for k in antes)  # la de A intacta
    row_b = despues[next(iter(nuevas))]
    cols = [c.name for c in PushSubscription.__table__.columns if c.name != "id"]
    assert row_b[cols.index("tenant_id")] == ids["tenant_b"]

    otro_usuario_a = call(
        "a",
        "POST",
        "/api/alerts/push/subscriptions",
        json_body=payload,
        user=f"otro-usuario-a-{suffix}",
    )
    assert otro_usuario_a.status_code == 403, otro_usuario_a.text


# 2. B borra por el endpoint de A: removed False y ninguna fila cambia.
# Control: A si puede borrar la suya.
def test_remove_de_b_no_borra_el_dispositivo_de_a(world):
    call, ids, suffix = world
    payload = _sub_payload(suffix, "a")
    assert call("a", "POST", "/api/alerts/push/subscriptions", json_body=payload).status_code == 201
    antes = _snapshot(PushSubscription)

    res_b = call(
        "b", "POST", "/api/alerts/push/subscriptions/remove", json_body={"endpoint": payload["endpoint"]}
    )
    assert res_b.status_code == 200, res_b.text
    assert res_b.json()["removed"] is False
    assert _snapshot(PushSubscription) == antes

    res_a = call(
        "a", "POST", "/api/alerts/push/subscriptions/remove", json_body={"endpoint": payload["endpoint"]}
    )
    assert res_a.json()["removed"] is True


# 3. MISMO usuario presente en A y en B (un usuario puede pertenecer a dos
# tenants): B no puede activar una preferencia con el dispositivo que ese
# usuario registro EN A: 403 enable_notifications_first. B si puede registrar
# su preferencia desactivada.
def test_preferencia_enabled_exige_dispositivo_propio(world):
    call, ids, suffix = world
    user = f"compartido-{suffix}"
    assert (
        call(
            "a", "POST", "/api/alerts/push/subscriptions", json_body=_sub_payload(suffix, "a"), user=user
        ).status_code
        == 201
    )
    res_a = call(
        "a", "PUT", "/api/alerts/push/preferences/thesis_broken", json_body={"enabled": True}, user=user
    )
    assert res_a.status_code == 200, res_a.text
    assert res_a.json()["enabled"] is True
    antes = _snapshot(PushPreference)

    res_b = call(
        "b", "PUT", "/api/alerts/push/preferences/thesis_broken", json_body={"enabled": True}, user=user
    )
    assert res_b.status_code == 403, res_b.text
    assert "Activa las notificaciones" in res_b.json()["detail"]
    assert _snapshot(PushPreference) == antes

    res_b_off = call(
        "b", "PUT", "/api/alerts/push/preferences/thesis_broken", json_body={"enabled": False}, user=user
    )
    assert res_b_off.status_code == 200, res_b_off.text
    assert res_b_off.json()["enabled"] is False
    despues = _snapshot(PushPreference)
    assert all(despues[k] == antes[k] for k in antes)  # la preferencia de A intacta


# 4. MISMO usuario en A y B: el estado que ve en B no incluye ni los
# dispositivos ni las preferencias que tiene en A.
def test_status_de_b_no_ve_nada_de_a(world):
    call, ids, suffix = world
    user = f"compartido-{suffix}"
    assert (
        call(
            "a", "POST", "/api/alerts/push/subscriptions", json_body=_sub_payload(suffix, "a"), user=user
        ).status_code
        == 201
    )
    assert (
        call(
            "a", "PUT", "/api/alerts/push/preferences/thesis_broken", json_body={"enabled": True}, user=user
        ).status_code
        == 200
    )

    status_a = call("a", "GET", "/api/alerts/push/status", user=user).json()
    assert status_a["devices"] == 1
    assert any(p["event_type"] == "thesis_broken" and p["enabled"] for p in status_a["preferences"])

    status_b = call("b", "GET", "/api/alerts/push/status", user=user).json()
    assert status_b["devices"] == 0
    assert all(not p["enabled"] for p in status_b["preferences"])


# 5. Reserva A1 (FAV #7073): mutante M2c = quitar SOLO el filtro de user_id en
# remove_push_device. Dos usuarios DEL MISMO tenant A: el segundo no puede
# borrar el dispositivo del primero (removed False y la fila queda). Control:
# el propietario si puede.
def test_remove_mismo_tenant_otro_usuario_no_borra(world):
    call, ids, suffix = world
    owner = f"user-a-{suffix}"
    otro = f"otro-usuario-a-{suffix}"
    payload = _sub_payload(suffix, "a")
    assert (
        call("a", "POST", "/api/alerts/push/subscriptions", json_body=payload, user=owner).status_code == 201
    )
    antes = _snapshot(PushSubscription)

    res = call(
        "a",
        "POST",
        "/api/alerts/push/subscriptions/remove",
        json_body={"endpoint": payload["endpoint"]},
        user=otro,
    )
    assert res.status_code == 200, res.text
    assert res.json()["removed"] is False
    assert _snapshot(PushSubscription) == antes

    res_owner = call(
        "a",
        "POST",
        "/api/alerts/push/subscriptions/remove",
        json_body={"endpoint": payload["endpoint"]},
        user=owner,
    )
    assert res_owner.json()["removed"] is True


# 6. Reserva A1 (FAV #7077): mutante M3c = quitar SOLO el filtro de user_id
# en web_push.devices_for. Dos usuarios DEL MISMO tenant: el segundo, sin
# dispositivo propio, no puede activar una preferencia apoyandose en el
# dispositivo del primero (403).
def test_enable_mismo_tenant_otro_usuario_sin_dispositivo_propio(world):
    call, ids, suffix = world
    owner = f"user-a-{suffix}"
    otro = f"otro-usuario-a-{suffix}"
    assert (
        call(
            "a",
            "POST",
            "/api/alerts/push/subscriptions",
            json_body=_sub_payload(suffix, "a"),
            user=owner,
        ).status_code
        == 201
    )

    res = call(
        "a",
        "PUT",
        "/api/alerts/push/preferences/thesis_broken",
        json_body={"enabled": True},
        user=otro,
    )
    assert res.status_code == 403, res.text
    assert "Activa las notificaciones" in res.json()["detail"]

    # Control: el propietario (con dispositivo) si puede activarla.
    res_owner = call(
        "a",
        "PUT",
        "/api/alerts/push/preferences/thesis_broken",
        json_body={"enabled": True},
        user=owner,
    )
    assert res_owner.status_code == 200, res_owner.text
    assert res_owner.json()["enabled"] is True
