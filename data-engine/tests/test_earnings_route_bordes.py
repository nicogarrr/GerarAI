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
