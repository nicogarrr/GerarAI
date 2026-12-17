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
                  url="https://example.com/autor", materiality_score=90, metadata_={"public": True}),
        NewsEvent(tenant_id=1, company_id=company.id, date=when,
                  title="Noticia privada del autor", source="Reuters", materiality_score=90),
    ])
    db.commit()
    as_user(db, 2, "reader", "marco")
    data = service.check_corrections(db, pub.id)
    titles = [c["citation"].get("news_title") for c in data["corrections"]]
    assert "Noticia del tenant del autor" in titles
    assert "Noticia privada de otro tenant" not in titles
    assert "Noticia privada del autor" not in titles
    assert data["preview_only"] is True and data["corrections_created"] == 0
    assert service.detail(db, pub.id)["corrections"] == []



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


def test_busqueda_ticker_exacto_precede_coincidencia_textual_y_autor_seguido(db):
    from app.models import ThesisInvestorFollow

    doc = KnowledgeDocument(
        tenant_id=3, title="Tesis de saneamiento", author="nora", document_type="own_thesis",
        ticker="OTHER", language="es", status="ready", metadata_={},
    )
    db.add(doc)
    db.flush()
    candidate = CommunityThesisPublication(
        tenant_id=3, user_id="nora", author_username="nora", document_id=doc.id,
        title=doc.title, ticker=doc.ticker, summary="", visibility="public", version=1,
    )
    db.add(candidate)
    db.add(ThesisInvestorFollow(
        tenant_id=2, user_id="reader", followed_tenant_id=3, followed_user_id="nora",
    ))
    db.commit()
    as_user(db, 2, "reader", "marco")
    # Sin consulta, la coincidencia textual gana por follow; con consulta
    # caseless tiene que bajar una posición, no desaparecer del resultado.
    assert service.feed(db)["items"][0]["id"] == candidate.id
    assert [r["id"] for r in service.feed(db, query="san")["items"]] == [db.info["public_id"], candidate.id]


def test_subida_rechaza_ticker_malformado_antes_de_ingesta(db, monkeypatch):
    as_user(db, 2, "reader", "marco")

    def forbidden(*_args, **_kwargs):
        pytest.fail("un ticker malformado no puede llegar a la ingesta")

    monkeypatch.setattr(service.KnowledgeLibraryService, "ingest_bytes", forbidden)
    publications = select(sa.func.count()).select_from(CommunityThesisPublication).execution_options(
        include_all_tenants=True,
    )
    before = db.scalar(publications)
    with pytest.raises(service.CommunityThesisError, match="no parece un símbolo") as upload:
        service.publish_upload(
            db, title="Tesis de prueba", summary="", ticker="ZZZZNOPE", visibility="public",
            price_cents=None, language="es", content=b"contenido de prueba", filename="sample.md",
            content_type="text/markdown",
        )
    assert upload.value.status == 422
    assert not db.new
    assert db.scalar(publications) == before


def test_lista_rechaza_ticker_malformado_antes_de_crear_token(db, monkeypatch):
    from app.models import SharedList
    from app.services import shared_lists

    as_user(db, 2, "reader", "marco")

    def forbidden(*_args, **_kwargs):
        pytest.fail("un ticker malformado no puede llegar a crear un token")

    monkeypatch.setattr(shared_lists.secrets, "token_urlsafe", forbidden)
    monkeypatch.setattr(shared_lists, "_watchlist_items", lambda _db: [{"symbol": "ZZZZNOPE"}])
    with pytest.raises(shared_lists.CommentError, match="ZZZZNOPE") as share:
        shared_lists.create(db, "watchlist", "Lista de prueba", "", "community")
    assert share.value.status_code == 422
    assert not db.new
    assert db.scalar(select(sa.func.count()).select_from(SharedList)) == 0


def test_nueva_version_retira_la_anterior_de_biblioteca(db):
    from app.models import KnowledgeDocument as _Doc
    from app.services.knowledge_library_service import (
        is_publicly_shareable_knowledge_doc,
    )

    as_user(db, 1, "author", "luz")
    v1 = service.publish_upload(
        db, title="Tesis versionada", summary="", ticker="SAN",
        visibility="public", price_cents=None, language="es",
        content=("Primera versión de la tesis sobre el banco, con foso "
                 "durable y PER de 8x según mis cuentas.").encode(),
        filename="tesis-v1.txt", content_type="text/plain")
    doc_v1 = db.scalar(select(_Doc).where(_Doc.title == "Tesis versionada"))
    assert doc_v1.metadata_["visibility"] == "community"
    v2 = service.publish_new_version(
        db, v1["id"],
        content=("Segunda versión corregida de la tesis sobre el banco, "
                 "con cifras actualizadas y PER de 9x.").encode(),
        filename="tesis-v2.txt", content_type="text/plain")
    assert v2["version"] == 2
    db.refresh(doc_v1)
    # La v1 ya no se comparte: ni metadata community ni shareable.
    assert doc_v1.metadata_["visibility"] == "tenant_private"
    assert "public" not in doc_v1.metadata_
    assert not is_publicly_shareable_knowledge_doc(doc_v1)
    # Y pasar la tesis a privada tampoco resucita la v1.
    service.update_visibility(db, v1["id"], visibility="private",
                              price_cents=None, summary=None)
    db.refresh(doc_v1)
    assert not is_publicly_shareable_knowledge_doc(doc_v1)


