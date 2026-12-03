"""Ingestor del manifiesto de fuentes oficiales.

Solo ingiere entradas con ``policy == "ingest"`` y derechos coherentes. La
regla se aplica en runtime (no solo en tests): una entrada ``link_only`` o con
derechos ``unknown`` levanta ``OfficialSourcePolicyError`` y no se registra.

Enrutado de tenant: ``public_domain`` y ``open_license`` van al corpus
compartido (``tenant_id=None``); ``private_use`` (CNMV) solo se registra en el
tenant del propietario y nunca en el corpus compartido.

No descarga nada: lee ficheros ya presentes en el inbox. Un fichero ausente se
informa como ``missing``, no se inventa.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.services.knowledge_rag.domain import (
    DocType,
    SourceMetadata,
    is_public_rights,
)
from app.services.knowledge_rag.ingest import (
    InboxPathError,
    RegisterResult,
    register_source,
    resolve_inbox_path,
)

INGEST_POLICY = "ingest"
PRIVATE_RIGHTS = "private_use"
INGESTABLE_RIGHTS = frozenset({"public_domain", "open_license", PRIVATE_RIGHTS})


class OfficialSourcePolicyError(ValueError):
    pass


@dataclass(frozen=True)
class OfficialEntry:
    id: str
    meta: SourceMetadata
    inbox_filename: str
    rights: str
    conditions: tuple[str, ...]
    license_basis_url: str
    retrieved_on: date


def load_manifest(path: Path) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))["sources"]


def entry_from_manifest(raw: dict[str, Any]) -> OfficialEntry:
    """Valida una entrada; levanta si no esta permitida para ingesta."""
    sid = raw.get("id", "?")
    if raw.get("policy") != INGEST_POLICY:
        raise OfficialSourcePolicyError(f"{sid}: policy {raw.get('policy')!r} is not ingestable")
    rights = raw.get("rights")
    if rights not in INGESTABLE_RIGHTS:
        raise OfficialSourcePolicyError(f"{sid}: rights {rights!r} do not allow ingestion")
    for field in ("license_basis_url", "retrieved_on", "source_uri", "inbox_filename"):
        if not str(raw.get(field) or "").strip():
            raise OfficialSourcePolicyError(f"{sid}: {field} is required")
    meta = SourceMetadata(
        title=raw["title"],
        source_uri=raw["source_uri"],
        language=raw["language"],
        doc_type=DocType(raw["doc_type"]),
        rights=rights,
        author=raw.get("author"),
    ).validate()
    return OfficialEntry(
        id=sid,
        meta=meta,
        inbox_filename=raw["inbox_filename"],
        rights=rights,
        conditions=tuple(raw.get("conditions") or ()),
        license_basis_url=raw["license_basis_url"],
        retrieved_on=date.fromisoformat(raw["retrieved_on"]),
    )


def tenant_for(entry: OfficialEntry, owner_tenant_id: int | None) -> int | None:
    """Corpus compartido solo para derechos publicos; el resto, tenant del dueno."""
    if is_public_rights(entry.rights):
        return None
    if owner_tenant_id is None:
        raise OfficialSourcePolicyError(
            f"{entry.id}: private_use requires the owner tenant, never the shared corpus"
        )
    return owner_tenant_id


@dataclass
class IngestReport:
    registered: list[str]
    duplicates: list[str]
    missing: list[str]
    skipped_not_ingest: list[str]


def ingest_official_sources(
    db: Session,
    *,
    raw_sources: list[dict[str, Any]],
    inbox: Path,
    owner_tenant_id: int | None,
    max_mb: int = 50,
) -> IngestReport:
    """Registra (queued) las entradas ingestables. No indexa ni descarga."""
    report = IngestReport([], [], [], [])
    # Preflight: se valida y enruta TODO el lote antes de registrar nada, asi un
    # lote mixto no deja fuentes publicas registradas si una privada no tiene dueno.
    plan: list[tuple[OfficialEntry, int | None]] = []
    for raw in raw_sources:
        if raw.get("policy") != INGEST_POLICY:
            # link_only: se informa y no se toca; nunca llega a register_source.
            report.skipped_not_ingest.append(raw.get("id", "?"))
            continue
        entry = entry_from_manifest(raw)
        plan.append((entry, tenant_for(entry, owner_tenant_id)))
    for entry, tenant_id in plan:
        try:
            path = resolve_inbox_path(inbox, entry.inbox_filename, max_mb)
        except InboxPathError:
            report.missing.append(entry.id)
            continue
        result: RegisterResult = register_source(
            db, path=path, relative_path=entry.inbox_filename, meta=entry.meta, tenant_id=tenant_id
        )
        (report.registered if result.created else report.duplicates).append(entry.id)
    return report
