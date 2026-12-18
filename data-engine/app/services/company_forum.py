"""Opiniones por cotizada, solo entre miembros autenticados.

La identidad procede de la sesión firmada. Solo cruzan cuentas las opiniones
publicadas, su alias al publicar y la cola de revisión del propietario. No se
consultan posiciones, versiones de tesis ni el directorio de cuentas.
"""
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

from sqlalchemy import and_, case, func, or_, select, tuple_, update
from sqlalchemy.orm import Session

from app.models import (
    Company,
    CompanyForumSanction,
    CompanyPost,
    CompanyPostReport,
    CompanyPostVote,
    Tenant,
    ThesisVersion,
)
from app.services import thesis_comments as community
from app.services.community_demo_visibility import (
    demo_visible,
    is_demo_author,
    is_demo_body,
    is_demo_tenant,
    not_demo_author,
    not_demo_body,
    not_demo_tenant,
)
from app.services.company_resolver import resolve_company
from app.services.thesis_comments import CommentError
from app.services.thesis_social_copy import public_alias

PAGE_SIZE = 20
MAX_POSTS_PER_DAY = 20
QUEUE_SIZE = 100
HUB_LEADERS = 10
SANCTION_DAYS = 7
# Reputación derivada de votos «útil» sobre publicaciones visibles. Sin
# contador guardado: ocultar, retirar o borrar cuenta la recalcula sola.
LEVEL_ACTIVE_AT = 5
LEVEL_REFERENCE_AT = 25


def _company(db: Session, ticker: str) -> Company:
    company = resolve_company(db, ticker)
    if not company:
        raise CommentError(404, "Empresa no encontrada.")
    return company


def _lock_actor(db: Session, tenant_id: int) -> None:
    # Serializa la cuota del actor incluso si publica desde dos pestañas.
    active = db.scalar(select(Tenant.id).where(Tenant.id == tenant_id, Tenant.status == "active").with_for_update())
    if active is None:
        raise CommentError(403, "Cuenta no disponible.")


def _visible(db: Session, company_id: int, post_id: int, *, lock: bool = False) -> CompanyPost:
    query = select(CompanyPost).where(
        CompanyPost.id == post_id, CompanyPost.company_id == company_id, CompanyPost.status == "visible"
    ).execution_options(include_all_tenants=True)
    row = db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise CommentError(404, "Comentario no disponible.")
    return row


def _preview(row: CompanyPost) -> dict:
    # Alias aparcado («~…»): interno; sin nombre público viaja vacío.
    return {"id": row.id, "author": public_alias(row.author_username) or "", "body": row.body}


def _not_demo(column):
    """Autor real, ni demo ni de prueba: nunca cuenta como debate real
    en activos, seguidas ni referentes, igual que public_summary lo
    excluye de las cifras públicas."""
    return not_demo_author(column)


def _real_post():
    """Debate real para listados y conteos: autor, cuerpo y tenant sin
    marca demo/E2E. El tenant es la marca canónica del seed y de las
    cuentas de prueba: un alias y un texto limpios no lo vuelven real."""
    return and_(_not_demo(CompanyPost.author_username),
                not_demo_body(CompanyPost.body),
                not_demo_tenant(CompanyPost.tenant_id))


def _demo_post(db: Session, row: CompanyPost) -> bool:
    """Fila demo/E2E ya leída, para enlaces directos y acciones."""
    return (is_demo_author(row.author_username) or is_demo_body(row.body)
            or is_demo_tenant(db, row.tenant_id))


def _level(points: int) -> str:
    if points >= LEVEL_REFERENCE_AT:
        return "referente"
    if points >= LEVEL_ACTIVE_AT:
        return "activo"
    return "miembro"


def _points(db: Session, authors: set[tuple[int | None, str]]) -> dict[tuple[int | None, str], int]:
    """Votos «útil» recibidos por autor, solo sobre publicaciones visibles."""
    if not authors:
        return {}
    rows = db.execute(
        select(CompanyPost.tenant_id, CompanyPost.user_id, func.count(CompanyPostVote.id))
        .join(CompanyPostVote, CompanyPostVote.post_id == CompanyPost.id)
        .where(CompanyPost.status == "visible",
               _real_post(),
               not_demo_tenant(CompanyPostVote.tenant_id),
               tuple_(CompanyPost.tenant_id, CompanyPost.user_id).in_(authors))
        .group_by(CompanyPost.tenant_id, CompanyPost.user_id)
        .execution_options(include_all_tenants=True)
    ).all()
    return {(tenant_id, user_id): count for tenant_id, user_id, count in rows}


