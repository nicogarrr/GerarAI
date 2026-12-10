"""Humo end-to-end GraphRAG: core REAL + costura + analyze_second_order.

Durable: salta (skip) mientras el core #7733 no este fusionado. Cubre con
sqlite sintetico: ok con procedencia por arista (manual vs automatic,
exclusion as-of de aristas futuras, no_evidence distinto de degraded,
degraded por evento sin empresa, etiquetas de hipotesis inequivocas tras
serializacion JSON, y la ruta HTTP GET /api/news/{id}/second-order devolviendo
la clave graph con el servicio real (consumidor real de la API).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import (
    Company,
    NewsEvent,
    PeerRelationship,
    Tenant,
)
from app.models.entities import Base

pytest.importorskip(
    "app.services.graph_retrieval_service",
    reason="core GraphRAG (#7733) aun no fusionado",
)

from fastapi.testclient import TestClient

import main
from app.core.database import get_db
from app.services import second_order_news_service as service
from app.services.knowledge_graph_service import KnowledgeGraphService


def _company(db, ticker, name):
    company = Company(
        ticker=ticker, name=name, exchange="NASDAQ", currency="USD",
        sector="Tech", industry="Software", company_type="growth",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.flush()
    return company


def _peer(db, company_id, peer_id, source, updated_at):
    rel = PeerRelationship(
        company_id=company_id, peer_company_id=peer_id,
        score=Decimal("0.8"), source=source, rationale=["mismo sector"],
        selected=True, selection_trace={},
    )
    db.add(rel)
    db.flush()
    rel.updated_at = updated_at
    db.flush()
    return rel


def _event(db, company_id, title="Noticia sintetica"):
    event = NewsEvent(
        company_id=company_id, date=datetime(2026, 9, 27, tzinfo=UTC),
        title=title, source="manual", summary="", event_type="news",
        metadata_={"date_source": "source"}, url="https://example.test/e",
    )
    db.add(event)
    db.flush()
    return event


def _db():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    db = Session(engine)
    db.add(Tenant(id=1, external_id="owner"))
    db.commit()
    db.info.update(tenant_id=1, user_id="owner")
    return db


def _setup(db):
    before = datetime(2026, 9, 1, tzinfo=UTC)
    after = datetime(2026, 10, 1, tzinfo=UTC)  # posterior a la noticia
    src = _company(db, "SRC", "Source Co")
    obs = _company(db, "OBS", "Observed Peer")
    inf = _company(db, "INF", "Inferred Peer")
    fut = _company(db, "FUT", "Future Peer")
    solo = _company(db, "SOLO", "No Edges Co")
    _peer(db, src.id, obs.id, "manual", before)       # observed
    _peer(db, src.id, inf.id, "automatic", before)    # inferred
    _peer(db, src.id, fut.id, "manual", after)        # futura: excluida as-of
    db.commit()
    KnowledgeGraphService().sync(db)
    return src, obs, inf, fut, solo


def test_e2e_ok_con_evidencia_por_arista_y_corte_as_of(monkeypatch):
    db = _db()
    try:
        src, obs, inf, fut, _solo = _setup(db)
        event = _event(db, src.id)
        db.commit()
        monkeypatch.setattr(service, "_jev_marker", lambda theme: {
            "direction": None, "confidence": None, "backend": None,
        })
        result = service.analyze_second_order(db, event)
        graph = result["graph"]
        assert graph["status"] == "ok"
        by_company = {c["company_id"]: c for c in graph["candidates"]}
        assert obs.id in by_company and inf.id in by_company
        assert fut.id not in by_company  # arista futura nunca respalda as-of
        prov_por_empresa = {
            cid: tuple(step["provenance"] for step in c["path"])
            for cid, c in by_company.items()
        }
        assert prov_por_empresa[obs.id] == ("manual",)
        assert prov_por_empresa[inf.id] == ("automatic",)
        for candidate in graph["candidates"]:
            assert candidate["hypothesis"] == "candidate_by_graph_relationship"
            for step in candidate["path"]:
                # peer_of es SIEMPRE discovery: nunca etiqueta "observed".
                assert step["classification"] == "discovery"
                assert "evidence_status" not in step
                assert set(step) >= {"provenance", "date", "confidence", "edge_type"}
        # Separacion: el grafo nunca se funde con candidatos de metadatos.
        assert all(
            item.get("hypothesis") != "candidate_by_graph_relationship"
            for item in result["candidates"]
        )
        # Serializacion final: JSON real y etiquetas inequivocas.
        payload = json.dumps(result, ensure_ascii=False)
        assert "candidate_by_graph_relationship" in payload
        assert "no son beneficiarios confirmados" in payload
        assert "no una relacion economica observada" in payload
        assert result["graph"]["discovery_only"] is True
        assert result["source_verified"] is False
        assert "hipótesis" in result["warning"]
    finally:
        db.close()


def test_e2e_no_evidence_distinto_de_degraded(monkeypatch):
    db = _db()
    try:
        _src, _obs, _inf, _fut, solo = _setup(db)
        event_solo = _event(db, solo.id)     # empresa sincronizada sin aristas
        event_sin = _event(db, None)         # sin empresa: degraded
        db.commit()
        monkeypatch.setattr(service, "_jev_marker", lambda theme: {
            "direction": None, "confidence": None, "backend": None,
        })
        r_solo = service.analyze_second_order(db, event_solo)
        r_sin = service.analyze_second_order(db, event_sin)
        assert r_solo["graph"]["status"] == "no_evidence"
        assert r_solo["graph"]["candidates"] == []
        assert r_sin["graph"]["status"] == "degraded"
        assert r_sin["graph"]["candidates"] == []
        assert r_sin["graph"]["notes"]
        payload_solo = json.dumps(r_solo, ensure_ascii=False)
        assert '"no_evidence"' in payload_solo
        assert '"degraded"' not in payload_solo
    finally:
        db.close()


def test_ruta_http_second_order_incluye_graph_con_servicio_real(monkeypatch):
    db = _db()
    try:
        src, obs, _inf, _fut, _solo = _setup(db)
        event = _event(db, src.id)
        db.commit()
        monkeypatch.setattr(service, "_jev_marker", lambda theme: {
            "direction": None, "confidence": None, "backend": None,
        })
        main.app.dependency_overrides[get_db] = lambda: db
        try:
            client = TestClient(main.app, raise_server_exceptions=False)
            response = client.get(f"/api/news/{event.id}/second-order")
        finally:
            main.app.dependency_overrides.pop(get_db, None)
        assert response.status_code == 200, response.text[:400]
        data = response.json()
        assert data["graph"]["status"] == "ok"
        assert data["graph"]["discovery_only"] is True
        by_company = {c["company_id"]: c for c in data["graph"]["candidates"]}
        assert obs.id in by_company
        assert by_company[obs.id]["ticker"] == "OBS"
        assert all(
            item.get("hypothesis") != "candidate_by_graph_relationship"
            for item in data["candidates"]
        )
        assert any(
            "no son beneficiarios confirmados" in lim
            for lim in data["graph"]["limitations"]
        )
    finally:
        db.close()
