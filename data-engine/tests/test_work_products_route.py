"""POST /api/work-products/generate: el handler de la ruta, no el servicio.

El servicio tiene sus propios tests; aqui se fija el contrato HTTP:

- ticker desconocido -> 404 fijo (sin filtrar si existe otra empresa parecida);
- el ticker se normaliza a mayusculas antes de buscar;
- ValueError del servicio -> 404 solo si es "unknown ticker" (comparacion en
  minusculas); cualquier otro -> 400 generico con referencia logueada, sin
  filtrar el mensaje interno;
- excepcion inesperada -> 500 generico con referencia logueada;
- el schema valida product_type, longitud del ticker y 1 <= years <= 20;
- aislamiento: un claim contradicho de OTRO tenant nunca aparece en el memo.
"""

from __future__ import annotations

import re
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Company, Tenant
from app.models.entities import Claim
from app.services.work_product_service import WorkProductService
from tests.auth_helpers import auth_settings, signed_request

SECRET = "work-products-route-test-secret-32-chars"
PATH = "/api/work-products/generate"


def _client(monkeypatch) -> tuple[TestClient, str, str]:
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET),
    )
    init_db()
    tenant_ext = f"wp-{uuid4().hex[:12]}"
    db = SessionLocal()
    tenant = Tenant(external_id=tenant_ext, name="Work products route test")
    db.add(tenant)
    db.commit()
    db.close()
    return TestClient(main.app, raise_server_exceptions=False), tenant_ext, "wp-user"


def _post(client, tenant, payload):
    return signed_request(client, SECRET, tenant, "wp-user", "POST", PATH, json_body=payload)


def _make_company(ticker: str) -> None:
    db = SessionLocal()
    db.add(
        Company(
            ticker=ticker,
            name="Memo Co",
            exchange="TEST",
            currency="USD",
            sector="Industrials",
            industry="Equipment",
            company_type="standard",
            valuation_model="standard_dcf",
            special_sources=[],
            special_risks=[],
            factor_tags=[],
        )
    )
    db.commit()
    db.close()


def test_unknown_ticker_is_a_plain_404(monkeypatch) -> None:
    client, tenant, _ = _client(monkeypatch)
    res = _post(client, tenant, {"product_type": "one_page_memo", "ticker": f"NOPE{uuid4().hex[:6].upper()}"})
    assert res.status_code == 404, res.text
    assert res.json() == {"detail": "Company not found"}


def test_lowercase_ticker_is_normalised_and_generates(monkeypatch) -> None:
    client, tenant, _ = _client(monkeypatch)
    ticker = f"WP{uuid4().hex[:6].upper()}"
    _make_company(ticker)
    res = _post(client, tenant, {"product_type": "one_page_memo", "ticker": ticker.lower()})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["ticker"] == ticker
    assert body["product_type"] == "one_page_memo"
    assert body["sections"]["company"]["ticker"] == ticker


