"""Verifica que la migracion legacy -> RAG v2 esta completa.

    python scripts/verify_knowledge_migration.py --tenant-id 2
    python scripts/verify_knowledge_migration.py --tenant-id 2 --document-ids-file /tmp/ids.txt

Compara documentos con chunks contra fuentes registradas, y los contadores
declarados (`chunk_count`/`parent_count`) contra los puntos reales de Qdrant y
las filas de `knowledge_rag_parents`. Exit 1 si algo no cuadra.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verifica la migracion legacy -> knowledge_rag_v2.")
    parser.add_argument("--tenant-id", type=int, required=True)
    parser.add_argument("--document-id", type=int, action="append", default=[])
    parser.add_argument("--document-ids-file", default="")
    parser.add_argument("--include-own-thesis", action="store_true")
    parser.add_argument("--output", default="")
    return parser.parse_args(argv)


def _ids(args: argparse.Namespace) -> tuple[int, ...]:
    ids = list(args.document_id)
    if args.document_ids_file:
        ids.extend(
            int(line.strip())
            for line in Path(args.document_ids_file).read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
    return tuple(dict.fromkeys(ids))


def main(argv: list[str] | None = None, *, db=None, store=None) -> int:
    args = _parse_args(argv)
    from app.core.config import get_settings
    from app.core.database import SessionLocal
    from app.services.knowledge_rag import runtime
    from app.services.knowledge_rag.legacy_migration import (
        select_legacy_documents,
        verify_migration,
    )

    own_session = db is None
    if own_session:
        db = SessionLocal()
    try:
        db.info["tenant_id"] = args.tenant_id
        documents = select_legacy_documents(
            db,
            tenant_id=args.tenant_id,
            include_own_thesis=args.include_own_thesis,
            document_ids=_ids(args),
        )
        if store is None:
            store = runtime.make_store(get_settings())
        result = verify_migration(db, tenant_id=args.tenant_id, store=store, documents=documents)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.output:
            Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0 if result["match"] else 1
    finally:
        if own_session:
            db.close()


if __name__ == "__main__":
    raise SystemExit(main())
