"""Pruebas de mejoras en knowledge_rag v2: metadatos, filtros, abstencion, rerank bilingue y chunking."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from llama_index.core.schema import NodeWithScore, QueryBundle, TextNode
from qdrant_client import QdrantClient
from qdrant_client.models import PayloadSchemaType
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.services.knowledge_rag.chunking import ChunkConfig, chunk_document
from app.services.knowledge_rag.domain import (
    Block,
    DocType,
    ExtractedDocument,
    Section,
    SourceMetadata,
    payload_for_child,
)
from app.services.knowledge_rag.ingest import index_source, parent_resolver, register_source
from app.services.knowledge_rag.rerank import RerankPostprocessor
from app.services.knowledge_rag.retrieval import search_knowledge
from app.services.knowledge_rag.store import KnowledgeStore, SearchFilters, build_filter
from tests.knowledge_rag_helpers import FakeEmbedder, fake_count

SHA = "cd" * 32


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.info["tenant_id"] = 1
    return session


def _meta(**kw) -> SourceMetadata:
    base = dict(
        title="Doc Prueba",
        source_uri="https://example.org/doc.pdf",
        language="en",
        doc_type=DocType.FILING,
        rights="private_use",
        author="ACME Corp",
        as_of=date(2025, 12, 31),
    )
    base.update(kw)
    return SourceMetadata(**base)


def test_metadata_payload_and_qdrant_indexes_include_ticker_entity_kind_and_is_latest() -> None:
    class SpyClient:
        def __init__(self) -> None:
            self.indexes: dict[str, PayloadSchemaType] = {}

        def get_collections(self):
            return type("Cols", (), {"collections": []})()

        def create_collection(self, *args, **kwargs):
            return None

        def create_payload_index(self, _collection, *, field_name, field_schema):
            self.indexes[field_name] = field_schema

    spy = SpyClient()
    KnowledgeStore(spy, "k_idx", dims=384).ensure_collection()
    assert spy.indexes["ticker"] == PayloadSchemaType.KEYWORD
    assert spy.indexes["entity_kind"] == PayloadSchemaType.KEYWORD
    assert spy.indexes["is_latest"] == PayloadSchemaType.BOOL

    doc = ExtractedDocument([Section(("S1",), [Block("ACME revenue grew strongly.")])], "fake")
    meta = _meta(ticker="aapl", entity_kind="filing", is_latest=True)
    parents, children = chunk_document(doc, title=meta.title, source_sha256=SHA, count=fake_count)
    payload = payload_for_child(
        children[0],
        parents[0],
        meta,
        tenant_id=1,
        source_id=7,
        source_sha256=SHA,
        extractor="fake",
    )
    assert payload["ticker"] == "AAPL"
    assert payload["entity_kind"] == "filing"
    assert payload["is_latest"] is True


def test_search_filters_by_ticker_entity_kind_is_latest_and_corpus_any(tmp_path: Path) -> None:
    db = _db()
    store = KnowledgeStore(QdrantClient(":memory:"), "k_filt")
    store.ensure_collection()
    try:
        flt = build_filter(
            1,
            SearchFilters(corpus="any", ticker="aapl", entity_kind="thesis", is_latest=True),
        )
        keys = {c.key for c in flt.must}
        assert {"tenant_id", "ticker", "entity_kind", "is_latest"} <= keys
        assert "corpus" not in keys

        def ingest(name: str, text: str, meta: SourceMetadata) -> None:
            p = tmp_path / name
            p.write_text(text)
            reg = register_source(db, path=p, relative_path=name, meta=meta, tenant_id=1)
            index_source(
                db,
                reg.source.id,
                path=p,
                store=store,
                embedder=FakeEmbedder(),
                extractor=lambda _p, t=text: ExtractedDocument(
                    [Section(("Cap",), [Block(t, page=1)])], "fake"
                ),
                counter=fake_count,
                config=ChunkConfig(child_max_tokens=50, child_overlap_tokens=10, parent_max_tokens=160),
            )
            # Inyecta campos de ticker/entity_kind/is_latest en los puntos del store
            # (simula reindex/ingesta con SourceMetadata enriquecida).
            points, _ = store.client.scroll("k_filt", limit=100, with_payload=True)
            for pt in points:
                if pt.payload["source_id"] == reg.source.id:
                    store.client.set_payload(
                        "k_filt",
                        payload={
                            "ticker": meta.ticker,
                            "entity_kind": meta.entity_kind,
                            "is_latest": meta.is_latest,
                        },
                        points=[pt.id],
                    )

        ingest(
            "a1.txt",
            "Apple services revenue expanded margin significantly.",
            _meta(title="AAPL v1", ticker="AAPL", entity_kind="thesis", is_latest=False),
        )
        ingest(
            "a2.txt",
            "Apple services revenue expanded margin significantly latest.",
            _meta(title="AAPL v2", ticker="AAPL", entity_kind="thesis", is_latest=True),
        )
        ingest(
            "m1.txt",
            "Microsoft cloud revenue expanded margin significantly.",
            _meta(title="MSFT v1", ticker="MSFT", entity_kind="filing", is_latest=True),
        )

        res = search_knowledge(
            "services revenue margin",
            tenant_id=1,
            store=store,
            embedder=FakeEmbedder(),
            resolve_parents=parent_resolver(db),
            filters=SearchFilters(corpus="any", ticker="AAPL", entity_kind="thesis", is_latest=True),
        )
        assert [c.title for c in res.citations] == ["AAPL v2"]
    finally:
        db.close()


def test_abstention_gate_rejects_low_dense_and_low_rerank_scores(tmp_path: Path) -> None:
    db = _db()
    store = KnowledgeStore(QdrantClient(":memory:"), "k_abstain")
    store.ensure_collection()
    try:
        p = tmp_path / "doc.txt"
        text = "El margen de seguridad protege contra errores de valoracion."
        p.write_text(text)
        reg = register_source(
            db,
            path=p,
            relative_path="doc.txt",
            meta=_meta(
                title="Carta",
                language="es",
                doc_type=DocType.LETTER,
                as_of=None,
                rights="public_domain",
            ),
            tenant_id=1,
        )
        index_source(
            db,
            reg.source.id,
            path=p,
            store=store,
            embedder=FakeEmbedder(),
            extractor=lambda _p: ExtractedDocument([Section(("C",), [Block(text, page=1)])], "fake"),
            counter=fake_count,
            config=ChunkConfig(child_max_tokens=50, child_overlap_tokens=10, parent_max_tokens=160),
        )

        off_topic = search_knowledge(
            "receta tortilla patatas cebolla",
            tenant_id=1,
            store=store,
            embedder=FakeEmbedder(),
            resolve_parents=parent_resolver(db),
        )
        assert off_topic.citations == []
        assert any("abstain" in note for note in off_topic.notes)

        missing_score = search_knowledge(
            "margen de seguridad",
            tenant_id=1,
            store=store,
            embedder=FakeEmbedder(),
            resolve_parents=parent_resolver(db),
            min_dense_score=0.0,
            min_rerank_score=0.0,
        )
        assert missing_score.citations == []
        assert any("abstain" in note for note in missing_score.notes)

        class LowLogitReranker:
            def score(self, _q: str, passages: list[str]) -> list[float]:
                return [-5.5 for _ in passages]

        rerank_rejected = search_knowledge(
            "margen de seguridad",
            tenant_id=1,
            store=store,
            embedder=FakeEmbedder(),
            resolve_parents=parent_resolver(db),
            postprocessors=[RerankPostprocessor(reranker=LowLogitReranker(), top_n=5)],
            min_rerank_score=-1.0,
        )
        assert rerank_rejected.citations == []
        assert any("abstain" in note for note in rerank_rejected.notes)
    finally:
        db.close()


def test_bilingual_reranker_uses_max_score_across_query_variants() -> None:
    class BilingualStub:
        def score(self, query: str, passages: list[str]) -> list[float]:
            if "margin of safety" in query.lower():
                return [9.5 if "margin of safety" in p else -2.0 for p in passages]
            # Consulta en espanol penaliza pasajes en ingles.
            return [-4.0 for _ in passages]

    nodes = [
        NodeWithScore(node=TextNode(text="Texto generico en espanol.", id_="es-1"), score=0.5),
        NodeWithScore(
            node=TextNode(text="The margin of safety is essential.", id_="en-1"), score=0.4
        ),
    ]
    post = RerankPostprocessor(reranker=BilingualStub(), top_n=2)
    bundle = QueryBundle(
        query_str="que es el margen de seguridad",
        custom_embedding_strs=[
            "que es el margen de seguridad",
            "what is the margin of safety",
        ],
    )
    out = post._postprocess_nodes(nodes, bundle)
    assert out[0].node.node_id == "en-1"
    assert out[0].score == 9.5
    assert out[0].node.metadata["rerank_score"] == 9.5


def test_chunking_defaults_table_header_preservation_and_abbreviations() -> None:
    assert ChunkConfig().child_overlap_tokens == 50

    abbrev_text = (
        "Mr. Market offers prices every day. "
        "Mrs. Smith met Acme Inc. and Foo Ltd. in U.S. markets vs. Telefónica S.A. yesterday. "
        "They remained patient."
    )
    _, abbrev_children = chunk_document(
        ExtractedDocument([Section(("Abbrev",), [Block(abbrev_text)])], "fake"),
        title="T",
        source_sha256=SHA,
        count=fake_count,
        config=ChunkConfig(child_max_tokens=32, child_overlap_tokens=5, parent_max_tokens=200),
    )
    # No debe cortar justo despues de "Mr." / "Inc." / "S.A." / "U.S." / "vs.".
    for child in abbrev_children[:-1]:
        assert not child.text.endswith(("Mr.", "Mrs.", "Inc.", "Ltd.", "S.A.", "U.S.", "vs."))

    header = "| Company | Revenue |\n| --- | --- |"
    rows = "\n".join(f"| Firm {i} | {100 + i} million dollars |" for i in range(18))
    table_doc = ExtractedDocument([Section(("Financials",), [Block(f"{header}\n{rows}", page=2)])], "fake")
    cfg = ChunkConfig(child_max_tokens=45, child_overlap_tokens=8, parent_max_tokens=400)
    parents, children = chunk_document(
        table_doc,
        title="Table",
        source_sha256=SHA,
        count=fake_count,
        config=cfg,
    )
    assert len(children) >= 2
    by_parent = {p.id: p for p in parents}
    for child in children:
        assert child.token_count <= cfg.child_max_tokens
        assert by_parent[child.parent_id].text[child.char_start : child.char_end] == child.text
        assert child.embed_text.endswith(child.text)
        assert header in child.embed_text


def test_thesis_ingest_enriches_payload_and_new_version_supersedes_older(tmp_path: Path) -> None:
    """Tesis exportadas (``app://theses/<TICKER>/v<N>``): el payload lleva de verdad
    ticker/entity_kind/is_latest, y la version nueva retira el latest de las anteriores."""
    db = _db()
    store = KnowledgeStore(QdrantClient(":memory:"), "k_thesis_latest")
    store.ensure_collection()

    marks: list[tuple[int | None, list[int]]] = []
    orig_mark = store.mark_not_latest

    def spy_mark(tenant_id, source_ids):
        marks.append((tenant_id, list(source_ids)))
        orig_mark(tenant_id, source_ids)

    store.mark_not_latest = spy_mark

    def ingest_version(ticker: str, version: int, text: str) -> int:
        p = tmp_path / f"thesis-{ticker.lower()}-v{version}.md"
        p.write_text(text)
        meta = _meta(
            title=f"Tesis {ticker} v{version} (publicada)",
            source_uri=f"app://theses/{ticker}/v{version}",
            doc_type=DocType.MEMO,
            as_of=None,
            published_date=date(2026, 1, version),
        )
        reg = register_source(
            db, path=p, relative_path=f"theses/thesis-{ticker.lower()}-v{version}.md", meta=meta, tenant_id=1
        )
        index_source(
            db,
            reg.source.id,
            path=p,
            store=store,
            embedder=FakeEmbedder(),
            extractor=lambda _p, t=text: ExtractedDocument([Section(("Cap",), [Block(t, page=1)])], "fake"),
            counter=fake_count,
            config=ChunkConfig(child_max_tokens=50, child_overlap_tokens=10, parent_max_tokens=160),
        )
        return reg.source.id

    try:
        v1 = ingest_version("AAPL", 1, "Apple services revenue expanded margin.")
        msft = ingest_version("MSFT", 1, "Microsoft cloud revenue expanded margin.")
        v2 = ingest_version("AAPL", 2, "Apple services revenue expanded margin, latest version.")
        points, _ = store.client.scroll("k_thesis_latest", limit=100, with_payload=True)
        by_source: dict[int, set] = {}
        for pt in points:
            by_source.setdefault(pt.payload["source_id"], set()).add(
                (pt.payload["ticker"], pt.payload["entity_kind"], pt.payload["is_latest"])
            )
        assert by_source[v1] == {("AAPL", "thesis", False)}
        assert by_source[v2] == {("AAPL", "thesis", True)}
        # La sucesion es por documento (mismo ticker): otras tesis no se tocan.
        assert by_source[msft] == {("MSFT", "thesis", True)}
        # Solo la v1 de AAPL se marca, con su tenant explicito.
        assert marks == [(1, [v1])]

        res = search_knowledge(
            "services revenue margin",
            tenant_id=1,
            store=store,
            embedder=FakeEmbedder(),
            resolve_parents=parent_resolver(db),
            filters=SearchFilters(corpus="any", ticker="AAPL", entity_kind="thesis", is_latest=True),
        )
        assert {c.title for c in res.citations} == {"Tesis AAPL v2 (publicada)"}
    finally:
        db.close()


def test_thesis_source_version_parse() -> None:
    from app.services.knowledge_rag.ingest import _thesis_source_version

    assert _thesis_source_version("app://theses/AAPL/v2") == ("AAPL", 2)
    assert _thesis_source_version("app://theses/brk.b/v10") == ("BRK.B", 10)
    assert _thesis_source_version("https://example.org/doc.pdf") is None
    assert _thesis_source_version("app://theses/") is None
    assert _thesis_source_version("app://theses//v2") is None
    assert _thesis_source_version("app://theses/AAPL/vx") is None