def test_nueva_version_no_publica_un_libro_ajeno(db):
    from app.models import KnowledgeDocument as _Doc
    from app.services.knowledge_library_service import KnowledgeLibraryService

    as_user(db, 1, "author", "luz")
    book = ("Libro de un tercero sobre inversión en valor con ejemplos "
            "históricos y cartas anuales de gestores.").encode()
    KnowledgeLibraryService().ingest_bytes(
        db, title="Libro ajeno", document_type="book", author="otro",
        language="es", ticker=None, content=book,
        filename="libro.txt", content_type="text/plain")
    mine = service.publish_upload(
        db, title="Mi tesis nueva", summary="", ticker="SAN",
        visibility="private", price_cents=None, language="es",
        content=("Mi tesis propia sobre el banco con análisis de márgenes "
                 "y capital regulatorio suficiente.").encode(),
        filename="mia.txt", content_type="text/plain")
    with pytest.raises(service.CommunityThesisError) as exc:
        service.publish_new_version(
            db, mine["id"], content=book,
            filename="libro.txt", content_type="text/plain")
    assert exc.value.status == 409
    detail = service.detail(db, mine["id"])
    assert detail["version"] == 1
    doc = db.scalar(select(_Doc).where(_Doc.title == "Libro ajeno"))
    assert doc.metadata_.get("visibility") != "community"


def test_version_superada_no_es_compartible(db):
    from app.models import KnowledgeDocument as _Doc
    from app.services.knowledge_library_service import (
        is_publicly_shareable_knowledge_doc,
    )

    doc = _Doc(
        tenant_id=1, title="Vieja", author="luz",
        document_type="own_thesis", language="es", status="ready",
        metadata_={"visibility": "community", "public": True,
                   "public_license": "Tesis propia compartida",
                   "upload": {"version": 1, "is_latest": False}})
    assert not is_publicly_shareable_knowledge_doc(doc)
    doc.metadata_ = {**doc.metadata_,
                     "upload": {"version": 2, "is_latest": True}}
    assert is_publicly_shareable_knowledge_doc(doc)


def test_correccion_per_se_refresca_sin_duplicarse(db):
    from app.models import CalculatedMetric, Company, FinancialFact

    company = Company(ticker="SAN", name="Banco Ejemplo", exchange="BME",
                      currency="EUR", company_type="bank",
                      valuation_model="dcf")
    db.add(company)
    db.flush()
    fact = FinancialFact(company_id=company.id, metric="net_income", value=100,
                         fiscal_year=2025, period="annual", source_type="sec")
    db.add(fact)
    db.flush()
    metric = CalculatedMetric(
        company_id=company.id, metric="pe_ratio", source_fact_ids=[fact.id],
        period="ttm", status="ok", value=20.0,
        formula="precio / BPA")
    db.add(metric)
    db.commit()
    as_user(db, 1, "author", "luz")
    first = service.check_corrections(db, db.info["public_id"])
    assert first["corrections_created"] == 1
    assert first["corrections"][0]["claim_excerpt"] == \
        "Banco sólido con PER de 8x."
    assert "20.0x" in first["corrections"][0]["correction"]
    # El precio se mueve y el PER calculado cambia: misma corrección
    # refrescada, no una segunda acumulada.
    metric.value = 24.0
    db.commit()
    second = service.check_corrections(db, db.info["public_id"])
    assert second["corrections_created"] == 0
    assert len(second["corrections"]) == 1
    assert "24.0x" in second["corrections"][0]["correction"]


def test_per_correction_requires_public_provenance_for_every_source_fact(db):
    from app.models import CalculatedMetric, Company, FinancialFact

    company = Company(ticker="SAN", name="Banco Ejemplo", exchange="BME",
                      currency="EUR", company_type="bank", valuation_model="dcf")
    db.add(company)
    db.flush()
    public_fact = FinancialFact(
        company_id=company.id, metric="net_income", value=100, fiscal_year=2025, period="annual",
        source_type="sec", source_id=None, is_reported=True)
    manual_fact = FinancialFact(
        company_id=company.id, metric="net_income", value=100, fiscal_year=2025, period="annual",
        source_type="manual", source_id=None, is_reported=True)
    db.add_all([public_fact, manual_fact])
    db.flush()
    metric = CalculatedMetric(company_id=company.id, metric="pe_ratio", period="ttm",
                              status="ok", value=20.0, formula="precio / BPA",
                              source_fact_ids=[manual_fact.id])
    db.add(metric)
    db.commit()
    as_user(db, 1, "author", "luz")
    assert service.check_corrections(db, db.info["public_id"])["corrections_created"] == 0
    metric.source_fact_ids = []
    db.commit()
    assert service.check_corrections(db, db.info["public_id"])["corrections_created"] == 0
    metric.source_fact_ids = [public_fact.id]
    db.commit()
    assert service.check_corrections(db, db.info["public_id"])["corrections_created"] == 1


def test_buscar_en_el_texto_solo_donde_puedes_leer(db):
    # Fragmentos con una palabra que no está en título/resumen/ticker/autor.
    from app.models import KnowledgeChunk as _Chunk
    from app.models.community_thesis import CommunityThesisPublication as _Pub

    for pub_id, word in ((db.info["public_id"], "zapatillas"),
                         (db.info["paid_id"], "sombreros"),
                         (db.info["private_id"], "bufandas")):
        pub = db.get(_Pub, pub_id)
        db.add(_Chunk(tenant_id=1, knowledge_document_id=pub.document_id,
                      chunk_index=9, content=f"Texto sobre {word} del banco.",
                      token_count=5, source_locator={}, metadata_={}))
    db.commit()
    as_user(db, 2, "reader", "marco")
    # Pública: el texto se busca. De pago ajena: no (oráculo de paywall).
    # Privada ajena: ni existe.
    assert [i["id"] for i in service.feed(db, query="zapatillas")["items"]] == \
        [db.info["public_id"]]
    assert service.feed(db, query="sombreros")["items"] == []
    assert service.feed(db, query="bufandas")["items"] == []
    # La tuya privada sí se busca por texto.
    as_user(db, 1, "author", "luz")
    assert [i["id"] for i in service.feed(db, query="bufandas")["items"]] == \
        [db.info["private_id"]]


