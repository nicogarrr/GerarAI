"""La subida interactiva no modifica ni declara actualizado un duplicado."""

import hashlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes.knowledge import router
from app.core.database import Base, get_db
from app.models import KnowledgeDocument, Tenant


@pytest.mark.parametrize("visibility", ["community", "tenant_private"])
def test_upload_conflicts_on_duplicate_without_changing_visibility(visibility):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    original = b"Una tesis de prueba sobre valor y margen de seguridad."
    with Session(engine) as db:
        tenant = Tenant(external_id="duplicate-upload", name="Prueba")
        db.add(tenant)
        db.flush()
        existing = KnowledgeDocument(
            tenant_id=tenant.id,
            title="Tesis original",
            document_type="own_thesis",
            checksum=hashlib.sha256(original).hexdigest(),
            metadata_={},
        )
        db.add(existing)
        db.flush()
        tenant_id, existing_id = tenant.id, existing.id
        db.commit()

    def db_override():
        with Session(engine) as session:
            session.info.update(tenant_id=tenant_id, username="prueba")
            yield session

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = db_override
    response = TestClient(app).post(
        "/documents/upload",
        data={"title": "Tesis original", "document_type": "own_thesis", "visibility": visibility},
        files={"file": ("tesis.txt", original, "text/plain")},
    )
    assert response.status_code == 409
    assert response.json()["detail"] == {
        "code": "knowledge_upload_duplicate",
        "knowledge_document_id": existing_id,
        "visibility": "tenant_private",
        "price_cents": None,
    }
    with Session(engine) as db:
        current = db.get(KnowledgeDocument, existing_id)
        assert current is not None and current.metadata_ == {}
