"""Mensajes de cola manipulados: un (tenant_id, row_id) cruzado no actua.

Los actores Dramatiq reciben tenant_id y user_id en el mensaje y abren la
sesion con _session (fail-closed: tenant inexistente o inactivo = error).
Un mensaje que empareja el tenant de B con una fila de A (manipulado en el
broker, o reencaminado por un bug) NO puede leerla ni escribirla: la sesion
ligada a B la hace invisible.

La frontera de confianza es el broker (Redis en red privada con password,
sin puertos publicados): estas sondas fijan la defensa en profundidad por
encima de el.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.core.database import SessionLocal, init_db
from app.models import KnowledgeDocument, ProcessingJob, Tenant
from app.workers import dramatiq_app


@pytest.fixture()
def tenants():
    init_db()
    suffix = uuid4().hex[:8]
    with SessionLocal() as db:
        rows = {}
        for name in ("a", "b"):
            tenant = Tenant(external_id=f"wmq-{name}-{suffix}", name=f"Workspace {name}")
            db.add(tenant)
            db.commit()
            db.refresh(tenant)
            rows[name] = tenant.id
    return rows


def _seed_knowledge_job(tenant_id: int) -> tuple[int, int]:
    with SessionLocal() as db:
        document = KnowledgeDocument(
            tenant_id=tenant_id, title="Doc privado de A",
            document_type="memo", language="es", status="ready",
        )
        db.add(document)
        db.commit()
        db.refresh(document)
        job = ProcessingJob(
            tenant_id=tenant_id, job_type="extract_principles",
            entity_type="knowledge_document", entity_id=document.id,
            status="queued",
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        return job.id, document.id


def test_mensaje_con_tenant_ajeno_no_toca_el_job_ni_el_documento(tenants):
    """Sonda clave: actor con (processing_job_id de A, tenant_id de B).

    La sesion se liga a B: el job de A es invisible, no pasa a 'running' y
    el documento no se procesa. Mata el mutante del listener de tenant:
    sin el, el actor encontraria la fila y la marcaria 'running'.
    """
    job_id, document_id = _seed_knowledge_job(tenants["a"])

    try:
        dramatiq_app.extract_knowledge_principles.fn(
            job_id, tenant_id=tenants["b"], user_id="user-b",
        )
    except Exception:
        pass  # el hallazgo seria una ESCRITURA, no un error controlado

    with SessionLocal() as db:
        job = db.get(ProcessingJob, job_id)
        assert job.status == "queued", f"el job de A cambio: {job.status}"
        assert job.started_at is None
        assert job.progress_current == 0
        document = db.get(KnowledgeDocument, document_id)
        assert document.status == "ready"


def test_mensaje_con_tenant_ajeno_no_extrae_kpis_del_documento(tenants):
    from app.models import Document

    with SessionLocal() as db:
        document = Document(
            tenant_id=tenants["a"], title="Resultados A",
            source_type="manual", metadata_={"marca": "privada"},
        )
        db.add(document)
        db.commit()
        db.refresh(document)
        document_id = document.id

    result = dramatiq_app.extract_document_kpis.fn(
        document_id, tenant_id=tenants["b"], user_id="user-b",
    )

    # La sonda exige el camino "documento invisible para la sesion de B":
    # otro error cualquiera (p.ej. red) no prueba el aislamiento.
    assert result.get("status") == "error", result
    assert "was not found" in str(result.get("error", {}).get("message", "")), result
    with SessionLocal() as db:
        document = db.get(Document, document_id)
        assert document.metadata_ == {"marca": "privada"}


def test_mensaje_con_tenant_inexistente_falla_cerrado(tenants):
    """_session exige tenant activo: un id inexistente es error estructurado,
    nunca una sesion sin acotar."""
    job_id, _ = _seed_knowledge_job(tenants["a"])

    result = dramatiq_app.refresh_paper_trades.fn(tenant_id=999999999, user_id="user-x")
    assert result.get("status") != "ok"
    # Y el job de A sigue intacto (ningun actor corrio con contexto alguno).
    with SessionLocal() as db:
        assert db.get(ProcessingJob, job_id).status == "queued"
