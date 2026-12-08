"""Cableado del Cerebro: la pregunta de régimen llega a la herramienta de régimen.

La pregunta es la real del probing en prod («¿en qué régimen de mercado
estamos?»), que entonces caía al LLM y se moría en un timeout. Con el
cableado, el despacho la entrega a answer_regime_question y la respuesta es
la lectura determinista del snapshot guardado; sin snapshot, el hueco se
declara. Una herramienta rota no rompe el chat.
"""

import asyncio
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, MarketRegimeSnapshot
from app.services.chat_service import ChatService

NICO_QUESTION = "¿En qué régimen de mercado estamos ahora mismo?"


class _LLMCaido:
    name = "caido"

    async def complete(self, request):
        raise RuntimeError("proveedor caido")


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def test_pregunta_regimen_sin_snapshot_declara_el_hueco_sin_llm(db):
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    assert response.llm_trace["path"] == "regime"
    assert response.llm_trace["provider_calls"] == 0
    assert response.model == "deterministic"
    assert "todavía no hay ningún snapshot de régimen guardado" in response.answer


def test_pregunta_regimen_con_snapshot_responde_las_cifras(db):
    today = date.today()
    db.add(
        MarketRegimeSnapshot(
            snapshot_date=today,
            model_version="macro-context-hmm-v2",
            input_hash="abc123",
            metrics={
                "vix_us": {
                    "value": 16.5,
                    "date": today.isoformat(),
                    "unit": "índice",
                    "source": "FRED",
                    "source_url": "https://fred.stlouisfed.org/series/VIXCLS",
                    "fetched_at": datetime.now(UTC).isoformat(),
                    "evidence_id": 7,
                },
                "hmm": {"status": "sin datos", "reason": "observaciones recientes ausentes"},
            },
            probabilities={},
            evidence_ids=[7],
            coverage="partial",
            generated_at=datetime.now(UTC),
        )
    )
    db.commit()
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    assert response.llm_trace["path"] == "regime"
    assert "cobertura parcial" in response.answer
    assert "VIX: 16,50" in response.answer


def test_herramienta_regimen_rota_no_rompe_el_chat(db, monkeypatch):
    from app.services import brain_regime_tools

    def _boom(*args, **kwargs):
        raise RuntimeError("herramienta rota")

    monkeypatch.setattr(brain_regime_tools, "answer_regime_question", _boom)
    rollbacks = []
    monkeypatch.setattr(db, "rollback", lambda: rollbacks.append(1))
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    assert response is not None
    assert response.llm_trace.get("path") != "regime"
    assert rollbacks == [1]  # la sesión queda limpia tras el fallo
