"""Doctrina: aislamiento, texto literal y degradación sin inventar páginas."""
import asyncio
import json
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import KnowledgeChunk, KnowledgeDocument
from app.models.entities import Base
from app.services.knowledge_chat import ask_library, retrieve


def setup_library():
    db = Session(create_engine("sqlite://"))
    Base.metadata.create_all(db.get_bind())
    for tenant, author, kind, text, page in [
        (1, "Buffett", "fund_letter", "We buy wonderful businesses. Repurchases can add value at sensible prices.", 8),
        (2, "Buffett", "fund_letter", "Repurchases SECRET for tenant two", 9),
        (1, "Magallanes", "fund_letter", "Repurchases depend on the price and capital needs.", None),
        (1, "Other", "book", "Repurchases appear in this book too.", 1),
    ]:
        doc = KnowledgeDocument(tenant_id=tenant, title=author, author=author,
                                document_type=kind, status="ready")
        db.add(doc)
        db.flush()
        db.add(KnowledgeChunk(tenant_id=tenant, knowledge_document_id=doc.id,
                              chunk_index=0, content=text, page_number=page))
    db.commit()
    db.info["tenant_id"] = 1
    return db


class Provider:
    def __init__(self, payload=None, fail=False):
        self.payload = payload
        self.fail = fail
        self.request = None

    async def complete(self, request):
        self.request = request
        if self.fail:
            raise RuntimeError("unavailable")
        sources = json.loads(request.messages[1].content)["sources"]
        payload = self.payload if self.payload is not None else {"answers": [
            {"text": "Las recompras se valoran según el precio.", "chunk_id": sources[0]["chunk_id"],
             "quote": "Repurchases can add value at sensible prices."}
        ]}
        return SimpleNamespace(text=json.dumps(payload), degraded=False)


def test_letters_exact_author_and_tenant_scope(monkeypatch):
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "0")
    db = setup_library()
    rows, mode = retrieve(db, "repurchases", scope="letters", author="Buffett")
    assert len(rows) == 1 and rows[0][0].page_number == 8
    assert mode == "solo_texto"
    rows, _ = retrieve(db, "repurchases", scope="library")
    assert len(rows) == 3


def test_verified_citation_comes_from_database(monkeypatch):
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "0")
    db = setup_library()
    provider = Provider()
    result = asyncio.run(ask_library(db, "repurchases", author="Buffett", provider=provider))
    assert result["status"] == "ok" and result["kind"] == "doctrina"
    citation = result["answers"][0]["citation"]
    assert citation["page_number"] == 8 and citation["author"] == "Buffett"
    assert citation["publication_date"] is None
    assert provider.request.model == "space-bunny-free"


def test_fabricated_quote_and_new_numbers_are_not_shown(monkeypatch):
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "0")
    db = setup_library()
    chunk = retrieve(db, "repurchases", scope="letters", author="Buffett")[0][0][0]
    for item in [
        {"chunk_id": chunk.id, "quote": "Fabricated quote about repurchases", "text": "fake"},
        {"chunk_id": chunk.id, "quote": "Repurchases can add value at sensible prices.", "text": "Rentabilidad del 50%"},
        {"chunk_id": 99999, "quote": "Repurchases can add value at sensible prices.", "text": "fake"},
    ]:
        result = asyncio.run(ask_library(db, "repurchases", author="Buffett", provider=Provider({"answers": [item]})))
        assert result["status"] == "fragmentos"
        assert all(a["text"] is None for a in result["answers"])


def test_failing_provider_preserves_exact_sources_and_unknown_page(monkeypatch):
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "0")
    result = asyncio.run(ask_library(setup_library(), "repurchases", author="Magallanes", provider=Provider(fail=True)))
    assert result["status"] == "fragmentos"
    assert result["answers"][0]["citation"]["page_number"] is None


def test_unknown_question_and_missing_tenant_are_honest(monkeypatch):
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "0")
    db = setup_library()
    provider = Provider()
    result = asyncio.run(ask_library(db, "satellites launch", provider=provider))
    assert result["status"] == "sin_datos" and provider.request is None
    db.info.clear()
    assert retrieve(db, "repurchases", scope="library")[0] == []


