"""Patrimonio manual (deuda/inmuebles/cripto): declarado, no verificado.

La deuda resta, las divisas no se suman entre si sin tipo de cambio y nada
de esto se disfraza de precio en vivo: source=manual, verified=False y la
fecha declarada viajan siempre en el wire.
"""

from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Tenant
from app.schemas.api import ManualNetWorthOut
from tests.auth_helpers import auth_settings, signed_request

SECRET = "manual-net-worth-test-secret"  # noqa: S105 - secreto de test


def _client(monkeypatch) -> tuple[TestClient, str, str]:
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET),
    )
    init_db()
    tenant_ext = f"manual-net-worth-{uuid4().hex[:8]}"
    db = SessionLocal()
    db.add(Tenant(external_id=tenant_ext, name="Manual net worth test"))
    db.commit()
    db.close()
    return TestClient(main.app), tenant_ext, "manual-net-worth-user"


def _create(client, tenant, user, body):
    return signed_request(
        client, SECRET, tenant, user, "POST", "/api/portfolio/net-worth-manual",
        json_body=body,
    )


def test_empty_is_empty_not_zero_net_worth(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    res = signed_request(
        client, SECRET, tenant, user, "GET", "/api/portfolio/net-worth-manual"
    )
    assert res.status_code == 200, res.text
    payload = res.json()
    ManualNetWorthOut.model_validate(payload)
    assert payload == {
        "items": [],
        "totals_by_currency": [],
        "source": "manual",
        "verified": False,
    }


def test_debt_subtracts_and_currencies_are_not_mixed(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    for body in (
        {"kind": "real_estate", "label": "Piso", "currency": "EUR",
         "amount": 300000, "as_of": "2026-11-30"},
        {"kind": "debt", "label": "Hipoteca", "currency": "EUR",
         "amount": 180000.50, "as_of": "2026-11-30"},
        {"kind": "crypto", "label": "BTC en frio", "currency": "EUR",
         "amount": 10000, "quantity": 0.25, "symbol": "btc",
         "as_of": "2026-11-15"},
        {"kind": "debt", "label": "Prestamo USD", "currency": "USD",
         "amount": 5000, "as_of": "2026-11-01"},
    ):
        res = _create(client, tenant, user, body)
        assert res.status_code == 201, res.text
        row = res.json()
        assert row["source"] == "manual"
        assert row["verified"] is False

    res = signed_request(
        client, SECRET, tenant, user, "GET", "/api/portfolio/net-worth-manual"
    )
    assert res.status_code == 200, res.text
    payload = res.json()
    ManualNetWorthOut.model_validate(payload)
    assert len(payload["items"]) == 4
    crypto = next(i for i in payload["items"] if i["kind"] == "crypto")
    assert crypto["symbol"] == "BTC"
    assert crypto["quantity"] == 0.25
    # EUR y USD nunca se suman sin tipo de cambio: dos totales, no uno.
    assert payload["totals_by_currency"] == [
        {"currency": "EUR", "assets": 310000.0, "debts": 180000.5,
         "net": 129999.5, "item_count": 3, "oldest_as_of": "2026-11-15"},
        {"currency": "USD", "assets": 0.0, "debts": 5000.0, "net": -5000.0,
         "item_count": 1, "oldest_as_of": "2026-11-01"},
    ]


def test_update_and_delete_round_trip(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    created = _create(client, tenant, user, {
        "kind": "debt", "label": "Hipoteca", "currency": "EUR",
        "amount": 100000, "as_of": "2026-11-30",
    })
    assert created.status_code == 201, created.text
    item_id = created.json()["id"]

    updated = signed_request(
        client, SECRET, tenant, user, "PUT",
        f"/api/portfolio/net-worth-manual/{item_id}",
        json_body={"kind": "debt", "label": "Hipoteca", "currency": "EUR",
                   "amount": 99000, "as_of": "2026-12-01"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["amount"] == 99000.0
    assert updated.json()["as_of"] == "2026-12-01"

    deleted = signed_request(
        client, SECRET, tenant, user, "DELETE",
        f"/api/portfolio/net-worth-manual/{item_id}",
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {"deleted": True, "id": item_id}

    again = signed_request(
        client, SECRET, tenant, user, "DELETE",
        f"/api/portfolio/net-worth-manual/{item_id}",
    )
    assert again.status_code == 404, again.text


def test_validation_rejects_dishonest_or_ambiguous_rows(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    base = {"kind": "debt", "label": "Hipoteca", "currency": "EUR",
            "amount": 1000, "as_of": "2026-11-30"}
    for body in (
        {**base, "amount": -1000},                    # el signo lo pone kind
        {**base, "amount": 1000.001},                 # centimos, sin redondeo
        {**base, "as_of": "2099-01-01"},              # fecha futura
        {**base, "label": "   "},                     # etiqueta vacia
        {**base, "currency": "EURO"},                 # no es codigo ISO
        {**base, "quantity": 2, "symbol": "BTC"},     # cantidad solo cripto
        {"kind": "crypto", "label": "BTC", "currency": "EUR",
         "amount": 1000, "quantity": 0.5},            # cantidad sin simbolo
        {"kind": "crypto", "label": "BTC", "currency": "EUR",
         "amount": 1000, "quantity": 0, "symbol": "BTC"},
        {**base, "kind": "cash"},                     # la caja ya tiene su sitio
    ):
        res = _create(client, tenant, user, body)
        assert res.status_code == 422, (body, res.text)


def test_other_tenant_cannot_see_or_touch_items(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    created = _create(client, tenant, user, {
        "kind": "real_estate", "label": "Piso", "currency": "EUR",
        "amount": 300000, "as_of": "2026-11-30",
    })
    assert created.status_code == 201, created.text
    item_id = created.json()["id"]

    other_ext = f"manual-net-worth-other-{uuid4().hex[:8]}"
    db = SessionLocal()
    db.add(Tenant(external_id=other_ext, name="Other tenant"))
    db.commit()
    db.close()

    listing = signed_request(
        client, SECRET, other_ext, "other-user", "GET",
        "/api/portfolio/net-worth-manual",
    )
    assert listing.status_code == 200, listing.text
    assert listing.json()["items"] == []

    for method, body in (
        ("PUT", {"kind": "debt", "label": "X", "currency": "EUR", "amount": 1}),
        ("DELETE", None),
    ):
        res = signed_request(
            client, SECRET, other_ext, "other-user", method,
            f"/api/portfolio/net-worth-manual/{item_id}", json_body=body,
        )
        assert res.status_code == 404, (method, res.text)


def test_wealth_personal_net_worth_includes_declared_manual() -> None:
    """El patrimonio personal suma lo manual declarado; el financiero, no."""
    from datetime import date
    from decimal import Decimal

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.models.entities import Base, CashBalance, ManualNetWorthItem
    from app.services.portfolio_wealth_service import PortfolioWealthService

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(CashBalance(currency="EUR", balance=Decimal("500"),
                           settled_cash=Decimal("500"), source="manual",
                           as_of=date.today()))
        # Sin partidas manuales: SIN_DATOS, no cero, y sin total personal.
        wealth = PortfolioWealthService().build(db)["wealth"]
        assert wealth["other_assets"] == "SIN_DATOS"
        assert wealth["other_liabilities"] == "SIN_DATOS"
        assert wealth["personal_net_worth_base"] is None

        db.add_all([
            ManualNetWorthItem(kind="real_estate", label="Piso", currency="EUR",
                               amount=Decimal("300000"), as_of=date.today()),
            ManualNetWorthItem(kind="debt", label="Hipoteca", currency="EUR",
                               amount=Decimal("180000"), as_of=date.today()),
            ManualNetWorthItem(kind="crypto", label="BTC", currency="EUR",
                               amount=Decimal("10000"), quantity=Decimal("0.25"),
                               symbol="BTC", as_of=date.today()),
        ])
        db.commit()
        wealth = PortfolioWealthService().build(db)["wealth"]
        assert wealth["net_worth_base"] == 500.0  # financiero: solo caja
        assert wealth["manual_assets_base"] == 310000.0
        assert wealth["manual_debts_base"] == 180000.0
        assert wealth["manual_net_base"] == 130000.0
        assert wealth["personal_net_worth_base"] == 130500.0
        assert wealth["other_assets"] == 310000.0
        assert wealth["other_liabilities"] == 180000.0
        assert "sin verificar" in wealth["note"]
