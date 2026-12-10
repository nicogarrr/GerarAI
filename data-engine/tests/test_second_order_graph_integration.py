"""Integracion GraphRAG en el flujo de segundo orden (#7733 como interfaz).

El core puede no estar fusionado: todos los caminos del integration seam se
prueban con mocks de ``second_order_graph_candidates``. Cubre: core ausente
-> degraded; error de contrato del core -> degraded; error inesperado ->
degraded sin propagar; no_evidence distinto de degraded; ok conserva path
con evidencia por arista; candidatos de grafo NUNCA se funden con los de
metadatos ni se presentan como hechos; aristas inferidas etiquetadas.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, NewsEvent
from app.services import second_order_graph_integration as integration
from app.services import second_order_news_service as service


class _FakeCoreError(ValueError):
    pass


def _graph_payload(status="ok", candidates=None):
    return {
        "status": status,
        "news_event_id": 1,
        "company_id": 10,
        "as_of": "2026-09-27",
        "discovery_only": True,
        "candidates": candidates or [],
        "notes": [],
    }


def _edge(provenance="manual"):
    # Contrato actual del core: classification=discovery + provenance
    # (manual/curated/automatic). Sin evidence_status observed/inferred.
    return {
        "edge_id": 7,
        "edge_type": "peer_of",
        "from": 100,
        "to": 200,
        "classification": "discovery",
        "provenance": provenance,
        "date": "2026-09-01",
        "confidence": 0.7,
    }


def _candidate(path):
    return {
        "company_id": 20,
        "node_key": "company:GRID",
        "label": "Grid Co",
        "hypothesis": "candidate_by_graph_relationship",
        "path": path,
    }


def _db_with_event():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    db.info["tenant_id"] = 1
    company = Company(
        ticker="SRC", name="Source Co", exchange="NYSE", currency="USD",
        sector="Tech", industry="Software", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    event = NewsEvent(
        title="Nada relevante", summary="", source="GDELT",
        url="https://example.test/n", date=datetime(2026, 9, 27, tzinfo=UTC),
        metadata_={"date_source": "source"},
    )
    db.add_all([company, event])
    db.commit()
    return db, event


def test_core_absent_reports_degraded_never_simulated(monkeypatch):
    # A nivel de costura: cuando #7733 fusione el modulo existira siempre;
    # la ausencia se simula en _load_core, no en sys.modules (fragil una vez
    # el modulo existe de verdad).
    monkeypatch.setattr(integration, "_load_core", lambda: None)
    result = integration.graph_candidates_for_event(None, 1)
    assert result["status"] == "degraded"
    assert result["candidates"] == []
    assert any("not available" in note for note in result["notes"])
    assert result["discovery_only"] is True


def test_contract_error_is_degraded_not_no_evidence(monkeypatch):
    class _Core:
        GraphRetrievalError = _FakeCoreError

        @staticmethod
        def second_order_graph_candidates(db, *, news_event_id):
            raise _FakeCoreError("news event not found")

    monkeypatch.setattr(integration, "_load_core", lambda: _Core)
    result = integration.graph_candidates_for_event(None, 999)
    assert result["status"] == "degraded"
    assert "_FakeCoreError" in result["notes"][0]


def test_unexpected_error_degrades_without_propagating(monkeypatch):
    class _Core:
        GraphRetrievalError = _FakeCoreError

        @staticmethod
        def second_order_graph_candidates(db, *, news_event_id):
            raise RuntimeError("db exploded")

    monkeypatch.setattr(integration, "_load_core", lambda: _Core)
    result = integration.graph_candidates_for_event(None, 1)
    assert result["status"] == "degraded"
    assert "RuntimeError" in result["notes"][0]
    assert "db exploded" not in result["notes"][0]


def test_no_evidence_stays_distinct_from_degraded(monkeypatch):
    class _Core:
        GraphRetrievalError = _FakeCoreError

        @staticmethod
        def second_order_graph_candidates(db, *, news_event_id):
            return _graph_payload(status="no_evidence")

    monkeypatch.setattr(integration, "_load_core", lambda: _Core)
    result = integration.graph_candidates_for_event(None, 1)
    assert result["status"] == "no_evidence"
    assert result["candidates"] == []


def test_ok_preserves_directed_path_with_per_edge_evidence(monkeypatch):
    path = [_edge(provenance="curated"), _edge(provenance="automatic")]
    db, _event_row = _db_with_event()
    peer = Company(
        ticker="GRID", name="Grid Co", exchange="NYSE", currency="USD",
        sector="Tech", industry="Software", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[], id=20,
    )
    db.add(peer)
    db.commit()

    class _Core:
        GraphRetrievalError = _FakeCoreError

        @staticmethod
        def second_order_graph_candidates(db, *, news_event_id):
            return _graph_payload(status="ok", candidates=[_candidate(path)])

    monkeypatch.setattr(integration, "_load_core", lambda: _Core)
    result = integration.graph_candidates_for_event(db, 1)
    assert result["status"] == "ok"
    (candidate,) = result["candidates"]
    assert candidate["ticker"] == "GRID"  # anotado por la costura (1 consulta)
    assert candidate["hypothesis"] == "candidate_by_graph_relationship"
    assert [step["provenance"] for step in candidate["path"]] == ["curated", "automatic"]
    assert all(step["classification"] == "discovery" for step in candidate["path"])
    assert all(set(step) >= {"provenance", "date", "confidence", "edge_type"} for step in candidate["path"])
    assert all("evidence_status" not in step for step in candidate["path"])
    assert any("no son beneficiarios confirmados" in lim for lim in result["limitations"])
    assert any("no una relacion economica observada" in lim for lim in result["limitations"])
    assert any("relacion inferida" in lim for lim in result["limitations"])


def test_analyze_second_order_keeps_graph_separate_from_candidates(monkeypatch):
    db, event = _db_with_event()
    try:
        monkeypatch.setattr(service, "_jev_marker", lambda theme: {
            "direction": None, "confidence": None, "backend": None,
        })
        calls = {}

        def _fake_graph(db_arg, news_event_id):
            calls["news_event_id"] = news_event_id
            return _graph_payload(status="ok", candidates=[_candidate([_edge()])])

        monkeypatch.setattr(service, "graph_candidates_for_event", _fake_graph)
        result = service.analyze_second_order(db, event)
        # El grafo vive en su propia clave; los candidatos de metadatos no se
        # contaminan con candidatos de grafo.
        assert result["graph"]["status"] == "ok"
        assert calls["news_event_id"] == event.id
        assert all(item.get("hypothesis") != "candidate_by_graph_relationship"
                   for item in result["candidates"])
        assert result["graph"]["discovery_only"] is True
        assert result["source_verified"] is False
    finally:
        db.close()


def test_analyze_second_order_survives_graph_core_absent(monkeypatch):
    db, event = _db_with_event()
    try:
        monkeypatch.setattr(service, "_jev_marker", lambda theme: {
            "direction": None, "confidence": None, "backend": None,
        })
        monkeypatch.setattr(integration, "_load_core", lambda: None)
        # El servicio importa la funcion; forzamos el camino real del seam.
        monkeypatch.setattr(
            service, "graph_candidates_for_event", integration.graph_candidates_for_event
        )
        result = service.analyze_second_order(db, event)
        assert result["graph"]["status"] == "degraded"
        assert result["status"] in {"sin_datos", "hipótesis_no_verificadas"}
    finally:
        db.close()
