"""POST /api/portfolio/import/commit con response_model.

Forma medida contra TransactionImportService.commit_import: exito -> 5
claves siempre (success/message/imported_count/duplicates_skipped/
import_batch); errores -> 400. Reimportar el mismo lote omite duplicados
(lote estable por contenido). Servicio real, sin mock.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Company, ProductEvent, Tenant, Transaction
from app.schemas.api import PortfolioImportCommitOut
from tests.auth_helpers import auth_settings, signed_request

SECRET = "portfolio-import-commit-secret--"


def _client(monkeypatch) -> tuple[TestClient, str, str]:
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET),
    )
    init_db()
    tenant_ext = f"portfolio-import-commit-{uuid4().hex[:8]}"
    db = SessionLocal()
    db.add(Tenant(external_id=tenant_ext, name="Portfolio import commit test"))
    db.commit()
    db.close()
    return TestClient(main.app), tenant_ext, "portfolio-import-commit-user"


def _seed_company(tenant_ext: str) -> str:
    db = SessionLocal()
    tenant_row = db.query(Tenant).filter(Tenant.external_id == tenant_ext).one()
    db.info["tenant_id"] = tenant_row.id
    ticker = f"IMP{uuid4().hex[:4].upper()}"
    db.add(Company(
        ticker=ticker, name="Import commit test co", exchange="TEST",
        currency="EUR", company_type="stock", valuation_model="dcf",
    ))
    db.commit()
    db.close()
    return ticker


def test_commit_wire_and_reimport_dedup(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    ticker = _seed_company(tenant)
    body = {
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

    res = signed_request(
        client, SECRET, tenant, user, "POST", "/api/portfolio/import/commit",
        json_body=body,
    )

    assert res.status_code == 200, res.text
    payload = res.json()
    PortfolioImportCommitOut.model_validate(payload)
    # Las 5 claves del exito, ni una mas ni una menos.
    assert set(payload) == {
        "success",
        "message",
        "imported_count",
        "duplicates_skipped",
        "import_batch",
    }
    assert payload["success"] is True
    assert payload["imported_count"] == 1
    assert payload["duplicates_skipped"] == 0
    assert payload["import_batch"].startswith("csv-")

    # Reimportar con la fila desplazada (2 -> 3): mismo batch e identidad, pata
    # omitida como duplicada.
    body["transactions"][0]["row_number"] = 3
    res2 = signed_request(
        client, SECRET, tenant, user, "POST", "/api/portfolio/import/commit",
        json_body=body,
    )
    assert res2.status_code == 200, res2.text
    payload2 = res2.json()
    PortfolioImportCommitOut.model_validate(payload2)
    assert payload2["import_batch"] == payload["import_batch"]
    assert payload2["imported_count"] == 0
    assert payload2["duplicates_skipped"] == 1

    # Activacion 1.000 MAU: el primer commit emite portfolio_reconciled y
    # la reimportacion sin cambios no duplica el evento.
    from app.services.product_metrics import actor_key

    db = SessionLocal()
    try:
        rows = (
            db.query(ProductEvent)
            .filter(
                ProductEvent.actor_key == actor_key(user),
                ProductEvent.event == "portfolio_reconciled",
            )
            .all()
        )
        assert len(rows) == 1
        assert rows[0].props == {"method": "import"}
        for row in rows:
            db.delete(row)
        db.commit()
    finally:
        db.close()


@pytest.mark.parametrize("external_ref", [None, "degiro:trade-42"])
def test_reimport_identical_buys_after_deleting_first_occurrence(monkeypatch, external_ref) -> None:
    client, tenant, _ = _client(monkeypatch)
    user = f"reimport-{uuid4().hex[:8]}"
    ticker = _seed_company(tenant)
    trade = {
        "ticker": ticker, "date": "2026-10-29", "action": "buy", "quantity": 3,
        "price": 50, "fees": 1, "currency": "EUR", "external_ref": external_ref,
    }

    def commit(count: int) -> tuple[int, int]:
        result = signed_request(
            client, SECRET, tenant, user, "POST", "/api/portfolio/import/commit",
            json_body={"transactions": [{**trade, "row_number": i + 2} for i in range(count)]},
        )
        assert result.status_code == 200, result.text
        return result.json()["imported_count"], result.json()["duplicates_skipped"]

    def legs() -> dict[int, str | None]:
        with SessionLocal() as db:
            db.info["tenant_id"] = db.query(Tenant).filter(Tenant.external_id == tenant).one().id
            return {tx.id: tx.external_id for tx in db.query(Transaction).order_by(Transaction.id)}

    assert commit(2) == (2, 0)
    first, survivor = legs().items()
    removed = signed_request(
        client, SECRET, tenant, user, "DELETE", f"/api/portfolio/transactions/{first[0]}",
    )
    assert removed.status_code == 204, removed.text
    assert commit(3) == (2, 1)
    restored = legs()
    assert None not in restored.values()
    assert len(restored) == len(set(restored.values())) == 3
    assert restored[survivor[0]] == survivor[1]
    assert commit(3) == (0, 3)
    assert legs() == restored
    positions = signed_request(client, SECRET, tenant, user, "GET", "/api/portfolio/positions")
    assert positions.status_code == 200, positions.text
    assert [(row["ticker"], row["quantity"]) for row in positions.json()["items"]] == [(ticker, 9)]