def _active_sanction(db: Session, tenant_id: int, user_id: str,
                     *, cross_tenant: bool = False) -> CompanyForumSanction | None:
    # La moderación actúa sobre cuentas ajenas: misma lectura cross-tenant
    # que el resto de la cola, para ver/extender la pausa vigente en vez de
    # crear otra. Publicar solo consulta la sanción propia.
    query = select(CompanyForumSanction).where(
        CompanyForumSanction.tenant_id == tenant_id,
        CompanyForumSanction.user_id == user_id,
        CompanyForumSanction.until > datetime.now(UTC),
    ).order_by(CompanyForumSanction.until.desc()).limit(1)
    if cross_tenant:
        query = query.execution_options(include_all_tenants=True)
    return db.scalar(query)


def _thesis_versions(db: Session, rows: list[CompanyPost]) -> dict[int, int]:
    """Número de versión de las tesis vinculadas, en bloque. Solo tesis
    publicadas: si la vinculada dejó de estarlo, el vínculo no se muestra
    (nunca se expone una tesis sin publicar ni su tenant)."""
    ids = {row.thesis_version_id for row in rows if row.thesis_version_id}
    if not ids:
        return {}
    return dict(db.execute(
        select(ThesisVersion.id, ThesisVersion.version).where(
            ThesisVersion.id.in_(ids), ThesisVersion.status == "published")
        .execution_options(include_all_tenants=True)
    ).all())


def _validate_evidence_url(raw: str | None) -> str | None:
    if raw is None or not raw.strip():
        return None
    url = raw.strip()
    parsed = urlparse(url)
    if (len(url) > 500 or parsed.scheme != "https" or not parsed.hostname
            or parsed.username or parsed.password
            or any(ch.isspace() for ch in url)):
        raise CommentError(422, "La evidencia debe ser un enlace https válido.")
    return url


def _validate_thesis_link(db: Session, company: Company,
                          thesis_version_id: int | None,
                          attach_thesis: bool = False) -> int | None:
    if thesis_version_id is None and attach_thesis:
        # «Vincular la tesis publicada»: la última publicada de la empresa
        # (propia o compartida en solo lectura), resuelta en servidor.
        thesis = db.scalar(
            select(ThesisVersion).where(
                ThesisVersion.company_id == company.id,
                ThesisVersion.status == "published")
            .order_by(ThesisVersion.version.desc(), ThesisVersion.id.desc())
            .limit(1).execution_options(include_all_tenants=True))
        if thesis is None:
            raise CommentError(422, "No hay tesis publicada para esta empresa.")
        return thesis.id
    if thesis_version_id is None:
        return None
    thesis = db.scalar(
        select(ThesisVersion).where(
            ThesisVersion.id == thesis_version_id,
            ThesisVersion.company_id == company.id,
            ThesisVersion.status == "published")
        .execution_options(include_all_tenants=True))
    if thesis is None:
        raise CommentError(422, "La tesis vinculada no está publicada para esta empresa.")
    return thesis.id


def _item(row: CompanyPost, actor: tuple[int, str], parent: CompanyPost | None,
          *, reported: bool = False, replies: int = 0, helpful: int = 0,
          voted: bool = False, author_points: int = 0, followed: bool = False,
          thesis_version: int | None = None) -> dict:
    mine = (row.tenant_id, row.user_id) == actor
    return {
        **_preview(row),
        "created_at": community._aware(row.created_at),
        "mine": mine,
        "hidden": row.status == "hidden",
        "can_report": actor[0] != row.tenant_id,
        "reported": reported,
        "replies": replies,
        "is_reply": row.is_reply,
        "reply_to": _preview(parent) if parent else None,
        "helpful": helpful,
        "voted": voted,
        "followed": followed and not mine,
        "author_points": author_points,
        "author_level": _level(author_points),
        "thesis_version": thesis_version,
        "evidence_url": row.evidence_url,
    }


