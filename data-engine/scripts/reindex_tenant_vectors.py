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
apagado, «0 de N fragmentos buscables»). Idempotente; --limit-documents
acota el lote. Sin --missing-only se hace el rebuild completo de siempre
(borra los puntos del tenant y regenera: necesario al cambiar de dims).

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
import os
import sys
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
        help="con --missing-only, maximo de documentos a indexar en esta corrida.",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="no reindexa: solo verifica puntos/dims del tenant en la coleccion objetivo.",
    )
    args = parser.parse_args()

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
                payload["missing"] = RAGIndex().backfill_missing_documents(
                    db, limit_documents=args.limit_documents, dry_run=True
                )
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
            result = RAGIndex().backfill_missing_documents(
                db, limit_documents=args.limit_documents
            )
            print(json.dumps(
                {"tenant_id": tenant.id, "target": args.target, **result},
                indent=2, default=str,
            ))
            if result.get("errors"):
                raise SystemExit(f"Backfill con {len(result['errors'])} errores.")
            if args.limit_documents is None and result.get("chunks_missing_after"):
                raise SystemExit(
                    f"Quedan {result['chunks_missing_after']} chunks sin indexar."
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
