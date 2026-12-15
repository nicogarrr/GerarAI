"""Veredicto de expertos del lote de recomendaciones sin N+1.

Con el panel encendido (producción), build_inputs pagaba una consulta
con extracción JSON y la hidratación de hasta 20 payloads completos por
ticker: hasta 60 consultas en el lote que el presupuesto de queries no
veía porque corre con el panel apagado. latest_expert_theses resuelve
todo el universo en dos consultas con la misma semántica por ticker.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.core.latency_budgets import budget_for_route
from app.models.entities import Base, Tenant, WorkflowRun
from app.services.expert_team.view import latest_expert_theses, latest_expert_thesis

TICKERS = [f"QX{i:02}" for i in range(60)]


def _result(tenant: int, text: str) -> dict:
    return {
        "context": {"tenant_id": tenant, "mode": "thesis"},
        "plan": ["fundamental"],
        "reports": [
            {"expert": "fundamental", "status": "ok", "summary": text,
             "stance": "bullish", "claims": []}
        ],
        "sources": [],
        "conflicts": [],
        "verdict": {"source": "judge", "label": "bullish", "rationale": text},
    }


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    finished = datetime(2026, 12, 1, 20, 0, tzinfo=UTC)
    with Session(engine) as session:
        session.add_all([Tenant(id=1, external_id="a"), Tenant(id=2, external_id="b")])
        session.flush()

        def run(tenant, status, result, ticker):
            return WorkflowRun(
                tenant_id=tenant,
                workflow_name="ExpertTeamThesisWorkflow",
                status=status,
                input_payload={"ticker": ticker, "params": {}},
                result_payload={"status": status, "result": result} if result else None,
                finished_at=finished,
            )

        rows = []
        # QX00: la válida es la segunda más reciente (la última es de
        # otro tenant y la anterior no tiene resultado válido).
        rows.append(run(1, "completed", _result(1, "buena QX00"), "QX00"))
        rows.append(run(1, "completed", {"context": {"tenant_id": 1}}, "QX00"))
        rows.append(run(2, "completed", _result(2, "DEL OTRO TENANT"), "QX00"))
        # QX01: solo corrida en curso -> ausente.
        rows.append(run(1, "running", None, "QX01"))
        # QX02: válida antigua tras 20 inválidas recientes -> fuera del
        # escaneo de 20, igual que la lectura por ticker.
        rows.append(run(1, "completed", _result(1, "fuera de escaneo"), "QX02"))
        rows.extend(
            run(1, "completed", {"context": {"tenant_id": 1}}, "QX02")
            for _ in range(20)
        )
        session.add_all(rows)
        session.commit()
        session.info["tenant_id"] = 1
        session.info["engine"] = engine
        yield session
    engine.dispose()


def test_batch_matches_per_ticker_semantics(db):
    batch = latest_expert_theses(db, TICKERS)
    assert set(batch) == {"QX00"}
    run, result = batch["QX00"]
    assert result["verdict"]["rationale"] == "buena QX00"
    for ticker in TICKERS:
        single = latest_expert_thesis(db, ticker)
        if ticker in batch:
            assert single is not None and single[0].id == batch[ticker][0].id
        else:
            assert single is None


def test_batch_is_two_queries_for_sixty_tickers(db):
    statements: list[str] = []

    @event.listens_for(db.info["engine"], "before_cursor_execute")
    def record(conn, cursor, statement, params, context, many):
        statements.append(statement)

    latest_expert_theses(db, TICKERS)
    assert len(statements) <= 2, statements


def test_empty_batch_is_empty_without_queries(db):
    assert latest_expert_theses(db, []) == {}
    assert latest_expert_theses(db, [" ", ""]) == {}


def test_latency_budgets_cover_incident_routes():
    assert budget_for_route("GET /api/alerts/inbox") == 2_500.0
    assert budget_for_route("GET /api/alerts/open-count") == 2_500.0
    assert budget_for_route("GET /api/recommendations") == 10_000.0
    assert budget_for_route("GET /api/screeners/real") == 4_000.0
    # Frontera de segmento: un prefijo parecido no hereda el presupuesto.
    assert budget_for_route("GET /api/alerts-x") == 5_000.0