def feed(db: Session, ticker: str, before: int | None = None, reply_to: int | None = None) -> dict:
    actor = community._identity(db)
    company = _company(db, ticker)
    parent = _visible(db, company.id, reply_to) if reply_to is not None else None
    if parent is not None and not demo_visible() and (
            (parent.tenant_id, parent.user_id) != actor) and _demo_post(db, parent):
        # El hilo directo a un mensaje demo oculto es el mismo 404.
        raise CommentError(404, "Comentario no disponible.")
    own = and_(CompanyPost.tenant_id == actor[0], CompanyPost.user_id == actor[1])
    query = select(CompanyPost).where(
        CompanyPost.company_id == company.id,
        or_(CompanyPost.status == "visible", and_(own, CompanyPost.status == "hidden")),
    ).execution_options(include_all_tenants=True)
    if not demo_visible():
        # Sin opt-in demo, el foro de una empresa no enseña el debate
        # sembrado ni el de pruebas; lo propio siempre se ve.
        query = query.where(or_(own, _real_post()))
    if reply_to is not None:
        query = query.where(CompanyPost.reply_to_id == reply_to)
    if before is not None:
        query = query.where(CompanyPost.id < before)
    rows = db.scalars(query.order_by(CompanyPost.id.desc()).limit(PAGE_SIZE + 1)).all()
    page = rows[:PAGE_SIZE]
    ids = [row.id for row in page]
    # Respuestas y reportes en bloque; nunca una consulta por publicación.
    # No se copia el texto al responder: ocultar o borrar también retira la cita.
    parent_ids = {row.reply_to_id for row in page if row.reply_to_id is not None}
    parents = {row.id: row for row in db.scalars(
        select(CompanyPost).where(
            CompanyPost.company_id == company.id, CompanyPost.id.in_(parent_ids),
            CompanyPost.status == "visible",
            # La cita del padre no puede colar el debate demo que el
            # listado oculta (lo propio sí, como en el feed).
            *(() if demo_visible() else (or_(
                and_(CompanyPost.tenant_id == actor[0],
                     CompanyPost.user_id == actor[1]),
                _real_post()),)),
        ).execution_options(include_all_tenants=True)
    )} if parent_ids else {}
    reported = set(db.scalars(select(CompanyPostReport.post_id).where(
        CompanyPostReport.tenant_id == actor[0], CompanyPostReport.post_id.in_(ids)
    ))) if ids else set()
    counts_query = select(CompanyPost.reply_to_id, func.count()).where(
        CompanyPost.company_id == company.id, CompanyPost.reply_to_id.in_(ids),
        CompanyPost.status == "visible",
    )
    if not demo_visible():
        # El contador de respuestas cuenta lo que se puede leer.
        counts_query = counts_query.where(_real_post())
    counts = dict(db.execute(
        counts_query.group_by(CompanyPost.reply_to_id)
        .execution_options(include_all_tenants=True)).all()) if ids else {}
    helpful, voted, points = _vote_context(db, actor, page)
    thesis_versions = _thesis_versions(db, page)
    followed_pairs = community._followed_pairs(db, actor[0], actor[1])
    return {
        "ticker": company.ticker,
        "parent": _preview(parent) if parent else None,
        "posts": [_item(row, actor, parents.get(row.reply_to_id) if row.reply_to_id else None,
                        reported=row.id in reported,
                        replies=counts.get(row.id, 0),
                        helpful=helpful.get(row.id, 0), voted=row.id in voted,
                        author_points=points.get((row.tenant_id, row.user_id), 0),
                        followed=(row.tenant_id, row.user_id) in followed_pairs,
                        thesis_version=thesis_versions.get(row.thesis_version_id))
                  for row in page],
        "next_before": page[-1].id if len(rows) > PAGE_SIZE else None,
    }


def _vote_context(db: Session, actor: tuple[int, str], page: list[CompanyPost]):
    """Votos por publicación, los del actor y reputación de autores, en bloque."""
    ids = [row.id for row in page]
    if not ids:
        return {}, set(), {}
    helpful = dict(db.execute(
        select(CompanyPostVote.post_id, func.count(CompanyPostVote.id))
        .where(CompanyPostVote.post_id.in_(ids),
               not_demo_tenant(CompanyPostVote.tenant_id))
        .group_by(CompanyPostVote.post_id)
        .execution_options(include_all_tenants=True)
    ).all())
    voted = set(db.scalars(select(CompanyPostVote.post_id).where(
        CompanyPostVote.tenant_id == actor[0], CompanyPostVote.post_id.in_(ids)
    )))
    points = _points(db, {(row.tenant_id, row.user_id) for row in page})
    return helpful, voted, points


