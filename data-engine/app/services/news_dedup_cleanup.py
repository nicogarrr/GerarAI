"""Limpieza por lotes de duplicados historicos de ``news_events``.

Complemento de la migracion 0172: la columna ``dedup_key`` nace NULL y
el indice unico solo gobierna inserciones nuevas. Este barrido, en
orden de id y por lotes con commit por lote:

- calcula la clave natural de cada fila (news_identity.dedup_key);
- la primera fila de cada (tenant_id, clave) es la canonica y recibe
  el backfill de ``dedup_key`` si no lo tenia, salvo que una fila
  posterior ya guarde esa clave (ingerida tras 0172): entonces la
  canonica es esa y la historica cuenta como duplicado;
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
    # Token solo de este barrido (sets en memoria). No se persiste ni se
    # compara con claves guardadas, asi que es sha256. Acotar el token
    # evita guardar 1 M claves completas (cientos de MB).
    return hashlib.sha256(f"{tenant_id}\x00{key}".encode()).digest()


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


def _backfill_collisions(
    db: Session, candidates: list[tuple[int, int | None, str]],
) -> set[int]:
    """Ids cuyo backfill chocaria con el indice unico: otra fila (p.ej.
    ingerida tras 0172, con id mayor y aun sin barrer) ya guarda la misma
    (tenant_id, dedup_key). Esa fila es la canonica y la historica pasa a
    duplicado; sin esto el UPDATE del lote viola el unico y la limpieza
    entera se cae. tenant_id NULL no colisiona en el indice (NULLs
    distintos), asi que no cuenta como choque."""
    wanted = [(row_id, tenant_id, key) for row_id, tenant_id, key in candidates
              if tenant_id is not None]
    if not wanted:
        return set()
    holders: dict[tuple[int, str], set[int]] = {}
    keys = list({key for _, _, key in wanted})
    for start in range(0, len(keys), 500):
        chunk = keys[start:start + 500]
        for holder_id, tenant_id, key in db.execute(
            select(NewsEvent.id, NewsEvent.tenant_id, NewsEvent.dedup_key)
            .where(NewsEvent.dedup_key.in_(chunk))
            .execution_options(include_all_tenants=True)
        ):
            if tenant_id is not None:
                holders.setdefault((tenant_id, key), set()).add(holder_id)
    return {
        row_id for row_id, tenant_id, key in wanted
        if holders.get((tenant_id, key), set()) - {row_id}
    }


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
    # Tokens cuya canonica es una fila posterior que ya guarda la clave
    # (choque de backfill): al barrerla cuenta como canonica, no duplicado.
    awaiting_holder: set[bytes] = set()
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
        # (id, tenant_id, clave, sec, token) pendientes de choque.
        backfill_candidates: list[tuple[int, int | None, str, str | None, bytes]] = []
        # (id, token, clave guardada, clave calculada, sec) duplicados.
        dup_entries: list[tuple[int, bytes, str | None, str, str | None]] = []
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
                    backfill_candidates.append(
                        (row.id, row.tenant_id, key,
                         row.sec_filing_identity, token)
                    )
                continue
            if token in awaiting_holder and row.dedup_key == key:
                awaiting_holder.discard(token)
                stats.canonical += 1
                continue
            stats.duplicates += 1
            dup_entries.append(
                (row.id, token, row.dedup_key, key, row.sec_filing_identity)
            )
        collisions = _backfill_collisions(
            db, [(i, t, k) for i, t, k, _, _ in backfill_candidates]
        )
        backfill: list[tuple[int, str]] = []
        for row_id, _tenant_id, key, sec_identity, token in backfill_candidates:
            if row_id not in collisions:
                backfill.append((row_id, key))
                continue
            # La canonica es la fila que ya guarda la clave; esta historica
            # es el duplicado (con la misma proteccion que los demas).
            stats.canonical -= 1
            stats.duplicates += 1
            awaiting_holder.add(token)
            dup_entries.append((row_id, token, None, key, sec_identity))
        # La titular de la clave puede estar en este mismo lote, clasificada
        # duplicado antes de conocer el choque: se rescata como canonica.
        rescued: list[tuple[int, bytes, str | None, str, str | None]] = []
        for entry in dup_entries:
            _row_id, token, stored_key, key, _sec = entry
            if token in awaiting_holder and stored_key == key:
                awaiting_holder.discard(token)
                stats.canonical += 1
                stats.duplicates -= 1
            else:
                rescued.append(entry)
        dup_ids = [row_id for row_id, _, _, _, sec in rescued if not sec]
        stats.protected += sum(1 for *_, sec in rescued if sec)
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
