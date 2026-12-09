"""Migra la biblioteca historica de Postgres al RAG de conocimiento v2.

Uso (desde data-engine/), SIEMPRE dry-run primero:
    python scripts/migrate_legacy_knowledge_to_rag_v2.py --tenant-id 2
    python scripts/migrate_legacy_knowledge_to_rag_v2.py --tenant-id 2 --apply
    python scripts/migrate_legacy_knowledge_to_rag_v2.py --tenant-id 2 --limit 5 --document-id 42 --apply

Por defecto migra la doctrina (cartas, libros, articulos, tesis de terceros):
las tesis propias se dejan fuera porque su version publicada ya tiene su
sincronizacion (`app://theses/<TICKER>/v<N>`) y duplicarlas ensuciaria la
busqueda. Con `--include-own-thesis` se migran tambien.

La migracion es idempotente: una fuente ya `indexed` se salta salvo
`--reindex-indexed`. Un fallo por documento se registra y no detiene el lote.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.services.knowledge_rag import runtime
from app.services.knowledge_rag.legacy_migration import (
    MigrationItem,
    migrate_library,
    select_legacy_documents,
)


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Migra knowledge_documents/chunks al RAG v2.")
    parser.add_argument("--tenant-id", type=int, required=True)
    parser.add_argument("--apply", action="store_true", help="Escribe de verdad; sin esto es dry-run.")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--document-id", type=int, action="append", default=[])
    parser.add_argument(
        "--document-ids-file",
        default="",
        help="Fichero con un id por linea (para dividir el lote en shards).",
    )
    parser.add_argument(
        "--include-own-thesis",
        action="store_true",
        help="Incluye own_thesis (por defecto se excluyen: su version publicada se sincroniza aparte).",
    )
    parser.add_argument(
        "--reindex-indexed",
        action="store_true",
        help="Reindexa tambien fuentes ya indexadas (por defecto se saltan).",
    )
    parser.add_argument("--output", default="", help="Ruta del informe JSON.")
    parser.add_argument(
        "--embed-batch",
        type=int,
        default=16,
        help="Hijos por lote de embeddings durante la migracion (default 16).",
    )
    parser.add_argument(
        "--direct-chunks",
        action="store_true",
        help="Conserva los chunks legacy 1:1 (shortcut) en vez de re-trocear a 200/900.",
    )
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit < 1:
        parser.error("--limit debe ser >= 1")
    return args


def _document_ids(args: argparse.Namespace) -> tuple[int, ...]:
    ids = list(args.document_id)
    if args.document_ids_file:
        ids.extend(
            int(line.strip())
            for line in Path(args.document_ids_file).read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
    return tuple(dict.fromkeys(ids))


def _print_progress(index: int, total: int, item: MigrationItem) -> None:
    detail = f" {item.detail}" if item.detail else ""
    print(
        f"[{index}/{total}] doc={item.document_id} {item.status} chunks={item.chunks} "
        f"{item.title[:80]}{detail}",
        flush=True,
    )


def main(argv: list[str] | None = None, *, db=None, store=None, embedder=None, counter=None, config=None) -> int:
    args = _parse_args(argv)
    settings = get_settings()
    print(
        f"objetivo: tenant={args.tenant_id} coleccion={settings.knowledge_rag_collection} "
        f"modelo={settings.knowledge_rag_dense_model} dims={settings.knowledge_rag_dense_dims} "
        f"apply={args.apply} include_own_thesis={args.include_own_thesis}",
        flush=True,
    )
    if args.apply and settings.knowledge_rag_collection != "knowledge_rag_v2":
        print(
            "AVISO: la coleccion configurada no es knowledge_rag_v2; se migrara a la coleccion configurada.",
            file=sys.stderr,
            flush=True,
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
            limit=args.limit,
            document_ids=_document_ids(args),
        )
        if store is None:
            store = runtime.make_store(settings)
        if embedder is None:
            embedder = runtime.make_embedder(settings)
        if counter is None:
            counter = runtime.make_counter(settings.knowledge_rag_dense_model)
        if config is None:
            config = runtime.chunk_config(settings)

        summary = migrate_library(
            db,
            tenant_id=args.tenant_id,
            store=store,
            embedder=embedder,
            counter=counter,
            config=config,
            documents=documents,
            apply=args.apply,
            skip_existing=not args.reindex_indexed,
            embed_batch=args.embed_batch,
            direct_chunks=args.direct_chunks,
            progress=_print_progress,
        )
        report = summary.as_dict()
        print("RESULTADO_MIGRACION: " + json.dumps({
            key: report[key] for key in ("tenant_id", "selected", "migrated", "skipped", "failed")
        }, ensure_ascii=False), flush=True)
        if args.output:
            Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"informe en {args.output}", flush=True)
        return 1 if summary.failed else 0
    finally:
        if own_session:
            db.close()


if __name__ == "__main__":
    raise SystemExit(main())
