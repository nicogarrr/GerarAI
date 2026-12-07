"""Bateria: export PDF de cartera y enlaces publicos de tesis, a nivel de ruta.

Huecos de cobertura respecto a lo existente [leido]:
- test_cross_tenant_exports_channels.py cubre epub/pdf/obsidian de TESIS,
  export anual y feed ICS, pero NO el PDF de cartera
  (GET /api/portfolio/{portfolio_id}/pdf).
- tests/test_thesis_share_links_edges_6282.py cubre el aislamiento de los
  enlaces a nivel de SERVICIO (Session directa), no como actor firmado en
  ruta: aqui B llama de verdad a GET/POST/DELETE /api/thesis/{t}/share.

Sondas:
1. PDF de cartera: A siembra una posicion; A descarga su PDF (contiene el
   ticker); B pide el MISMO portfolio_id -> 404, sin PDF.
2. Enlace publico: A publica tesis y crea enlace; B no ve estado activo
   (GET share), su DELETE revoca 0 y el enlace de A sigue resolviendo en la
   ruta publica; B no puede crear enlace sin tesis publicada propia (404) y
   el intento NO revoca el de A.

Los tickers/empresas son unicos por test (init_db no limpia la base; medido
en la bateria de importadores) y las aserciones de enlace usan snapshot
global de ThesisShareLink.

Mutantes nombrados muertos (aplicados y verificados en rojo):
- M-pdf: lookup de Portfolio en export_portfolio_pdf_report con
  include_all_tenants=True -> B descarga el PDF de A: sonda 1 roja.
- M-share: active_for_company sin tenant_filters y con
  include_all_tenants=True -> el DELETE de B revoca el enlace de A:
  sonda 2 roja.
"""

from __future__ import annotations

import io
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import (
    Company,
    FundamentalModelVersion,
    Portfolio,
    Tenant,
    ThesisShareLink,
    ThesisVersion,
)
from tests.auth_helpers import auth_settings, signed_request
from tests.test_cross_tenant_probes import _no_network

SECRET = "exports-share-xtenant-secret-with-32-chars"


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
    client = TestClient(main.app, raise_server_exceptions=False)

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

    ticker = f"XS{suffix.upper()}"
    ensured = call("a", "POST", "/api/companies/ensure", {"ticker": ticker})
    assert ensured.status_code in (200, 201), ensured.text

    with SessionLocal() as db:
        ids = {
            "tenant_a": db.scalar(select(Tenant.id).where(Tenant.external_id == f"a-{suffix}")),
            "tenant_b": db.scalar(select(Tenant.id).where(Tenant.external_id == f"b-{suffix}")),
            "company": db.scalar(select(Company.id).where(Company.ticker == ticker)),
        }
        assert all(v is not None for v in ids.values())
    return call, ids, ticker


def _seed_published_thesis(tenant_pk: int, company_pk: int) -> None:
    db = SessionLocal()
    db.info["tenant_id"] = tenant_pk
    try:
        db.add(
            ThesisVersion(
                tenant_id=tenant_pk,
                company_id=company_pk,
                version=1,
                status="published",
                thesis_markdown="# Tesis\n\nTexto publico.",
                executive_summary="Resumen publico.",
                rating="buy",
                current_price=100,
                expected_value=150,
                margin_of_safety=0.33,
                hypothesis="Hipotesis publica.",
                catalysts=[{"label": "Resultados", "date": "2027-02-01"}],
                invalidation_criteria=["Margen bajo 20 %"],
            )
        )
        db.add(
            FundamentalModelVersion(
                tenant_id=tenant_pk,
                company_id=company_pk,
                version=1,
                engine_version="test",
                algorithm_version="test",
                framework_key="dcf",
                horizon_years=5,
                status="ready",
                publishable=True,
                input_fingerprint="a" * 64,
                forecast_fingerprint="b" * 64,
                market_snapshot_fingerprint="c" * 64,
                valuation_snapshot_fingerprint="d" * 64,
                scenario_probabilities={},
                model_snapshot={},
            )
        )
        db.commit()
    finally:
        db.close()


def _pdf_text(content: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(content))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _snapshot_links() -> dict:
    db = SessionLocal()
    try:
        rows = db.scalars(select(ThesisShareLink).execution_options(include_all_tenants=True)).all()
        return {r.id: (r.tenant_id, r.thesis_version_id, r.revoked_at) for r in rows}
    finally:
        db.close()


# 1. PDF de cartera: B pide el portfolio_id de A -> 404, sin contenido.
def test_pdf_cartera_de_a_no_lo_descarga_b(world):
    call, ids, ticker = world
    created = call(
        "a",
        "POST",
        "/api/portfolio/transactions",
        {
            "ticker": ticker,
            "action": "buy",
            "quantity": 7,
            "price": 100,
            "trade_date": "2024-01-15",
            "currency": "USD",
        },
    )
    assert created.status_code == 201, created.text

    db = SessionLocal()
    db.info["tenant_id"] = ids["tenant_a"]
    try:
        portfolio_id = db.scalar(select(Portfolio.id))
        assert portfolio_id is not None
    finally:
        db.close()

    own = call("a", "GET", f"/api/portfolio/{portfolio_id}/pdf")
    assert own.status_code == 200, own.text
    assert ticker in _pdf_text(own.content)

    res_b = call("b", "GET", f"/api/portfolio/{portfolio_id}/pdf")
    assert res_b.status_code == 404, res_b.text[:200]


# 2. Enlace publico de tesis: B no lo ve, no lo revoca y no puede crear uno
# sin tesis publicada propia; el de A sigue resolviendo en la ruta publica.
def test_share_link_b_no_ve_ni_revoca_el_de_a(world):
    call, ids, ticker = world
    _seed_published_thesis(ids["tenant_a"], ids["company"])

    created = call("a", "POST", f"/api/thesis/{ticker}/share")
    assert created.status_code == 201, created.text
    token = created.json()["token"]
    antes = _snapshot_links()

    state_a = call("a", "GET", f"/api/thesis/{ticker}/share")
    assert state_a.json()["active"] is True

    state_b = call("b", "GET", f"/api/thesis/{ticker}/share")
    assert state_b.status_code == 200, state_b.text
    assert state_b.json()["active"] is False

    revoked_b = call("b", "DELETE", f"/api/thesis/{ticker}/share")
    assert revoked_b.status_code == 200, revoked_b.text
    assert revoked_b.json()["revoked"] == 0

    create_b = call("b", "POST", f"/api/thesis/{ticker}/share")
    assert create_b.status_code == 404, create_b.text

    assert _snapshot_links() == antes

    # Unica llamada publica (la ruta publica tiene limite por IP): el enlace
    # de A sigue vivo tras los intentos de B. Sin firma: la ruta es publica.
    public = TestClient(main.app, raise_server_exceptions=False).get(f"/api/thesis/share/{token}")
    assert public.status_code == 200, public.text
