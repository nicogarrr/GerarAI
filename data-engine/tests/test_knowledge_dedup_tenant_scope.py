"""Pin: el dedup por checksum de la biblioteca es POR TENANT, nunca global.

El select de dedup no lleva filtro explicito de tenant; lo acota el
with_loader_criteria de _scope_tenant_queries (database.py). Si alguien lo
quita (o abre include_all_tenants), subir un contenido que ya tiene OTRO
tenant devuelve "duplicate" con el knowledge_document_id ajeno: confirma la
existencia de ese contenido en otro tenant (fuga). Este pin lo mata.

Medido: tenant1 y tenant2 con el mismo contenido reciben cada uno su propio
documento; sin tenant (dev sin auth) el dedup global legacy sigue.
"""

from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Tenant
from app.services.knowledge_library_service import KnowledgeLibraryService

CONTENT = b"Mismo contenido en dos tenants, texto suficiente para parsear."


def _ingest(service, db, tag):
    return service.ingest_bytes(
        db,
        title=f"Doc {tag}",
        content=CONTENT,
        filename=f"doc-{tag}.txt",
        document_type="personal_note",
        language="en",
        content_type="text/plain",
    )


def test_mismo_contenido_en_dos_tenants_cada_uno_su_documento():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        tenant1 = Tenant(external_id=f"s1-{uuid4().hex[:8]}", name="S1")
        tenant2 = Tenant(external_id=f"s2-{uuid4().hex[:8]}", name="S2")
        db.add_all([tenant1, tenant2])
        db.flush()
        service = KnowledgeLibraryService()

        db.info["tenant_id"] = tenant1.id
        r1 = _ingest(service, db, uuid4().hex)
        assert r1["status"] == "ingested"

        db.info["tenant_id"] = tenant2.id
        r2 = _ingest(service, db, uuid4().hex)
        # Nunca "duplicate" con el id ajeno: documento propio.
        assert r2["status"] == "ingested"
        assert r2["knowledge_document_id"] != r1["knowledge_document_id"]

        # Y dentro del mismo tenant el dedup sigue funcionando.
        r2b = _ingest(service, db, uuid4().hex)
        assert r2b["status"] == "duplicate"
        assert r2b["knowledge_document_id"] == r2["knowledge_document_id"]
