"""Reports on uploaded thesis comments only; no automatic hiding."""

from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import String, cast, func, select, update
from sqlalchemy.orm import Session

from app.models import AuditLog, Tenant
from app.models.community_thesis import (
    CommunityThesisComment,
    CommunityThesisCommentReport,
)
from app.services import thesis_comments
from app.services.audit_service import record_audit_event
from app.services.community_thesis_service import CommunityThesisError, _identity, _visible_publication

MAX_REPORTS_PER_DAY = 20
MAX_QUEUE_SIZE = 100
RESOURCE = "community_thesis_comment"
REMOVE_EVENT = "community_comment.remove"
RESTORE_EVENT = "community_comment.restore"


def _require_owner(db: Session) -> None:
    _identity(db)
    try:
        thesis_comments._require_owner(db)
    except thesis_comments.CommentError as exc:
        raise CommunityThesisError(403, "Solo el propietario modera.") from exc


def _comment_not_found() -> CommunityThesisError:
    return CommunityThesisError(404, "Comentario no encontrado.")


def report_comment(db: Session, publication_id: int, comment_id: int, reason: str) -> dict[str, bool]:
    tenant_id, user_id, _ = _identity(db)
    if reason not in thesis_comments.REPORT_REASONS:
        raise CommunityThesisError(422, "Motivo no válido.")
    # Como en el foro, la fila del tenant serializa la cuota entre workers.
    active_tenant = db.scalar(select(Tenant.id).where(
        Tenant.id == tenant_id, Tenant.status == "active",
    ).with_for_update())
    if active_tenant is None:
        raise CommunityThesisError(403, "Cuenta no disponible.")
    try:
        _visible_publication(db, publication_id, tenant_id, user_id, for_update=True)
    except CommunityThesisError as exc:
        if exc.status == 404:
            raise _comment_not_found() from exc
        raise
    row = db.scalar(select(CommunityThesisComment).where(
        CommunityThesisComment.id == comment_id,
        CommunityThesisComment.publication_id == publication_id,
        CommunityThesisComment.status == "visible",
    ).with_for_update().execution_options(include_all_tenants=True, populate_existing=True))
    if row is None:
        raise _comment_not_found()
    if row.tenant_id == tenant_id:
        raise CommunityThesisError(403, "No puedes reportar comentarios de tu propio tenant.")
    existing = db.scalar(select(CommunityThesisCommentReport.id).where(
        CommunityThesisCommentReport.comment_id == comment_id,
        CommunityThesisCommentReport.tenant_id == tenant_id,
    ))
    if existing is not None:
        return {"reported": True}
    since = datetime.now(UTC) - timedelta(days=1)
    recent = db.scalar(select(func.count(CommunityThesisCommentReport.id)).where(
        CommunityThesisCommentReport.tenant_id == tenant_id,
        CommunityThesisCommentReport.user_id == user_id,
        CommunityThesisCommentReport.created_at >= since,
    )) or 0
    if recent >= MAX_REPORTS_PER_DAY:
        raise CommunityThesisError(429, "Límite diario de reportes alcanzado.")
    db.add(CommunityThesisCommentReport(
        tenant_id=tenant_id, user_id=user_id, comment_id=comment_id, reason=reason,
    ))
    db.commit()
    return {"reported": True}


def _reported_condition(*, pending: bool, after_id: int):
    if pending:
        # En las páginas con pocos reportes, el índice (reviewed_at,
        # comment_id) acota candidatos sin empezar por todos los comentarios.
        report = CommunityThesisCommentReport
        return CommunityThesisComment.id.in_(
            select(report.comment_id).where(report.reviewed_at.is_(None), report.comment_id > after_id)
        )
    # El dueño de la tesis puede retirar y vaciar comentarios (BCT-12). Nunca
    # se presentan como restaurables ni se reponen los ocultos por saneado.
    return select(AuditLog.id).where(
        AuditLog.resource_type == RESOURCE,
        AuditLog.resource_id == cast(CommunityThesisComment.id, String),
        AuditLog.action == REMOVE_EVENT,
    ).exists()


def review_queue(db: Session, *, state: Literal["pending", "removed"] = "pending",
                 after_id: int = 0, limit: int = MAX_QUEUE_SIZE) -> dict:
    _require_owner(db)
    pending = state == "pending"
    limit = max(1, min(MAX_QUEUE_SIZE, limit))
    rows = db.scalars(select(CommunityThesisComment).where(
        CommunityThesisComment.id > after_id,
        CommunityThesisComment.status == ("visible" if pending else "removed"),
        CommunityThesisComment.body != "",
        _reported_condition(pending=pending, after_id=after_id),
    ).order_by(CommunityThesisComment.id).limit(limit + 1)
      .execution_options(include_all_tenants=True)).all()
    items = {row.id: {
        "id": row.id, "publication_id": row.publication_id, "body": row.body,
        "status": row.status, "reports": {}, "created_at": row.created_at,
    } for row in rows[:limit]}
    if items:
        report = CommunityThesisCommentReport
        filters = [report.comment_id.in_(items)]
        if pending:
            filters.append(report.reviewed_at.is_(None))
        for comment_id, reason, count in db.execute(select(
            report.comment_id, report.reason, func.count(report.id),
        ).where(*filters).group_by(report.comment_id, report.reason).execution_options(include_all_tenants=True)):
            items[comment_id]["reports"][reason] = count
    return {"items": list(items.values()), "next_after_id": rows[limit - 1].id if len(rows) > limit else None}


def moderate_comment(db: Session, comment_id: int, action: Literal["restore", "remove"]) -> dict:
    _require_owner(db)
    if action not in ("restore", "remove"):
        raise CommunityThesisError(422, "Acción no válida.")
    row = db.scalar(select(CommunityThesisComment).where(
        CommunityThesisComment.id == comment_id,
        CommunityThesisComment.body != "",
        CommunityThesisComment.status.in_(("visible", "removed") if action == "restore" else ("visible",)),
    ).with_for_update().execution_options(include_all_tenants=True, populate_existing=True))
    if row is None:
        raise _comment_not_found()
    before = row.status
    if before == "visible":
        reviewed = db.execute(update(CommunityThesisCommentReport).where(
            CommunityThesisCommentReport.comment_id == comment_id,
            CommunityThesisCommentReport.reviewed_at.is_(None),
        ).values(reviewed_at=datetime.now(UTC)).returning(CommunityThesisCommentReport.id)
          .execution_options(include_all_tenants=True)).first()
        if reviewed is None:
            raise _comment_not_found()
    elif db.scalar(select(AuditLog.id).where(
        AuditLog.action == REMOVE_EVENT, AuditLog.resource_type == RESOURCE,
        AuditLog.resource_id == str(comment_id),
    ).limit(1)) is None:
        raise _comment_not_found()
    row.status = "removed" if action == "remove" else "visible"
    # Es un registro append-only, en la misma transacción. Sin texto ni
    # identidad del reportante en la decisión; el actor auditado es el dueño global.
    record_audit_event(db, action=REMOVE_EVENT if action == "remove" else RESTORE_EVENT,
                       resource_type=RESOURCE, resource_id=str(comment_id),
                       before_state={"status": before}, after_state={"status": row.status})
    db.commit()
    return {"id": row.id, "status": row.status}
