"""Contrato HTTP de /product-metrics (eventos propios + panel del propietario).

La ruta no tenia ningun test: el servicio puro si (test_product_metrics.py).
Aqui se prueba la capa que decide quien puede escribir y quien puede leer
el agregado cross-tenant, con BD real en memoria:

- POST sin identidad de usuario = 401, sin guardar nada.
- POST fuera de la allowlist (evento, propiedad o valor libre) = 422.
- POST valido = 201, actor seudonimizado (nunca el user_id en claro) y
  paso de onboarding derivado una sola vez en el servidor.
- GET /summary sin propietario configurado = 403 (fail-closed), con
  propietario distinto = 403, y solo el propietario ve el agregado,
  incluidas filas de otro tenant.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import product_metrics as routes
from app.core.database import Base, get_db
from app.models import ProductEvent, Tenant
from app.services.product_metrics import actor_key

OWNER = "owner-1"


@pytest.fixture
def sessions():
    engine = sa.create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as db:
        db.add_all(
            [
                Tenant(id=1, external_id="tenant-1", name="Tenant 1"),
                Tenant(id=2, external_id="tenant-2", name="Tenant 2"),
            ]
        )
        db.commit()
    yield factory
    engine.dispose()


@pytest.fixture
def make_client(sessions, monkeypatch):
    """Cliente con identidad de sesion inyectada (db.info) y owner configurable."""

    def _make(*, user_id: str | None = "user-1", tenant_id: int | None = 1, owner=OWNER):
        monkeypatch.setattr(
            routes,
            "get_settings",
            lambda: SimpleNamespace(global_alert_owner_user_id=owner),
        )
        app = FastAPI()
        app.include_router(routes.router, prefix="/api/product-metrics")

        def override_db():
            with sessions() as db:
                if tenant_id is not None:
                    db.info["tenant_id"] = tenant_id
                if user_id is not None:
                    db.info["user_id"] = user_id
                yield db

        app.dependency_overrides[get_db] = override_db
        return TestClient(app)

    return _make


def _rows(sessions) -> list[ProductEvent]:
    with sessions() as db:
        return (
            db.query(ProductEvent)
            .execution_options(include_all_tenants=True)
            .order_by(ProductEvent.id)
            .all()
        )


def test_post_sin_identidad_es_401_y_no_guarda(make_client, sessions):
    client = make_client(user_id=None)
    response = client.post(
        "/api/product-metrics/events",
        json={"event": "app_opened", "props": {"surface": "inicio"}},
    )
    assert response.status_code == 401
    assert _rows(sessions) == []


@pytest.mark.parametrize(
    "payload",
    [
        {"event": "page_view_libre", "props": {}},
        {"event": "app_opened", "props": {"surface": "texto libre del usuario"}},
        {"event": "app_opened", "props": {"ticker": "NVDA"}},
        {"event": "thesis_published", "props": {"nota": "secreto"}},
        {"event": "", "props": {}},
    ],
)
def test_post_fuera_de_allowlist_es_422_y_no_guarda(make_client, sessions, payload):
    client = make_client()
    response = client.post("/api/product-metrics/events", json=payload)
    assert response.status_code == 422
    assert _rows(sessions) == []


def test_post_valido_201_actor_seudonimizado_y_onboarding_una_vez(
    make_client, sessions
):
    client = make_client(user_id="user-1", tenant_id=1)
    payload = {"event": "daily_brief_viewed", "props": {"source": "inicio"}}
    first = client.post("/api/product-metrics/events", json=payload)
    assert first.status_code == 201
    assert first.json()["event"] == "daily_brief_viewed"
    assert isinstance(first.json()["id"], int)

    second = client.post("/api/product-metrics/events", json=payload)
    assert second.status_code == 201

    rows = _rows(sessions)
    assert [row.event for row in rows] == [
        "daily_brief_viewed",
        "onboarding_step_completed",
        "daily_brief_viewed",
    ]
    assert all(row.actor_key == actor_key("user-1") for row in rows)
    assert all("user-1" not in row.actor_key for row in rows)
    assert all(row.tenant_id == 1 for row in rows)
    onboarding = [row for row in rows if row.event == "onboarding_step_completed"]
    assert len(onboarding) == 1
    assert onboarding[0].props == {"step": "brief"}


def test_summary_sin_propietario_configurado_es_403_fail_closed(make_client):
    client = make_client(user_id=OWNER, owner=None)
    response = client.get("/api/product-metrics/summary")
    assert response.status_code == 403


def test_summary_usuario_no_propietario_es_403(make_client):
    client = make_client(user_id="user-1", owner=OWNER)
    response = client.get("/api/product-metrics/summary")
    assert response.status_code == 403
    assert response.json()["detail"] == "solo el propietario"


def test_summary_sin_identidad_es_403(make_client):
    client = make_client(user_id=None, owner=OWNER)
    assert client.get("/api/product-metrics/summary").status_code == 403


def test_summary_propietario_ve_agregado_cross_tenant(make_client, sessions):
    # Dos actores de tenants distintos activan hoy; un tercero solo abre.
    for user_id, tenant_id in (("user-1", 1), ("user-2", 2)):
        client = make_client(user_id=user_id, tenant_id=tenant_id)
        assert (
            client.post(
                "/api/product-metrics/events",
                json={"event": "portfolio_reconciled", "props": {"method": "import"}},
            ).status_code
            == 201
        )
        assert (
            client.post(
                "/api/product-metrics/events", json={"event": "thesis_published"}
            ).status_code
            == 201
        )
    client = make_client(user_id="user-3", tenant_id=2)
    assert (
        client.post(
            "/api/product-metrics/events",
            json={"event": "app_opened", "props": {"surface": "cartera"}},
        ).status_code
        == 201
    )

    owner_client = make_client(user_id=OWNER, tenant_id=1)
    response = owner_client.get("/api/product-metrics/summary")
    assert response.status_code == 200
    body = response.json()
    assert body["actors_total"] == 3
    assert body["dau"] == 3
    assert body["mau"] == 3
    assert body["activation"]["activated"] == 2
    assert body["activation"]["funnel_first_time"] == {
        "portfolio_reconciled": 2,
        "thesis_published": 2,
    }
    assert body["onboarding_funnel_first_time"]["cartera"] == 2
    assert body["onboarding_funnel_first_time"]["tesis"] == 2
    # El agregado nunca expone identidades en claro.
    assert "user-1" not in response.text
    assert "user-2" not in response.text