def publish(db: Session, ticker: str, body: str, reply_to: int | None,
            thesis_version_id: int | None = None, evidence_url: str | None = None,
            attach_thesis: bool = False) -> dict:
    actor = community._identity(db)
    username = db.info.get("username")
    if not username:
        raise CommentError(403, "Elige un nombre de usuario para comentar.")
    text = community.validate_body(body)
    company = _company(db, ticker)
    thesis_link = _validate_thesis_link(db, company, thesis_version_id, attach_thesis)
    evidence = _validate_evidence_url(evidence_url)
    _lock_actor(db, actor[0])
    sanction = _active_sanction(db, actor[0], actor[1])
    if sanction is not None:
        raise CommentError(423, "Tu cuenta está en pausa en el foro por moderación.")
    parent = _visible(db, company.id, reply_to, lock=True) if reply_to is not None else None
    now = datetime.now(UTC)
    own = (CompanyPost.tenant_id == actor[0], CompanyPost.user_id == actor[1])
    if db.scalar(select(CompanyPost.id).where(
        *own, CompanyPost.company_id == company.id, CompanyPost.reply_to_id == reply_to,
        CompanyPost.body == text, CompanyPost.created_at >= now - timedelta(minutes=5),
    ).limit(1)) is not None:
        raise CommentError(409, "Ya has publicado este comentario.")
    count = db.scalar(select(func.count(CompanyPost.id)).where(
        *own, CompanyPost.created_at >= now - timedelta(days=1)
    )) or 0
    if count >= MAX_POSTS_PER_DAY:
        raise CommentError(429, "Demasiados comentarios hoy.")
    row = CompanyPost(company_id=company.id, reply_to_id=reply_to, is_reply=parent is not None,
                      user_id=actor[1], author_username=username, body=text,
                      thesis_version_id=thesis_link, evidence_url=evidence)
    db.add(row)
    db.flush()
    result = _item(row, actor, parent,
                   author_points=_points(db, {actor}).get(actor, 0),
                   thesis_version=_thesis_versions(db, [row]).get(row.thesis_version_id))
    db.commit()
    return result


def _erase(row: CompanyPost) -> None:
    # El hueco conserva la referencia de respuestas ajenas y la cuota; ni
    # cuerpo ni alias sobreviven al borrado. El borrado de cuenta purga la fila.
    row.status, row.body, row.author_username = "removed", "", ""
    row.thesis_version_id, row.evidence_url = None, None


def remove_own(db: Session, ticker: str, post_id: int) -> dict:
    tenant_id, user_id = community._identity(db)
    company = _company(db, ticker)
    row = db.scalar(select(CompanyPost).where(
        CompanyPost.id == post_id, CompanyPost.company_id == company.id,
        CompanyPost.tenant_id == tenant_id, CompanyPost.user_id == user_id,
        CompanyPost.status != "removed",
    ).with_for_update())
    if row is None:
        raise CommentError(404, "Comentario no disponible.")
    _erase(row)
    db.commit()
    return {"deleted": True}


def report(db: Session, ticker: str, post_id: int, reason: str) -> dict:
    tenant_id, user_id = community._identity(db)
    if reason not in community.REPORT_REASONS:
        raise CommentError(422, "Motivo no válido.")
    company = _company(db, ticker)
    _lock_actor(db, tenant_id)
    row = _visible(db, company.id, post_id, lock=True)
    if not demo_visible() and row.tenant_id != tenant_id and _demo_post(db, row):
        raise CommentError(404, "Comentario no disponible.")
    if row.tenant_id == tenant_id:
        raise CommentError(403, "No puedes reportar tu propio comentario.")
    if db.scalar(select(CompanyPostReport.id).where(
        CompanyPostReport.tenant_id == tenant_id, CompanyPostReport.post_id == post_id,
    )) is not None:
        return {"duplicate": True, "hidden": False}
    count = db.scalar(select(func.count(CompanyPostReport.id)).where(
        CompanyPostReport.tenant_id == tenant_id, CompanyPostReport.user_id == user_id,
        CompanyPostReport.created_at >= datetime.now(UTC) - timedelta(days=1),
    )) or 0
    if count >= community.MAX_REPORTS_PER_DAY:
        raise CommentError(429, "Demasiados reportes hoy.")
    db.add(CompanyPostReport(post_id=post_id, user_id=user_id, reason=reason))
    db.flush()
    reports = db.scalar(select(func.count(CompanyPostReport.id)).where(
        CompanyPostReport.post_id == post_id, CompanyPostReport.resolved.is_(False)
    ).execution_options(include_all_tenants=True)) or 0
    hidden = reports >= community.HIDE_AT_DISTINCT_REPORTERS
    if hidden:
        row.status = "hidden"
    db.commit()
    return {"duplicate": False, "hidden": hidden}


