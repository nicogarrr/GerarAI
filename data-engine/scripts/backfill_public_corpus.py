"""Marca como públicas las cartas del corpus libre ya ingeridas.

La ingesta nueva (``corpus_ingestion_service``) ya etiqueta cada carta con
``public=True``, licencia y visibilidad. Los documentos anteriores a #6266 no
tenían esos campos y por eso la biblioteca compartida salía vacía. Este script
es idempotente y solo toca el corpus libre: colección ``corpus-libre-value-
investing``, tipo ``fund_letter``, estado ``ready`` y URL de origen http(s).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.database import SessionLocal
from app.models import KnowledgeCollection, KnowledgeDocument

CORPUS_SLUG = "corpus-libre-value-investing"
PUBLIC_LICENSE = "public_investor_letter"


def public_corpus_metadata(metadata: dict | None) -> dict | None:
    """Metadatos públicos para una carta del corpus; None si ya es privada."""
    current = dict(metadata or {})
    if str(current.get("visibility") or "").strip().lower() == "tenant_private":
        return None
    if current.get("public") is False:
        return None
    license_value = current.get("public_license") or current.get("license")
    if current.get("public") is True and isinstance(license_value, str) and license_value.strip():
        return None
    current["public"] = True
    current["public_license"] = PUBLIC_LICENSE
    current["visibility"] = "public"
    return current


def backfill_public_corpus(db, *, confirm: bool) -> dict:
    collection_ids = db.scalars(
        select(KnowledgeCollection.id)
        .where(KnowledgeCollection.slug == CORPUS_SLUG)
        .execution_options(include_all_tenants=True)
    ).all()
    if not collection_ids:
        return {"candidates": 0, "updated": 0, "skipped": 0}
    documents = db.scalars(
        select(KnowledgeDocument)
        .where(
            KnowledgeDocument.collection_id.in_(collection_ids),
            KnowledgeDocument.document_type == "fund_letter",
            KnowledgeDocument.status == "ready",
            KnowledgeDocument.source_url.ilike("http%"),
        )
        .execution_options(include_all_tenants=True)
    ).all()
    updated: list[int] = []
    skipped = 0
    for document in documents:
        metadata = public_corpus_metadata(document.metadata_)
        if metadata is None:
            skipped += 1
            continue
        updated.append(document.id)
        if confirm:
            document.metadata_ = metadata
    if confirm and updated:
        db.commit()
    return {
        "candidates": len(documents),
        "updated": len(updated),
        "skipped": skipped,
        "document_ids": updated if not confirm else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm", action="store_true", help="Aplica los cambios; sin esto solo lista")
    args = parser.parse_args()
    db = SessionLocal()
    try:
        print(json.dumps(backfill_public_corpus(db, confirm=args.confirm), ensure_ascii=False, indent=1))
    finally:
        db.close()


if __name__ == "__main__":
    main()
