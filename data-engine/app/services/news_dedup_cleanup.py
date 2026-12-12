"""Limpieza por lotes de duplicados historicos de ``news_events``.

Complemento de la migracion 0172: la columna ``dedup_key`` nace NULL y
el indice unico solo gobierna inserciones nuevas. Este barrido, en
orden de id y por lotes con commit por lote:

- calcula la clave natural de cada fila (news_identity.dedup_key);
- la primera fila de cada (tenant_id, clave) es la canonica y recibe
  el backfill de ``dedup_key`` si no lo tenia;
- las siguientes son duplicados y se borran, salvo protegidas:
  referenciadas por ``alert_analyses`` (FK sin ondelete) o
  ``primary_source_records`` (enlace a documento oficial), con
  ``sec_filing_identity`` (Form 144 / 13D-G: identidad propia) o
  privadas del usuario (metadata public=False). Las protegidas se
  cuentan y se dejan sin clave para no violar el indice unico.

Dry-run por defecto (``apply=False``): cuenta sin escribir. Pensado
para ejecutarse a mano con scripts/dedup_news_events.py tras el
deploy de 0172; no corre en ningun worker.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from sqlalchemy import bindparam, delete, select, update
from sqlalchemy.orm import Session

from app.models.entities import AlertAnalysis, NewsEvent, PrimarySourceRecord
from app.services.news_identity import dedup_key


@dataclass
class NewsDedupStats:
    scanned: int = 0
    canonical: int = 0
    backfilled: int = 0
    duplicates: int = 0
    deleted: int = 0
    protected: int = 0
    skipped_no_key: int = 0
    skipped_private: int = 0


def _seen_token(tenant_id: int | None, key: str) -> bytes:
    # Hash acotado en memoria: 1 M claves completas serian cientos de MB.
    return hashlib.sha1(f"{tenant_id}\x00{key}".encode()).digest()


def _protected_ids(db: Session, ids: list[int]) -> set[int]:
    if not ids:
        return set()
    protected = set(db.scalars(
        select(AlertAnalysis.news_event_id)
        .where(AlertAnalysis.news_event_id.in_(ids))
        .execution_options(include_all_tenants=True)
    ))
    protected.update(db.scalars(
        select(PrimarySourceRecord.news_event_id)
        .where(PrimarySourceRecord.news_event_id.in_(ids))
        .execution_options(include_all_tenants=True)
    ))
    return protected


def run_news_dedup_cleanup(
    db: Session,
    *,
    apply: bool = False,
    batch_size: int = 5000,
    max_batches: int | None = None,
) -> NewsDedupStats:
    """Barrido id ascendente; commit por lote solo si ``apply``."""
    stats = NewsDedupStats()
    seen: set[bytes] = set()
    last_id = 0
    batches = 0
    while max_batches is None or batches < max_batches:
        rows = db.execute(
            select(
                NewsEvent.id, NewsEvent.tenant_id, NewsEvent.company_id,
                NewsEvent.url, NewsEvent.title, NewsEvent.dedup_key,
                NewsEvent.sec_filing_identity, NewsEvent.metadata_,
            )
            .where(NewsEvent.id > last_id)
            .order_by(NewsEvent.id)
            .limit(batch_size)
            .execution_options(include_all_tenants=True)
        ).all()
        if not rows:
            break
        batches += 1
        last_id = rows[-1].id
        backfill: list[tuple[int, str]] = []
        dup_ids: list[int] = []
        for row in rows:
            stats.scanned += 1
            metadata = row.metadata_ or {}
            if metadata.get("public") is False:
                stats.skipped_private += 1
                continue
            key = dedup_key(row.url, row.title, row.company_id)
            if key is None:
                stats.skipped_no_key += 1
                continue
            token = _seen_token(row.tenant_id, key)
            if token not in seen:
                seen.add(token)
                stats.canonical += 1
                if row.dedup_key is None:
                    backfill.append((row.id, key))
                continue
            stats.duplicates += 1
            if row.sec_filing_identity:
                stats.protected += 1
                continue
            dup_ids.append(row.id)
        protected = _protected_ids(db, dup_ids)
        deletable = [i for i in dup_ids if i not in protected]
        stats.protected += len(protected)
        if apply:
            if backfill:
                # Executemany por PK (solo filas leidas con dedup_key NULL).
                table = NewsEvent.__table__
                db.execute(
                    update(table)
                    .where(table.c.id == bindparam("row_id"))
                    .values(dedup_key=bindparam("key"))
                    .execution_options(include_all_tenants=True),
                    [{"row_id": row_id, "key": key} for row_id, key in backfill],
                )
            if deletable:
                db.execute(
                    delete(NewsEvent)
                    .where(NewsEvent.id.in_(deletable))
                    .execution_options(include_all_tenants=True)
                )
            db.commit()
            stats.backfilled += len(backfill)
            stats.deleted += len(deletable)
        else:
            db.rollback()
    return stats
