"""Reindexa el indice vectorial Qdrant de un tenant desde Postgres/SQLite.

Usa ``RAGIndex().rebuild_tenant(db)``: borra los puntos del tenant en la
coleccion objetivo y los regenera desde los chunks persistidos (Document +
KnowledgeDocument). Operacion idempotente y acotada al tenant indicado.

Uso:
    python scripts/reindex_tenant_vectors.py --tenant-external-id <id>
    python scripts/reindex_tenant_vectors.py --tenant-id 1
    python scripts/reindex_tenant_vectors.py --tenant-id 1 --target v2
    python scripts/reindex_tenant_vectors.py --tenant-id 1 --target v2 --dry-run
    python scripts/reindex_tenant_vectors.py --tenant-id 1 --target v2 --verify-only
    python scripts/reindex_tenant_vectors.py --tenant-id 1 --missing-only --dry-run
    python scripts/reindex_tenant_vectors.py --tenant-id 1 --missing-only

--missing-only repara sin borrar el indice: indexa solo los documentos con
chunks sin punto en Qdrant (lo ingerido con CAVAAI_ENABLE_VECTOR_INGEST
apagado, «0 de N fragmentos buscables»). Corre en bucle de lotes acotados
(--batch-documents/--batch-chunks, los mismos topes que el boton de la
app) imprimiendo una linea JSON de progreso por lote, con frenos:
--max-batches, --max-seconds, --max-errors y parada si un lote no reduce
los pendientes (quedan solo documentos que fallan). Es reanudable sin
estado guardado: cada lote es idempotente y lo ya indexado no vuelve a
salir como pendiente, asi que interrumpir (Ctrl-C incluido) y relanzar el
mismo comando continua donde iba. --limit-documents acota el TOTAL de
documentos de la corrida, no el lote. Salida: 0 vaciado (o limite total
alcanzado), 1 errores, 2 freno alcanzado con pendientes (relanzar para
seguir), 130 interrumpido. Sin --missing-only se hace el rebuild completo
de siempre (borra los puntos del tenant y regenera: necesario al cambiar
de dims).

Objetivos (--target):
    legacy  la coleccion historica con los settings actuales (default;
            hoy MiniLM 384 en portfolio_research_documents).
    v2      la coleccion versionada e5-large (W-G4): portfolio_research_documents_v2,
            intfloat/multilingual-e5-large, 1024 dims. La historica NO se
            toca: mientras la v2 no esta reindexada y activada, lo que
            responde hoy no cambia. El cambio de coleccion es opt-in por
            settings (RAG_COLLECTION + RAG_DENSE_MODEL + RAG_DENSE_DIMS);
            ver docs/rag-e5-migration.md.

Verificacion: tras el rebuild (o con --verify-only) compara los puntos del
tenant en la coleccion objetivo (entity_type document_chunk/knowledge_chunk)
con los chunks en base de datos, y comprueba las dims de la coleccion.
Un descuadre es exit 1: un indice a medias no es un indice.

Variables de entorno relevantes:
    DATABASE_URL  (por defecto la del settings)
    QDRANT_URL    (por defecto http://localhost:6333)
    FASTEMBED_CACHE_PATH  (cache de modelos ONNX; en /tmp no cabe e5-large)
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import func, select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models import Document, DocumentChunk, KnowledgeChunk, KnowledgeDocument, Tenant  # noqa: E402
from app.services.hybrid_retrieval import E5_LARGE_DIMS, E5_LARGE_MODEL, LEGACY_COLLECTION_V2  # noqa: E402
from app.services.rag import RAGIndex  # noqa: E402

TARGETS: dict[str, dict] = {
    # legacy: sin overrides; manda lo que haya en settings/.env.
    "legacy": {"collection": None, "model": None, "dims": None},
    "v2": {
        "collection": LEGACY_COLLECTION_V2,
        "model": E5_LARGE_MODEL,
        "dims": E5_LARGE_DIMS,
    },
}


def resolve_target(target: str) -> dict:
    """Overrides (coleccion/modelo/dims) de un objetivo; SystemExit si no existe."""
    if target not in TARGETS:
        raise SystemExit(f"Objetivo desconocido: {target!r} (validos: {sorted(TARGETS)}).")
    return dict(TARGETS[target])


def apply_target_env(overrides: dict) -> None:
    """Fija los settings del objetivo en el proceso (antes de usar RAGIndex).

    ``get_settings()`` construye Settings nuevos en cada llamada, asi que
    basta con fijar el entorno antes del primer uso. Sin overrides (legacy)
    no se toca nada.
    """
    if overrides.get("collection"):
        os.environ["RAG_COLLECTION"] = str(overrides["collection"])
    if overrides.get("model"):
        os.environ["RAG_DENSE_MODEL"] = str(overrides["model"])
    if overrides.get("dims"):
        os.environ["RAG_DENSE_DIMS"] = str(overrides["dims"])


# Topes por lote: los mismos que el boton «Indexar ahora» de Biblioteca,
# para que operador y app reparen con la misma presion sobre CPU/Qdrant.
DEFAULT_BATCH_DOCUMENTS = 10
DEFAULT_BATCH_CHUNKS = 300
DEFAULT_MAX_BATCHES = 25
DEFAULT_MAX_SECONDS = 1800.0
DEFAULT_MAX_ERRORS = 5
DEFAULT_PAUSE_SECONDS = 1.0


def drain_missing_backfill(
    run_batch: Callable[[int], dict],
    *,
    max_batches: int = DEFAULT_MAX_BATCHES,
    max_seconds: float = DEFAULT_MAX_SECONDS,
    max_errors: int = DEFAULT_MAX_ERRORS,
    pause_seconds: float = DEFAULT_PAUSE_SECONDS,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    on_batch: Callable[[dict], None] | None = None,
) -> dict:
    """Drena el backlog --missing-only lote a lote, con frenos.

    ``run_batch(n)`` ejecuta el lote ``n`` (1-based) y devuelve el dict de
    ``RAGIndex.backfill_missing_documents``. Antes una sola llamada sin
    topes re-embebia miles de fragmentos en silencio: ni progreso, ni
    forma de parar sin matar el proceso a ciegas, ni distincion entre
    «terminado» y «quedan los que fallan».

    Frenos, en orden de comprobacion tras cada lote: pendientes a cero
    (``done``), errores acumulados >= ``max_errors`` (``max_errors``),
    lote sin progreso —los pendientes no bajan: encabezan la cola
    documentos que siempre fallan y repetir no los repara—
    (``no_progress``), tope de lotes (``max_batches``) y presupuesto de
    tiempo agotado antes del siguiente lote (``max_seconds``). Entre
    lotes se duerme ``pause_seconds`` para no monopolizar la VM.

    Reanudable por construccion: no guarda estado; cada lote es
    idempotente y lo indexado deja de contar como pendiente, asi que
    relanzar el comando continua. ``KeyboardInterrupt`` se propaga con
    el resumen parcial en ``exc.args[0]`` si ya hubo lotes.
    """
    if max_batches < 1:
        raise ValueError("max_batches must be >= 1")
    if max_seconds <= 0:
        raise ValueError("max_seconds must be > 0")
    if max_errors < 1:
        raise ValueError("max_errors must be >= 1")
    if pause_seconds < 0:
        raise ValueError("pause_seconds must be >= 0")

    started = clock()
    summary: dict = {
        "batches": 0,
        "documents_indexed": 0,
        "chunks_indexed": 0,
        "errors": [],
        "chunks_missing_before": None,
        "chunks_missing_after": None,
        "stop_reason": None,
        "elapsed_seconds": 0.0,
    }
    previous_missing: int | None = None
    try:
        for batch_number in range(1, max_batches + 1):
            if batch_number > 1 and clock() - started >= max_seconds:
                summary["stop_reason"] = "max_seconds"
                break
            result = run_batch(batch_number)
            if result.get("stop_reason") == "limit_documents":
                # Cupo total de la corrida agotado: no es un lote real,
                # no cuenta ni imprime progreso.
                summary["stop_reason"] = "limit_documents"
                if summary["chunks_missing_after"] is None:
                    summary["chunks_missing_after"] = int(
                        result.get("chunks_missing_after") or 0
                    )
                break
            summary["batches"] = batch_number
            if summary["chunks_missing_before"] is None:
                summary["chunks_missing_before"] = int(
                    result.get("chunks_missing_before") or 0
                )
            summary["documents_indexed"] += int(result.get("documents_indexed") or 0)
            summary["chunks_indexed"] += int(result.get("chunks_indexed") or 0)
            summary["errors"].extend(result.get("errors") or [])
            missing_after = int(result.get("chunks_missing_after") or 0)
            summary["chunks_missing_after"] = missing_after
            summary["elapsed_seconds"] = round(clock() - started, 3)
            if on_batch is not None:
                on_batch(
                    {
                        "batch": batch_number,
                        "documents_indexed": summary["documents_indexed"],
                        "chunks_indexed": summary["chunks_indexed"],
                        "chunks_missing_after": missing_after,
                        "errors": len(summary["errors"]),
                        "elapsed_seconds": summary["elapsed_seconds"],
                    }
                )
            if missing_after <= 0:
                summary["stop_reason"] = "done"
                break
            if int(result.get("batch_documents") or 0) == 0:
                # Sin candidatos tras excluir los que ya fallaron en esta
                # corrida: lo que queda pendiente es solo lo irreparable
                # en esta pasada, no un atasco del resto de la biblioteca.
                summary["stop_reason"] = (
                    "only_failed_remaining" if summary["errors"] else "no_progress"
                )
                break
            if len(summary["errors"]) >= max_errors:
                summary["stop_reason"] = "max_errors"
                break
            batch_errors = result.get("errors") or []
            if (
                previous_missing is not None
                and missing_after >= previous_missing
                and not batch_errors
            ):
                summary["stop_reason"] = "no_progress"
                break
            if (
                previous_missing is None
                and int(result.get("chunks_indexed") or 0) == 0
                and not batch_errors
            ):
                summary["stop_reason"] = "no_progress"
                break
            # Un lote entero de errores no es sin-progreso: esos
            # documentos quedan excluidos del siguiente lote (ver
            # run_batch en main) y la cola avanza a los de detras.
            previous_missing = missing_after
            if batch_number == max_batches:
                summary["stop_reason"] = "max_batches"
                break
            if pause_seconds:
                sleep(pause_seconds)
    except KeyboardInterrupt as exc:
        summary["stop_reason"] = "interrupted"
        summary["elapsed_seconds"] = round(clock() - started, 3)
        raise KeyboardInterrupt(summary) from exc
    summary["elapsed_seconds"] = round(clock() - started, 3)
    return summary


def _resolve_tenant(db, tenant_id: int | None, external_id: str | None) -> Tenant:
    if tenant_id is not None:
        tenant = db.get(Tenant, tenant_id)
    elif external_id is not None:
        tenant = db.scalar(
            select(Tenant).where(Tenant.external_id == external_id)
        )
    else:
        raise SystemExit("Indica --tenant-id o --tenant-external-id.")
    if tenant is None:
        raise SystemExit("Tenant no encontrado.")
    return tenant


def count_db_chunks(db, tenant_id: int) -> dict:
    """Chunks persistidos del tenant (documentos + conocimiento)."""
    doc_ids = select(Document.id).where(Document.tenant_id == tenant_id)
    knowledge_ids = select(KnowledgeDocument.id).where(
        KnowledgeDocument.tenant_id == tenant_id
    )
    documents = int(
        db.scalar(
            select(func.count())
            .select_from(DocumentChunk)
            .where(DocumentChunk.document_id.in_(doc_ids))
        )
        or 0
    )
    knowledge = int(
        db.scalar(
            select(func.count())
            .select_from(KnowledgeChunk)
            .where(KnowledgeChunk.knowledge_document_id.in_(knowledge_ids))
        )
        or 0
    )
    return {"document_chunks": documents, "knowledge_chunks": knowledge, "total": documents + knowledge}


def verify_tenant_index(db, tenant_id: int, collection: str) -> dict:
    """Compara puntos Qdrant del tenant con chunks en BD, y dims de la coleccion.

    Solo cuenta entity_type document_chunk/knowledge_chunk: otros tipos de
    punto del mismo tenant (p. ej. noticias, si las hubiera) no pertenecen a
    este reindexado y no deben descuadrar la verificacion.
    """
    from qdrant_client.models import FieldCondition, Filter, MatchAny, MatchValue

    client = RAGIndex().client()
    expected = count_db_chunks(db, tenant_id)
    if not client.collection_exists(collection):
        return {
            "collection": collection,
            "exists": False,
            "points": 0,
            "expected_chunks": expected["total"],
            "dims": None,
            "match": False,
            "error": "la coleccion objetivo no existe",
        }
    info = client.get_collection(collection)
    vectors = info.config.params.vectors
    dims = vectors.size if hasattr(vectors, "size") else None
    count = client.count(
        collection_name=collection,
        count_filter=Filter(
            must=[
                FieldCondition(key="tenant_id", match=MatchValue(value=tenant_id)),
                FieldCondition(
                    key="entity_type",
                    match=MatchAny(any=["document_chunk", "knowledge_chunk"]),
                ),
            ]
        ),
        exact=True,
    ).count
    return {
        "collection": collection,
        "exists": True,
        "points": int(count),
        "expected_chunks": expected["total"],
        "expected_detail": expected,
        "dims": dims,
        "match": bool(dims is not None and int(count) == expected["total"]),
        "error": None if int(count) == expected["total"] else (
            f"puntos en Qdrant ({count}) != chunks en BD ({expected['total']})"
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Reconstruye el indice Qdrant de un tenant (RAGIndex.rebuild_tenant)."
    )
    parser.add_argument("--tenant-id", type=int, default=None)
    parser.add_argument("--tenant-external-id", default=None)
    parser.add_argument(
        "--target",
        default="legacy",
        choices=sorted(TARGETS),
        help="legacy (coleccion historica, settings actuales) o v2 (e5-large, 1024 dims).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="no toca Qdrant: muestra objetivo, coleccion, modelo, dims y chunks.",
    )
    parser.add_argument(
        "--missing-only",
        action="store_true",
        help="no borra el indice: indexa solo documentos con chunks sin punto (idempotente).",
    )
    parser.add_argument(
        "--limit-documents",
        type=int,
        default=None,
        help="con --missing-only, maximo TOTAL de documentos a indexar en esta corrida (todos los lotes).",
    )
    parser.add_argument(
        "--batch-documents",
        type=int,
        default=DEFAULT_BATCH_DOCUMENTS,
        help=f"con --missing-only, documentos por lote (default {DEFAULT_BATCH_DOCUMENTS}).",
    )
    parser.add_argument(
        "--batch-chunks",
        type=int,
        default=DEFAULT_BATCH_CHUNKS,
        help=f"con --missing-only, fragmentos a re-embeber por lote (default {DEFAULT_BATCH_CHUNKS}).",
    )
    parser.add_argument(
        "--max-batches",
        type=int,
        default=DEFAULT_MAX_BATCHES,
        help=f"con --missing-only, freno de lotes por corrida (default {DEFAULT_MAX_BATCHES}); relanzar continua.",
    )
    parser.add_argument(
        "--max-seconds",
        type=float,
        default=DEFAULT_MAX_SECONDS,
        help=f"con --missing-only, freno de tiempo antes de abrir otro lote (default {DEFAULT_MAX_SECONDS:.0f}s).",
    )
    parser.add_argument(
        "--max-errors",
        type=int,
        default=DEFAULT_MAX_ERRORS,
        help=f"con --missing-only, freno de errores acumulados (default {DEFAULT_MAX_ERRORS}).",
    )
    parser.add_argument(
        "--pause-seconds",
        type=float,
        default=DEFAULT_PAUSE_SECONDS,
        help=f"con --missing-only, pausa entre lotes (default {DEFAULT_PAUSE_SECONDS:.0f}s).",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="no reindexa: solo verifica puntos/dims del tenant en la coleccion objetivo.",
    )
    args = parser.parse_args()
    for name in ("limit_documents", "batch_documents", "batch_chunks", "max_batches", "max_errors"):
        value = getattr(args, name)
        if value is not None and value < 1:
            parser.error(f"--{name.replace('_', '-')} debe ser >= 1")
    if args.max_seconds <= 0:
        parser.error("--max-seconds debe ser > 0")
    if args.pause_seconds < 0:
        parser.error("--pause-seconds debe ser >= 0")

    overrides = resolve_target(args.target)
    apply_target_env(overrides)

    db = SessionLocal()
    try:
        tenant = _resolve_tenant(db, args.tenant_id, args.tenant_external_id)
        db.info["tenant_id"] = tenant.id
        # La coleccion efectiva: el override del objetivo si lo hay, si no lo
        # que digan los settings (RAG_COLLECTION o la historica).
        collection = RAGIndex()._collection()
        if args.dry_run:
            payload = {
                "tenant_id": tenant.id,
                "target": args.target,
                "collection": collection,
                "dense_model": overrides.get("model") or "settings actuales",
                "dense_dims": overrides.get("dims") or "settings actuales",
                "chunks": count_db_chunks(db, tenant.id),
                "dry_run": True,
            }
            if args.missing_only:
                missing = RAGIndex().backfill_missing_documents(db, dry_run=True)
                payload["missing"] = missing
                pending = int(missing.get("chunks_missing_before") or 0)
                # Cota inferior: re-ingerir re-embebe el documento entero,
                # no solo lo pendiente, asi que los lotes reales pueden
                # ser mas. Sirve para dimensionar la corrida, no promete.
                payload["plan"] = {
                    "batch_documents": args.batch_documents,
                    "batch_chunks": args.batch_chunks,
                    "max_batches": args.max_batches,
                    "max_seconds": args.max_seconds,
                    "max_errors": args.max_errors,
                    "limit_documents_total": args.limit_documents,
                    "estimated_batches_min": (
                        math.ceil(pending / args.batch_chunks) if pending else 0
                    ),
                    "resumable": True,
                    "note": (
                        "Sin --dry-run corre en lotes con esos frenos e "
                        "imprime progreso por lote; interrumpir y relanzar "
                        "el mismo comando continua (idempotente, no borra "
                        "lo ya buscable)."
                    ),
                }
            print(json.dumps(payload, indent=2, default=str))
            return
        status = RAGIndex().status()
        if not status.get("configured"):
            raise SystemExit(
                f"Qdrant no alcanzable: {status.get('error')}. "
                "Levanta Qdrant primero (docker compose up -d qdrant)."
            )
        if args.verify_only:
            verification = verify_tenant_index(db, tenant.id, collection)
            print(json.dumps(
                {"tenant_id": tenant.id, "target": args.target, "verification": verification},
                indent=2, default=str,
            ))
            if not verification["match"]:
                raise SystemExit(f"Verificacion fallida: {verification.get('error')}.")
            return
        if args.missing_only:
            attempted = 0
            # Documentos que ya fallaron en esta corrida: sin excluirlos
            # encabezaban cada lote (orden por id) y los de detras no se
            # intentaban nunca; el backfill no llegaba a cero aunque el
            # resto de la biblioteca fuera indexable. RAGIndex ya aceptaba
            # ``exclude``; el script no se lo pasaba.
            failed: set[tuple[str, int]] = set()

            def run_batch(_batch_number: int) -> dict:
                nonlocal attempted
                # --limit-documents es el total de la corrida: cada lote
                # recibe solo el cupo que queda.
                if args.limit_documents is not None:
                    remaining_quota = args.limit_documents - attempted
                    if remaining_quota < 1:
                        # Cupo agotado: lote vacio sin tocar Qdrant; el
                        # bucle lo lee como sin progreso y para, y abajo
                        # se distingue de un freno real.
                        return {
                            "stop_reason": "limit_documents",
                            "chunks_missing_after": last_missing[0],
                        }
                    batch_documents = min(args.batch_documents, remaining_quota)
                else:
                    batch_documents = args.batch_documents
                result = RAGIndex().backfill_missing_documents(
                    db,
                    limit_documents=batch_documents,
                    limit_chunks=args.batch_chunks,
                    exclude=failed,
                )
                for error in result.get("errors") or []:
                    if error.get("knowledge_document_id") is not None:
                        failed.add(("knowledge", int(error["knowledge_document_id"])))
                    elif error.get("document_id") is not None:
                        failed.add(("document", int(error["document_id"])))
                attempted += int(result.get("batch_documents") or 0)
                last_missing[0] = int(result.get("chunks_missing_after") or 0)
                return result

            last_missing = [0]

            def print_progress(progress: dict) -> None:
                print(
                    json.dumps(
                        {"tenant_id": tenant.id, "target": args.target, **progress},
                        default=str,
                    ),
                    flush=True,
                )

            try:
                summary = drain_missing_backfill(
                    run_batch,
                    max_batches=args.max_batches,
                    max_seconds=args.max_seconds,
                    max_errors=args.max_errors,
                    pause_seconds=args.pause_seconds,
                    on_batch=print_progress,
                )
            except KeyboardInterrupt as exc:
                partial = exc.args[0] if exc.args else {}
                print(json.dumps(
                    {
                        "tenant_id": tenant.id,
                        "target": args.target,
                        **partial,
                        "resumable": True,
                        "note": "Interrumpido: relanza el mismo comando para continuar.",
                    },
                    indent=2, default=str,
                ))
                raise SystemExit(130) from exc
            if (
                args.limit_documents is not None
                and attempted >= args.limit_documents
                and summary["stop_reason"] in {"no_progress", "max_batches"}
                and summary["chunks_missing_after"]
            ):
                summary["stop_reason"] = "limit_documents"
            print(json.dumps(
                {"tenant_id": tenant.id, "target": args.target, **summary},
                indent=2, default=str,
            ))
            if summary["errors"]:
                raise SystemExit(
                    f"Backfill con {len(summary['errors'])} errores; quedan "
                    f"{summary['chunks_missing_after']} chunks sin indexar "
                    f"(motivo: {summary['stop_reason']}). Los documentos "
                    "fallidos quedan excluidos solo en esta corrida: "
                    "repararlos o relanzar con --max-errors mayor."
                )
            if summary["stop_reason"] not in {"done", "limit_documents"} and summary[
                "chunks_missing_after"
            ]:
                # Freno alcanzado con pendientes: no es un fallo del
                # indice, es una corrida acotada. Exit 2 para que un
                # operador/cron relance hasta vaciar sin confundirlo
                # con errores (1).
                raise SystemExit(
                    f"Freno {summary['stop_reason']}: quedan "
                    f"{summary['chunks_missing_after']} chunks sin indexar; "
                    "relanza el mismo comando para continuar."
                )
            return
        result = RAGIndex().rebuild_tenant(db)
        verification = verify_tenant_index(db, tenant.id, collection)
        print(json.dumps(
            {"tenant_id": tenant.id, "target": args.target, **result, "verification": verification},
            indent=2, default=str,
        ))
        if result.get("errors"):
            raise SystemExit(f"Reindexado con {len(result['errors'])} errores.")
        if not verification["match"]:
            raise SystemExit(f"Verificacion fallida: {verification.get('error')}.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