def vote_helpful(db: Session, ticker: str, post_id: int) -> dict:
    """Alterna el voto «útil» del actor. Uno por tenant, nunca a lo propio."""
    tenant_id, user_id = community._identity(db)
    company = _company(db, ticker)
    _lock_actor(db, tenant_id)
    row = _visible(db, company.id, post_id, lock=True)
    if not demo_visible() and row.tenant_id != tenant_id and _demo_post(db, row):
        raise CommentError(404, "Comentario no disponible.")
    if row.tenant_id == tenant_id:
        raise CommentError(403, "No puedes votar tu propio comentario.")
    existing = db.scalar(select(CompanyPostVote).where(
        CompanyPostVote.tenant_id == tenant_id, CompanyPostVote.post_id == post_id,
    ).with_for_update())
    if existing is not None:
        db.delete(existing)
        voted = False
    else:
        db.add(CompanyPostVote(post_id=post_id, user_id=user_id))
        voted = True
    db.flush()
    helpful = db.scalar(select(func.count(CompanyPostVote.id)).where(
        CompanyPostVote.post_id == post_id,
        not_demo_tenant(CompanyPostVote.tenant_id),
    ).execution_options(include_all_tenants=True)) or 0
    db.commit()
    return {"helpful": helpful, "voted": voted}



def follow_post_author(db: Session, ticker: str, post_id: int) -> dict:
    """Seguir al autor de un comentario del foro, anclado al comentario:
    el alias guardado puede reasignarse y no identifica el perfil actual,
    pero la fila trae (tenant, user) y el follow se guarda contra eso,
    igual que en los comentarios de tesis. Solo sobre comentarios
    visibles de esta empresa; lo oculto o de otra cotizada es un 404."""
    company = _company(db, ticker)
    row = _visible(db, company.id, post_id)
    if not demo_visible() and _demo_post(db, row):
        raise CommentError(404, "Comentario no disponible.")
    return community.follow_author_identity(
        db, row.tenant_id, row.user_id, row.author_username)


def unfollow_post_author(db: Session, ticker: str, post_id: int) -> dict:
    """Dejar de seguir al autor. Idempotente y sin oráculo: siempre 200,
    exista o no el comentario, para que el follow nunca quede atascado."""
    company = _company(db, ticker)
    row = db.scalar(select(CompanyPost).where(
        CompanyPost.id == post_id, CompanyPost.company_id == company.id,
    ).execution_options(include_all_tenants=True))
    if row is None:
        community._identity(db)
        return {"followed": False}
    return community.unfollow_author_identity(db, row.tenant_id, row.user_id)


