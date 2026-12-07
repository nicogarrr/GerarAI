"""Bateria 2: escrituras de cartera y alertas entre tenants, a nivel de ruta.

Las rutas de cartera cargan por id (db.get) o por ticker del catalogo
COMPARTIDO (Company no es TenantOwned); la barrera entre la cartera del
tenant A y las manos del tenant B es el criteria de sesion (y los
tenant_filters explicitos). Los tests de rutas existentes son de un solo
tenant y los tests de modelo no ejercitan la ruta: una relajacion del
criteria aqui dejaria editar/borrar operaciones ajenas, liquidar posiciones
ajenas o mover precios manuales ajenos con un 200.

Para cada sonda: B recibe 404 (nunca 2xx) y el recurso de A queda intacto
en BD. Controles del mismo tenant: B SI escribe en lo suyo (caja,
configuracion, add) sin que aparezca nada en la cartera de A.

Mutante nombrado: `db.get(Transaction, id, execution_options=
{"include_all_tenants": True})` en update/delete_transaction -> las sondas
1 y 2 caen (B edita y borra la operacion de A). Verificado aplicandolo.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Tenant
from app.models.entities import (
    AlertRule,
    CashBalance,
    Company,
    Portfolio,
    Position,
    PushPreference,
    ResearchAlert,
    Transaction,
)
from tests.auth_helpers import auth_settings, signed_request
from tests.test_cross_tenant_probes import _no_network

SECRET = "portfolio-write-xtenant-secret-with-at-least-32-chars"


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

    ticker = f"PW{suffix.upper()}"
    with SessionLocal() as db:
        tenant_a = db.scalar(select(Tenant).where(Tenant.external_id == f"a-{suffix}"))
        assert tenant_a is not None
        company = Company(
            ticker=ticker,
            name="PW Co",
            currency="USD",
            exchange="NASDAQ",
            sector="Tech",
            industry="Test",
            company_type="standard",
            valuation_model="standard_dcf",
        )
        db.add(company)
        db.flush()
        db.info["tenant_id"] = tenant_a.id
        tx = Transaction(
            company_id=company.id,
            action="buy",
            trade_date=date(2026, 1, 15),
            quantity=Decimal("10"),
            price=Decimal("100"),
            fees=Decimal("0"),
            currency="USD",
        )
        position = Position(
            company_id=company.id,
            quantity=Decimal("10"),
            average_cost=Decimal("100"),
            market_price=Decimal("100"),
            currency="USD",
        )
        cash = CashBalance(
            currency="USD",
            balance=Decimal("5000"),
            settled_cash=Decimal("5000"),
            interest_rate=Decimal("0"),
            source="manual",
            as_of=date(2026, 1, 15),
        )
        portfolio = Portfolio(name="Cartera de A", base_currency="USD")
        rule = AlertRule(
            company_id=company.id,
            name="Regla privada de A",
            rule_type="price_below",
            active=True,
        )
        pref = PushPreference(
            tenant_id=tenant_a.id,
            user_id=f"user-a-{suffix}",
            event_type="earnings",
            enabled=True,
        )
        db.add_all([tx, position, cash, portfolio, rule, pref])
        db.commit()
        ids = {
            "tx": tx.id,
            "position": position.id,
            "cash": cash.id,
            "portfolio": portfolio.id,
            "rule": rule.id,
            "pref": pref.id,
            "company": company.id,
            "tenant_a": tenant_a.id,
        }
    return call, ids, ticker


def _row(model, row_id: int, tenant_pk: int):
    db = SessionLocal()
    db.info["tenant_id"] = tenant_pk
    try:
        return db.get(model, row_id)
    finally:
        db.close()


def _count(model, tenant_pk: int) -> int:
    db = SessionLocal()
    db.info["tenant_id"] = tenant_pk
    try:
        return db.scalar(select(func.count()).select_from(model))
    finally:
        db.close()


# 1. Editar la operacion de A por id: 404 y fila intacta.
def test_put_transaction_ajena_404_e_intacta(world):
    call, ids, ticker = world
    res = call(
        "b",
        "PUT",
        f"/api/portfolio/transactions/{ids['tx']}",
        json_body={
            "ticker": ticker,
            "action": "buy",
            "quantity": "999",
            "price": "1",
            "trade_date": "2026-02-01",
        },
    )
    assert res.status_code == 404, res.text
    row = _row(Transaction, ids["tx"], ids["tenant_a"])
    assert row is not None
    assert row.quantity == Decimal("10") and row.price == Decimal("100")


# 2. Borrar la operacion de A por id: 404 y fila intacta.
def test_delete_transaction_ajena_404_e_intacta(world):
    call, ids, _ticker = world
    res = call("b", "DELETE", f"/api/portfolio/transactions/{ids['tx']}")
    assert res.status_code == 404, res.text
    assert _row(Transaction, ids["tx"], ids["tenant_a"]) is not None


# 3. Liquidar la posicion de A por ticker compartido: 404 y posicion intacta.
def test_delete_holding_ajeno_404_e_intacto(world):
    call, ids, ticker = world
    res = call("b", "DELETE", f"/api/portfolio/holdings/{ticker}")
    assert res.status_code == 404, res.text
    row = _row(Position, ids["position"], ids["tenant_a"])
    assert row is not None and row.quantity == Decimal("10")


# 4. Mover el precio manual de A por ticker compartido: 404 y precio intacto.
def test_patch_price_ajeno_404_e_intacto(world):
    call, ids, ticker = world
    res = call(
        "b",
        "PATCH",
        "/api/portfolio/prices",
        json_body={"ticker": ticker, "price": "999"},
    )
    assert res.status_code == 404, res.text
    row = _row(Position, ids["position"], ids["tenant_a"])
    assert row is not None and row.market_price == Decimal("100")


# 5. Control: B fija SU caja; la de A no cambia ni le aparece la divisa de B.
def test_put_cash_escribe_en_lo_suyo(world):
    call, ids, _ticker = world
    res = call(
        "b",
        "PUT",
        "/api/portfolio/cash",
        json_body={"currency": "EUR", "balance": "123"},
    )
    assert res.status_code == 200, res.text
    row = _row(CashBalance, ids["cash"], ids["tenant_a"])
    assert row is not None and row.balance == Decimal("5000")
    db = SessionLocal()
    db.info["tenant_id"] = ids["tenant_a"]
    try:
        assert (
            db.scalar(select(func.count()).select_from(CashBalance).where(CashBalance.currency == "EUR")) == 0
        )
    finally:
        db.close()


# 6. Control: B cambia SU divisa base; la cartera de A sigue en USD.
def test_put_configuration_escribe_en_lo_suyo(world):
    call, ids, _ticker = world
    res = call(
        "b",
        "PUT",
        "/api/portfolio/configuration",
        json_body={"base_currency": "EUR"},
    )
    assert res.status_code == 200, res.text
    row = _row(Portfolio, ids["portfolio"], ids["tenant_a"])
    assert row is not None and row.base_currency == "USD"


# 7. Control: B compra el MISMO ticker compartido; la posicion de A no se
# mueve ni le aparecen operaciones de B.
def test_post_add_mismo_ticker_no_contamina_a_a(world):
    call, ids, ticker = world
    res = call(
        "b",
        "POST",
        "/api/portfolio/add",
        json_body={
            "ticker": ticker,
            "action": "buy",
            "quantity": "1",
            "price": "1",
            "trade_date": "2026-02-02",
        },
    )
    assert res.status_code == 201, res.text
    row = _row(Position, ids["position"], ids["tenant_a"])
    assert row is not None and row.quantity == Decimal("10")
    assert _count(Transaction, ids["tenant_a"]) == 1


# 8. Preferencias push: B desactiva SU evento; la preferencia de A intacta.
def test_push_preference_ajena_intacta(world):
    call, ids, _ticker = world
    res = call(
        "b",
        "PUT",
        "/api/alerts/push/preferences/earnings",
        json_body={"enabled": False},
    )
    assert res.status_code == 200, res.text
    row = _row(PushPreference, ids["pref"], ids["tenant_a"])
    assert row is not None and row.enabled is True


# 9. Evaluar reglas como B: no evalua las de A (0 evaluadas) ni crea
# alertas en el tenant A.
def test_evaluate_rules_no_toca_las_de_a(world):
    call, ids, _ticker = world
    res = call("b", "POST", "/api/alerts/rules/evaluate")
    assert res.status_code == 200, res.text
    assert res.json()["evaluated"] == 0
    rule = _row(AlertRule, ids["rule"], ids["tenant_a"])
    assert rule is not None and rule.active is True
    assert _count(ResearchAlert, ids["tenant_a"]) == 0