def test_feed_conteos_en_lote_coherentes(db):
    as_user(db, 2, "reader", "marco")
    service.toggle_like(db, db.info["public_id"])
    service.create_comment(db, db.info["public_id"], "Buena tesis")
    service.fork(db, db.info["public_id"])
    service.adopt(db, db.info["public_id"])
    items = {i["id"]: i for i in service.feed(db)["items"]}
    public = items[db.info["public_id"]]
    assert public["like_count"] == 1 and public["my_like"] is True
    assert public["comment_count"] == 1
    assert public["fork_count"] == 1
    assert public["adopted"] is True
    assert public["corrections_count"] == 0


def test_comentarios_rechazan_datos_personales_enlaces_y_promesas(db):
    pub_id = db.info["public_id"]
    as_user(db, 2, "reader", "marco")
    for body in (
        "Escribeme a marco@example.com y lo vemos",
        "Mi telefono es 612 345 678, llamame",
        "Entra en www.captacion.example y duplica",
        "Rentabilidad garantizada del 20 por ciento",
    ):
        with pytest.raises(service.CommunityThesisError) as exc:
            service.create_comment(db, pub_id, body)
        assert exc.value.status == 422
    # La discusion legitima sigue entrando.
    ok = service.create_comment(db, pub_id, "El PER de 8x me parece exigente.")
    assert ok["body"].startswith("El PER")
    assert len(service.list_comments(db, pub_id)["items"]) == 1


def test_adopt_fork_sync_and_unadopt_with_v2_without_shared_inbox(db, monkeypatch, tmp_path):
    from qdrant_client import QdrantClient

    from app.core.config import Settings
    from app.models.community_thesis import CommunityThesisAdoption
    from app.models.knowledge_rag import KnowledgeRagSource
    from app.services.knowledge_rag import runtime
    from app.services.knowledge_rag.ingest import parent_resolver
    from app.services.knowledge_rag.jobs import run_ingest_job
    from app.services.knowledge_rag.retrieval import search_knowledge
    from app.services.knowledge_rag.store import KnowledgeStore, SearchFilters
    from app.workers.knowledge_rag_actors import ingest_knowledge_source
    from tests.knowledge_rag_helpers import FakeEmbedder, fake_count

    settings = Settings(_env_file=None, knowledge_rag_enabled=True, knowledge_rag_inbox_dir=tmp_path / "absent")
    monkeypatch.setenv("KNOWLEDGE_RAG_ENABLED", "1")
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_INGEST", "0")
    monkeypatch.setattr(runtime, "get_settings", lambda: settings)
    sent = []
    monkeypatch.setattr(ingest_knowledge_source, "send", lambda sid, **kwargs: sent.append((sid, kwargs)))
    store = KnowledgeStore(QdrantClient(":memory:"), "copies")
    monkeypatch.setattr(runtime, "make_store", lambda _: store)
    embedder = FakeEmbedder()
    pub_id = db.info["public_id"]
    as_user(db, 2, "reader", "marco")
    service.adopt(db, pub_id)
    adopted = db.scalar(select(CommunityThesisAdoption))
    assert adopted is not None
    adopted_id = adopted.copied_document_id
    service.fork(db, pub_id)
    assert len(sent) == 2
    assert all(kwargs["tenant_id"] == 2 for _, kwargs in sent)
    source_ids = [sid for sid, _ in sent]
    for sid in source_ids:
        result = run_ingest_job(db, sid, settings, store=store, embedder=embedder, counter=fake_count)
        assert result["status"] == "ok", result
    own = db.get(KnowledgeRagSource, source_ids[0])
    forked = db.get(KnowledgeRagSource, source_ids[1])
    assert own is not None and forked is not None
    assert own.source_uri == f"legacy://knowledge/{adopted_id}"
    assert own.rights == forked.rights == "private_use"
    assert forked.source_uri != own.source_uri
    assert not settings.knowledge_rag_inbox_dir.exists()

    as_user(db, 1, "author", "luz")
    publication = db.get(CommunityThesisPublication, pub_id)
    assert publication is not None
    source_chunk = db.scalar(select(KnowledgeChunk).where(KnowledgeChunk.knowledge_document_id == publication.document_id))
    assert source_chunk is not None
    source_chunk.content = "Banco sólido con liquidez récord y PER de 14x."
    publication.version += 1
    db.commit()
    as_user(db, 2, "reader", "marco")
    service.sync_adoption(db, pub_id)
    assert len(sent) == 3 and db.get(KnowledgeRagSource, source_ids[0]) is None
    current_id = sent[-1][0]
    assert run_ingest_job(db, current_id, settings, store=store, embedder=embedder, counter=fake_count)["status"] == "ok"
    citations = search_knowledge(
        "Banco sólido liquidez", tenant_id=2, store=store, embedder=embedder,
        resolve_parents=parent_resolver(db), filters=SearchFilters(source_ids=(current_id,)),
    ).citations
    assert any("liquidez récord" in c.quote and c.source_uri == f"legacy://knowledge/{adopted_id}" for c in citations)
    # Reindex masivo vuelve a despachar fuentes indexadas tras perder Qdrant.
    store.delete_source(2, current_id)
    assert run_ingest_job(db, current_id, settings, store=store, embedder=embedder, counter=fake_count)["status"] == "ok"
    points, _ = store.client.scroll("copies", limit=50, with_payload=True)
    assert any(p.payload and p.payload["source_id"] == current_id for p in points)
    service.unadopt(db, pub_id)
    assert db.get(KnowledgeRagSource, current_id) is None
    assert db.get(KnowledgeRagSource, source_ids[1]) is not None