def test_portfolio_review_without_ticker_or_company(monkeypatch) -> None:
    client, tenant, _ = _client(monkeypatch)
    res = _post(client, tenant, {"product_type": "portfolio_review"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["ticker"] is None
    assert "portfolio_intelligence" in body["sections"]


def test_service_unknown_ticker_value_error_maps_to_404(monkeypatch) -> None:
    client, tenant, _ = _client(monkeypatch)

    def _raise(self, db, **kwargs):
        raise ValueError("UNKNOWN TICKER XYZ")  # mayusculas: la comparacion es case-insensitive

    monkeypatch.setattr(WorkProductService, "generate", _raise)
    res = _post(client, tenant, {"product_type": "portfolio_review"})
    assert res.status_code == 404, res.text
    assert res.json() == {"detail": "Company not found"}


def test_service_value_error_maps_to_400_with_ref_and_no_internals(monkeypatch, caplog) -> None:
    client, tenant, _ = _client(monkeypatch)

    def _raise(self, db, **kwargs):
        raise ValueError("detalle interno que no debe filtrarse")

    monkeypatch.setattr(WorkProductService, "generate", _raise)
    with caplog.at_level("ERROR", logger="app.api.routes.work_products"):
        res = _post(client, tenant, {"product_type": "portfolio_review"})
    assert res.status_code == 400, res.text
    detail = res.json()["detail"]
    match = re.fullmatch(r"Work product generation failed \(ref ([0-9a-f]{8})\)", detail)
    assert match, detail
    assert "detalle interno" not in detail
    assert match.group(1) in caplog.text


def test_unexpected_error_maps_to_500_with_ref_and_no_internals(monkeypatch, caplog) -> None:
    client, tenant, _ = _client(monkeypatch)

    def _raise(self, db, **kwargs):
        raise RuntimeError("kaboom interno")

    monkeypatch.setattr(WorkProductService, "generate", _raise)
    with caplog.at_level("ERROR", logger="app.api.routes.work_products"):
        res = _post(client, tenant, {"product_type": "portfolio_review"})
    assert res.status_code == 500, res.text
    detail = res.json()["detail"]
    match = re.fullmatch(r"Work product generation failed \(ref ([0-9a-f]{8})\)", detail)
    assert match, detail
    assert "kaboom" not in detail
    assert match.group(1) in caplog.text


@pytest.mark.parametrize("years", [0, 21, -3])
def test_years_out_of_bounds_is_422(monkeypatch, years: int) -> None:
    client, tenant, _ = _client(monkeypatch)
    res = _post(client, tenant, {"product_type": "portfolio_review", "years": years})
    assert res.status_code == 422, res.text


@pytest.mark.parametrize("years", [1, 20])
def test_years_at_bounds_are_accepted(monkeypatch, years: int) -> None:
    client, tenant, _ = _client(monkeypatch)
    res = _post(client, tenant, {"product_type": "portfolio_review", "years": years})
    assert res.status_code == 200, res.text


def test_invalid_product_type_is_422(monkeypatch) -> None:
    client, tenant, _ = _client(monkeypatch)
    res = _post(client, tenant, {"product_type": "resumen_magico"})
    assert res.status_code == 422, res.text


def test_ticker_over_max_length_is_422(monkeypatch) -> None:
    client, tenant, _ = _client(monkeypatch)
    res = _post(client, tenant, {"product_type": "one_page_memo", "ticker": "A" * 21})
    assert res.status_code == 422, res.text


def test_claims_from_other_tenants_never_leak_into_the_memo(monkeypatch) -> None:
    client, tenant_ext, _ = _client(monkeypatch)
    ticker = f"WP{uuid4().hex[:6].upper()}"
    _make_company(ticker)

    db = SessionLocal()
    tenant_a = db.query(Tenant).filter_by(external_id=tenant_ext).one()
    tenant_b = Tenant(external_id=f"wp-{uuid4().hex[:12]}", name="Otro tenant")
    db.add(tenant_b)
    db.flush()
    company = db.query(Company).filter_by(ticker=ticker).one()
    db.add_all(
        [
            Claim(
                tenant_id=tenant_a.id,
                company_id=company.id,
                statement="Riesgo propio del tenant A visible en su memo",
                status="contradicted",
            ),
            Claim(
                tenant_id=tenant_b.id,
                company_id=company.id,
                statement="SECRETO-DEL-TENANT-B que jamas debe aparecer",
                status="contradicted",
            ),
        ]
    )
    db.commit()
    db.close()

    res = _post(client, tenant_ext, {"product_type": "one_page_memo", "ticker": ticker})
    assert res.status_code == 200, res.text
    body = res.json()
    rendered = str(body["sections"]) + body["markdown"]
    assert "Riesgo propio del tenant A" in rendered
    assert "SECRETO-DEL-TENANT-B" not in rendered
