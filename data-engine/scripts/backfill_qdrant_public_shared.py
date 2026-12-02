"""Rellena ``public_shared`` en los payloads Qdrant ya indexados.

Los puntos anteriores a la frontera de corpus publico no tienen el campo
booleano ``public_shared``. Sin el, una busqueda con ``include_public`` o
``public_only`` no los ve (fail-closed) y el corpus publico seguiria dependiendo
del tenant que lo subio.

Este script NO re-embebe: solo actualiza el payload de los puntos existentes a
partir de PostgreSQL, que es la fuente de verdad.

- Coleccion del chat de biblioteca (``rag_collection``, puntos
  ``entity_type=knowledge_chunk``): ``public_shared`` = gate publico de
  ``KnowledgeDocument`` (tipo publico + ``metadata.public is True`` + licencia).
- Coleccion del RAG de fuentes (``knowledge_rag_collection``): ``public_shared``
  = derechos redistribuibles del ``KnowledgeRagSource`` (``public_domain`` u
  ``open_license``).

Por defecto es DRY-RUN; ``--apply`` escribe. Es idempotente: fija True/False en
ambos grupos de documentos/fuentes, asi que repetirlo no cambia el resultado.

Alternativa completa (re-extrae, re-trocea y re-embebe) para la coleccion de
fuentes: ``python scripts/reindex_knowledge_library.py --user-id <operador>
--apply``. Para la coleccion del chat, ``RAGIndex.rebuild_tenant`` por cada
tenant propietario regenera los payloads, pero cuesta embeddings; este backfill
es el camino barato. Los puntos viejos sin ``public_shared`` quedan fuera de
``include_public``/``public_only`` hasta ejecutar este script o el reindex.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.models import KnowledgeDocument
from app.models.knowledge_rag import KnowledgeRagSource
from app.services.knowledge_library_service import is_publicly_shareable_knowledge_doc
from app.services.knowledge_rag.domain import is_public_rights


def _set_public_shared(client, collection: str, key: str, ids: list[int], value: bool) -> None:
    if not ids:
        return
    from qdrant_client.models import FieldCondition, Filter, MatchAny, MatchValue

    must: list[Any] = [FieldCondition(key=key, match=MatchAny(any=ids))]
    if key == "knowledge_document_id":
        must.append(FieldCondition(key="entity_type", match=MatchValue(value="knowledge_chunk")))
    client.set_payload(
        collection_name=collection,
        payload={"public_shared": value},
        points=Filter(must=must),
        wait=True,
    )


def backfill_public_shared(
    db,
    client,
    *,
    rag_collection: str,
    knowledge_rag_collection: str,
    apply: bool = False,
) -> dict:
    """Actualiza (o simula) ``public_shared`` en las dos colecciones del RAG."""
    documents = list(
        db.scalars(
            select(KnowledgeDocument).execution_options(include_all_tenants=True)
        ).all()
    )
    sources = list(
        db.scalars(
            select(KnowledgeRagSource).execution_options(include_all_tenants=True)
        ).all()
    )
    public_docs = [d.id for d in documents if is_publicly_shareable_knowledge_doc(d)]
    public_doc_ids = set(public_docs)
    private_docs = [d.id for d in documents if d.id not in public_doc_ids]
    public_sources = [s.id for s in sources if is_public_rights(s.rights)]
    public_source_ids = set(public_sources)
    private_sources = [s.id for s in sources if s.id not in public_source_ids]

    if apply:
        _set_public_shared(client, rag_collection, "knowledge_document_id", public_docs, True)
        _set_public_shared(client, rag_collection, "knowledge_document_id", private_docs, False)
        _set_public_shared(
            client, knowledge_rag_collection, "source_id", public_sources, True
        )
        _set_public_shared(
            client, knowledge_rag_collection, "source_id", private_sources, False
        )
    return {
        "applied": apply,
        "documents": len(documents),
        "documents_public": len(public_docs),
        "sources": len(sources),
        "sources_public": len(public_sources),
        "rag_collection": rag_collection,
        "knowledge_rag_collection": knowledge_rag_collection,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Rellena public_shared en los payloads Qdrant existentes (sin re-embeder)."
    )
    parser.add_argument(
        "--apply", action="store_true", help="Escribe en Qdrant; sin esto solo cuenta."
    )
    args = parser.parse_args(argv)

    from qdrant_client import QdrantClient

    from app.core.config import get_settings
    from app.core.database import SessionLocal
    from app.services.rag import RAGIndex

    settings = get_settings()
    db = SessionLocal()
    try:
        result = backfill_public_shared(
            db,
            QdrantClient(url=settings.qdrant_url, timeout=120),
            rag_collection=settings.rag_collection or RAGIndex.collection_name,
            knowledge_rag_collection=settings.knowledge_rag_collection,
            apply=args.apply,
        )
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())  # pragma: no cover - entrada de proceso, testeada via main()