def test_semantic_payload_rehydrated_and_foreign_chunk_refused(monkeypatch):
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "1")
    db = setup_library()
    from app.services.rag import RAGIndex
    monkeypatch.setattr(RAGIndex, "search", lambda *args, **kwargs: [
        {"entity_id": 2, "text": "spoofed"}, {"entity_id": 1, "text": "spoofed"},
    ])
    rows, mode = retrieve(db, "¿Cómo asignar capital?", scope="letters", author="Buffett")
    assert mode == "semantica_y_texto" and len(rows) == 1
    assert rows[0][0].content.startswith("We buy wonderful")


def _cross_tenant_library():
    db = Session(create_engine("sqlite://"))
    Base.metadata.create_all(db.get_bind())
    specs = [
        (1, "fund_letter", {}, "Tenant one buys wonderful businesses and repurchases shares."),
        (2, "fund_letter", {"public": True, "public_license": "cc-by"},
         "Public letter explains when repurchases create value."),
        (2, "fund_letter", {}, "Private tenant two repurchases secret memo."),
        (2, "own_thesis", {"public": True, "public_license": "cc-by"},
         "Public-looking own thesis with private repurchases notes."),
    ]
    for tenant, kind, meta, text in specs:
        doc = KnowledgeDocument(
            tenant_id=tenant, title=f"{kind}-{len(text)}", author="Buffett",
            document_type=kind, status="ready", metadata_=meta,
        )
        db.add(doc)
        db.flush()
        db.add(KnowledgeChunk(
            tenant_id=tenant, knowledge_document_id=doc.id, chunk_index=0, content=text,
        ))
    db.commit()
    db.info["tenant_id"] = 1
    return db


def test_semantic_retrieval_includes_public_tenant_but_never_foreign_private(monkeypatch):
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "1")
    db = _cross_tenant_library()
    calls = {}
    from app.services.rag import RAGIndex

    def search(*args, **kwargs):
        calls.update(kwargs)
        return [{"entity_id": 2}, {"entity_id": 3}, {"entity_id": 4}, {"entity_id": 1}]

    monkeypatch.setattr(RAGIndex, "search", search)
    rows, _ = retrieve(db, "repurchases", scope="library")
    assert calls["include_public"] is True
    assert {doc.id for _, doc in rows} == {1, 2}


def test_semantic_collection_scope_never_opens_public_corpus(monkeypatch):
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "1")
    db = _cross_tenant_library()
    calls = {}
    from app.services.rag import RAGIndex

    def search(*args, **kwargs):
        calls.update(kwargs)
        return [{"entity_id": 2}]

    monkeypatch.setattr(RAGIndex, "search", search)
    rows, _ = retrieve(db, "repurchases", scope="library", collection_id=99)
    assert calls["include_public"] is False
    assert rows == []


def test_paid_configuration_never_calls_provider(monkeypatch):
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "0")
    import app.services.knowledge_chat as chat
    settings = chat.get_settings().model_copy(update={"opencode_go_model": "paid-model"})
    monkeypatch.setattr(chat, "get_settings", lambda: settings)
    monkeypatch.setattr(chat, "create_chat_llm_provider", lambda *args: (_ for _ in ()).throw(AssertionError("paid")))
    result = asyncio.run(ask_library(setup_library(), "repurchases"))
    assert result["status"] == "fragmentos"


def test_multi_page_chunk_never_attributes_quote_to_first_page(monkeypatch):
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "0")
    db = setup_library()
    chunk = db.get(KnowledgeChunk, 1)
    chunk.metadata_ = {"block_metadata": [{"page": 8}, {"page": 9}]}
    db.commit()
    result = asyncio.run(ask_library(db, "repurchases", author="Buffett", provider=Provider()))
    assert result["answers"][0]["citation"]["page_number"] is None