def _reputation_hub(db: Session, actor: tuple[int, str]) -> dict:
    """Referentes y reputación propia para el hub. La identidad interna
    (tenant, usuario) agrupa la reputación pero nunca sale en la respuesta."""
    leader_rows = db.execute(
        select(CompanyPost.tenant_id, CompanyPost.user_id,
               func.count(CompanyPostVote.id).label("points"))
        .join(CompanyPostVote, CompanyPostVote.post_id == CompanyPost.id)
        .where(CompanyPost.status == "visible", _real_post(),
               not_demo_tenant(CompanyPostVote.tenant_id))
        .group_by(CompanyPost.tenant_id, CompanyPost.user_id)
        .order_by(func.count(CompanyPostVote.id).desc(), CompanyPost.tenant_id)
        .limit(HUB_LEADERS)
        .execution_options(include_all_tenants=True)
    ).all()
    leaders = []
    if leader_rows:
        authors = {(tenant_id, user_id) for tenant_id, user_id, _ in leader_rows}
        # Alias y publicaciones visibles del referente, en bloque: el alias es
        # el de su publicación visible más reciente (puede haberlo cambiado).
        posts_by_author = {
            (tenant_id, user_id): count
            for tenant_id, user_id, count in db.execute(
                select(CompanyPost.tenant_id, CompanyPost.user_id, func.count(CompanyPost.id))
                .where(CompanyPost.status == "visible", _real_post(),
                       tuple_(CompanyPost.tenant_id, CompanyPost.user_id).in_(authors))
                .group_by(CompanyPost.tenant_id, CompanyPost.user_id)
                .execution_options(include_all_tenants=True)
            ).all()
        }
        latest = select(func.max(CompanyPost.id)).where(
            CompanyPost.status == "visible", _real_post(),
            tuple_(CompanyPost.tenant_id, CompanyPost.user_id).in_(authors),
        ).group_by(CompanyPost.tenant_id, CompanyPost.user_id)
        alias = {
            (tenant_id, user_id): username
            for tenant_id, user_id, username in db.execute(
                select(CompanyPost.tenant_id, CompanyPost.user_id, CompanyPost.author_username)
                .where(CompanyPost.id.in_(latest))
                .execution_options(include_all_tenants=True)
            ).all()
        }
        leaders = [
            {"author": public_alias(alias.get((tenant_id, user_id))) or "", "points": points_count,
             "level": _level(points_count),
             "posts": posts_by_author.get((tenant_id, user_id), 0),
             "mine": (tenant_id, user_id) == actor}
            for tenant_id, user_id, points_count in leader_rows
            if public_alias(alias.get((tenant_id, user_id)))
        ]
    my_points = _points(db, {actor}).get(actor, 0)
    my_posts = db.scalar(select(func.count(CompanyPost.id)).where(
        CompanyPost.tenant_id == actor[0], CompanyPost.user_id == actor[1],
        CompanyPost.status == "visible", _real_post(),
    ).execution_options(include_all_tenants=True)) or 0
    sanction = _active_sanction(db, actor[0], actor[1])
    return {
        "leaders": leaders,
        "me": {"points": my_points, "level": _level(my_points), "posts": my_posts,
               "suspended_until": community._aware(sanction.until).isoformat() if sanction else None},
    }



def review(db: Session) -> dict:
    # Desde el primer reporte, aunque aún no se haya ocultado automáticamente.
    community._require_owner(db)
    # Una cuenta puede eliminar sus reportes al darse de baja. Un comentario
    # ya oculto no debe quedarse sin revisión aunque se borren los tres avisos.
    unresolved = (
        select(CompanyPostReport.post_id.label("post_id"),
               func.count(CompanyPostReport.id).label("total"))
        .where(CompanyPostReport.resolved.is_(False))
        .group_by(CompanyPostReport.post_id)
        .execution_options(include_all_tenants=True)
        .subquery()
    )
    reports_total = func.coalesce(unresolved.c.total, 0)
    rows = db.execute(select(
        CompanyPost.id, CompanyPost.body, CompanyPost.company_id, Company.ticker, CompanyPost.status,
        CompanyPost.author_username, CompanyPost.tenant_id, CompanyPost.user_id,
        CompanyPost.created_at, reports_total,
    ).join(Company).outerjoin(unresolved, unresolved.c.post_id == CompanyPost.id).where(
        or_(CompanyPost.status == "hidden",
            and_(CompanyPost.status == "visible", unresolved.c.post_id.is_not(None))),
    ).order_by(
        case((CompanyPost.status == "hidden", 0), else_=1),
        reports_total.desc(),
        CompanyPost.id,
    ).limit(QUEUE_SIZE + 1).execution_options(include_all_tenants=True)).all()
    page = rows[:QUEUE_SIZE]
    authors = {(row[6], row[7]) for row in page}
    points = _points(db, authors)
    removed_by_author: dict[tuple[int | None, str], int] = {}
    if authors:
        for tenant_id, user_id, count in db.execute(
            select(CompanyPost.tenant_id, CompanyPost.user_id, func.count(CompanyPost.id))
            .where(CompanyPost.status == "removed",
                   tuple_(CompanyPost.tenant_id, CompanyPost.user_id).in_(authors))
            .group_by(CompanyPost.tenant_id, CompanyPost.user_id)
            .execution_options(include_all_tenants=True)
        ).all():
            removed_by_author[(tenant_id, user_id)] = count
    sanctions: dict[tuple[int | None, str], str] = {}
    if authors:
        for sanction in db.scalars(
            select(CompanyForumSanction).where(
                tuple_(CompanyForumSanction.tenant_id, CompanyForumSanction.user_id).in_(authors),
                CompanyForumSanction.until > datetime.now(UTC),
            ).order_by(CompanyForumSanction.until)
            .execution_options(include_all_tenants=True)
        ):
            sanctions[(sanction.tenant_id, sanction.user_id)] = community._aware(sanction.until).isoformat()
    items: dict[int, dict] = {
        post_id: {"id": post_id, "body": body, "company_id": company_id, "ticker": ticker,
                  "hidden_reason": "reports" if status == "hidden" else None, "reports": {},
                  "author": author,
                  "author_points": points.get((tenant_id, user_id), 0),
                  "author_removed": removed_by_author.get((tenant_id, user_id), 0),
                  "suspended_until": sanctions.get((tenant_id, user_id)),
                  "created_at": community._aware(created_at),
                  "reports_total": int(total or 0)}
        for (post_id, body, company_id, ticker, status, author, tenant_id, user_id,
             created_at, total) in page
    }
    if items:
        counts = db.execute(select(
            CompanyPostReport.post_id, CompanyPostReport.reason, func.count(CompanyPostReport.id),
        ).where(
            CompanyPostReport.post_id.in_(items.keys()), CompanyPostReport.resolved.is_(False),
        ).group_by(CompanyPostReport.post_id, CompanyPostReport.reason).execution_options(include_all_tenants=True))
        for post_id, reason, count in counts:
            items[post_id]["reports"][reason] = count
    return {"items": list(items.values()), "more": len(rows) > QUEUE_SIZE}


