"""Social sobre tesis SUBIDAS: comentarios, likes, fork y avisos.

La actividad vive en el tenant de quien actúa; el autor la ve derivada en
su bandeja. Correo/push solo con opt-in «community_activity» del autor.
"""
import pytest
import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.core.database  # noqa: F401 - registra listeners de tenant
from app.models import KnowledgeChunk, KnowledgeDocument
from app.models.community_thesis import CommunityThesisPublication
from app.services import community_thesis_service as service


@pytest.fixture
def db():
    eng = sa.create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    app.core.database.Base.metadata.create_all(eng)
    factory = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
    with factory() as session:
        doc = KnowledgeDocument(
            tenant_id=1, title="Tesis SAN", author="luz", document_type="own_thesis",
            ticker="SAN", language="es", status="ready", metadata_={})
        session.add(doc)
        session.flush()
        session.add(KnowledgeChunk(
            tenant_id=1, knowledge_document_id=doc.id, chunk_index=0,
            content="Banco sólido con PER de 8x.", token_count=6,
            source_locator={}, metadata_={}))
        pub = CommunityThesisPublication(
            tenant_id=1, user_id="author", author_username="luz",
            document_id=doc.id, title="Tesis SAN", ticker="SAN",
            summary="Resumen", visibility="public", version=1)
        private_doc = KnowledgeDocument(
            tenant_id=1, title="Privada", author="luz",
            document_type="own_thesis", language="es", status="ready",
            metadata_={})
        session.add(private_doc)
        session.flush()
        private = CommunityThesisPublication(
            tenant_id=1, user_id="author", author_username="luz",
            document_id=private_doc.id, title="Privada",
            visibility="private", version=1)
        paid_doc = KnowledgeDocument(
            tenant_id=1, title="De pago", author="luz",
            document_type="own_thesis", language="es", status="ready",
            metadata_={})
        session.add(paid_doc)
        session.flush()
        paid = CommunityThesisPublication(
            tenant_id=1, user_id="author", author_username="luz",
            document_id=paid_doc.id, title="De pago", visibility="paid",
            price_cents=900, version=1)
        session.add_all([pub, private, paid])
        session.commit()
        session.info.update(public_id=pub.id, private_id=private.id,
                            paid_id=paid.id)
        yield session
    eng.dispose()


def as_user(db, tenant_id, user_id, username):
    db.info.update(tenant_id=tenant_id, user_id=user_id, username=username)


def test_comentarios_likes_y_bandeja_del_autor(db):
    pub_id = db.info["public_id"]
    as_user(db, 2, "reader", "marco")
    comment = service.create_comment(db, pub_id, "  Buen   análisis ")
    assert comment["body"] == "Buen análisis"
    assert comment["author"] == "marco"
    assert service.toggle_like(db, pub_id) == {"liked": True, "like_count": 1}
    assert service.toggle_like(db, pub_id) == {"liked": False, "like_count": 0}
    service.toggle_like(db, pub_id)
    items = service.list_comments(db, pub_id)["items"]
    assert [i["body"] for i in items] == ["Buen análisis"]
    # Sin opt-in de canal: bandeja sí, correo/push no.
    as_user(db, 1, "author", "luz")
    inbox = service.notifications(db)
    assert [i["kind"] for i in inbox["items"]] == ["like", "comment"] or \
        {i["kind"] for i in inbox["items"]} == {"like", "comment"}
    assert inbox["channels"] == {"email": False, "push": False}
    detail = service.detail(db, pub_id)
    assert detail["like_count"] == 1
    assert detail["comment_count"] == 1
    # El autor modera comentarios en su tesis.
    assert service.delete_comment(db, pub_id, comment["id"])["deleted"]


def test_privada_invisible_y_pago_sin_fork(db):
    as_user(db, 2, "reader", "marco")
    with pytest.raises(service.CommunityThesisError) as exc:
        service.create_comment(db, db.info["private_id"], "hola")
    assert exc.value.status == 404
    with pytest.raises(service.CommunityThesisError) as exc:
        service.toggle_like(db, db.info["private_id"])
    assert exc.value.status == 404
    # De pago sin derecho: comentar/like sobre el resumen sí, fork no.
    service.create_comment(db, db.info["paid_id"], "¿Merece la pena?")
    with pytest.raises(service.CommunityThesisError) as exc:
        service.fork(db, db.info["paid_id"])
    assert exc.value.status == 402


def test_fork_privado_con_procedencia_e_idempotente(db):
    pub_id = db.info["public_id"]
    as_user(db, 2, "reader", "marco")
    forked = service.fork(db, pub_id)
    assert forked["visibility"] == "private"
    assert forked["mine"] is True
    assert forked["forked_from_publication_id"] == pub_id
    assert forked["forked_from_author"] == "luz"
    assert forked["chunks"][0]["content"].startswith("Banco sólido")
    again = service.fork(db, pub_id)
    assert again["id"] == forked["id"]
    as_user(db, 1, "author", "luz")
    assert service.detail(db, pub_id)["fork_count"] == 1
    assert any(i["kind"] == "fork"
               for i in service.notifications(db)["items"])
    with pytest.raises(service.CommunityThesisError):
        service.fork(db, pub_id)  # el autor no hace fork de lo suyo