def test_no_pool_checkout_during_vector_or_llm_after_tenant_lookup(monkeypatch):
    from sqlalchemy import select
    from sqlalchemy.pool import QueuePool

    from app.models import Tenant
    from app.services.rag import RAGIndex

    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "1")
    engine = create_engine("sqlite://", poolclass=QueuePool, pool_size=1, max_overflow=0)
    Base.metadata.create_all(engine)
    db = Session(engine)
    tenant = Tenant(external_id="pool-test", name="pool")
    db.add(tenant)
    db.flush()
    tenant_id = tenant.id
    document = KnowledgeDocument(tenant_id=tenant_id, title="Letter", author="Buffett",
                                 document_type="fund_letter", status="ready")
    db.add(document)
    db.flush()
    chunk = KnowledgeChunk(tenant_id=tenant_id, knowledge_document_id=document.id,
                           chunk_index=0, content="Repurchases can add value at sensible prices.")
    db.add(chunk)
    db.flush()
    chunk_id = chunk.id
    db.commit()
    # Reproduce get_db: lookup del tenant más lectura lexical previa.
    assert db.scalar(select(Tenant).where(Tenant.external_id == "pool-test")).id == tenant_id
    db.info["tenant_id"] = tenant_id
    assert db.scalar(select(KnowledgeChunk).where(KnowledgeChunk.id == chunk_id)) is not None
    assert engine.pool.checkedout() == 1
    phases = []

    def search(*args, **kwargs):
        assert engine.pool.checkedout() == 0
        assert db.info["tenant_id"] == tenant_id
        phases.append("vector")
        return [{"entity_id": chunk_id}]

    class PoolProvider(Provider):
        async def complete(self, request):
            assert engine.pool.checkedout() == 0
            assert db.info["tenant_id"] == tenant_id
            phases.append("llm")
            return await super().complete(request)

    monkeypatch.setattr(RAGIndex, "search", search)
    result = asyncio.run(ask_library(db, "repurchases", author="Buffett", provider=PoolProvider()))
    assert result["status"] == "ok"
    assert phases == ["vector", "llm"]
    assert engine.pool.checkedout() == 0
    db.close()
    engine.dispose()


def test_library_chat_uses_verified_free_chat_chain(monkeypatch):
    """La biblioteca va por la cadena gratuita de chat (OpenCode -> Groq ->
    Gemini): sin ella, un 403 de OpenCode degradaba cada análisis."""
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "0")
    import app.services.knowledge_chat as chat
    provider = Provider()
    monkeypatch.setattr(chat, "create_chat_llm_provider", lambda settings: provider)
    result = asyncio.run(ask_library(setup_library(), "repurchases", author="Buffett"))
    assert result["status"] == "ok"
    assert provider.request.task == "chat"


def test_degraded_analysis_message_does_not_claim_citations(monkeypatch):
    """Degradado honesto: sin modelo nada fue «citado»; se muestran los
    fragmentos relacionados y se dice que el análisis no está disponible."""
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "0")
    result = asyncio.run(ask_library(
        setup_library(), "repurchases", author="Buffett",
        mode="analisis", provider=Provider(fail=True)))
    assert result["status"] == "fragmentos"
    assert "no está disponible" in result["message"]
    assert "citados" not in result["message"]
    assert result["answers"] and all(a["text"] is None for a in result["answers"])


def test_chunk_id_como_cadena_se_acepta(monkeypatch):
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "0")
    db = setup_library()
    chunk = retrieve(db, "repurchases", scope="letters", author="Buffett")[0][0][0]
    provider = Provider({"answers": [
        {"text": "Las recompras se valoran según el precio.", "chunk_id": str(chunk.id),
         "quote": "Repurchases can add value at sensible prices."}
    ]})
    result = asyncio.run(ask_library(db, "repurchases", author="Buffett", provider=provider))
    assert result["status"] == "ok"
    assert result["answers"][0]["citation"]["chunk_id"] == chunk.id


