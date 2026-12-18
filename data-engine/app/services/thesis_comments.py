"""Comentarios cortos de titulares sobre tesis publicadas (fase 2 comunidad).

Reglas: solo versiones publicadas o compartidas; solo si el tenant DEL AUTOR
tiene hoy una posicion abierta en la empresa (misma regla y mismo limite
documentado que los votos: demo/audit por subcadena); 1 comentario por usuario
y version, 280 caracteres, texto plano, sin enlaces ni menciones ni marcado y
con el guard de corrupcion/idioma (sin LLM, coste 0). Seudonimo por empresa:
no enlazable entre empresas, sin nombre ni tenant en ninguna respuesta. Opinion
no verificada: nunca entra en valoracion, puerta de publicacion ni tesis.

Moderacion: un reporte por (comentario, tenant); solo cuentan para ocultar los
reportes de tenants que tambien tienen posicion en esa empresa (cuentas
desechables no esconden a nadie); 3 tenants distintos => oculto. Tope diario de
reportes por usuario. Cola de revision y restaurar/retirar solo para el
propietario (GLOBAL_ALERT_OWNER_USER_ID).
"""
from __future__ import annotations

import hashlib
import hmac
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.i18n import current_language
from app.models import (
    Tenant,
    ThesisComment,
    ThesisCommentLike,
    ThesisCommentReport,
    ThesisInvestorFollow,
    ThesisInvestorFollowEvent,
)
from app.services import thesis_votes as _votes
from app.services.community_demo_visibility import (
    demo_visible,
    is_demo_author,
    is_demo_body,
)
from app.services.llm_output_guard import inspect_text
from app.services.thesis_social_copy import message, public_alias
from app.services.thesis_votes import VoteError, _holds_position, votable_thesis

MAX_LEN = 280
EDIT_WINDOW = timedelta(minutes=10)
MAX_NEW_COMMENTS_PER_DAY = 5
MAX_REPORTS_PER_DAY = 20
MAX_ACTIVE_FOLLOWS = 50
MAX_NEW_FOLLOWS_PER_DAY = 20
HIDE_AT_DISTINCT_REPORTERS = 3
REPORT_REASONS = ("spam", "abuso", "datos_falsos", "datos_personales", "promesa", "otro")
LABEL = "Opinión de un usuario, no verificada"

_LINK_RE = re.compile(r"(https?://|www\.|\b[\w-]+\.(com|es|net|org|io|ly|co)\b)", re.I)
_MARKUP_RE = re.compile(r"[<>`]|\[[^\]]*\]\([^)]*\)|(^|\s)[*_#]{1,3}\S")
_MENTION_RE = re.compile(r"(^|\s)@\w")
# Datos personales y promesas de rentabilidad no entran en la comunidad:
# el comentario es opinion sobre una tesis, no un canal de contacto ni una
# senal. Patrones estrechos a proposito (email, IBAN, telefono ES de 9
# digitos con prefijo o separadores, y «garantiz*» junto a rentabilidad/
# ganancia/beneficio) para no censurar la discusion legitima de riesgos.
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?\d{4}){4,6}\b", re.I)
_PHONE_RE = re.compile(r"(?:\+34[ ]?)?\b[6789]\d{2}[ ]\d{3}[ ]\d{3}\b")
_PROMISE_RE = re.compile(
    r"(rentabilidad|ganancia|beneficio|retorno)s?\s+(garantizad\w*|segur\w*|sin riesgo)"
    r"|garantiz\w*\s+(una\s+)?(rentabilidad|ganancia|beneficio|retorno)",
    re.I,
)


