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

Puerta de encendido (fail-closed, A17): bloquean ``recall@6 >= 0.80``,
``abstention_rate >= 0.85`` y ``citation_verifiable_rate = 1.0``, y ademas
debe haber una puerta de abstencion ACTIVA en la configuracion evaluada
(``min_dense_score > 0`` o ``min_rerank_score`` con reranker): sin puerta, la
abstencion medida no prueba nada y el veredicto falla aunque las metricas
salgan altas. ``citation_precision >= 0.60`` se mide y se reporta pero NO
bloquea: con ``top_k=6`` y una sola cita esperada por caso su techo
estructural es ~1/6 por caso acertado (piloto 2026-12-07: 0,228 con
recall@6 0,816; docs/knowledge-rag.md lo registra como mal calibrado).
Una metrica ausente (``None``: dataset sin casos con/sin respuesta o sin
citas) tambien falla: la puerta no se puede omitir por omision.
"""

from __future__ import annotations

import argparse
import json
import time
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

DEFAULT_DATASET = "evals/rag/knowledge_prod/doctrine_golden_v1.json"
SWEEP = (None, -8.0, -6.0, -4.0, -2.0, -1.0, 0.0, 1.0, 2.0, 3.0, 4.0, 5.0)
# El denso e5 vive en 0,7-0,9 incluso para ruido (config.py): el barrido denso
# cubre esa banda para calibrar sin reranker.
DENSE_SWEEP = (None, 0.70, 0.75, 0.80, 0.83, 0.85, 0.87, 0.90)
THRESHOLDS = {
    "recall@6": 0.80,
    "citation_precision": 0.60,
    "citation_verifiable_rate": 1.0,
    "abstention_rate": 0.85,
}
# citation_precision no bloquea (ver docstring): se reporta en el veredicto
# pero no decide el exit code ni el encendido.
NON_BLOCKING = ("citation_precision",)


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evalua el RAG v2 sobre la biblioteca real.")
    parser.add_argument("--tenant-id", type=int, required=True)
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--candidates", type=int, default=0, help="0 = settings.knowledge_rag_candidates")
    # Palanca de latencia A21/A22: comparar pool/pasaje sin tocar el env de
    # produccion (0 = settings). Cambiar los defaults exige que esta eval
    # pase la puerta con la config candidata Y quepa en el deadline (20 s).
    parser.add_argument("--rerank-pool", type=int, default=0, help="0 = settings.knowledge_rag_rerank_pool")
    parser.add_argument("--rerank-passage-chars", type=int, default=0, help="0 = settings.knowledge_rag_rerank_passage_chars")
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
        started = time.monotonic()
        out[case.id] = search(case)
        # Segundos por caso en stderr: la latencia es la otra mitad de la
        # puerta (deadline de pata 20 s); sin esto la eval solo dice recall.
        print(f"[{index}/{total}] {case.id} en {time.monotonic() - started:.1f} s", file=sys.stderr, flush=True)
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


def _dense_threshold(citations: list[dict[str, Any]], threshold: float | None) -> list[dict[str, Any]]:
    if threshold is None:
        return citations
    kept = []
    for citation in citations:
        dense = (citation.get("scores") or {}).get("dense")
        # Sin score denso no se puede probar relevancia: fuera (fail-closed,
        # misma regla que _passes_relevance_gate en retrieval.py).
        if dense is not None and float(dense) >= threshold:
            kept.append(citation)
    return kept


def dense_threshold_sweep(
    cases: list[Any], responses: dict[str, list[dict[str, Any]]]
) -> dict[str, Any]:
    from app.services.knowledge_rag.pilot import score_pilot

    out: dict[str, Any] = {}
    for threshold in DENSE_SWEEP:
        filtered = {
            case_id: _dense_threshold(citations, threshold)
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
    metrics["dense_threshold_sweep"] = dense_threshold_sweep(cases, responses)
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
    verdict: dict[str, bool] = {}
    for name, threshold in THRESHOLDS.items():
        value = metrics.get(name)
        # None (sin denominador) no es un aprobado: fail-closed.
        verdict[name] = value is not None and float(value) >= threshold
    return verdict


def gate(
    metrics: dict[str, Any], *, min_dense_score: float, min_rerank_score: float | None
) -> dict[str, Any]:
    """Veredicto de encendido fail-closed con motivos legibles.

    Bloquea si falta cualquier metrica bloqueante, si no hay puerta de
    abstencion activa en la configuracion evaluada o si el dataset no trae
    casos de ambos tipos. ``citation_precision`` se reporta sin bloquear.
    """
    verdict = _verdict(metrics)
    gate_active = min_dense_score > 0.0 or min_rerank_score is not None
    reasons: list[str] = []
    if not gate_active:
        reasons.append(
            "sin puerta de abstencion activa (min_dense_score<=0 y sin "
            "min_rerank_score): la abstencion medida no habilita el encendido"
        )
    if not metrics.get("answerable"):
        reasons.append("dataset sin casos con respuesta: recall no medible")
    if not metrics.get("unanswerable"):
        reasons.append("dataset sin casos sin respuesta: abstencion no medible")
    for name, threshold in THRESHOLDS.items():
        if name in NON_BLOCKING:
            continue
        value = metrics.get(name)
        if value is None:
            reasons.append(f"{name} no medible (None) < {threshold}")
        elif float(value) < threshold:
            reasons.append(f"{name} {float(value):.3f} < {threshold}")
    passed = gate_active and not reasons
    return {
        "passed": passed,
        "abstention_gate_active": gate_active,
        "blocking": [name for name in THRESHOLDS if name not in NON_BLOCKING],
        "non_blocking": list(NON_BLOCKING),
        "verdict": verdict,
        "reasons": reasons,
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
            # Mismo wiring que produccion (pool + truncado de pasaje de
            # settings): la eval debe medir la configuracion que se
            # encenderia, no una variante mas cara (A18).
            from app.services.knowledge_rag.rerank import FastembedReranker, RerankPostprocessor

            postprocessors = [
                RerankPostprocessor(
                    reranker=FastembedReranker(
                        reranker_model,
                        passage_chars=args.rerank_passage_chars
                        or int(getattr(settings, "knowledge_rag_rerank_passage_chars", 0) or 0),
                    ),
                    top_n=args.top_k * 2,
                    pool=args.rerank_pool
                    or int(getattr(settings, "knowledge_rag_rerank_pool", 0) or 0),
                )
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
        "rerank_pool": args.rerank_pool
        or int(getattr(settings, "knowledge_rag_rerank_pool", 0) or 0),
        "rerank_passage_chars": args.rerank_passage_chars
        or int(getattr(settings, "knowledge_rag_rerank_passage_chars", 0) or 0),
    }
    metrics["thresholds"] = dict(THRESHOLDS)
    metrics["verdict"] = _verdict(metrics)
    metrics["gate"] = gate(metrics, min_dense_score=min_dense, min_rerank_score=min_rerank)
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
        "gate": metrics["gate"],
        "threshold_sweep": metrics["threshold_sweep"],
        "dense_threshold_sweep": metrics["dense_threshold_sweep"],
        "config": metrics["config"],
    }, ensure_ascii=False, indent=2))
    if args.out:
        Path(args.out).write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"informe en {args.out}")
    if not metrics["gate"]["passed"]:
        for reason in metrics["gate"]["reasons"]:
            print(f"PUERTA CERRADA: {reason}", file=sys.stderr)
    return 0 if metrics["gate"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