def test_respuestas_descartadas_en_verificacion_se_distinguen(monkeypatch):
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "0")
    db = setup_library()
    provider = Provider({"answers": [
        {"text": "fake", "chunk_id": 99999, "quote": "Repurchases can add value at sensible prices."}
    ]})
    result = asyncio.run(ask_library(db, "repurchases", author="Buffett", provider=provider))
    assert result["status"] == "fragmentos"
    assert "no superaron la verificacion de citas" in result["message"]


def test_motivos_de_descarte_se_registran_sin_texto_ni_citas(monkeypatch, caplog):
    import logging

    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "0")
    db = setup_library()
    secret = "SECRETO-NO-DEBE-SALIR"
    provider = Provider({"answers": [
        "no es objeto",
        {"text": secret, "chunk_id": "x", "quote": secret},
        {"text": secret, "chunk_id": 99999, "quote": secret},
        {"text": secret, "chunk_id": 1, "quote": secret + " no esta en el chunk de origen"},
        {"text": "Compra 777 acciones", "chunk_id": 1,
         "quote": "Repurchases can add value at sensible prices."},
    ]})
    with caplog.at_level(logging.WARNING):
        result = asyncio.run(ask_library(db, "repurchases", author="Buffett", provider=provider))
    assert "no superaron la verificacion de citas" in result["message"]
    line = next(r.getMessage() for r in caplog.records if "descartadas" in r.getMessage())
    for reason in ("item_no_objeto", "chunk_id_invalido", "chunk_id_no_enviado",
                   "cita_no_literal_o_longitud", "cifras_fuera_de_la_cita"):
        assert reason in line
    assert secret not in line and "777" not in line


def test_analysis_request_uses_registered_prompt_and_traces_it(monkeypatch):
    from app.services import prompt_registry

    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "0")
    provider = Provider()
    asyncio.run(ask_library(setup_library(), "repurchases", author="Buffett",
                            mode="analisis", provider=provider))
    resolved = prompt_registry.get_prompt("knowledge_analysis", allow_remote=False)
    assert provider.request.messages[0].content == resolved.text
    assert provider.request.metadata == resolved.trace_metadata()


def test_answer_request_uses_registered_prompt_and_traces_it(monkeypatch):
    from app.services import prompt_registry

    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "0")
    provider = Provider()
    asyncio.run(ask_library(setup_library(), "repurchases", author="Buffett", provider=provider))
    resolved = prompt_registry.get_prompt("knowledge_chat", allow_remote=False)
    assert provider.request.messages[0].content == resolved.text
    assert provider.request.metadata == resolved.trace_metadata()


def test_knowledge_chat_rejects_cjk_output_in_answer_mode(monkeypatch):
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "0")
    db = setup_library()
    chunk = retrieve(db, "repurchases", scope="letters", author="Buffett")[0][0][0]
    provider = Provider({"answers": [
        {"text": "Las recompras añaden valor 문화?", "chunk_id": chunk.id,
         "quote": "Repurchases can add value at sensible prices."}
    ]})
    result = asyncio.run(ask_library(db, "repurchases", author="Buffett", provider=provider))
    assert result["status"] == "fragmentos"
    assert "no superaron la verificacion de citas" in result["message"]


def test_analysis_mode_degrades_when_validated_analysis_has_cjk_text(monkeypatch):
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "0")
    from app.services import knowledge_analysis

    monkeypatch.setattr(
        knowledge_analysis, "validate",
        lambda payload, sources: {"tesis": ["Las recompras crean valor 文化"], "error": "x"},
    )
    result = asyncio.run(ask_library(
        setup_library(), "repurchases", author="Buffett",
        mode="analisis", provider=Provider({"tesis": []})))
    assert result["status"] == "fragmentos"
    assert "no está disponible" in result["message"]


def test_analysis_mode_keeps_clean_validated_analysis(monkeypatch):
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "0")
    from app.services import knowledge_analysis

    clean = {"tesis": ["Las recompras crean valor a precios razonables."], "error": "x"}
    monkeypatch.setattr(knowledge_analysis, "validate", lambda payload, sources: clean)
    result = asyncio.run(ask_library(
        setup_library(), "repurchases", author="Buffett",
        mode="analisis", provider=Provider({"tesis": []})))
    assert result["status"] == "ok"
    assert result["analysis"] == clean


