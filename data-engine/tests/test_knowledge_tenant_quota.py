"""Vector 28: tope de documentos por tenant en la biblioteca de conocimiento.

Sin tope, un usuario firmado sube 15MB por request hasta llenar el disco
(el rate limit frena, no para). Duplicados por checksum no cuentan.
"""

from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Tenant
from app.services import knowledge_library_service as library
from app.services.knowledge_library_service import KnowledgeLibraryService


def _ingest(service, db, tag: str) -> dict:
    content = f"Nota unica {tag} con texto suficiente para el parser minimo.".encode()
    return service.ingest_bytes(
        db,
        title=f"Nota {tag}",
        content=content,
        filename=f"nota-{tag}.txt",
        document_type="personal_note",
        language="en",
        content_type="text/plain",
    )


def test_tope_por_tenant_y_duplicados_no_cuentan(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        tenant1 = Tenant(external_id=f"q1-{uuid4().hex[:8]}", name="T1")
        tenant2 = Tenant(external_id=f"q2-{uuid4().hex[:8]}", name="T2")
        db.add_all([tenant1, tenant2])
        db.flush()

        monkeypatch.setattr(library, "MAX_TENANT_DOCUMENTS", 2)
        service = KnowledgeLibraryService()

        db.info["tenant_id"] = tenant1.id
        tag = uuid4().hex
        first = _ingest(service, db, tag)
        assert first["status"] == "ingested"
        assert _ingest(service, db, uuid4().hex)["status"] == "ingested"
        # Un duplicado NO cuenta contra el tope: con el cupo lleno entra igual.
        again = _ingest(service, db, tag)
        assert again["status"] == "duplicate"
        assert again["knowledge_document_id"] == first["knowledge_document_id"]
        # El tercero UNICO del mismo tenant salta el tope.
        with pytest.raises(ValueError, match="quota exceeded"):
            _ingest(service, db, uuid4().hex)

        # Otro tenant no hereda el tope del primero.
        db.info["tenant_id"] = tenant2.id
        assert _ingest(service, db, uuid4().hex)["status"] == "ingested"

        # Sin tenant (dev/test sin auth): el tope no aplica (comportamiento legacy).
        db.info.pop("tenant_id", None)
        for _ in range(3):
            assert _ingest(service, db, uuid4().hex)["status"] == "ingested"
