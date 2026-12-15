"""Immutable, per-tenant staging outside the operator's file inbox."""

from __future__ import annotations

import re
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.tenancy import session_tenant_id
from app.models.knowledge_rag import KnowledgeRagSource
from app.services.knowledge_rag.ingest import InboxPathError, check_disk, resolve_inbox_path

_EXPORT_PREFIX = "internal-exports/"
_EXPORT_KINDS = {
    "theses": ("app://theses/", ".md"),
    "propicks": ("app://propicks/runs/", ".txt"),
    "strategy-lab": ("app://strategy-lab/verdicts/", ".txt"),
}


def _relative(kind: str, tenant_id: int, digest: str) -> str:
    suffix = _EXPORT_KINDS[kind][1]
    return f"{_EXPORT_PREFIX}{kind}/t{tenant_id}/{digest}{suffix}"


def stage_internal_export(
    db: Session, settings: Settings, *, tenant_id: int | None, kind: str, text: str,
) -> tuple[Path, str]:
    """Write a server-generated export once its owning session is known."""
    if type(tenant_id) is not int or session_tenant_id(db) != tenant_id:
        raise ValueError("internal export requires its owner tenant")
    body = text.encode("utf-8")
    if len(body) > settings.knowledge_rag_max_file_mb * 1024 * 1024:
        raise InboxPathError("internal export exceeds the maximum file size")
    root = (settings.knowledge_rag_export_dir or settings.knowledge_rag_inbox_dir).resolve()
    relative = _relative(kind, tenant_id, sha256(body).hexdigest())
    target = root / relative
    if target.parent.resolve() != target.parent:
        raise InboxPathError("non-canonical internal export directory")
    check_disk(root, settings.knowledge_rag_min_free_gb)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(dir=target.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(body)
        # Un worker con el mismo hash ve los mismos bytes, nunca un parcial.
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return resolve_inbox_path(root, relative, settings.knowledge_rag_max_file_mb), relative


def registered_file_root(settings: Settings, source: KnowledgeRagSource) -> Path:
    """Choose storage using server provenance, never an arbitrary root from the row."""
    if not source.filename.startswith(_EXPORT_PREFIX):
        # Includes operator staging, approved manifests and preexisting exports.
        return settings.knowledge_rag_inbox_dir
    tenant_id = source.tenant_id
    if tenant_id is None or tenant_id <= 0 or source.rights != "private_use" or not re.fullmatch(r"[0-9a-f]{64}", source.sha256):
        raise InboxPathError("invalid internal export ownership")
    for kind, (uri_prefix, _) in _EXPORT_KINDS.items():
        if source.source_uri.startswith(uri_prefix) and source.filename == _relative(kind, tenant_id, source.sha256):
            root = (settings.knowledge_rag_export_dir or settings.knowledge_rag_inbox_dir).resolve()
            path = root / source.filename
            if path.resolve() != path:
                raise InboxPathError("non-canonical internal export path")
            return root
    raise InboxPathError("invalid internal export provenance")
