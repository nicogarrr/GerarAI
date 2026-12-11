"""Evaluacion del RAG v2 sobre la biblioteca real (sin ingerir ni escribir).

Lee un golden set con citas literales y consulta la coleccion configurada con
el mismo pipeline de produccion (e5-large + BM25 + reranker opcional). Sirve
para fijar el umbral de abstencion antes de desplegarlo:

    python scripts/run_knowledge_eval.py --tenant-id 2 --out /tmp/prod-eval.json
    python scripts/run_knowledge_eval.py --tenant-id 2 --min-rerank-score 0.0

El informe incluye ``threshold_sweep``: con las citas ya recuperadas sin
umbral, calcula recall/precision/abstencion al filtrar por cada score de
reranker. Es una aproximacion para elegir el umbral; la validacion final se
hace pasando ``--min-rerank-score`` al buscador.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

DEFAULT_DATASET = "evals/rag/knowledge_prod/doctrine_golden_v1.json"
SWEEP = (None, -8.0, -6.0, -4.0, -2.0, -1.0, 0.0, 1.0, 2.0, 3.0, 4.0, 5.0)


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evalua el RAG v2 sobre la biblioteca real.")
    parser.add_argument("--tenant-id", type=int, required=True)
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--candidates", type=int, default=0, help="0 = settings.knowledge_rag_candidates")
    parser.add_argument("--min-dense-score", type=float, default=None)
    parser.add_argument("--min-rerank-score", type=float, default=None)
    parser.add_argument("--reranker-model", default="")
    parser.add_argument("--no-reranker", action="store_true")
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)
    if args.no_reranker and args.min_rerank_score is not None:
        parser.error("--no-reranker no admite --min-rerank-score")
    return args


def _citations_by_case(
    cases: list[Any],
    search: Callable[[Any], list[dict[str, Any]]],
) -> dict[str, list[dict[str, Any]]]:
    # Progreso por caso en stderr: la eval carga e5-large (~2 GB) y recorre
    # todos los casos sin escribir nada hasta el JSON final; en el deploy del
    # 2026-12-11 parecio colgada ~17 min consumiendo RAM sin salida y bloqueo
    # el despliegue. Con una linea por caso se sabe si avanza o donde se atasca.
    total = len(cases)
    out: dict[str, list[dict[str, Any]]] = {}
    for index, case in enumerate(cases, start=1):
        print(f"[{index}/{total}] caso {case.id}", file=sys.stderr, flush=True)
        out[case.id] = search(case)
    return out


def _rerank_threshold(citations: list[dict[str, Any]], threshold: float | None) -> list[dict[str, Any]]:
    if threshold is None:
        return citations
    from app.services.knowledge_rag.retrieval import meets_rerank_threshold

    return [
        citation for citation in citations
        if meets_rerank_threshold((citation.get("scores") or {}).get("rerank"), threshold)
    ]


def threshold_sweep(cases: list[Any], responses: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    from app.services.knowledge_rag.pilot import score_pilot

    out: dict[str, Any] = {}
    for threshold in SWEEP:
        filtered = {
            case_id: _rerank_threshold(citations, threshold)
            for case_id, citations in responses.items()
        }
        out["sin_umbral" if threshold is None else str(threshold)] = score_pilot(cases, filtered)
    return out


def evaluate_cases(
    cases: list[Any],
    search: Callable[[Any], list[dict[str, Any]]],
) -> dict[str, Any]:
    from app.services.knowledge_rag.pilot import score_pilot

    responses = _citations_by_case(cases, search)
    metrics = score_pilot(cases, responses)
    print("barrido de umbrales...", file=sys.stderr, flush=True)
    metrics["threshold_sweep"] = threshold_sweep(cases, responses)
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
    return metrics


def _verdict(metrics: dict[str, Any]) -> dict[str, bool]:
    return {
        "recall@6": (metrics.get("recall@6") or 0) >= 0.80,
        "citation_precision": (metrics.get("citation_precision") or 0) >= 0.60,
        "citation_verifiable_rate": (metrics.get("citation_verifiable_rate") or 0) >= 1.0,
        "abstention_rate": (metrics.get("abstention_rate") or 0) >= 0.85,
    }


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    from app.core.config import get_settings
    from app.core.database import SessionLocal
    from app.services.knowledge_rag import runtime
    from app.services.knowledge_rag.ingest import parent_resolver
    from app.services.knowledge_rag.pilot import PilotCase
    from app.services.knowledge_rag.retrieval import search_knowledge
    from app.services.knowledge_rag.store import SearchFilters

    data = json.loads(Path(args.dataset).read_text(encoding="utf-8"))
    cases = [
        PilotCase(
            id=item["id"],
            question=item["question"],
            expected_quote=item.get("expected_quote"),
            expected_title=item.get("expected_title"),
            filters=item.get("filters"),
        )
        for item in data["cases"]
    ]
    settings = get_settings()
    reranker_model = "" if args.no_reranker else (args.reranker_model or settings.knowledge_rag_reranker_model)
    min_dense = (
        float(getattr(settings, "knowledge_rag_min_dense_score", 0.12))
        if args.min_dense_score is None
        else args.min_dense_score
    )
    min_rerank = (
        getattr(settings, "knowledge_rag_min_rerank_score", None)
        if args.min_rerank_score is None
        else args.min_rerank_score
    )
    if args.no_reranker:
        min_rerank = None
    elif min_rerank is not None and not reranker_model:
        raise SystemExit("Un umbral de rerank requiere un modelo; configura --reranker-model o usa --no-reranker.")
    candidates = args.candidates or settings.knowledge_rag_candidates

    db = SessionLocal()
    db.info["tenant_id"] = args.tenant_id
    try:
        store = runtime.make_store(settings)
        info = store.client.get_collection(settings.knowledge_rag_collection)
        if not (info.points_count or 0):
            print("ABSTENCION: la coleccion esta vacia", file=sys.stderr)
            return 1
        print(
            f"cargando embedder ({settings.knowledge_rag_dense_model}, ~2 GB)...",
            file=sys.stderr,
            flush=True,
        )
        embedder = runtime.make_embedder(settings)
        print(
            f"embedder listo ({settings.knowledge_rag_dense_model}); "
            f"{len(cases)} casos",
            file=sys.stderr,
            flush=True,
        )
        postprocessors = []
        if reranker_model:
            from app.services.knowledge_rag.rerank import FastembedReranker, RerankPostprocessor

            postprocessors = [
                RerankPostprocessor(reranker=FastembedReranker(reranker_model), top_n=args.top_k * 2)
            ]

        def search(case: PilotCase) -> list[dict[str, Any]]:
            filters = case.filters or {}
            result = search_knowledge(
                case.question,
                tenant_id=args.tenant_id,
                store=store,
                embedder=embedder,
                resolve_parents=parent_resolver(db),
                filters=SearchFilters(
                    corpus=filters.get("corpus", "evergreen"),
                    authors=tuple(filters.get("authors") or ()),
                    languages=tuple(filters.get("languages") or ()),
                    doc_types=tuple(filters.get("doc_types") or ()),
                ),
                top_k=args.top_k,
                candidates=candidates,
                postprocessors=postprocessors,
                rrf_k=settings.rag_rrf_k,
                dense_weight=settings.rag_dense_weight,
                sparse_weight=settings.rag_sparse_weight,
                min_dense_score=min_dense,
                min_rerank_score=min_rerank,
            )
            return [citation.public(include_context=True) for citation in result.citations]

        metrics = evaluate_cases(cases, search)
    finally:
        db.close()
    metrics["config"] = {
        "dataset": data.get("dataset"),
        "tenant_id": args.tenant_id,
        "collection": settings.knowledge_rag_collection,
        "dense_model": settings.knowledge_rag_dense_model,
        "dense_dims": settings.knowledge_rag_dense_dims,
        "reranker": reranker_model or None,
        "candidates": candidates,
        "top_k": args.top_k,
        "min_dense_score": min_dense,
        "min_rerank_score": min_rerank,
    }
    metrics["thresholds"] = {
        "recall@6": 0.80,
        "citation_precision": 0.60,
        "citation_verifiable_rate": 1.0,
        "abstention_rate": 0.85,
    }
    metrics["verdict"] = _verdict(metrics)
    print(json.dumps({
        "dataset": data.get("dataset"),
        "cases": metrics["cases"],
        "answerable": metrics["answerable"],
        "unanswerable": metrics["unanswerable"],
        "recall@1": metrics["recall@1"],
        "recall@3": metrics["recall@3"],
        "recall@6": metrics["recall@6"],
        "citation_precision": metrics["citation_precision"],
        "citation_verifiable_rate": metrics["citation_verifiable_rate"],
        "abstention_rate": metrics["abstention_rate"],
        "verdict": metrics["verdict"],
        "threshold_sweep": metrics["threshold_sweep"],
        "config": metrics["config"],
    }, ensure_ascii=False, indent=2))
    if args.out:
        Path(args.out).write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"informe en {args.out}")
    return 0 if all(metrics["verdict"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