@pytest.mark.parametrize("body", ["<b>Opinión</b>", "&lt;b&gt;Opinión&lt;/b&gt;", "**Opinión**"])
def test_uploaded_thesis_comments_accept_plain_text_only(db, body):
    pub_id = db.info["public_id"]
    as_user(db, 2, "reader", "marco")
    with pytest.raises(service.CommunityThesisError) as exc:
        service.create_comment(db, pub_id, body)
    assert exc.value.status == 422
    assert service.list_comments(db, pub_id)["items"] == []


def test_publisher_moderation_keeps_tombstone_but_no_public_content(db):
    from app.models.community_thesis import CommunityThesisComment

    pub_id = db.info["public_id"]
    as_user(db, 2, "reader", "marco")
    comment = service.create_comment(db, pub_id, "Opinión sobre el negocio")
    as_user(db, 3, "other", "otra")
    with pytest.raises(service.CommunityThesisError) as exc:
        service.delete_comment(db, pub_id, comment["id"])
    assert exc.value.status == 403
    as_user(db, 1, "author", "luz")
    assert service.delete_comment(db, pub_id, comment["id"])["deleted"]
    row = db.get(CommunityThesisComment, comment["id"], execution_options={"include_all_tenants": True})
    assert row is not None and row.status == "removed" and row.body == ""
    assert service.list_comments(db, pub_id)["items"] == []
    assert service.detail(db, pub_id)["comment_count"] == 0
    assert not any(item["kind"] == "comment" for item in service.notifications(db)["items"])
    assert next(item for item in service.feed(db)["items"] if item["id"] == pub_id)["comment_count"] == 0
    as_user(db, 2, "reader", "marco")
    assert service.delete_comment(db, pub_id, comment["id"])["deleted"]
    assert db.get(CommunityThesisComment, comment["id"], execution_options={"include_all_tenants": True}) is None


def test_like_and_fork_read_the_current_source_under_a_transaction_lock(db, monkeypatch):
    from sqlalchemy.dialects import postgresql

    original = db.scalar
    statements = []

    def observe(statement, *args, **kwargs):
        statements.append((statement.compile(dialect=postgresql.dialect()).string,
                           statement.get_execution_options()))
        return original(statement, *args, **kwargs)

    monkeypatch.setattr(db, "scalar", observe)
    as_user(db, 2, "reader", "marco")
    pub_id = db.info["public_id"]
    for operate in (service.toggle_like, service.fork):
        statements.clear()
        operate(db, pub_id)
        sql, options = statements[0]
        assert "FOR UPDATE OF community_thesis_publications" in sql
        assert options["populate_existing"] is True


def test_external_activity_alerts_are_deduped_and_recipient_throttled(db, monkeypatch):
    from app.services import web_push

    pushed = []
    monkeypatch.setattr(service, "_channel_opt_ins", lambda *_: {"email": False, "push": True})
    monkeypatch.setattr(web_push, "send_community_payload", lambda *a, **kw: pushed.append(kw))
    class RedisGate:
        keys = {}
        now = 0

        def eval(self, script, numkeys, cooldown, dedup, seconds, dedup_seconds):
            assert numkeys == 2 and seconds < dedup_seconds
            assert "redis.call('SET'" in script
            if any(self.keys.get(k, 0) > self.now for k in (cooldown, dedup)):
                return 0
            self.keys.update({cooldown: self.now + seconds, dedup: self.now + dedup_seconds})
            return 1

    gate = RedisGate()
    monkeypatch.setattr(service, "redis_client_with_backoff", lambda *_a, **_kw: gate, raising=False)
    pub_id = db.info["public_id"]
    as_user(db, 2, "reader", "marco")
    service.toggle_like(db, pub_id)
    service.toggle_like(db, pub_id)
    gate.now += 70
    service.toggle_like(db, pub_id)
    service.create_comment(db, pub_id, "Una nota")
    as_user(db, 3, "reader-two", "otro")
    service.create_comment(db, pub_id, "Otra nota")
    assert len(pushed) == 2
    as_user(db, 1, "author", "luz")
    assert len(service.notifications(db)["items"]) == 3


def test_unavailable_notification_gate_keeps_in_app_activity(db, monkeypatch):
    from app.services import web_push

    pushed = []
    monkeypatch.setattr(service, "_channel_opt_ins", lambda *_: {"email": False, "push": True})
    monkeypatch.setattr(web_push, "send_community_payload", lambda *a, **kw: pushed.append(kw))
    monkeypatch.setattr(service, "redis_client_with_backoff", lambda *_a, **_kw: None, raising=False)
    as_user(db, 2, "reader", "marco")
    service.create_comment(db, db.info["public_id"], "Nota sin Redis")
    assert pushed == []
    as_user(db, 1, "author", "luz")
    assert len(service.notifications(db)["items"]) == 1

