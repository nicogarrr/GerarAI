"""Endpoint /thesis/{ticker}/infer-inputs (botón «Inferencia cerebro»).

Cubre el contrato HTTP: 404 de ticker desconocido, 200 con lo inferido y lo
que sigue pendiente, 503 con el LLM deshabilitado y 429 con la cuota diaria
agotada. La lógica fina vive en test_declared_input_inference_service.py.
"""

import json
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes.thesis import router
from app.core.database import get_db
from app.llm import LLMResponse, Message, Usage
from app.models import DeclaredInputValue, Tenant
from app.models.entities import Base, BudgetUsage, Company, Document, DocumentChunk
from app.services import declared_input_inference_service as svc

NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)
URL = "https://investors.example.com/press/2026-q3"
ARPU_CHUNK = "Monthly ARPU was $9.50 in the quarter; subscriber base kept growing."
GOOD = {
    "estimaciones": [
        {
            "key": "monthly_arpu",
            "value": 9.5,
            "base": "Dado que el extracto src:1 indica un ARPU mensual de 9,50 USD, inferimos 9,5.",
            "source_ids": ["src:1"],
        }
    ]
}


class Provider:
    name = "stub"

    async def complete(self, request):
        return LLMResponse(
            Message("assistant", json.dumps(GOOD)), Usage(10, 10, 20), "m", "p"
        )


@pytest.fixture()
def env(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.info["tenant_id"] = 1
    session.add(Tenant(id=1, external_id="i-1"))
    session.add(Company(
        id=1, ticker="SYNTH", name="Synthetic Networks", exchange="NASDAQ", currency="USD",
        sector="Telecom", industry="Telecom Services", company_type="operating",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=["subscriber"],
    ))
    session.add(Document(id=1, company_id=1, title="Q3", source_type="press",
                         published_at=NOW, source_url=URL))
    session.add(DocumentChunk(document_id=1, chunk_index=0, text=ARPU_CHUNK))
    session.commit()
    monkeypatch.setattr(svc, "create_llm_provider", lambda: Provider())
    app = FastAPI()
    app.include_router(router, prefix="/thesis")
    app.dependency_overrides[get_db] = lambda: session
    yield TestClient(app), session
    session.close()
    engine.dispose()


def test_ticker_desconocido_404(env):
    client, _ = env
    res = client.post("/thesis/NOPE/infer-inputs")
    assert res.status_code == 404


def test_200_infiere_y_reporta_pendientes(env):
    client, session = env
    res = client.post("/thesis/SYNTH/infer-inputs")
    assert res.status_code == 200, res.text
    body = res.json()
    assert [i["input_key"] for i in body["inferred"]] == ["monthly_arpu"]
    assert body["inferred"][0]["status"] == "estimado"
    assert body["inferred"][0]["source_urls"] == [URL]
    assert body["requires_regeneration"] is True
    pending = {p["input_key"]: p["reason"] for p in body["pending"]}
    assert pending["subscribers"] == "sin_fuentes"
    row = session.scalar(
        __import__("sqlalchemy").select(DeclaredInputValue).where(
            DeclaredInputValue.input_key == "monthly_arpu"
        )
    )
    assert row is not None and row.method == "infer" and row.status == "estimado"


def test_llm_deshabilitado_503(env, monkeypatch):
    class Disabled:
        name = "disabled"

    monkeypatch.setattr(svc, "create_llm_provider", lambda: Disabled())
    client, _ = env
    res = client.post("/thesis/SYNTH/infer-inputs")
    assert res.status_code == 503


def test_cuota_agotada_429(env):
    client, session = env
    for _ in range(svc.DAILY_CALL_QUOTA):
        session.add(BudgetUsage(tenant_id=1, usage_date=date.today(), model="m",
                                workflow=svc.WORKFLOW, cost_eur=Decimal("0"), token_count=1))
    session.commit()
    res = client.post("/thesis/SYNTH/infer-inputs")
    assert res.status_code == 429
