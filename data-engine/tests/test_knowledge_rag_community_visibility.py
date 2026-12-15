"""Community privacy changes must withdraw stale v2 citations too."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.models.community_thesis import CommunityThesisPublication
from app.models.knowledge_rag import KnowledgeRagParent, KnowledgeRagSource
from app.services import community_thesis_service
from app.services.knowledge_rag import runtime
from app.services.knowledge_rag.ingest import parent_resolver
from tests.test_community_thesis_social import as_user
from tests.test_community_thesis_social import db as community_db  # noqa: F401 - pytest fixture


@pytest.mark.parametrize("visibility,price", [("private", None), ("paid", 200)])
def test_community_withdrawals_remove_v2_citations(community_db, monkeypatch, visibility, price):
    db = community_db
    as_user(db, 1, "author", "luz")
    publication = db.get(CommunityThesisPublication, db.info["public_id"])
    assert publication is not None
    source = KnowledgeRagSource(
        tenant_id=1, title="Tesis", sha256="a" * 64,
        source_uri=f"legacy://knowledge/{publication.document_id}", filename="file.txt",
        language="es", doc_type="memo", corpus="evergreen", status="indexed", rights="open_license",
    )
    db.add(source)
    db.flush()
    source_id = source.id
    parent_id = str(uuid4())
    db.add(KnowledgeRagParent(
        id=parent_id, source_id=source_id, tenant_id=1, ordinal=0,
        text="Texto de prueba", text_sha256="b" * 64,
    ))
    db.commit()
    deleted = []
    monkeypatch.setattr(runtime, "make_store", lambda _: SimpleNamespace(
        delete_source=lambda tenant, sid: deleted.append((tenant, sid)),
    ))
    assert parent_id in parent_resolver(db)([parent_id])
    out = community_thesis_service.update_visibility(
        db, publication.id, visibility=visibility, price_cents=price, summary=None,
    )
    assert out["visibility"] == visibility
    assert db.get(KnowledgeRagSource, source_id) is None
    assert parent_resolver(db)([parent_id]) == {}
    assert deleted == [(1, source_id)]
