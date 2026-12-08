"""Panel de sincronizaciones de tesis fallidas + cruce por ticker (W-G7).

Rutas /api/knowledge/thesis-sync/failed y /retry, principios por ticker
y frescura en /api/knowledge/documents. Fixtures sinteticos con TestClient
y peticiones firmadas, como test_knowledge_routes_tenant_isolation.py.
"""

from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import (
    Company,
    InvestmentPrinciple,
    KnowledgeDocument,
    ProcessingJob,
    Tenant,
    ThesisVersion,
)
from app.seed import seed
from app.services.knowledge_library_service import KnowledgeLibraryService
from app.services.thesis_knowledge_sync import THESIS_KNOWLEDGE_SYNC_JOB_TYPE
from tests.auth_helpers import auth_settings, signed_request

secret = uuid4().hex


def _setup(monkeypatch):
    init_db()
    seed()
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=secret, app_env="local"),
    )
    suffix = uuid4().hex[:8]
    tenant, user = f"kn-sync-{suffix}", f"user-sync-{suffix}"
    client = TestClient(main.app)

    def call(method, path, **kw):
        return signed_request(client, secret, tenant, user, method, path, **kw)

    assert call("GET", "/api/knowledge/collections").status_code == 200
    with SessionLocal() as db:
        tenant_id = db.scalar(select(Tenant.id).where(Tenant.external_id == tenant))
    assert tenant_id
    return client, call, tenant_id, suffix


def _seed_thesis_and_failed_job(tenant_id, suffix):
    ticker = f"T{suffix.upper()}"
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        company = Company(
            ticker=ticker,
            name="Sync Test",
            exchange="TEST",
            currency="USD",
            sector="Technology",
            industry="Software",
            company_type="operating_company",
            valuation_model="standard_dcf",
            factor_tags=["software"],
        )
        db.add(company)
        db.flush()
        thesis = ThesisVersion(
            company_id=company.id,
            version=1,
            status="final",
            thesis_markdown="# Tesis",
            executive_summary="Resumen ejecutivo de prueba con contenido suficiente.",
            rating="watch",
            hypothesis="Hipotesis de prueba con texto suficiente para la ingesta.",
        )
        db.add(thesis)
        db.flush()
        job = ProcessingJob(
            job_type=THESIS_KNOWLEDGE_SYNC_JOB_TYPE,
            entity_type="thesis_version",
            entity_id=thesis.id,
            status="failed",
            result={
                "ticker": ticker,
                "thesis_version_id": thesis.id,
                "thesis_version": 1,
                "published": True,
                "document_id": None,
            },
            error="RuntimeError",
        )
        db.add(job)
        db.commit()
        return ticker, thesis.id, job.id


def test_panel_lista_fallidas_y_reintento_las_completa(monkeypatch):
    _, call, tenant_id, suffix = _setup(monkeypatch)
    ticker, thesis_id, job_id = _seed_thesis_and_failed_job(tenant_id, suffix)

    failed = call("GET", "/api/knowledge/thesis-sync/failed")
    assert failed.status_code == 200
    items = failed.json()
    assert len(items) == 1
    assert items[0]["id"] == job_id
    assert items[0]["status"] == "failed"
    assert items[0]["error"] == "RuntimeError"
    assert items[0]["result"]["ticker"] == ticker

    retried = call("POST", f"/api/knowledge/thesis-sync/{job_id}/retry")
    assert retried.status_code == 200
    assert retried.json()["status"] == "completed"
    assert retried.json()["result"]["retry_status"] == "indexed"
    assert isinstance(retried.json()["result"]["document_id"], int)

    assert call("GET", "/api/knowledge/thesis-sync/failed").json() == []
    docs = call("GET", "/api/knowledge/documents", params={"ticker": ticker}).json()
    assert any(d["title"] == f"Tesis {ticker} v1 (publicada)" for d in docs)


def test_reintento_de_trabajo_inexistente_es_404(monkeypatch):
    _, call, _, _ = _setup(monkeypatch)
    assert call("POST", "/api/knowledge/thesis-sync/999999/retry").status_code == 404
    assert call("GET", "/api/knowledge/thesis-sync/failed").json() == []


def test_reintento_exige_trabajo_fallido_409(monkeypatch):
    """Un trabajo completado NO se reintenta: 409 y la fila no se toca."""
    _, call, tenant_id, suffix = _setup(monkeypatch)
    _, _, job_id = _seed_thesis_and_failed_job(tenant_id, suffix)
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        job = db.get(ProcessingJob, job_id)
        job.status = "completed"
        job.error = None
        db.commit()

    retried = call("POST", f"/api/knowledge/thesis-sync/{job_id}/retry")
    assert retried.status_code == 409
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        job = db.get(ProcessingJob, job_id)
        assert job.status == "completed"
        assert "retried_at" not in (job.result or {})


def test_principios_por_ticker_solo_los_de_sus_documentos(monkeypatch):
    _, call, tenant_id, suffix = _setup(monkeypatch)
    ticker = f"P{suffix.upper()}"
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        doc = KnowledgeDocument(
            tenant_id=tenant_id,
            title="Carta con principios",
            author="Autor",
            document_type="fund_letter",
            status="ready",
            ticker=ticker,
        )
        db.add(doc)
        db.flush()
        db.add(InvestmentPrinciple(
            tenant_id=tenant_id,
            knowledge_document_id=doc.id,
            principle="No pagar de mas por crecer.",
            principle_fingerprint=f"fp-{suffix}",
            category="Valoracion",
            exact_fragment="No pagar de mas por crecer.",
            status="approved",
        ))
        db.commit()

    mine = call(
        "GET", "/api/knowledge/principles",
        params={"ticker": ticker, "status": "approved"},
    )
    assert mine.status_code == 200
    assert len(mine.json()) == 1
    assert mine.json()[0]["principle"] == "No pagar de mas por crecer."
    other = call(
        "GET", "/api/knowledge/principles",
        params={"ticker": "ZZZZ", "status": "approved"},
    )
    assert other.json() == []


def test_documents_expone_frescura(monkeypatch):
    _, call, tenant_id, suffix = _setup(monkeypatch)
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        ingested = KnowledgeLibraryService().ingest_bytes(
            db,
            title=f"Nota frescura {suffix}",
            content=f"Contenido con sustancia {suffix} para fragmentar en varios trozos.".encode(),
            filename="nota.txt",
            document_type="personal_note",
            author="audit",
            language="es",
            content_type="text/plain",
        )
    document_id = ingested["knowledge_document_id"]
    docs = call("GET", "/api/knowledge/documents").json()
    mine = next(d for d in docs if d["id"] == document_id)
    assert mine["ingested_at"] == mine["created_at"]
    assert isinstance(mine["chunk_count"], int) and mine["chunk_count"] >= 1
    assert isinstance(mine["rag_indexed_chunks"], int)
    assert mine["rag_collection"] == "portfolio_research_documents"
    assert mine["stale"] is False
