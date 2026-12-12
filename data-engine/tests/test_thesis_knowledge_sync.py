"""La aprobacion de una tesis la indexa como conocimiento (y lo retira).

Sin red: la ingesta usa el almacen local de APP_ENV=test y el provider LLM
de prueba no se llega a usar (la ingesta no extrae principios).
"""

from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal, init_db
from app.models import (
    Company,
    KnowledgeChunk,
    KnowledgeCollection,
    KnowledgeDocument,
    ProcessingJob,
    ThesisVersion,
)
from app.services.thesis_approval_service import apply_approval_decision
from app.services import thesis_knowledge_sync
from app.services.thesis_knowledge_sync import THESIS_KNOWLEDGE_SYNC_JOB_TYPE, sync_thesis_knowledge


@pytest.fixture
def db_thesis():
    init_db()
    db = SessionLocal()
    ticker = f"K{uuid4().hex[:8].upper()}"
    company = Company(
        ticker=ticker,
        name="Knowledge Sync Test",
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
    db.commit()
    db.refresh(thesis)
    try:
        yield db, company, thesis
    finally:
        db.close()


def _auto_docs(db, ticker):
    return list(
        db.scalars(
            select(KnowledgeDocument).where(
                KnowledgeDocument.metadata_["auto"].as_string() == "thesis",
                KnowledgeDocument.metadata_["ticker"].as_string() == ticker,
            )
        ).all()
    )


def test_approve_indexes_thesis_as_knowledge(db_thesis):
    db, company, thesis = db_thesis
    apply_approval_decision(db, thesis.id, "approve", via="test")
    docs = _auto_docs(db, company.ticker)
    assert len(docs) == 1
    assert docs[0].document_type == "own_thesis"
    # W-G7: el documento lleva el ticker en la columna (no solo en
    # metadata), para que aparezca en la ficha y en el filtro del chat.
    assert docs[0].ticker == company.ticker
    collection = db.get(KnowledgeCollection, docs[0].collection_id)
    assert collection is not None
    assert collection.name == "Tesis publicadas"
    chunks = list(
        db.scalars(
            select(KnowledgeChunk).where(
                KnowledgeChunk.knowledge_document_id == docs[0].id
            )
        ).all()
    )
    assert chunks, "la tesis publicada debe quedar fragmentada para el RAG"


def test_reject_published_removes_knowledge(db_thesis):
    db, company, thesis = db_thesis
    apply_approval_decision(db, thesis.id, "approve", via="test")
    assert len(_auto_docs(db, company.ticker)) == 1
    apply_approval_decision(db, thesis.id, "reject", via="test")
    assert _auto_docs(db, company.ticker) == []


def test_new_version_replaces_previous_document(db_thesis):
    db, company, thesis = db_thesis
    apply_approval_decision(db, thesis.id, "approve", via="test")
    newer = ThesisVersion(
        company_id=company.id,
        version=2,
        status="final",
        thesis_markdown="# Tesis v2",
        executive_summary="Resumen ejecutivo renovado con contenido suficiente.",
        rating="watch",
        hypothesis="Hipotesis renovada con texto suficiente para la ingesta.",
    )
    db.add(newer)
    db.commit()
    db.refresh(newer)
    apply_approval_decision(db, newer.id, "approve", via="test")
    docs = _auto_docs(db, company.ticker)
    assert len(docs) == 1
    assert docs[0].metadata_["thesis_version_id"] == newer.id


def test_reject_unpublished_keeps_older_published_document(db_thesis):
    db, company, thesis = db_thesis
    apply_approval_decision(db, thesis.id, "approve", via="test")
    newer = ThesisVersion(
        company_id=company.id,
        version=2,
        status="final",
        thesis_markdown="# Tesis v2",
        executive_summary="Otro resumen de prueba con contenido suficiente.",
        rating="watch",
    )
    db.add(newer)
    db.commit()
    db.refresh(newer)
    apply_approval_decision(db, newer.id, "reject", via="test")
    docs = _auto_docs(db, company.ticker)
    assert len(docs) == 1
    assert docs[0].metadata_["thesis_version_id"] == thesis.id


def test_approve_reports_indexed_status(db_thesis):
    db, company, thesis = db_thesis
    out: dict = {}
    apply_approval_decision(db, thesis.id, "approve", via="test", out=out)
    assert out["knowledge_sync"]["status"] == "indexed"
    assert isinstance(out["knowledge_sync"]["document_id"], int)


def test_second_approve_reports_unchanged(db_thesis):
    db, company, thesis = db_thesis
    apply_approval_decision(db, thesis.id, "approve", via="test")
    out: dict = {}
    apply_approval_decision(db, thesis.id, "approve", via="test", out=out)
    assert out["knowledge_sync"]["status"] == "unchanged"
    assert isinstance(out["knowledge_sync"]["document_id"], int)
    # Idempotente: sigue habiendo un unico documento automatico.
    assert len(_auto_docs(db, company.ticker)) == 1


def test_reject_reports_removed_status(db_thesis):
    db, company, thesis = db_thesis
    apply_approval_decision(db, thesis.id, "approve", via="test")
    out: dict = {}
    apply_approval_decision(db, thesis.id, "reject", via="test", out=out)
    assert out["knowledge_sync"] == {"status": "removed", "document_id": None}


def test_reject_without_document_reports_none(db_thesis):
    db, company, thesis = db_thesis
    out: dict = {}
    apply_approval_decision(db, thesis.id, "reject", via="test", out=out)
    assert out["knowledge_sync"] == {"status": "none", "document_id": None}


def test_sync_failure_reports_failed_and_never_raises(db_thesis, monkeypatch):
    db, company, thesis = db_thesis

    def _boom(*args, **kwargs):
        raise RuntimeError("ingesta rota")

    monkeypatch.setattr(
        "app.services.thesis_knowledge_sync._sync", _boom
    )
    out: dict = {}
    apply_approval_decision(db, thesis.id, "approve", via="test", out=out)
    # La aprobacion se mantiene; el fallo de indexado se reporta, no se oculta.
    db.refresh(thesis)
    assert thesis.status == "published"
    assert out["knowledge_sync"] == {
        "status": "failed",
        "document_id": None,
        "error": "RuntimeError",
    }


def test_fallo_de_sync_queda_persistido_para_el_panel(db_thesis, monkeypatch):
    """W-G7: un fallo de sync crea la fila que lista /knowledge (con reintento)."""
    db, company, thesis = db_thesis

    def _boom(*args, **kwargs):
        raise RuntimeError("ingesta rota")

    monkeypatch.setattr("app.services.thesis_knowledge_sync._sync", _boom)
    apply_approval_decision(db, thesis.id, "approve", via="test")
    jobs = list(
        db.scalars(
            select(ProcessingJob).where(
                ProcessingJob.job_type == THESIS_KNOWLEDGE_SYNC_JOB_TYPE,
                ProcessingJob.entity_type == "thesis_version",
                ProcessingJob.entity_id == thesis.id,
            )
        ).all()
    )
    assert len(jobs) == 1
    job = jobs[0]
    assert job.status == "failed"
    assert job.error == "RuntimeError"
    assert job.result["ticker"] == company.ticker
    assert job.result["thesis_version_id"] == thesis.id
    assert job.result["thesis_version"] == thesis.version
    assert job.result["published"] is True


def test_exito_de_sync_no_crea_fila_de_panel(db_thesis):
    """W-G7: solo los fallos se persisten; los exitos no ensucian el panel."""
    db, company, thesis = db_thesis
    apply_approval_decision(db, thesis.id, "approve", via="test")
    assert (
        db.scalar(
            select(ProcessingJob).where(
                ProcessingJob.job_type == THESIS_KNOWLEDGE_SYNC_JOB_TYPE,
                ProcessingJob.entity_id == thesis.id,
            )
        )
        is None
    )


def test_reaprobar_reintenta_exportacion_rag_v2(db_thesis, monkeypatch):
    """Backfill v2: tesis ya en Biblioteca legacy debe encolarse en v2 al re-sincronizar."""
    db, company, thesis = db_thesis
    calls = []

    def fake_export(db_, company_, thesis_, markdown):
        calls.append((company_.ticker, thesis_.version, bool(markdown.strip())))
        return {"status": "queued", "source_id": 1, "dispatched": True}

    monkeypatch.setattr(thesis_knowledge_sync, "_export_thesis_to_rag_v2", fake_export)
    first = sync_thesis_knowledge(db, company, thesis, published=True)
    assert first["status"] == "indexed" and first["rag_v2"]["status"] == "queued"
    second = sync_thesis_knowledge(db, company, thesis, published=True)
    assert second["status"] == "unchanged" and second["rag_v2"]["status"] == "queued"
    assert len(calls) == 2 and all(c[2] for c in calls)