def _mismatched_chunk_library():
    """Un chunk cuyo tenant no es el de su documento: enlace corrupto a rechazar.

    El verificador semántico debe exigir en la rama pública que chunk y
    documento sean del mismo tenant, y en la rama propia que el documento sea
    del tenant que pide. Un documento público o un chunk propio no bastan.
    """
    db = Session(create_engine("sqlite://"))
    Base.metadata.create_all(db.get_bind())
    public_doc = KnowledgeDocument(
        tenant_id=2, title="Public letter", author="Buffett",
        document_type="fund_letter", status="ready",
        metadata_={"public": True, "public_license": "cc-by"},
    )
    private_doc = KnowledgeDocument(
        tenant_id=2, title="Private memo", author="Buffett",
        document_type="fund_letter", status="ready",
    )
    db.add_all([public_doc, private_doc])
    db.flush()
    legit = KnowledgeChunk(
        tenant_id=2, knowledge_document_id=public_doc.id, chunk_index=0,
        content="Public letter explains repurchases with discipline.",
    )
    foreign_chunk_on_public_doc = KnowledgeChunk(
        tenant_id=3, knowledge_document_id=public_doc.id, chunk_index=1,
        content="Tenant three chunk glued to a public document about repurchases.",
    )
    own_chunk_on_foreign_doc = KnowledgeChunk(
        tenant_id=1, knowledge_document_id=private_doc.id, chunk_index=0,
        content="Tenant one chunk glued to a private foreign memo on repurchases.",
    )
    db.add_all([legit, foreign_chunk_on_public_doc, own_chunk_on_foreign_doc])
    db.commit()
    db.info["tenant_id"] = 1
    return db, legit.id, foreign_chunk_on_public_doc.id, own_chunk_on_foreign_doc.id


def test_semantic_public_branch_requires_chunk_and_document_same_tenant(monkeypatch):
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "1")
    db, legit_id, bad_id, _ = _mismatched_chunk_library()
    from app.services.rag import RAGIndex
    monkeypatch.setattr(RAGIndex, "search", lambda *args, **kwargs: [
        {"entity_id": bad_id}, {"entity_id": legit_id},
    ])
    rows, _ = retrieve(db, "repurchases", scope="library")
    assert [chunk.id for chunk, _ in rows] == [legit_id]


def test_semantic_own_branch_requires_document_in_requesting_tenant(monkeypatch):
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "1")
    db, legit_id, _, bad_id = _mismatched_chunk_library()
    from app.services.rag import RAGIndex
    monkeypatch.setattr(RAGIndex, "search", lambda *args, **kwargs: [
        {"entity_id": bad_id}, {"entity_id": legit_id},
    ])
    rows, _ = retrieve(db, "repurchases", scope="library")
    assert [chunk.id for chunk, _ in rows] == [legit_id]


def test_library_chat_prefers_v2_with_legacy_disabled(monkeypatch):
    from app.services import knowledge_chat
    from app.services import unified_retrieval as unified

    db = setup_library()
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_CHAT", "0")
    monkeypatch.setattr(knowledge_chat, "get_settings", lambda: SimpleNamespace(knowledge_rag_enabled=True))

    def v2(question, **kwargs):
        assert kwargs["tenant_id"] == 1
        assert kwargs["filters"].doc_types == ("letter",)
        assert kwargs["filters"].authors == ("Buffett",)
        assert kwargs["filters"].ticker == "BRK.B"
        assert kwargs["legacy_search"](question, 1, 6) == []
        return unified.UnifiedResult(passages=[unified.RetrievedPassage(
            origin="knowledge_rag_v2", text="Repurchases can add value at sensible prices.",
            title="Verified letter", author="Buffett", label="kr:test-point", verified=True,
            verification="citation_hash", source_id=27, point_id="test-point", page_number=3,
            source_uri="https://example.test/letter.pdf", doc_type="letter",
        )])

    monkeypatch.setattr(unified, "retrieve_unified", v2)
    resp = asyncio.run(ask_library(db, "Repurchases", author="Buffett", ticker="BRK.B", provider=Provider()))
    assert resp["status"] == "ok"
    assert resp["retrieval"] == "knowledge_rag_v2"
    citation = resp["answers"][0]["citation"]
    assert citation["source_kind"] == "knowledge_rag_v2"
    assert citation["source_id"] == 27 and citation["chunk_id"] == "test-point"
    assert citation["document_id"] is None
    assert citation["source_url"] == "https://example.test/letter.pdf#page=3"