def test_comentar_exige_nombre_publico(db):
    as_user(db, 2, "reader", None)
    with pytest.raises(service.CommunityThesisError) as exc:
        service.create_comment(db, db.info["public_id"], "hola")
    assert exc.value.status == 422


def test_ruta_notifications_no_queda_sombreada(db):
    # GET /notifications debe declararse antes que GET /{publication_id}:
    # si no, FastAPI casa «notifications» como id y responde 422 siempre.
    from app.api.routes.community_theses import router

    paths = [route.path for route in router.routes]
    assert paths.index("/notifications") < paths.index("/{publication_id}")


def test_correcciones_no_filtran_noticias_de_otro_tenant(db):
    from datetime import UTC, datetime, timedelta

    from app.models import Company, NewsEvent
    from app.models.community_thesis import CommunityThesisPublication

    pub = db.get(CommunityThesisPublication, db.info["public_id"])
    pub.published_at = datetime.now(UTC) - timedelta(days=30)
    company = Company(ticker="SAN", name="Banco Ejemplo", exchange="BME",
                      currency="EUR", company_type="bank",
                      valuation_model="dcf")
    db.add(company)
    db.flush()
    when = datetime.now(UTC) - timedelta(days=1)
    db.add_all([
        NewsEvent(tenant_id=99, company_id=company.id, date=when,
                  title="Noticia privada de otro tenant", source="Reuters",
                  url="https://example.com/privada", materiality_score=90),
        NewsEvent(tenant_id=1, company_id=company.id, date=when,
                  title="Noticia del tenant del autor", source="Reuters",
                  url="https://example.com/autor", materiality_score=90),
    ])
    db.commit()
    as_user(db, 2, "reader", "marco")
    data = service.check_corrections(db, pub.id)
    titles = [c["citation"].get("news_title") for c in data["corrections"]]
    assert "Noticia del tenant del autor" in titles
    assert "Noticia privada de otro tenant" not in titles


def test_adoptar_indexa_en_el_rag_y_quitar_borra_puntos(db, monkeypatch):
    calls = []

    class FakeIndex:
        def delete_knowledge_document_points(self, tenant_id, document_id):
            calls.append(("delete", tenant_id, document_id))
            return 1

        def ingest_knowledge_document(self, db_, document):
            calls.append(("ingest", document.id))
            return {"chunks_indexed": 1}

    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_INGEST", "1")
    monkeypatch.setattr("app.services.rag.RAGIndex", FakeIndex)
    as_user(db, 2, "reader", "marco")
    adopted = service.adopt(db, db.info["public_id"])
    assert adopted["adopted"] is True
    assert [c[0] for c in calls] == ["delete", "ingest"]
    from app.models import KnowledgeDocument as _Doc
    from app.models.community_thesis import CommunityThesisAdoption

    row = db.scalar(select(CommunityThesisAdoption))
    copy = db.get(_Doc, row.copied_document_id)
    assert copy.metadata_["visibility"] == "tenant_private"
    service.unadopt(db, db.info["public_id"])
    assert calls[-1][0] == "delete"


def test_resubir_mismo_fichero_aplica_la_visibilidad_pedida(db):
    from app.models import KnowledgeDocument as _Doc

    as_user(db, 1, "author", "luz")
    content = ("Tesis propia sobre un banco sólido con foso durable "
               "y PER de 8x según mis cuentas.").encode()
    first = service.publish_upload(
        db, title="Mi tesis", summary="", ticker="SAN", visibility="public",
        price_cents=None, language="es", content=content,
        filename="tesis.txt", content_type="text/plain")
    assert first["visibility"] == "public"
    doc = db.scalar(select(_Doc).where(_Doc.title == "Mi tesis"))
    assert doc.metadata_["visibility"] == "community"
    # Mismo fichero, ahora privada: no puede seguir pública.
    second = service.publish_upload(
        db, title="Mi tesis", summary="", ticker="SAN", visibility="private",
        price_cents=None, language="es", content=content,
        filename="tesis.txt", content_type="text/plain")
    assert second["id"] == first["id"]
    assert second["visibility"] == "private"
    db.refresh(doc)
    assert doc.metadata_["visibility"] == "tenant_private"
    # Y de pago tampoco se lee gratis por Biblioteca.
    service.update_visibility(db, first["id"], visibility="paid",
                              price_cents=900, summary=None)
    db.refresh(doc)
    assert doc.metadata_["visibility"] == "tenant_private"
    assert "public" not in doc.metadata_

def test_buscar_en_el_feed_por_titulo_ticker_y_autor(db):
    as_user(db, 2, "reader", "marco")
    assert [i["title"] for i in service.feed(db, query="SAN")["items"]] == ["Tesis SAN"]
    assert [i["title"] for i in service.feed(db, query="luz")["items"]] == \
        ["Tesis SAN", "De pago"] or \
        {i["title"] for i in service.feed(db, query="luz")["items"]} == {"Tesis SAN", "De pago"}
    # La privada ajena no aparece ni buscando su título exacto.
    assert service.feed(db, query="Privada")["items"] == []
    # Comodines literales: % no devuelve todo el feed.
    assert service.feed(db, query="%")["items"] == []