@pytest.fixture
def moderation_client(db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.routes.community_theses import router
    from app.core.database import get_db
    from app.models import Tenant
    from app.services import thesis_comments

    for tenant_id, user in [(1, "author"), (2, "reader"), (3, "alice"), (4, "bob"), (5, "owner")]:
        db.add(Tenant(id=tenant_id, external_id=user, name=user, status="active"))
    db.commit()
    monkeypatch.setattr(thesis_comments.get_settings(), "global_alert_owner_user_id", "owner")
    app = FastAPI()
    app.include_router(router, prefix="/api/community-theses")

    def override_db():
        try:
            yield db
        finally:
            db.rollback()

    app.dependency_overrides[get_db] = override_db
    with TestClient(app, base_url="http://fixture.invalid/api/community-theses/") as client:
        yield client


def test_uploaded_comment_report_owner_queue_and_audited_decision(db, moderation_client):
    from app.models import AuditLog

    api = moderation_client
    pub_id = db.info["public_id"]
    as_user(db, 2, "reader", "lectora")
    comment_id = service.create_comment(db, pub_id, "Análisis de prueba")['id']
    as_user(db, 3, "alice", "alias-a")
    report_path = f"{pub_id}/comments/{comment_id}/report"
    assert api.post(report_path, json={"reason": "spam"}).json() == {"reported": True}
    assert api.post(report_path, json={"reason": "abuso"}).json() == {"reported": True}
    assert api.get("moderation/comments").status_code == 403
    assert api.post(f"moderation/comments/{comment_id}", json={"action": "remove"}).status_code == 403
    as_user(db, 3, "owner", "otro-tenant")
    assert api.get("moderation/comments").status_code == 403
    as_user(db, 4, "bob", "alias-b")
    assert api.post(report_path, json={"reason": "spam"}).json() == {"reported": True}
    # Varios informes no retiran ni cambian la visibilidad.
    assert [r["id"] for r in api.get(f"{pub_id}/comments").json()["items"]] == [comment_id]
    as_user(db, 5, "owner", "moderador")
    queue = api.get("moderation/comments")
    assert queue.status_code == 200, queue.text
    assert queue.headers["cache-control"] == "no-store"
    item, = queue.json()["items"]
    assert set(item) == {"id", "publication_id", "body", "status", "reports", "created_at"}
    assert item["reports"] == {"spam": 2}
    assert api.post(f"moderation/comments/{comment_id}", json={"action": "remove"}).json() == {
        "id": comment_id, "status": "removed",
    }
    assert api.get("moderation/comments").json()["items"] == []
    assert api.get("moderation/comments?state=removed").json()["items"][0]["id"] == comment_id
    as_user(db, 1, "author", "luz")
    assert service.list_comments(db, pub_id)["items"] == []
    assert service.detail(db, pub_id)["comment_count"] == 0
    assert service.feed(db)["items"][0]["comment_count"] == 0
    assert service.notifications(db)["items"] == []
    as_user(db, 5, "owner", "moderador")
    assert api.post(f"moderation/comments/{comment_id}", json={"action": "restore"}).json() == {
        "id": comment_id, "status": "visible",
    }
    assert api.get("moderation/comments?state=removed").json()["items"] == []
    assert [r["id"] for r in service.list_comments(db, pub_id)["items"]] == [comment_id]
    audit = db.scalars(select(AuditLog).where(AuditLog.resource_id == str(comment_id)).order_by(AuditLog.id)).all()
    assert [(r.action, r.user_id, r.before_state, r.after_state) for r in audit] == [
        ("community_comment.remove", "owner", {"status": "visible"}, {"status": "removed"}),
        ("community_comment.restore", "owner", {"status": "removed"}, {"status": "visible"}),
    ]


def test_reports_require_access_validate_reason_and_limit_each_actor(db, moderation_client, monkeypatch):
    from app.services import community_comment_moderation as moderation

    api = moderation_client
    pub_id, private_id = db.info["public_id"], db.info["private_id"]
    as_user(db, 1, "author", "luz")
    private_comment = service.create_comment(db, private_id, "Comentario de una tesis privada")['id']
    as_user(db, 2, "reader", "lectora")
    first = service.create_comment(db, pub_id, "Primer comentario")['id']
    second = service.create_comment(db, pub_id, "Segundo comentario")['id']
    as_user(db, 3, "alice", "alias-a")
    assert api.post(f"{pub_id}/comments/{first}/report", json={"reason": "otro"}).status_code == 200
    assert api.post(f"{pub_id}/comments/{first}/report", json={"reason": "texto libre"}).status_code == 422
    not_found = api.post(f"{pub_id}/comments/999999/report", json={"reason": "spam"})
    assert not_found.status_code == 404
    for publication_id, comment_id in [(private_id, private_comment), (pub_id, private_comment), (private_id, first)]:
        blocked = api.post(f"{publication_id}/comments/{comment_id}/report", json={"reason": "spam"})
        assert blocked.status_code == 404
        assert blocked.json() == not_found.json()
    monkeypatch.setattr(moderation, "MAX_REPORTS_PER_DAY", 1)
    assert api.post(f"{pub_id}/comments/{first}/report", json={"reason": "otro"}).status_code == 200
    assert api.post(f"{pub_id}/comments/{second}/report", json={"reason": "otro"}).status_code == 429
    as_user(db, 4, "bob", "alias-b")
    assert api.post(f"{pub_id}/comments/{second}/report", json={"reason": "otro"}).status_code == 200
    as_user(db, 1, "author", "luz")
    assert service.delete_comment(db, pub_id, second)["deleted"]
    as_user(db, 5, "owner", "moderador")
    assert api.post(f"moderation/comments/{second}", json={"action": "restore"}).status_code == 404
    assert api.get("moderation/comments?state=removed").json()["items"] == []
    assert api.post(f"moderation/comments/{first}", json={"action": "restore"}).json() == {
        "id": first, "status": "visible",
    }
    assert api.get("moderation/comments").json()["items"] == []
    # El saneado de la migración BCT-12 no es una decisión de plataforma y
    # no puede publicarse desde esta API, aunque tenga cuerpo almacenado.
    from app.models.community_thesis import CommunityThesisComment
    hidden = db.get(CommunityThesisComment, first, execution_options={"include_all_tenants": True})
    hidden.status = "hidden"
    db.commit()
    assert api.post(f"moderation/comments/{first}", json={"action": "restore"}).status_code == 404
    assert api.post(f"{pub_id}/comments/{first}/report", json={"reason": "spam"}).status_code == 404


def test_el_autor_no_puede_darse_like_a_su_propia_tesis(db):
    pub_id = db.info["public_id"]
    as_user(db, 1, "author", "luz")
    with pytest.raises(service.CommunityThesisError) as exc:
        service.toggle_like(db, pub_id)
    assert exc.value.status == 422
    as_user(db, 2, "reader", "marco")
    assert service.toggle_like(db, pub_id) == {"liked": True, "like_count": 1}


def test_repeated_adopt_keeps_existing_copy_without_rebuilding(db, monkeypatch):
    as_user(db, 2, "reader", "marco")
    pub_id = db.info["public_id"]
    first = service.adopt(db, pub_id)
    assert first["adopted"]

    def unexpected_copy(*_args):
        pytest.fail("An unchanged adoption should not rebuild the reader's copy")

    monkeypatch.setattr(service, "_copy_into_my_library", unexpected_copy)
    assert service.adopt(db, pub_id)["adopted"]


def test_unadopt_unknown_publication_remains_noop(db):
    as_user(db, 2, "reader", "marco")
    assert service.unadopt(db, 999999) == {"adopted": False}


def test_notification_queries_scope_by_join_without_loading_all_publications(db):
    from sqlalchemy import event

    pub_id = db.info["public_id"]
    as_user(db, 2, "reader", "marco")
    for i in range(4):
        service.create_comment(db, pub_id, f"Comentario de prueba {i}")
    as_user(db, 1, "author", "luz")
    statements = []

    def record(_conn, _cursor, statement, _params, _context, _many):
        statements.append(statement.lower())

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", record)
    try:
        # One visible result or four: the activity query budget must not grow.
        for limit, expected in ((1, 1), (10, 4)):
            statements.clear()
            items = service.notifications(db, limit=limit)["items"]
            assert [(item["kind"], item["publication_id"]) for item in items] == [("comment", pub_id)] * expected
            activity = [sql for sql in statements if "community_thesis_publications" in sql]
            # Comments, likes, forks and corrections on adopted theses. No
            # per-result reads or separate query for a list of publication IDs.
            assert len(activity) == 4
            assert all("join community_thesis_publications" in sql and "limit" in sql for sql in activity)
            correction, = [sql for sql in activity if "from community_thesis_corrections" in sql]
            assert "join community_thesis_adoptions" in correction
            where = correction.split("where", 1)[1]
            assert "community_thesis_adoptions.tenant_id" in where
            assert "community_thesis_adoptions.user_id" in where
            assert "community_thesis_adoptions.updates_enabled" in where
    finally:
        event.remove(engine, "before_cursor_execute", record)


def test_correction_reader_preview_does_not_take_writer_lock_or_commit(db, monkeypatch):
    from sqlalchemy.dialects import postgresql

    original = db.scalar
    commits = 0
    locks = 0

    def scalar(statement, *args, **kwargs):
        nonlocal locks
        if "FOR UPDATE OF community_thesis_publications" in str(statement.compile(dialect=postgresql.dialect())):
            locks += 1
        return original(statement, *args, **kwargs)

    commit = db.commit

    def record_commit():
        nonlocal commits
        commits += 1
        return commit()

    monkeypatch.setattr(db, "scalar", scalar)
    monkeypatch.setattr(db, "commit", record_commit)
    pub_id = db.info["public_id"]
    as_user(db, 2, "reader", "marco")
    assert service.check_corrections(db, pub_id)["preview_only"] is True
    assert (locks, commits) == (0, 0)
    as_user(db, 1, "author", "luz")
    assert service.check_corrections(db, pub_id)["preview_only"] is False
    assert (locks, commits) == (1, 1)


def test_corrections_with_duplicate_claims_only_save_one_row(db):
    from app.models import CalculatedMetric, Company, FinancialFact

    company = Company(ticker="SAN", name="Banco Ejemplo", exchange="BME",
                      currency="EUR", company_type="bank", valuation_model="dcf")
    db.add(company)
    db.flush()
    fact = FinancialFact(company_id=company.id, metric="net_income", value=100,
                         fiscal_year=2025, period="annual", source_type="sec")
    db.add(fact)
    db.flush()
    db.add(CalculatedMetric(company_id=company.id, metric="pe_ratio", period="ttm",
                            status="ok", value=20.0, formula="precio / BPA", source_fact_ids=[fact.id]))
    pub_id = db.info["public_id"]
    pub = db.get(CommunityThesisPublication, pub_id)
    db.add(KnowledgeChunk(tenant_id=1, knowledge_document_id=pub.document_id, chunk_index=1,
                          content="La valoración usa un PER de 8x.", token_count=7))
    db.commit()
    as_user(db, 1, "author", "luz")
    result = service.check_corrections(db, pub_id)
    assert result["corrections_created"] == 1 and len(result["corrections"]) == 1


def test_correccion_nueva_avisa_al_adoptante_hasta_sincronizar(db):
    """La corrección empuja aviso interno al adoptante; al sincronizar, fuera."""
    from datetime import UTC, datetime, timedelta

    from app.models.community_thesis import (
        CommunityThesisAdoption,
        CommunityThesisCorrection,
    )

    pub_id = db.info["public_id"]
    synced_at = datetime.now(UTC) - timedelta(days=2)
    db.add(CommunityThesisAdoption(
        tenant_id=2, user_id="reader", publication_id=pub_id,
        adopted_version=1, updates_enabled=True, last_synced_at=synced_at))
    db.add(CommunityThesisCorrection(
        tenant_id=1, publication_id=pub_id, fingerprint="f" * 64,
        kind="per_mismatch", claim_excerpt="PER de 8x",
        correction="El PER calculado es 12,0x.",
        citation={"evidence_scope": "community_public_v1"}, status="open",
        created_at=datetime.now(UTC) - timedelta(days=1),
        updated_at=datetime.now(UTC) - timedelta(days=1)))
    # Corrección anterior a la sincronización: no avisa.
    db.add(CommunityThesisCorrection(
        tenant_id=1, publication_id=pub_id, fingerprint="e" * 64,
        kind="per_mismatch", claim_excerpt="vieja",
        correction="Corrección ya sincronizada.",
        citation={"evidence_scope": "community_public_v1"}, status="open",
        created_at=synced_at - timedelta(days=1),
        updated_at=synced_at - timedelta(days=1)))
    db.commit()
    as_user(db, 2, "reader", "marco")
    items = [i for i in service.notifications(db)["items"]
             if i["kind"] == "correction"]
    assert len(items) == 1
    assert items[0]["publication_id"] == pub_id
    assert "12,0x" in items[0]["excerpt"]
    # El autor no recibe el aviso de adoptante sobre su propia tesis.
    as_user(db, 1, "author", "luz")
    assert not any(i["kind"] == "correction"
                   for i in service.notifications(db)["items"])
    # Al sincronizar, el aviso desaparece.
    as_user(db, 2, "reader", "marco")
    service.sync_adoption(db, pub_id)
    assert not any(i["kind"] == "correction"
                   for i in service.notifications(db)["items"])


def test_api_publica_comunidad_respeta_visibilidad_y_acota_texto(db):
    """Paridad API/MCP/CLI: el payload público no filtra privadas ajenas
    ni texto de pago sin derecho, y el texto viaja acotado/declarado."""
    from app.services import public_api
    from app.services.public_api import PublicApiError

    as_user(db, 2, "reader", "marco")
    feed = public_api.community_feed_payload(db, limit=50)
    titles = {item["title"] for item in feed["items"]}
    assert titles == {"Tesis SAN", "De pago"}  # nunca la privada ajena
    paid = public_api.community_detail_payload(
        db, db.info["paid_id"], include_content=True)
    assert paid["can_read_full"] is False
    assert paid["content"] is None and "chunks" not in paid
    public = public_api.community_detail_payload(
        db, db.info["public_id"], include_content=True)
    assert "Banco sólido" in public["content"]
    assert public["content_truncated"] is False
    with pytest.raises(PublicApiError) as exc:
        public_api.community_detail_payload(db, db.info["private_id"])
    assert exc.value.status == 404


def test_feed_pone_primero_a_quien_sigues_y_marca_autor(db):
    """Seguir desde la tarjeta: el feed lo refleja y el autor sin perfil
    abierto no se anuncia como seguible (antes su @enlace caía en 404)."""
    from app.models import CommunityProfile, ThesisInvestorFollow

    # Otra autora, más reciente, sin perfil público.
    doc = KnowledgeDocument(
        tenant_id=3, title="Tesis nueva", author="nora",
        document_type="own_thesis", language="es", status="ready",
        metadata_={})
    db.add(doc)
    db.flush()
    db.add(CommunityThesisPublication(
        tenant_id=3, user_id="nora", author_username="nora",
        document_id=doc.id, title="Tesis nueva", summary="",
        visibility="public", version=1))
    db.add(CommunityProfile(
        tenant_id=1, user_id="author", username="luz", bio="",
        profile_public=True, portfolio_public=False))
    db.add(ThesisInvestorFollow(
        tenant_id=2, user_id="reader", followed_tenant_id=1,
        followed_user_id="author"))
    db.commit()

    as_user(db, 2, "reader", "marco")
    service.create_comment(db, db.info["public_id"], "La sigo de cerca")
    items = service.feed(db)["items"]
    # Las de luz (seguida) van antes que la nueva de nora pese a la fecha.
    assert [i["author"] for i in items[:2]] == ["luz", "luz"]
    assert items[2]["author"] == "nora"
    public = next(i for i in items if i["id"] == db.info["public_id"])
    assert public["author_following"] is True
    assert public["author_profile_public"] is True
    nora = next(i for i in items if i["author"] == "nora")
    assert nora["author_following"] is False
    assert nora["author_profile_public"] is False
    # Buscar por ticker exacto sigue mandando sobre el follow.
    assert service.feed(db, query="SAN")["items"][0]["id"] == db.info["public_id"]
    # El comentario propio no ofrece seguirse; el de la autora sí se marca.
    as_user(db, 1, "author", "luz")
    service.create_comment(db, db.info["public_id"], "Gracias")
    as_user(db, 2, "reader", "marco")
    comments = {c["author"]: c
                for c in service.list_comments(db, db.info["public_id"])["items"]}
    assert comments["luz"]["author_following"] is True
    assert comments["luz"]["author_profile_public"] is True
    assert comments["marco"]["author_following"] is False
    # Mis propias tesis nunca se marcan como seguibles.
    as_user(db, 1, "author", "luz")
    mine = next(i for i in service.feed(db)["items"] if i["mine"])
    assert mine["author_following"] is False
    assert mine["author_profile_public"] is False


def test_checkout_no_confirma_una_tesis_privada_ajena(db):
    as_user(db, 2, "reader", "marco")
    with pytest.raises(service.CommunityThesisError) as exc:
        service.checkout_prepared(db, db.info["private_id"])
    assert exc.value.status == 404
    with pytest.raises(service.CommunityThesisError) as exc:
        service.checkout_prepared(db, db.info["public_id"])
    assert exc.value.status == 422
    prepared = service.checkout_prepared(db, db.info["paid_id"])
    assert prepared["status"] == "prepared_no_charge"
    assert prepared["charged"] is False
    assert prepared["entitlement_granted"] is False
    # Ni siquiera el autor puede «comprar» su propia tesis de pago.
    as_user(db, 1, "author", "luz")
    with pytest.raises(service.CommunityThesisError) as exc:
        service.checkout_prepared(db, db.info["paid_id"])
    assert exc.value.status == 422


def test_comentarios_y_feed_declaran_su_paginacion(db):
    as_user(db, 2, "reader", "marco")
    for body in ("Primero", "Segundo", "Tercero"):
        service.create_comment(db, db.info["public_id"], body)
    first = service.list_comments(db, db.info["public_id"], limit=2)
    assert [c["body"] for c in first["items"]] == ["Primero", "Segundo"]
    assert first["total"] == 3
    assert first["has_more"] is True
    assert first["next_offset"] == 2
    rest = service.list_comments(
        db, db.info["public_id"], limit=2, offset=first["next_offset"])
    assert [c["body"] for c in rest["items"]] == ["Tercero"]
    assert rest["has_more"] is False
    assert rest["next_offset"] is None
    beyond = service.list_comments(db, db.info["public_id"], offset=10**30)
    assert beyond["items"] == []
    assert beyond["total"] == 3
    feed = service.feed(db, limit=1, offset=-5)
    assert feed["offset"] == 0
    assert feed["total"] >= 2
    assert feed["has_more"] is True
    assert feed["next_offset"] == 1


def test_correccion_per_se_resuelve_al_retirar_la_afirmacion(db):
    """Nueva versión sin el PER afirmado: la corrección no queda open."""
    from app.models import CalculatedMetric, Company, FinancialFact
    from app.models.community_thesis import CommunityThesisCorrection

    company = Company(ticker="SAN", name="Banco Ejemplo", exchange="BME",
                      currency="EUR", company_type="bank",
                      valuation_model="dcf")
    db.add(company)
    db.flush()
    fact = FinancialFact(company_id=company.id, metric="net_income", value=100,
                         fiscal_year=2025, period="annual", source_type="sec")
    db.add(fact)
    db.flush()
    db.add(CalculatedMetric(
        company_id=company.id, metric="pe_ratio", source_fact_ids=[fact.id],
        period="ttm", status="ok", value=20.0, formula="precio / BPA"))
    db.commit()
    as_user(db, 1, "author", "luz")
    first = service.check_corrections(db, db.info["public_id"])
    assert first["corrections_created"] == 1
    assert first["corrections_count"] == 1
    v2 = service.publish_new_version(
        db, db.info["public_id"],
        content=("Segunda versión de la tesis sobre el banco, con foso "
                 "durable y cifras actualizadas sin múltiplo afirmado.").encode(),
        filename="tesis-v2.txt", content_type="text/plain")
    assert v2["version"] == 2
    assert v2["corrections"] == []
    assert v2["corrections_count"] == 0
    row = db.scalar(select(CommunityThesisCorrection).where(
        CommunityThesisCorrection.publication_id == db.info["public_id"]))
    assert row.status == "resolved"
    assert row.citation["resolved_reason"] == "claim_retired"
    assert row.citation["resolved_in_version"] == 2
    # Re-chequear no la resucita ni crea otra.
    again = service.check_corrections(db, db.info["public_id"])
    assert again["corrections_created"] == 0
    assert again["corrections_count"] == 0


def test_notificaciones_declaran_si_hay_mas(db):
    as_user(db, 2, "reader", "marco")
    service.create_comment(db, db.info["public_id"], "Primero")
    service.create_comment(db, db.info["public_id"], "Segundo")
    as_user(db, 1, "author", "luz")
    inbox = service.notifications(db, limit=1)
    assert len(inbox["items"]) == 1
    assert inbox["has_more"] is True
    full = service.notifications(db, limit=50)
    assert len(full["items"]) == 2
    assert full["has_more"] is False


def test_biblioteca_comunidad_declara_total_al_cortar(db):
    from app.services.knowledge_library_service import KnowledgeLibraryService

    for index in range(3):
        db.add(KnowledgeDocument(
            tenant_id=1, title=f"Tesis legado {index}", author="luz",
            document_type="own_thesis", ticker="SAN", language="es",
            status="ready", checksum=f"legado-{index}",
            metadata_={"visibility": "community", "public": True,
                       "public_license": "Tesis propia compartida",
                       "upload": {"version": 1, "is_latest": True}}))
    db.commit()
    as_user(db, 2, "reader", "marco")
    page = KnowledgeLibraryService.community_theses_page(db, limit=2)
    assert len(page["items"]) == 2
    assert page["total"] == 3
    assert len(KnowledgeLibraryService.community_theses(db, limit=2)) == 2