def test_library_chat_does_not_broaden_a_pinned_document(monkeypatch):
    from app.services import knowledge_chat
    from app.services import unified_retrieval as unified

    db = setup_library()
    monkeypatch.setattr(knowledge_chat, "get_settings", lambda: SimpleNamespace(knowledge_rag_enabled=True))

    def unexpected(*args, **kwargs):
        raise AssertionError("a pinned source must not search the whole v2 index")

    monkeypatch.setattr(unified, "retrieve_unified", unexpected)
    resp = asyncio.run(ask_library(db, "Repurchases", document_id=1, provider=Provider()))
    assert resp["status"] == "ok"
    assert [a["citation"]["document_id"] for a in resp["answers"]] == [1]
    assert resp["degraded"] == []


def test_library_chat_declares_partial_search_when_v2_yields_nothing(monkeypatch):
    # CBR-04: con v2 encendido, caer al respaldo legacy sin decirlo
    # presentaba una búsqueda parcial como completa.
    from app.services import knowledge_chat

    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "0")
    monkeypatch.setattr(knowledge_chat, "get_settings", lambda: SimpleNamespace(knowledge_rag_enabled=True))

    def unavailable(*args, **kwargs):
        raise ConnectionError("private-downstream-detail")

    monkeypatch.setattr(knowledge_chat, "_verified_library_sources", unavailable)
    resp = asyncio.run(ask_library(setup_library(), "repurchases", author="Buffett", provider=Provider()))
    assert resp["status"] == "ok"
    assert resp["degraded"] == ["knowledge_rag_v2"]
    assert "private-downstream-detail" not in repr(resp)

    monkeypatch.setattr(knowledge_chat, "_verified_library_sources", lambda *a, **k: {})
    resp = asyncio.run(ask_library(setup_library(), "repurchases", author="Buffett", provider=Provider()))
    assert resp["degraded"] == ["knowledge_rag_v2"]


def test_library_chat_declares_partial_index_when_v2_yields_some_sources(monkeypatch):
    # CBR-04 (resto): v2 aporta fuentes verificadas pero una pata cayó y
    # otro pasaje no verificó; antes degraded salía vacío y la búsqueda
    # parcial se presentaba como completa.
    from app.services import knowledge_chat
    from app.services import unified_retrieval as unified

    db = setup_library()
    monkeypatch.setattr(knowledge_chat, "get_settings", lambda: SimpleNamespace(knowledge_rag_enabled=True))
    monkeypatch.setattr(unified, "retrieve_unified", lambda question, **kwargs: unified.UnifiedResult(
        passages=[unified.RetrievedPassage(
            origin="knowledge_rag_v2", text="Repurchases can add value at sensible prices.",
            title="Verified letter", author="Buffett", label="kr:test-point", verified=True,
            verification="citation_hash", source_id=27, point_id="test-point", page_number=3,
            source_uri="https://example.test/letter.pdf", doc_type="letter",
        )],
        degraded=["knowledge_rag_v2_sparse_unavailable"],
        dropped_unverified=1,
    ))
    resp = asyncio.run(ask_library(db, "Repurchases", author="Buffett", provider=Provider()))
    assert resp["status"] == "ok"
    assert resp["degraded"] == [
        "knowledge_rag_v2_sparse_unavailable",
        "knowledge_rag_v2_unverified_dropped",
    ]
