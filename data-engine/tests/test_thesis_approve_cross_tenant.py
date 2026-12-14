"""POST /api/thesis/{ticker}/approve bajo aislamiento tenant (nivel ruta).

El modelo ya esta pineado (test_thesis_crud_tenant), pero la RUTA resuelve
la Company del catalogo compartido (sin tenant) y luego selecciona la ultima
ThesisVersion por company_id: la unica barrera entre el boton "publicar" de
un tenant y la tesis de OTRO tenant sobre el mismo ticker es el criteria de
sesion en esa SELECT. Si alguien la relaja (p. ej. include_all_tenants) un
tenant publica o rechaza la tesis ajena y la deja indexada como conocimiento
(RAG) bajo su propia sesion.

Pin medido: tenant B -> 404 fijo y la fila del tenant A intacta en BD;
el dueno si puede publicar la suya (control, descarta un 404 espurio).
Mutante nombrado: `.execution_options(include_all_tenants=True)` en la
SELECT de la ruta -> el test cae (200 y la tesis de A publicada).
"""

from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Company, Tenant, ThesisVersion
from tests.auth_helpers import auth_settings, signed_request

SECRET = "thesis-approve-xtenant-test-secret-at-least-32-chars"


def _setup(monkeypatch):
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET),
    )
    init_db()
    suffix = uuid4().hex[:8]
    tenant_a_ext = f"aprx-a-{suffix}"
    tenant_b_ext = f"aprx-b-{suffix}"
    ticker = f"XT{suffix.upper()}"
    db = SessionLocal()
    db.add(Tenant(external_id=tenant_a_ext, name="Approve X A"))
    db.add(Tenant(external_id=tenant_b_ext, name="Approve X B"))
    db.add(
        Company(
            ticker=ticker,
            name="Approve X Co",
            currency="USD",
            exchange="NASDAQ",
            sector="Tech",
            industry="Test",
            company_type="standard",
            valuation_model="standard_dcf",
        )
    )
    db.commit()
    db.close()
    return TestClient(main.app), tenant_a_ext, tenant_b_ext, ticker


def _tenant_pk(external_id: str) -> int:
    db = SessionLocal()
    try:
        return db.scalar(select(Tenant.id).where(Tenant.external_id == external_id))
    finally:
        db.close()


def _seed_thesis(tenant_ext: str, ticker: str, *, status: str = "draft") -> int:
    """Tesis del tenant A sobre la company compartida (tenant via hook)."""
    db = SessionLocal()
    db.info["tenant_id"] = _tenant_pk(tenant_ext)
    try:
        company = db.scalar(select(Company).where(Company.ticker == ticker))
        row = ThesisVersion(
            company_id=company.id,
            version=1,
            status=status,
            thesis_markdown="# Tesis",
            executive_summary="Resumen ejecutivo.",
            rating="watch",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id
    finally:
        db.close()


def _thesis_row(thesis_id: int, tenant_pk: int) -> ThesisVersion | None:
    db = SessionLocal()
    db.info["tenant_id"] = tenant_pk
    try:
        return db.get(ThesisVersion, thesis_id)
    finally:
        db.close()


def test_cross_tenant_approve_and_reject_404_owner_row_untouched(monkeypatch):
    client, tenant_a, tenant_b, ticker = _setup(monkeypatch)
    thesis_id = _seed_thesis(tenant_a, ticker)
    tenant_a_pk = _tenant_pk(tenant_a)
    tenant_b_pk = _tenant_pk(tenant_b)

    for decision in ("approved", "rejected"):
        res = signed_request(
            client,
            SECRET,
            tenant_b,
            "uB",
            "POST",
            f"/api/thesis/{ticker}/approve",
            json_body={"decision": decision, "actor": "mallory", "thesis_version_id": thesis_id},
        )
        assert res.status_code == 404, res.text
        assert res.json()["detail"] == "No thesis for ticker"

    # La tesis del tenant A sigue en borrador, sin tocar.
    row = _thesis_row(thesis_id, tenant_a_pk)
    assert row is not None
    assert row.status == "draft"
    # Y al tenant B no se le ha materializado ninguna version al intentarlo.
    db = SessionLocal()
    db.info["tenant_id"] = tenant_b_pk
    try:
        assert db.scalar(select(func.count(ThesisVersion.id))) == 0
    finally:
        db.close()


def test_owner_approves_own_thesis_control(monkeypatch):
    """Control: el dueno SI publica la suya (el 404 de arriba no es espurio)."""
    client, tenant_a, _tenant_b, ticker = _setup(monkeypatch)
    thesis_id = _seed_thesis(tenant_a, ticker)
    tenant_a_pk = _tenant_pk(tenant_a)

    res = signed_request(
        client,
        SECRET,
        tenant_a,
        "uA",
        "POST",
        f"/api/thesis/{ticker}/approve",
        json_body={"decision": "approved", "thesis_version_id": thesis_id},
    )
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "published"
    assert _thesis_row(thesis_id, tenant_a_pk).status == "published"
