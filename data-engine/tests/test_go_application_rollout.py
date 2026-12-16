"""Entradas de la app con SQLite de pruebas, sin credenciales ni red."""

from __future__ import annotations

import json
from dataclasses import replace
from functools import partial

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import chat, thesis_v2
from app.core.config import get_settings
from app.core.database import get_db
from app.models.entities import Base, BudgetUsage, Company, Tenant
from app.services.expert_team import thesis_v2 as writer
from tests.test_thesis_v2 import _ctx

GO = "deepseek-v4.1-flash"
URL = "https://opencode.ai/inference/go/openai/v1/chat/completions"
GEMINI = "gemini-3.5-flash-lite"
ANSWER = "La rotación de existencias mide la actividad comercial. La liquidez también depende del cobro y de los pagos a proveedores."


@pytest.fixture
def database():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    try:
        Base.metadata.create_all(engine)
        with sessionmaker(bind=engine)() as db:
            db.add(Tenant(external_id="go-test", name="Prueba"))
            db.info["tenant_id"] = 1
            db.commit()
            yield db
    finally:
        engine.dispose()


@pytest.fixture
def appclient(monkeypatch, database):
    for k, v in {
        "LLM_REASONING_EFFORT_BY_SECTION": "{}",
        "LLM_ENABLED": "true",
        "LLM_PROVIDER": "opencode-go",
        "LLM_MODEL_OVERRIDES": "{}",
        "OPENCODE_GO_API_KEY": "test-subscription-only",
        "OPENCODE_GO_MODEL": GO,
        "OPENCODE_GO_FALLBACK_MODEL": "",
        "CHAT_GO_SUBSCRIPTION_ENABLED": "true",
        "GEMINI_API_KEY": "test-gemini",
        "GEMINI_FREE_PLAN_CONFIRMED": "true",
        "GEMINI_CHAT_FALLBACK_ENABLED": "auto",
        "OPENCODE_FREE_CHAT_FALLBACK_ENABLED": "false",
        "LLM_FREE_ONLY": "false",
        "THESIS_GO_ENABLED": "false",
        "LLM_DAILY_CAP_EUR": "1.5",
        "LLM_MONTHLY_CAP_EUR": "40",
    }.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()

    app = FastAPI()
    app.include_router(chat.router, prefix="/api/chat")
    app.include_router(thesis_v2.router, prefix="/api/companies")
    app.dependency_overrides[get_db] = lambda: database
    try:
        with TestClient(app) as client:
            yield client
    finally:
        get_settings.cache_clear()


def _transport(monkeypatch, mode):
    posts = []

    async def transport(req):
        body = json.loads(req.content)
        model = body["model"]
        posts.append((str(req.url), model))
        assert req.method == "POST"
        if model == GO:
            assert req.headers["authorization"] == "Bearer test-subscription-only"
            assert body.get("reasoning_effort") == ("high" if mode.startswith("thesis") else "low")
            assert req.headers.get("x-opencode-session")
            assert str(req.url) == URL
            if mode == "thesis_payment":
                return httpx.Response(402, json={"error": "payment required"})
            if mode in {"limited", "thesis_limited"}:
                return httpx.Response(429, json={"error": "weekly quota exhausted"})
        else:
            assert req.url.host == "generativelanguage.googleapis.com"
            assert req.headers["authorization"] == "Bearer test-gemini"
            assert model == GEMINI
        content = ANSWER
        if mode == "thesis":
            keys = [s["clave"] for s in json.loads(body["messages"][-1]["content"])["secciones"]]
            text = "El precio de {{punto.precio}} y una TIR base de {{esc.base.tir10}}."
            content = json.dumps({"sections": dict.fromkeys(keys, text)})
        return httpx.Response(
            200,
            json={
                "id": "test",
                "model": model,
                "choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 130, "completion_tokens": 20, "total_tokens": 150},
            },
        )

    monkeypatch.setattr(
        httpx, "AsyncClient", partial(httpx.AsyncClient, transport=httpx.MockTransport(transport))
    )
    return posts


@pytest.mark.parametrize("mode", ["ok", "limited", "missing", "budget", "rollback"])
def test_chat_route_go(monkeypatch, appclient, mode):
    if mode == "missing":
        monkeypatch.setenv("OPENCODE_GO_API_KEY", "")
    if mode == "budget":
        monkeypatch.setenv("LLM_DAILY_CAP_EUR", "0")
    if mode == "rollback":
        monkeypatch.setenv("LLM_PROVIDER", "gemini")
    get_settings.cache_clear()
    posts = _transport(monkeypatch, mode)
    result = appclient.post(
        "/api/chat",
        json={
            "question": "¿Cómo construirías una comparación entre dos cadenas de distribución sin confundir su rotación de existencias con su liquidez?",
            "scope": "general",
        },
    )
    assert result.status_code == 200
    data = result.json()
    if mode in {"missing", "budget"}:
        assert not posts and data["model"] == "fallback"
        assert data["llm_trace"]["reason"] == (
            "budget_exhausted" if mode == "budget" else "provider_or_guard_failure"
        )
        assert data["llm_trace"]["deterministic"] is True
        return
    assert ANSWER in data["answer"]
    if mode == "ok":
        assert posts == [(URL, GO)] and data["model"] == GO
        assert data["llm_trace"]["provider"] == "opencode-go-subscription"
        assert not data["llm_trace"]["fallback_trail"]
    elif mode == "limited":
        assert [x[1] for x in posts] == [GO, GEMINI]
        assert "Gemini" in data["answer"] and data["model"] == GEMINI
        assert data["llm_trace"]["provider"] == "gemini"
        assert data["llm_trace"]["fallback_trail"] == [f"opencode-go-subscription:{GO}:ProviderHTTPError429"]
    else:
        assert [x[1] for x in posts] == [GEMINI] and data["model"] == GEMINI


@pytest.mark.parametrize("mode", ["thesis", "thesis_limited", "thesis_payment"])
def test_thesis_v2_long_run_stops_or_reopens_without_extra_go_calls(monkeypatch, appclient, database, mode):
    posts = _transport(monkeypatch, mode)
    ctx = replace(_ctx(), ticker="GOTESTA")
    monkeypatch.setattr(writer, "build_context", lambda *args, **kwargs: ctx)
    db = database
    company = Company(
        ticker="GOTESTA",
        name="Ejemplo",
        currency="EUR",
        exchange="X",
        company_type="company",
        valuation_model="fcf",
    )
    db.add(company)
    db.commit()
    first = writer.generate_thesis_v2(db, company)
    if mode != "thesis":
        # El escritor v2 largo no es la cadena de narrativa: STOP_HTTP corta
        # al primer 402/429 incluso con Gemini de respaldo configurado.
        code = 402 if mode == "thesis_payment" else 429
        assert first["status"] == "provider_stopped"
        assert first["stopped"] == writer.STOP_HTTP[code]
        assert writer.read_thesis_v2(db, company) is None
        assert posts == [(URL, GO)]
        return
    assert first["status"] == "ok" and first["llm_calls"] == 2
    second = writer.generate_thesis_v2(db, company)
    assert second["status"] == "cached" and second["llm_calls"] == 0
    usage = db.scalars(select(BudgetUsage).where(BudgetUsage.tenant_id == 1)).all()
    assert len(usage) == 2
    assert all(row.model == GO and row.token_count == 150 for row in usage)
    result = appclient.get("/api/companies/GOTESTA/thesis-v2")
    assert result.status_code == 200
    assert result.json()["thesis"]["sections"] == first["sections"]
    assert posts == [(URL, GO), (URL, GO)]