def moderate(db: Session, post_id: int, action: str) -> dict:
    community._require_owner(db)
    if action not in ("restore", "remove", "suspend"):
        raise CommentError(422, "Acción no válida.")
    row = db.scalar(select(CompanyPost).where(
        CompanyPost.id == post_id, CompanyPost.status != "removed",
    ).execution_options(include_all_tenants=True).with_for_update())
    if row is None:
        raise CommentError(404, "Comentario no disponible.")
    reviewed = db.execute(update(CompanyPostReport).where(
        CompanyPostReport.post_id == post_id, CompanyPostReport.resolved.is_(False),
    ).values(resolved=True).returning(CompanyPostReport.id).execution_options(include_all_tenants=True)).first()
    if not reviewed and row.status != "hidden":
        raise CommentError(404, "Reporte ya revisado.")
    suspended_until = None
    if action == "restore":
        row.status = "visible"
    else:
        _erase(row)
        if action == "suspend":
            # Retirar no basta si el autor reincide: pausa de publicación de
            # SANCTION_DAYS, extendiendo la vigente si ya la hubiera.
            until = datetime.now(UTC) + timedelta(days=SANCTION_DAYS)
            current = _active_sanction(db, row.tenant_id, row.user_id, cross_tenant=True)
            if current is not None:
                current.until = max(community._aware(current.until), until)
                current.post_id = post_id
                suspended_until = current.until
            else:
                db.add(CompanyForumSanction(
                    tenant_id=row.tenant_id, user_id=row.user_id,
                    post_id=post_id, until=until))
                suspended_until = until
    status = row.status
    db.commit()
    return {"id": post_id, "status": status,
            "suspended_until": community._aware(suspended_until).isoformat() if suspended_until else None}


HUB_RECENT = 20
HUB_FOLLOWED_RECENT = 10
HUB_ACTIVE = 12
HUB_FOLLOWED_MAX = 50
_TICKER_RE = re.compile(r"\^?[A-Z0-9]{1,6}([.-][A-Z0-9]{1,4})?(=[A-Z])?$")


def _hub_tickers(raw: str | None) -> list[str]:
    """Tickers seguidos que manda el cliente: forma estricta, sin duplicados.

    Solo acotan el resumen de actividad; nunca autorizan nada: todo lo que
    devuelve el hub es visible para cualquier miembro autenticado.
    """
    if not raw:
        return []
    tickers = []
    for part in raw.split(","):
        ticker = part.strip().upper()
        if not ticker:
            continue
        if not _TICKER_RE.match(ticker):
            raise CommentError(422, "Ticker no válido.")
        if ticker not in tickers:
            tickers.append(ticker)
    if len(tickers) > HUB_FOLLOWED_MAX:
        raise CommentError(422, "Demasiados tickers.")
    return tickers


