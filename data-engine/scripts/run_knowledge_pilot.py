"""Piloto del RAG de conocimiento con corpus real (offline, sin servicios).

Ingiere el corpus de ``evals/rag/knowledge_pilot/corpus`` con el pipeline
real (``extract_file`` -> chunking -> ``LocalEmbedder`` -> Qdrant ``:memory:``)
y mide cada pregunta de ``questions.v1.json`` con ``search_knowledge`` y
``score_pilot``. Sin Postgres, sin Redis, sin LLM: la traduccion ES->EN de
la consulta queda desactivada (se anota) y el reranker solo si se pasa
``--reranker-model``.

Uso (desde ``data-engine/``)::

    uv run python scripts/run_knowledge_pilot.py
    uv run python scripts/run_knowledge_pilot.py --dense-model sentence-transformers/all-MiniLM-L6-v2
    uv run python scripts/run_knowledge_pilot.py --out evals/rag/knowledge_pilot/results-2026-12-07.json

Umbrales propuestos (docs/knowledge-rag.md): recall@6 >= 0.80,
citation_precision >= 0.60, citation_verifiable_rate = 1.0,
abstention_rate >= 0.85. El script NO decide si el piloto pasa: imprime
las metricas y la comparacion con los umbrales.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _load_questions(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    cases = data["cases"]
    if not 30 <= len(cases) <= 50:
        raise SystemExit(f"el dataset debe tener 30-50 preguntas, tiene {len(cases)}")
    return data


def _variant(value: str) -> tuple[str, int, float, float | None]:
    try:
        label, top_k, dense, rerank = value.split(':')
        k, d = int(top_k), float(dense)
        r = float(rerank) if rerank != 'off' else None
        if not label or not 1 <= k <= 6 or not math.isfinite(d) or (r is not None and not math.isfinite(r)):
            raise ValueError
        return label, k, d, r
    except ValueError as exc:
        raise argparse.ArgumentTypeError('variant format is NAME:TOP_K(1-6):DENSE_MIN:RERANK_MIN|off') from exc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-dir", default="evals/rag/knowledge_pilot/corpus")
    parser.add_argument("--questions", default="evals/rag/knowledge_pilot/questions.v1.json")
    parser.add_argument("--out", default="")
    parser.add_argument("--dense-model", default="")
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--candidates", type=int, default=0)
    parser.add_argument("--reranker-model", default="")
    parser.add_argument(
        "--min-dense-score",
        type=float,
        default=0.12,
        help="Umbral denso para abstener (default 0.12, el de retrieval.py). 0 lo desactiva.",
    )
    parser.add_argument(
        "--min-rerank-score",
        type=float,
        default=None,
        help="Umbral del reranker para abstener; sin valor no se aplica.",
    )
    parser.add_argument("--tenant-id", type=int, default=1)
    parser.add_argument('--compare', action='append', type=_variant, default=[],
                        help='Run named reranked variants plus unreranked baseline on the same index. Repeatable.')
    args = parser.parse_args()
    if args.compare:
        labels = [label for label, *_ in args.compare]
        if 'baseline' in labels or len(set(labels)) != len(labels) or not args.reranker_model:
            parser.error('--compare requires --reranker-model and unique names other than baseline')
        if (args.top_k, args.min_dense_score, args.min_rerank_score) != (6, 0.12, None):
            parser.error('--compare controls top-k and score floors; use default global settings')

    from qdrant_client import QdrantClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.core.config import get_settings
    from app.core.database import Base
    from app.services.knowledge_rag import runtime
    from app.services.knowledge_rag.chunking import ChunkConfig
    from app.services.knowledge_rag.domain import DocType, SourceMetadata
    from app.services.knowledge_rag.embedding import LocalEmbedder
    from app.services.knowledge_rag.extract import extract_file
    from app.services.knowledge_rag.ingest import index_source, parent_resolver, register_source
    from app.services.knowledge_rag.pilot import PilotCase, score_pilot
    from app.services.knowledge_rag.retrieval import search_knowledge
    from app.services.knowledge_rag.store import KnowledgeStore, SearchFilters

    settings = get_settings()
    dense_model = args.dense_model or settings.knowledge_rag_dense_model
    # Geometria por modelo (no se adivina: mezclar dims corrompe la busqueda).
    known_dims = {
        "intfloat/multilingual-e5-large": 1024,
        "sentence-transformers/all-MiniLM-L6-v2": 384,
    }
    if dense_model not in known_dims:
        raise SystemExit(f"modelo denso sin dims conocidos: {dense_model} (usa e5-large o MiniLM)")
    dims = known_dims[dense_model]
    candidates = args.candidates or settings.knowledge_rag_candidates
    data = _load_questions(Path(args.questions))
    corpus_dir = Path(args.corpus_dir)
    t0 = time.monotonic()

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    db.info["tenant_id"] = args.tenant_id
    store = KnowledgeStore(QdrantClient(":memory:"), "knowledge_pilot", dims=dims)
    store.ensure_collection()
    embedder = LocalEmbedder(dense_model, settings.rag_sparse_model, dims=dims)
    counter = runtime.make_counter(dense_model)
    config = ChunkConfig(
        child_max_tokens=settings.knowledge_rag_child_max_tokens,
        child_overlap_tokens=settings.knowledge_rag_child_overlap_tokens,
        parent_max_tokens=settings.knowledge_rag_parent_max_tokens,
    )

    sources = {s["file"]: s for s in data["sources"]}
    indexed = 0
    total_chunks = 0
    for filename in sorted(sources):
        meta = sources[filename]
        path = corpus_dir / filename
        reg = register_source(
            db,
            path=path,
            relative_path=filename,
            meta=SourceMetadata(
                title=meta["title"],
                source_uri=f"repo://{filename}",
                language=meta["language"],
                doc_type=DocType(meta["doc_type"]),
                rights=meta.get("rights", "open_license"),
                author=meta.get("author"),
            ),
            tenant_id=args.tenant_id,
        )
        if not reg.created:
            continue
        result = index_source(
            db, reg.source.id, path=path, store=store, embedder=embedder,
            extractor=extract_file, counter=counter, config=config,
        )
        indexed += 1
        total_chunks += int(result.get("chunks_indexed", 0) or 0)
    t_ingest = time.monotonic() - t0
    points = store.client.count("knowledge_pilot").count
    print(f"ingesta: {indexed} fuentes, {total_chunks} chunks, {points} puntos en {t_ingest:.1f}s")
    print(f"modelo denso: {dense_model} ({dims} dims); chunks hijo<={config.child_max_tokens} solape={config.child_overlap_tokens} padre<={config.parent_max_tokens}; candidatos={candidates}; reranker={args.reranker_model or 'off'}")

    postprocessors: list = []
    if args.reranker_model:
        from app.services.knowledge_rag.rerank import FastembedReranker, RerankPostprocessor

        reranker = FastembedReranker(args.reranker_model)
        postprocessors = [RerankPostprocessor(reranker=reranker, top_n=args.top_k * 2)]

    cases = [
        PilotCase(
            id=c["id"],
            question=c["question"],
            expected_quote=c.get("expected_quote"),
            expected_source_sha256=c.get("expected_source_sha256"),
            expected_title=c.get("expected_title"),
            filters=c.get("filters"),
        )
        for c in data["cases"]
    ]
    def run_queries(top_k, dense_min, rerank_min, processors):
        responses: dict[str, list[dict]] = {}
        t1 = time.monotonic()
        for case in cases:
            filters = SearchFilters(
                corpus=(case.filters or {}).get("corpus", "evergreen"),
                authors=tuple((case.filters or {}).get("authors") or ()),
                languages=tuple((case.filters or {}).get("languages") or ()),
                doc_types=tuple((case.filters or {}).get("doc_types") or ()),
            )
            result = search_knowledge(
                case.question,
                tenant_id=args.tenant_id,
                store=store,
                embedder=embedder,
                resolve_parents=parent_resolver(db),
                filters=filters,
                top_k=top_k,
                candidates=candidates,
                postprocessors=processors,
                rrf_k=settings.rag_rrf_k,
                dense_weight=settings.rag_dense_weight,
                sparse_weight=settings.rag_sparse_weight,
                min_dense_score=dense_min,
                min_rerank_score=rerank_min,
            )
            responses[case.id] = [c.public(include_context=True) for c in result.citations]
        t_query = time.monotonic() - t1
        return responses, t_query

    if args.compare:
        results = {}
        # Run the real verification/deduplication logic for every arm. No filtering a capped result.
        variants = [('baseline', 6, 0.0, None), *args.compare]
        for label, k, d, r in variants:
            engine_list = [] if label == 'baseline' else [RerankPostprocessor(reranker=reranker, top_n=12)]
            replies, elapsed = run_queries(k, d, r, engine_list)
            results[label] = {
                **score_pilot(cases, replies), 'top_k': k, 'min_dense_score': d, 'min_rerank_score': r,
                'reranker': args.reranker_model if engine_list else None, 'query_seconds': round(elapsed, 1),
                'abstained_ids': [case.id for case in cases if not replies.get(case.id)],
            }
        report = {
            'questions_sha256': hashlib.sha256(Path(args.questions).read_bytes()).hexdigest(),
            'corpus_sha256': {name: hashlib.sha256((corpus_dir / name).read_bytes()).hexdigest()
                              for name in sorted(sources)},
            'dense_model': dense_model, 'candidates': candidates, 'points': points,
            'chunk_child_max_tokens': config.child_max_tokens,
            'chunk_overlap_tokens': config.child_overlap_tokens,
            'chunk_parent_max_tokens': config.parent_max_tokens,
            'arms': results,
        }
        text = json.dumps(report, indent=2, ensure_ascii=False)
        if args.out:
            Path(args.out).write_text(text, encoding='utf-8')
        print(text)
        return 0

    responses, t_query = run_queries(args.top_k, args.min_dense_score, args.min_rerank_score, postprocessors)
    metrics = score_pilot(cases, responses)
    metrics["config"] = {
        "dense_model": dense_model,
        "dense_dims": dims,
        "candidates": candidates,
        "reranker": args.reranker_model or None,
        "top_k": args.top_k,
        "chunk_child_max_tokens": config.child_max_tokens,
        "chunk_overlap_tokens": config.child_overlap_tokens,
        "chunk_parent_max_tokens": config.parent_max_tokens,
        "sources_indexed": indexed,
        "chunks_indexed": total_chunks,
        "points": points,
        "ingest_seconds": round(t_ingest, 1),
        "query_seconds": round(t_query, 1),
        "query_translation": False,
        "min_dense_score": args.min_dense_score,
        "min_rerank_score": args.min_rerank_score,
        "notes": (
            "Sin traduccion ES->EN de la consulta (necesita LLM); el cruce de "
            "idiomas lo cubren el e5 multilingue y el BM25. Corpus real del "
            "repo, no de doctrina."
        ),
    }
    metrics["thresholds"] = {
        "recall@6": 0.80, "citation_precision": 0.60,
        "citation_verifiable_rate": 1.0, "abstention_rate": 0.85,
    }
    metrics["verdict"] = {
        "recall@6": (metrics["recall@6"] or 0) >= 0.80,
        "citation_precision": (metrics["citation_precision"] or 0) >= 0.60,
        "citation_verifiable_rate": (metrics["citation_verifiable_rate"] or 0) >= 1.0,
        "abstention_rate": (metrics["abstention_rate"] or 0) >= 0.85,
    }
    # Fallos por caso, para depurar sin releer todo el dataset.
    metrics["misses"] = [
        {"id": c.id, "question": c.question, "expected_quote": c.expected_quote}
        for c in cases
        if c.expected_quote is not None
        and not any(
            (c.expected_quote or "").strip().lower() in
            " ".join((cit.get("context") or cit.get("quote") or "").split()).lower()
            for cit in responses.get(c.id, [])
            if cit.get("number", 99) <= 6
        )
    ]
    # Traza de scores por caso: permite calibrar el umbral de abstencion sin
    # volver a ingerir el corpus entero (la parte cara del piloto).
    metrics["cases_detail"] = [
        {
            "id": case.id,
            "answerable": case.expected_quote is not None,
            "abstained": not responses.get(case.id),
            "citations": [
                {
                    "number": citation.get("number"),
                    "title": citation.get("title"),
                    "scores": citation.get("scores"),
                }
                for citation in responses.get(case.id, [])
            ],
        }
        for case in cases
    ]
    print(json.dumps(metrics, indent=2, ensure_ascii=False))
    if args.out:
        Path(args.out).write_text(json.dumps(metrics, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"resultados en {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
