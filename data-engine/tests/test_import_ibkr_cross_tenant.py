"""Bateria 2 (importadores y settings/IBKR): aislamiento entre tenants a nivel de ruta.

- POST /api/portfolio/import/commit: A y B importan el MISMO lote; la dedup
  por external_id es por tenant, asi que cada uno debe recibir SU copia
  (si la dedup fuese global, B recibiria imported_count=0 y su cartera
  quedaria vacia: fuga funcional). Y las operaciones de B no aparecen en A.
- POST /api/portfolio/import/ibkr/xml: la puerta de propietario Flex es
  explicita (ibkr_flex_tenant_id): B recibe 403 aunque firme bien; A (el
  propietario) importa y las patas quedan solo en A.
- PUT/DELETE/POST /api/settings/ibkr: B no puede conectar (sin cifrado o sin
  red: 4xx/503), desconectar ni sincronizar la conexion de A; la fila de A
  (token cifrado incluido) queda intacta.

Mutante nombrado muerto: `ibkr_connection_service.connection()` sin el where
de tenant y con `include_all_tenants=True` -> B desconecta la conexion de
otro tenant y las sondas 5/6 caen. Verificado en rojo aislado y en bateria
completa (con residuo de tests anteriores en la base).

Nota medida: en el importador, quitar `*tenant_filters(db, Transaction)` de
_legs_in_portfolio/_legs_in_tenant NO abre la lectura cruzada: el criterio
ORM de TenantOwned sigue scoping (defensa en profundidad confirmada, la
sonda 1 sigue verde). La dedup es por cartera, asi que un salto de B por la
pata de A no es alcanzable con un mutante de una linea realista.
"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

import main
from app.api.routes import portfolio as portfolio_module
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import IBKRConnection, Tenant
from app.models.entities import Company, Transaction
from tests.auth_helpers import auth_settings, signed_request
from tests.test_cross_tenant_probes import _no_network

SECRET = "import-ibkr-xtenant-secret-with-at-least-32-chars"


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

    def call(tenant: str, method: str, path: str, json_body=None, params=None):
        return signed_request(
            client,
            SECRET,
            f"{tenant}-{suffix}",
            f"user-{tenant}-{suffix}",
            method,
            path,
            json_body=json_body,
            params=params,
        )

    for who in ("a", "b"):
        assert call(who, "GET", "/api/alerts/rules").status_code == 200

    ticker = f"IM{suffix.upper()}"
    with SessionLocal() as db:
        tenant_a = db.scalar(select(Tenant).where(Tenant.external_id == f"a-{suffix}"))
        tenant_b = db.scalar(select(Tenant).where(Tenant.external_id == f"b-{suffix}"))
        assert tenant_a is not None and tenant_b is not None
        db.add(
            Company(
                ticker=ticker,
                name="Import X Co",
                currency="EUR",
                exchange="TEST",
                sector="Tech",
                industry="Test",
                company_type="standard",
                valuation_model="standard_dcf",
            )
        )
        db.commit()
        ids = {"tenant_a": tenant_a.id, "tenant_b": tenant_b.id}
    return call, ids, ticker


def _count(model, tenant_pk: int) -> int:
    db = SessionLocal()
    db.info["tenant_id"] = tenant_pk
    try:
        return db.scalar(select(func.count()).select_from(model))
    finally:
        db.close()


def _batch(ticker: str) -> dict:
    return {
        "transactions": [
            {
                "row_number": 2,
                "ticker": ticker,
                "date": "2026-10-29",
                "action": "buy",
                "quantity": 3,
                "price": 50,
                "fees": 1,
                "currency": "EUR",
            }
        ],
        "source_filename": "extracto.csv",
    }


def _seed_ibkr_connection(tenant_pk: int) -> int:
    db = SessionLocal()
    db.info["tenant_id"] = tenant_pk
    try:
        row = IBKRConnection(
            query_id="qA",
            account_id="UA",
            enabled=True,
            token_ciphertext=b"cifrado-de-A",
            revision=1,
            status="connected",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id
    finally:
        db.close()


def _snapshot_connections() -> dict:
    """Todas las IBKRConnection (bypass de tenant), para comparar antes/despues.

    init_db no limpia la base entre tests: quedan conexiones de tests
    anteriores. Comparar el estado global (no solo la fila de ESTE test) es
    lo que hace a la sonda determinista bajo cualquier mutante: si B toca
    cualquier conexion ajena, el snapshot cambia y la sonda cae.
    """
    db = SessionLocal()
    try:
        rows = db.scalars(select(IBKRConnection).execution_options(include_all_tenants=True)).all()
        return {r.id: (r.enabled, r.token_ciphertext, r.revision, r.status, r.tenant_id) for r in rows}
    finally:
        db.close()


# 1. El MISMO lote lo importan A y B: cada uno recibe su copia (dedup por
# tenant), y nada de B aparece en A.
def test_import_commit_misma_pata_cada_tenant_la_suya(world):
    call, ids, ticker = world
    res_a = call("a", "POST", "/api/portfolio/import/commit", json_body=_batch(ticker))
    assert res_a.status_code == 200, res_a.text
    assert res_a.json()["imported_count"] == 1

    res_b = call("b", "POST", "/api/portfolio/import/commit", json_body=_batch(ticker))
    assert res_b.status_code == 200, res_b.text
    assert res_b.json()["imported_count"] == 1, (
        "la dedup ha visto la pata de A y ha saltado la de B: fuga funcional"
    )

    assert _count(Transaction, ids["tenant_a"]) == 1
    assert _count(Transaction, ids["tenant_b"]) == 1


# 2. Reimportar en el MISMO tenant si deduplica (control de que la dedup
# existe y el imported_count=1 de B no es dedup rota).
def test_import_commit_reimport_en_a_deduplica(world):
    call, ids, ticker = world
    assert call("a", "POST", "/api/portfolio/import/commit", json_body=_batch(ticker)).status_code == 200
    res = call("a", "POST", "/api/portfolio/import/commit", json_body=_batch(ticker))
    assert res.status_code == 200, res.text
    assert res.json()["imported_count"] == 0
    assert res.json()["duplicates_skipped"] == 1
    assert _count(Transaction, ids["tenant_a"]) == 1


# 3. Puerta Flex: B (no propietario) recibe 403; A importa y las patas solo en A.
def test_ibkr_xml_solo_el_tenant_propietario(world, monkeypatch):
    call, ids, ticker = world
    monkeypatch.setattr(
        portfolio_module,
        "get_settings",
        lambda: SimpleNamespace(ibkr_flex_tenant_id=ids["tenant_a"], ibkr_flex_account_id="U1"),
    )
    day = date.today().isoformat()
    xml = (
        '<FlexQueryResponse><FlexStatements><FlexStatement accountId="U1" '
        f'toDate="{day}"><Trade symbol="AAPL" tradeID="X1" buySell="BUY" '
        f'quantity="1" tradePrice="10" tradeDate="{day}" currency="USD"/>'
        "</FlexStatement></FlexStatements></FlexQueryResponse>"
    )

    res_b = call("b", "POST", "/api/portfolio/import/ibkr/xml", json_body={"xml": xml})
    assert res_b.status_code == 403, res_b.text

    res_a = call("a", "POST", "/api/portfolio/import/ibkr/xml", json_body={"xml": xml})
    assert res_a.status_code == 200, res_a.text

    assert _count(Transaction, ids["tenant_a"]) == 1
    assert _count(Transaction, ids["tenant_b"]) == 0


# 4. B intenta conectar IBKR: nunca 2xx y ninguna conexion cambia.
def test_put_settings_ibkr_de_b_no_toca_la_conexion_de_a(world):
    call, ids, _ticker = world
    _seed_ibkr_connection(ids["tenant_a"])
    antes = _snapshot_connections()
    res = call(
        "b",
        "PUT",
        "/api/settings/ibkr",
        json_body={"token": "token-falso-de-b", "query_id": "123456"},
    )
    assert res.status_code in (400, 422, 503), res.text
    assert _snapshot_connections() == antes
    assert _count(IBKRConnection, ids["tenant_b"]) == 0


# 5. B "desconecta": no tiene conexion propia y ninguna ajena cambia.
def test_delete_settings_ibkr_de_b_no_toca_la_conexion_de_a(world):
    call, ids, _ticker = world
    _seed_ibkr_connection(ids["tenant_a"])
    antes = _snapshot_connections()
    res = call("b", "DELETE", "/api/settings/ibkr")
    assert res.status_code == 200, res.text
    assert res.json()["connected"] is False
    assert _snapshot_connections() == antes


# 6. B sincroniza sin conexion: 422 y ninguna ajena cambia.
def test_sync_ibkr_de_b_422_y_la_de_a_intacta(world):
    call, ids, _ticker = world
    _seed_ibkr_connection(ids["tenant_a"])
    antes = _snapshot_connections()
    res = call("b", "POST", "/api/settings/ibkr/sync")
    assert res.status_code == 422, res.text
    assert _snapshot_connections() == antes