def hub(db: Session, tickers_raw: str | None = None) -> dict:
    """Agregado del hub de Comunidad: seguidas, foros activos y recientes.

    Solo comentarios visibles y solo alias: ni ocultos, ni retirados, ni
    identidad de cuenta. Una consulta por bloque, nunca una por foro.
    """
    actor = community._identity(db)
    tickers = _hub_tickers(tickers_raw)
    since = datetime.now(UTC) - timedelta(days=30)
    visible = CompanyPost.status == "visible"
    # Sin opt-in demo, recientes es solo debate real: si no hay, el hub
    # se presenta vacío en vez de enseñar el seed como comunidad. Con
    # opt-in, el debate real va antes que el demo etiquetado, para que
    # re-sembrar no empuje fuera comentarios de personas.
    listed = visible if demo_visible() else and_(visible, _real_post())
    demo_last = case((_not_demo(CompanyPost.author_username), 0), else_=1)
    recent_rows = db.execute(
        select(CompanyPost, Company.ticker).join(Company, Company.id == CompanyPost.company_id)
        .where(listed).order_by(demo_last, CompanyPost.id.desc()).limit(HUB_RECENT)
        .execution_options(include_all_tenants=True)
    ).all()
    # Seguimiento: los últimos comentarios visibles en tus seguidas, aunque
    # el debate global los empuje fuera de los recientes generales.
    followed_recent_rows = db.execute(
        select(CompanyPost, Company.ticker).join(Company, Company.id == CompanyPost.company_id)
        .where(listed, Company.ticker.in_(tickers))
        .order_by(demo_last, CompanyPost.id.desc()).limit(HUB_FOLLOWED_RECENT)
        .execution_options(include_all_tenants=True)
    ).all() if tickers else []
    context_rows = {row.id: row for row, _ticker in recent_rows + followed_recent_rows}
    helpful, _voted, points = _vote_context(db, actor, list(context_rows.values()))
    thesis_versions = _thesis_versions(db, list(context_rows.values()))

    def hub_post(row: CompanyPost, ticker: str) -> dict:
        author_points = points.get((row.tenant_id, row.user_id), 0)
        return {
            "id": row.id, "ticker": ticker, "author": public_alias(row.author_username) or "", "body": row.body,
            "created_at": community._aware(row.created_at),
            "mine": (row.tenant_id, row.user_id) == actor, "is_reply": row.is_reply,
            "helpful": helpful.get(row.id, 0),
            "author_points": author_points,
            "author_level": _level(author_points),
            "thesis_version": thesis_versions.get(row.thesis_version_id),
            "evidence_url": row.evidence_url,
        }

    recent = [hub_post(row, ticker) for row, ticker in recent_rows]
    followed_recent = [hub_post(row, ticker) for row, ticker in followed_recent_rows]

    active_rows = db.execute(
        select(
            Company.ticker,
            func.count(CompanyPost.id),
            func.count(func.distinct(CompanyPost.author_username)),
            func.max(CompanyPost.created_at),
        ).join(Company, Company.id == CompanyPost.company_id)
        .where(visible, CompanyPost.created_at >= since, _real_post())
        .group_by(Company.ticker)
        .order_by(func.count(CompanyPost.id).desc(), func.max(CompanyPost.created_at).desc())
        .limit(HUB_ACTIVE).execution_options(include_all_tenants=True)
    ).all()
    active = [{
        "ticker": ticker, "posts_30d": posts, "authors_30d": authors,
        "last_at": community._aware(last_at) if last_at else None,
    } for ticker, posts, authors, last_at in active_rows]

    followed = []
    if tickers:
        followed_rows = db.execute(
            select(
                Company.ticker,
                func.sum(case((CompanyPost.created_at >= since, 1), else_=0)),
                func.count(CompanyPost.id),
                func.max(CompanyPost.created_at),
            ).join(Company, Company.id == CompanyPost.company_id)
            .where(visible, Company.ticker.in_(tickers), _real_post())
            .group_by(Company.ticker).execution_options(include_all_tenants=True)
        ).all()
        followed = [{
            "ticker": ticker, "posts_30d": int(posts_30d or 0), "posts_total": total,
            "last_at": community._aware(last_at) if last_at else None,
        } for ticker, posts_30d, total, last_at in followed_rows]
    return {"recent": recent, "active": active, "followed": followed,
            "followed_recent": followed_recent,
            **_reputation_hub(db, actor)}