class CommentError(VoteError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def pseudonym(tenant_id: int, user_id: str, company_id: int) -> str:
    key = (get_settings().research_auth_secret or "thesis-comments").encode()
    digest = hmac.new(key, f"{tenant_id}|{user_id}|{company_id}".encode(), hashlib.sha256).hexdigest()
    return f"Inversor #{digest[:4]}"


def validate_body(body: object) -> str:
    if not isinstance(body, str):
        raise CommentError(422, message("El comentario debe ser texto.", "The comment must be text."))
    text = " ".join(body.split())
    if not text:
        raise CommentError(422, message("El comentario está vacío.", "The comment is empty."))
    if len(text) > MAX_LEN:
        raise CommentError(422, message(f"Máximo {MAX_LEN} caracteres.", f"Up to {MAX_LEN} characters."))
    if _LINK_RE.search(text) or _MARKUP_RE.search(text) or _MENTION_RE.search(text):
        raise CommentError(422, message(
            "Solo texto, sin enlaces, menciones ni formato.",
            "Use plain text without links, mentions or formatting.",
        ))
    if _EMAIL_RE.search(text) or _IBAN_RE.search(text) or _PHONE_RE.search(text):
        raise CommentError(422, message(
            "No incluyas datos personales (correo, teléfono o IBAN) en los comentarios.",
            "Do not include personal data (email, phone number or IBAN) in comments.",
        ))
    if _PROMISE_RE.search(text):
        raise CommentError(422, message(
            "Comparte tu razonamiento sin prometer rentabilidad.",
            "Share your reasoning without promising returns.",
        ))
    if inspect_text(text, expected_language=current_language()):
        raise CommentError(422, message(
            "Revisa el idioma y el contenido del comentario.",
            "Check the language and content of your comment.",
        ))
    return text


def _own(db: Session, thesis_id: int, tenant_id: int, user_id: str) -> ThesisComment | None:
    return db.scalar(
        select(ThesisComment).where(
            ThesisComment.thesis_version_id == thesis_id,
            ThesisComment.tenant_id == tenant_id,
            ThesisComment.user_id == user_id,
        ).execution_options(include_all_tenants=True)
    )


def _item(row: ThesisComment, *, mine: bool) -> dict:
    return {
        "id": row.id,
        # Nombre público congelado al crear; los comentarios antiguos (NULL)
        # siguen con el seudónimo por empresa, como acordó el diseño.
        "author": public_alias(row.author_username) or pseudonym(row.tenant_id, row.user_id, row.company_id),
        "body": row.body,
        "created_at": row.created_at,
        "edited": row.edited_at is not None,
        "mine": mine,
        "status": row.status if mine else "visible",
        "like_count": 0,
        "my_like": False,
        "label": message(LABEL, "Unverified user opinion"),
    }


def list_comments(db: Session, ticker: str) -> dict:
    thesis = votable_thesis(db, ticker)
    if thesis is None:
        raise CommentError(404, message("No hay tesis publicada.", "No thesis has been published."))
    tenant_id, user_id = db.info.get("tenant_id"), db.info.get("user_id")
    rows = db.scalars(
        select(ThesisComment)
        .where(ThesisComment.thesis_version_id == thesis.id)
        .order_by(ThesisComment.created_at, ThesisComment.id)
        .execution_options(include_all_tenants=True)
    ).all()
    followed = _followed_pairs(db, tenant_id, user_id)  # una sola consulta
    # Likes por comentario en una sola consulta agregada (social de tesis).
    like_rows = db.execute(
        select(ThesisCommentLike.comment_id, func.count(ThesisCommentLike.id))
        .where(ThesisCommentLike.comment_id.in_([row.id for row in rows] or [0]))
        .group_by(ThesisCommentLike.comment_id)
        .execution_options(include_all_tenants=True)
    ).all()
    like_counts = {comment_id: int(count) for comment_id, count in like_rows}
    my_likes = set()
    if tenant_id is not None and user_id:
        my_likes = set(db.scalars(
            select(ThesisCommentLike.comment_id).where(
                ThesisCommentLike.tenant_id == tenant_id,
                ThesisCommentLike.user_id == str(user_id),
                ThesisCommentLike.comment_id.in_([row.id for row in rows] or [0]),
            ).execution_options(include_all_tenants=True)
        ).all())
    entries = []
    for row in rows:
        mine = tenant_id is not None and bool(user_id) and row.tenant_id == tenant_id and row.user_id == str(user_id)
        if row.status == "removed" or (row.status == "hidden" and not mine):
            continue
        # Comentarios demo/E2E sobre la tesis de una empresa: sin opt-in
        # no salen (esta lista era la única sin el filtro común). Lo
        # propio se ve para poder editarlo/borrarlo.
        if not mine and not demo_visible() and (
                is_demo_author(row.author_username) or is_demo_body(row.body)):
            continue
        item = _item(row, mine=mine)
        item["followed"] = not mine and (row.tenant_id, row.user_id) in followed
        item["can_follow"] = not mine and bool(public_alias(row.author_username))
        item["like_count"] = like_counts.get(row.id, 0)
        item["my_like"] = row.id in my_likes
        entries.append(item)
    # Seguidos primero (fase 3); el orden cronologico se conserva en cada grupo.
    entries.sort(key=lambda item: not item["followed"])
    return {"thesis_version_id": thesis.id, "version": thesis.version, "comments": entries,
            "label": message(LABEL, "Unverified user opinion")}




def _identity(db):
    """Same identity check as votes, but surfaced as CommentError."""
    try:
        return _votes._identity(db)
    except VoteError as exc:
        raise CommentError(exc.status_code, exc.detail) from exc

def _followed_pairs(db: Session, tenant_id, user_id) -> set[tuple[int, str]]:
    """Pares (tenant, usuario) que sigue la identidad actual. Lista vacia sin
    sesion firmada: los follows nunca revelan identidad en respuestas."""
    if tenant_id is None or user_id is None:
        return set()
    pairs = db.execute(
        select(ThesisInvestorFollow.followed_tenant_id, ThesisInvestorFollow.followed_user_id)
        .where(
            ThesisInvestorFollow.tenant_id == tenant_id,
            ThesisInvestorFollow.user_id == str(user_id),
        )
        .execution_options(include_all_tenants=True)
    ).all()
    return {(ft, fu) for ft, fu in pairs}


def _existing_follow(db: Session, tenant_id, user_id: str, followed_tenant_id: int, followed_user_id: str):
    return db.scalar(
        select(ThesisInvestorFollow).where(
            ThesisInvestorFollow.tenant_id == tenant_id,
            ThesisInvestorFollow.user_id == user_id,
            ThesisInvestorFollow.followed_tenant_id == followed_tenant_id,
            ThesisInvestorFollow.followed_user_id == followed_user_id,
        ).execution_options(include_all_tenants=True)
    )


def _comment_for_follow(db: Session, comment_id: int) -> ThesisComment:
    # include_all_tenants: seguir cruza tenants; el backend resuelve la
    # identidad del autor desde la fila y nunca la expone en la respuesta.
    row = db.get(ThesisComment, comment_id, execution_options={"include_all_tenants": True})
    if row is None:
        raise CommentError(404, message("Comentario no encontrado.", "Comment not found."))
    return row


def follow_author_identity(db: Session, followed_tenant_id: int,
                           followed_user_id: str, author_username: str | None) -> dict:
    """Seguir a un autor ya resuelto desde su fila (comentario de tesis o
    del foro): no existe directorio nombre -> identidad y la identidad
    nunca viaja en la respuesta. Idempotente; topes: 50 seguidos activos
    y 20 altas al dia."""
    tenant_id, user_id = _identity(db)
    user_id = str(user_id)
    if followed_tenant_id == tenant_id and followed_user_id == user_id:
        raise CommentError(422, message("No puedes seguirte a ti mismo.", "You cannot follow yourself."))
    if not demo_visible() and is_demo_author(author_username):
        # Alias de prueba oculto sin opt-in: no se puede empezar a seguir.
        raise CommentError(404, message("Comentario no encontrado.", "Comment not found."))
    if not public_alias(author_username):
        raise CommentError(422, message(
            "No puedes seguir a un autor sin nombre público.",
            "You cannot follow an author without a public username.",
        ))
    if _existing_follow(db, tenant_id, user_id, followed_tenant_id, followed_user_id) is not None:
        return {"followed": True, "author": author_username}
    active = db.scalar(
        select(func.count(ThesisInvestorFollow.id)).where(
            ThesisInvestorFollow.tenant_id == tenant_id,
            ThesisInvestorFollow.user_id == user_id,
        ).execution_options(include_all_tenants=True)
    ) or 0
    if active >= MAX_ACTIVE_FOLLOWS:
        raise CommentError(429, message(
            f"Puedes seguir hasta {MAX_ACTIVE_FOLLOWS} inversores.",
            f"You can follow up to {MAX_ACTIVE_FOLLOWS} investors.",
        ))
    since = _now() - timedelta(days=1)
    # El tope cuenta ALTAS registradas, no filas vivas: unfollow no devuelve cupo.
    today = db.scalar(
        select(func.count(ThesisInvestorFollowEvent.id)).where(
            ThesisInvestorFollowEvent.tenant_id == tenant_id,
            ThesisInvestorFollowEvent.user_id == user_id,
            ThesisInvestorFollowEvent.created_at >= since,
        ).execution_options(include_all_tenants=True)
    ) or 0
    if today >= MAX_NEW_FOLLOWS_PER_DAY:
        raise CommentError(429, message(
            "Hoy ya has alcanzado el límite de nuevos seguimientos.",
            "You have reached the daily limit for following new investors.",
        ))
    db.add(ThesisInvestorFollowEvent(user_id=user_id))
    db.add(ThesisInvestorFollow(user_id=user_id, followed_tenant_id=followed_tenant_id,
                                followed_user_id=followed_user_id))
    try:
        db.commit()
    except IntegrityError:
        # Carrera de follows simultaneos: el par ya existe, mismo resultado.
        db.rollback()
    return {"followed": True, "author": author_username}


def follow_comment_author(db: Session, comment_id: int) -> dict:
    """Seguir al autor de un comentario de tesis (fase 3), anclado al
    comentario porque la fila ya trae (tenant, user)."""
    tenant_id, user_id = _identity(db)
    row = _comment_for_follow(db, comment_id)
    self_follow = row.tenant_id == tenant_id and row.user_id == str(user_id)
    if not self_follow and not demo_visible() and (
            is_demo_author(row.author_username) or is_demo_body(row.body)):
        raise CommentError(404, message("Comentario no encontrado.", "Comment not found."))
    if row.status == "removed" or (row.status == "hidden" and not self_follow):
        # Como en el listado: lo oculto o retirado no existe para otros, y un
        # 404 no revela ni el estado ni el nombre del autor.
        raise CommentError(404, message("Comentario no encontrado.", "Comment not found."))
    return follow_author_identity(db, row.tenant_id, row.user_id, row.author_username)


def unfollow_comment_author(db: Session, comment_id: int) -> dict:
    """Dejar de seguir al autor de un comentario. Idempotente, siempre 200:
    ni el id inexistente ni el estado (oculto/retirado) cambian la respuesta,
    asi no hay oraculo de IDs y el follow nunca queda atascado."""
    row = db.get(ThesisComment, comment_id, execution_options={"include_all_tenants": True})
    if row is not None:
        return unfollow_author_identity(db, row.tenant_id, row.user_id)
    _identity(db)
    return {"followed": False}


def unfollow_author_identity(db: Session, followed_tenant_id: int,
                             followed_user_id: str) -> dict:
    """Dejar de seguir a un autor ya resuelto. Idempotente, siempre 200."""
    tenant_id, user_id = _identity(db)
    db.execute(
        delete(ThesisInvestorFollow).where(
            ThesisInvestorFollow.tenant_id == tenant_id,
            ThesisInvestorFollow.user_id == str(user_id),
            ThesisInvestorFollow.followed_tenant_id == followed_tenant_id,
            ThesisInvestorFollow.followed_user_id == followed_user_id,
        ).execution_options(include_all_tenants=True)
    )
    db.commit()
    return {"followed": False}


def create_comment(db: Session, ticker: str, body: object) -> dict:
    tenant_id, user_id = _identity(db)
    # Comentar exige nombre público (fase 3): llega firmado en la identidad.
    # El frontend lo pide antes en el flujo guiado; aquí se cierra cualquier
    # otra vía. El voto no lo exige, ni editar o borrar lo propio ya escrito.
    if not db.info.get("username"):
        raise CommentError(403, message(
            "Elige un nombre de usuario para comentar.",
            "Choose a username to comment.",
        ))
    text = validate_body(body)
    thesis = votable_thesis(db, ticker)
    if thesis is None:
        raise CommentError(404, message(
            "No hay tesis publicada para comentar.",
            "There is no published thesis to comment on.",
        ))
    if not _holds_position(db, thesis.company_id):
        raise CommentError(403, message(
            "Solo pueden comentar quienes tienen una posición en esta empresa.",
            "Only investors with a position in this company can comment.",
        ))
    own = _own(db, thesis.id, tenant_id, user_id)
    if own is not None and not (own.status == "removed" and own.hidden_reason == "author"):
        # Visible, oculto por reportes o retirado por el propietario: una
        # sola intervencion por version, sin reescribirla tras moderarla.
        raise CommentError(409, message(
            "Ya comentaste esta versión de la tesis.",
            "You already commented on this version of the thesis.",
        ))
    since = _now() - timedelta(days=1)
    recent = db.scalar(
        select(func.count(ThesisComment.id)).where(
            ThesisComment.tenant_id == tenant_id, ThesisComment.user_id == user_id,
            ThesisComment.created_at >= since,
        ).execution_options(include_all_tenants=True)
    ) or 0
    if recent >= MAX_NEW_COMMENTS_PER_DAY and (
            own is None or _aware(own.created_at) < since):
        # Revivir una fila de hoy ya conto en el tope; una antigua cuenta
        # como alta de hoy.
        raise CommentError(429, message(
            "Has alcanzado el límite diario de comentarios.",
            "You have reached the daily comment limit.",
        ))
    if own is not None:
        # Recomentar tras borrar lo propio revive la misma fila (el tope
        # diario ya conto su alta y el ancla de seguimiento no se rompe),
        # pero sin heredar likes ni reportes del texto anterior.
        db.execute(delete(ThesisCommentLike).where(
            ThesisCommentLike.comment_id == own.id).execution_options(include_all_tenants=True))
        db.execute(delete(ThesisCommentReport).where(
            ThesisCommentReport.comment_id == own.id).execution_options(include_all_tenants=True))
        own.body, own.status, own.hidden_reason = text, "visible", None
        own.author_username = db.info.get("username")
        own.edited_at = None
        own.created_at = _now()  # ventana de edicion y avisos desde el nuevo texto
        db.commit()
        return _item(own, mine=True)
    # El gate de arriba garantiza username no vacío: se congela en la fila.
    row = ThesisComment(thesis_version_id=thesis.id, company_id=thesis.company_id, user_id=user_id, body=text,
                        author_username=db.info.get("username"))
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise CommentError(409, message(
            "Ya comentaste esta versión de la tesis.",
            "You already commented on this version of the thesis.",
        )) from None
    return _item(row, mine=True)


def edit_comment(db: Session, ticker: str, body: object) -> dict:
    tenant_id, user_id = _identity(db)
    text = validate_body(body)
    thesis = votable_thesis(db, ticker)
    row = _own(db, thesis.id, tenant_id, user_id) if thesis else None
    if row is None or row.status == "removed":
        raise CommentError(404, message(
            "No tienes ningún comentario en esta tesis.",
            "You have not commented on this thesis.",
        ))
    if row.status != "visible":
        # Oculto por reportes: no se reescribe mientras lo revisa el
        # propietario; el texto reportado es el que tiene que ver.
        raise CommentError(409, message(
            "Tu comentario está en revisión y no se puede editar.",
            "Your comment is under review and cannot be edited.",
        ))
    if _now() - _aware(row.created_at) > EDIT_WINDOW:
        raise CommentError(409, message(
            "El plazo de 10 minutos para editar ha terminado.",
            "The 10-minute editing window has closed.",
        ))
    # La edición no borra reacciones. Cuenta solo las de este comentario
    # y distingue un cero real del valor por defecto de clientes anteriores.
    count = db.scalar(
        select(func.count(ThesisCommentLike.id))
        .where(ThesisCommentLike.comment_id == row.id)
        .execution_options(include_all_tenants=True)
    ) or 0
    row.body, row.edited_at = text, _now()
    db.commit()
    return {**_item(row, mine=True), "like_count": int(count), "like_count_verified": True}


def delete_comment(db: Session, ticker: str) -> dict:
    tenant_id, user_id = _identity(db)
    thesis = votable_thesis(db, ticker)
    row = _own(db, thesis.id, tenant_id, user_id) if thesis else None
    if row is not None and row.status != "removed":
        # Borrado suave con el texto fuera: el borrado duro devolvia el
        # cupo diario, rompia el ancla de quien seguia al autor desde ese
        # comentario (follow atascado) y borraba likes/reportes en cascada.
        # Si estaba oculto por reportes, el motivo se conserva: recomentar
        # no puede resucitar una intervencion ya moderada.
        row.body = ""
        if row.status == "visible":
            row.hidden_reason = "author"
        row.status = "removed"
        db.commit()
        return {"deleted": True}
    return {"deleted": False}


def report_comment(db: Session, comment_id: int, reason: str) -> dict:
    tenant_id, user_id = _identity(db)
    if reason not in REPORT_REASONS:
        raise CommentError(422, message("Motivo no válido.", "Invalid reason."))
    row = db.get(ThesisComment, comment_id, execution_options={"include_all_tenants": True})
    if row is None or row.status != "visible":
        # Oculto o retirado: mismo 404 que inexistente, sin oraculo de ids.
        raise CommentError(404, message("Comentario no encontrado.", "Comment not found."))
    if row.tenant_id == tenant_id:
        raise CommentError(403, message(
            "No puedes reportar comentarios de tu propio espacio.",
            "You cannot report comments from your own workspace.",
        ))
    since = _now() - timedelta(days=1)
    today = db.scalar(
        select(func.count(ThesisCommentReport.id)).where(
            ThesisCommentReport.tenant_id == tenant_id, ThesisCommentReport.user_id == user_id,
            ThesisCommentReport.created_at >= since,
        ).execution_options(include_all_tenants=True)
    ) or 0
    if today >= MAX_REPORTS_PER_DAY:
        raise CommentError(429, message(
            "Has alcanzado el límite diario de reportes.",
            "You have reached the daily report limit.",
        ))
    existing = db.scalar(
        select(ThesisCommentReport.id).where(
            ThesisCommentReport.comment_id == comment_id, ThesisCommentReport.tenant_id == tenant_id,
        ).execution_options(include_all_tenants=True)
    )
    if existing is None:
        db.add(ThesisCommentReport(
            comment_id=comment_id, user_id=user_id, reason=reason,
            reporter_is_holder=_holds_position(db, row.company_id),
        ))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
    counted = db.scalar(
        select(func.count(ThesisCommentReport.id)).where(
            ThesisCommentReport.comment_id == comment_id,
            ThesisCommentReport.reporter_is_holder.is_(True),
        ).execution_options(include_all_tenants=True)
    ) or 0
    if counted >= HIDE_AT_DISTINCT_REPORTERS and row.status == "visible":
        row.status, row.hidden_reason = "hidden", "reports"
        db.commit()
    return {"reported": True}


def _require_owner(db: Session) -> None:
    tenant_id, user_id = _identity(db)
    owner = str(get_settings().global_alert_owner_user_id or "").strip()
    if not owner or user_id != owner:
        raise CommentError(403, message("Solo el propietario puede moderar.", "Only the owner can moderate."))
    # El propietario es el par (tenant, usuario), como en owner_destination:
    # su tenant tiene como external_id su id de usuario. El mismo user_id en
    # otro tenant no modera.
    tenant = db.get(Tenant, tenant_id, execution_options={"include_all_tenants": True})
    if tenant is None or tenant.external_id != owner:
        raise CommentError(403, message("Solo el propietario puede moderar.", "Only the owner can moderate."))


def review_queue(db: Session) -> dict:
    _require_owner(db)
    rows = db.scalars(
        select(ThesisComment).where(ThesisComment.status == "hidden")
        .order_by(ThesisComment.id).execution_options(include_all_tenants=True)
    ).all()
    out = []
    for row in rows:
        reports = db.execute(
            select(ThesisCommentReport.reason, func.count(ThesisCommentReport.id))
            .where(ThesisCommentReport.comment_id == row.id)
            .group_by(ThesisCommentReport.reason).execution_options(include_all_tenants=True)
        ).all()
        out.append({"id": row.id, "body": row.body, "company_id": row.company_id,
                    "hidden_reason": row.hidden_reason, "reports": {r: int(n) for r, n in reports}})
    return {"hidden": out}


def moderate(db: Session, comment_id: int, action: str) -> dict:
    _require_owner(db)
    if action not in ("restore", "remove"):
        raise CommentError(422, message("Acción no válida.", "Invalid action."))
    row = db.get(ThesisComment, comment_id, execution_options={"include_all_tenants": True})
    if row is None:
        raise CommentError(404, message("Comentario no encontrado.", "Comment not found."))
    if action == "restore":
        row.status, row.hidden_reason = "visible", None
        # Restaurado por el propietario: los reportes previos ya no vuelven a ocultarlo.
        for rep in db.scalars(select(ThesisCommentReport).where(
                ThesisCommentReport.comment_id == comment_id).execution_options(include_all_tenants=True)):
            rep.reporter_is_holder = False
    else:
        row.status, row.hidden_reason = "removed", "owner"
    db.commit()
    return {"id": row.id, "status": row.status}
