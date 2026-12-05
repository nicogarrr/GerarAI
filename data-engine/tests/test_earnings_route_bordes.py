"""Bordes de la ruta /earnings: 404 por empresa y camino feliz del workflow."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import earnings as earnings_route
from app.core.database import Base, get_db
from app.models import Company, Tenant


def _run(**over):
    base = dict(
        id=7,
        company_id=1,
        fiscal_year=2025,
        fiscal_quarter="FY",
        status="completed",
        document_ids=[],
        extracted_metrics=[],
        guidance_changes=[],
        comparisons={},
        management_tone={},
        promise_tracking=[],
        risk_updates=[],
        catalyst_updates=[],
        claim_changes=[],
        thesis_change_id=None,
        error=None,
        trace={},
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
    )
    base.update(over)
    return SimpleNamespace(**base)


@pytest.fixture()
def env():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    db = SessionLocal()
    db.add(Tenant(id=1, external_id="t1", name="T1", status="active", metadata_={}))
    db.add(
        Company(
            id=1,
            ticker="ACME",
            name="Acme Corp",
            exchange="NASDAQ",
            currency="USD",
            cik="0000123456",
            sector="Technology",
            industry="Software",
            company_type="mature",
            valuation_model="standard_dcf",
            factor_tags=["saas"],
        )
    )
    db.commit()

    app = FastAPI()
    app.include_router(earnings_route.router, prefix="/earnings")

    def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)
    try:
        yield client, db
    finally:
        db.close()
        engine.dispose()


def test_run_unknown_ticker_is_404(env):
    client, _ = env
    res = client.post("/earnings/NOPE/run", json={"fiscal_year": 2025})
    assert res.status_code == 404


def test_runs_unknown_ticker_is_404(env):
    client, _ = env
    assert client.get("/earnings/NOPE/runs").status_code == 404


def test_run_happy_path_returns_run_and_passes_payload(env, monkeypatch):
    client, _ = env
    captured = {}

    class _StubService:
        def run(self, db, company, **kwargs):
            captured.update(kwargs)
            captured["company"] = company
            return _run()

    monkeypatch.setattr(earnings_route, "EarningsWorkflowService", _StubService)
    res = client.post(
        "/earnings/ACME/run",
        json={
            "fiscal_year": 2025,
            "fiscal_quarter": "Q4",
            "document_ids": [3, 4],
            "force_new_thesis": True,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["id"] == 7 and body["status"] == "completed"
    # La peticion llega entera al servicio.
    assert captured["fiscal_year"] == 2025
    assert captured["fiscal_quarter"] == "Q4"
    assert captured["document_ids"] == [3, 4]
    assert captured["force_new_thesis"] is True
    assert captured["company"].ticker == "ACME"


def test_run_failed_is_422_with_exact_detail(env, monkeypatch):
    client, _ = env

    class _StubService:
        def run(self, db, company, **kwargs):
            return _run(id=9, status="failed", error="boom de prueba")

    monkeypatch.setattr(earnings_route, "EarningsWorkflowService", _StubService)
    res = client.post("/earnings/ACME/run", json={"fiscal_year": 2025})
    assert res.status_code == 422
    # El detalle es exacto: id del run y su error, nada mas.
    assert res.json()["detail"] == {"earnings_run_id": 9, "error": "boom de prueba"}


def test_runs_solo_de_la_empresa_orden_desc_y_limite(env):
    client, db = env
    from app.models import EarningsRun

    db.add(
        Company(
            id=2,
            ticker="BETA",
            name="Beta Corp",
            exchange="NASDAQ",
            currency="USD",
            cik="0000999999",
            sector="Technology",
            industry="Software",
            company_type="mature",
            valuation_model="standard_dcf",
            factor_tags=[],
        )
    )
    # Insertados de mas viejo a mas nuevo: sin el order_by desc saldrian al reves.
    db.add_all(
        [
            EarningsRun(
                id=11, company_id=1, tenant_id=1, fiscal_year=2024, fiscal_quarter="FY",
                status="completed", created_at=datetime(2026, 12, 1, tzinfo=UTC),
            ),
            EarningsRun(
                id=12, company_id=1, tenant_id=1, fiscal_year=2025, fiscal_quarter="FY",
                status="completed", created_at=datetime(2026, 12, 2, tzinfo=UTC),
            ),
            EarningsRun(
                id=13, company_id=2, tenant_id=1, fiscal_year=2025, fiscal_quarter="FY",
                status="completed", created_at=datetime(2026, 12, 3, tzinfo=UTC),
            ),
        ]
    )
    db.commit()

    res = client.get("/earnings/ACME/runs")
    assert res.status_code == 200
    ids = [r["id"] for r in res.json()]
    # Solo los de ACME, mas reciente primero; el run de BETA no se cuela.
    assert ids == [12, 11]

    res = client.get("/earnings/ACME/runs?limit=1")
    assert res.status_code == 200
    assert [r["id"] for r in res.json()] == [12]

    res = client.get("/earnings/BETA/runs")
    assert res.status_code == 200
    assert [r["id"] for r in res.json()] == [13]


@pytest.mark.parametrize("limit", [0, 101])
def test_runs_limite_fuera_de_rango_es_422(env, limit):
    client, _ = env
    res = client.get(f"/earnings/ACME/runs?limit={limit}")
    assert res.status_code == 422


def test_runs_limite_por_defecto_es_20_y_el_maximo_100_es_valido(env):
    client, db = env
    from datetime import timedelta

    from app.models import EarningsRun

    base = datetime(2026, 1, 1, tzinfo=UTC)
    db.add_all(
        [
            EarningsRun(
                id=100 + i, company_id=1, tenant_id=1, fiscal_year=2000 + i, fiscal_quarter="FY",
                status="completed", created_at=base + timedelta(days=i),
            )
            for i in range(25)
        ]
    )
    db.commit()

    por_defecto = client.get("/earnings/ACME/runs").json()
    assert len(por_defecto) == 20
    assert por_defecto[0]["id"] == 124 and por_defecto[-1]["id"] == 105  # las 20 mas nuevas, desc

    assert len(client.get("/earnings/ACME/runs?limit=100").json()) == 25
    assert len(client.get("/earnings/ACME/runs?limit=1").json()) == 1
    assert client.get("/earnings/ACME/runs?limit=101").status_code == 422
