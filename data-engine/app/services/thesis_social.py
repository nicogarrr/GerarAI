"""Capa social de tesis: colecciones, suscripciones con notificaciones,
fork a borrador propio, propuestas de mejora y likes de comentarios.

Lo que ya existia y aqui NO se duplica: comentarios de titulares y seguir
autores (thesis_comments), voto «me sirve» (thesis_votes) e historial de
versiones (GET /{ticker}/history). Esto anade lo que faltaba encima:

- Colecciones personales de tesis publicadas (privadas o publicas).
- Seguir las actualizaciones de una tesis: las notificaciones se
  materializan al leer la bandeja del destinatario (nadie escribe en el
  tenant de otro) desde versiones publicadas posteriores a la suscripcion,
  comentarios de autores seguidos y propuestas recibidas/decididas.
- Fork: copia la tesis publicada como borrador propio editable, con la
  procedencia registrada. No hereda votos ni comentarios.
- Propuestas de mejora: opinion firmada con nombre publico que el tenant
  dueno de la tesis acepta o rechaza; nunca entra sola en la tesis.
- Like a comentarios ajenos.

Nada de esto entra en valoracion, puerta de publicacion ni texto de tesis.
Las respuestas nunca llevan tenant ni user_id de otro usuario.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, case, delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app.core.i18n import current_language_is_english
from app.models import (
    CommunityProfile,
    Company,
    CompanyPost,
    ThesisCollection,
    ThesisCollectionItem,
    ThesisComment,
    ThesisCommentLike,
    ThesisFork,
    ThesisImprovementProposal,
    ThesisInvestorFollow,
    ThesisSocialNotification,
    ThesisSubscription,
    ThesisVersion,
    ThesisVote,
)
from app.services import thesis_comments as _comments
from app.services import thesis_votes as _votes
from app.services.community_demo_visibility import (
    demo_visible,
    not_demo_author,
    not_demo_body,
    not_demo_tenant,
    not_demo_title,
)
from app.services.thesis_social_copy import UNAVAILABLE, message, notice_title, public_alias
from app.services.thesis_votes import VoteError, votable_thesis

MAX_COLLECTIONS = 20
MAX_ITEMS_PER_COLLECTION = 100
MAX_SUBSCRIPTIONS = 100
MAX_FORKS_PER_DAY = 5
MAX_PROPOSALS_PER_DAY = 5
NOTIFICATION_WINDOW_DAYS = 30

_SECTION_RE = re.compile(r"^[a-z0-9_-]{1,80}$")


class SocialError(VoteError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _identity(db: Session) -> tuple[int, str]:
    try:
        return _votes._identity(db)
    except VoteError as exc:
        raise SocialError(exc.status_code, exc.detail) from exc


def _thesis(db: Session, ticker: str) -> ThesisVersion:
    thesis = votable_thesis(db, ticker)
    if thesis is None:
        raise SocialError(404, message("No hay tesis publicada.", "No thesis has been published."))
    return thesis


def _ticker_of(db: Session, company_id: int) -> str:
    company = db.get(Company, company_id, execution_options={"include_all_tenants": True})
    return company.ticker if company else ""


def _company_id_of_ticker(db: Session, ticker: str) -> int:
    """Empresa por ticker sin exigir tesis publicada hoy.

    Deshacer (quitar de una coleccion, dejar de seguir actualizaciones) no
    puede depender de que la tesis siga publicada: si el autor la retira,
    el seguidor quedaba atascado sin forma de salir. Solo la empresa tiene
    que existir; un ticker desconocido sigue siendo 404.
    """
    company = db.scalar(
        select(Company).where(func.upper(Company.ticker) == ticker.strip().upper())
        .execution_options(include_all_tenants=True)
    )
    if company is None:
        raise SocialError(404, message("No hay tesis publicada.", "No thesis has been published."))
    return company.id


def _clean_text(value: object, *, max_len: int, label: str, required: bool = True) -> str:
    if not isinstance(value, str):
        raise SocialError(422, message(f"{label} debe ser texto.", f"{label} must be text."))
    text = " ".join(value.split())
    if required and not text:
        raise SocialError(422, message(f"{label} no puede quedar en blanco.", f"{label} cannot be blank."))
    if len(text) > max_len:
        raise SocialError(422, message(
            f"{label}: máximo {max_len} caracteres.",
            f"{label}: up to {max_len} characters.",
        ))
    if _comments._EMAIL_RE.search(text) or _comments._IBAN_RE.search(text) \
            or _comments._PHONE_RE.search(text):
        raise SocialError(422, message(
            "No incluyas datos personales (correo, teléfono o IBAN).",
            "Do not include personal data (email, phone number or IBAN).",
        ))
    if _comments._PROMISE_RE.search(text):
        raise SocialError(422, message(
            "Comparte tu razonamiento sin prometer rentabilidad.",
            "Share your reasoning without promising returns.",
        ))
    return text


# ---------------------------------------------------------------- colecciones

def _collection_items(db: Session, ids: list[int]) -> dict[int, list[dict]]:
    """Carga los elementos y sus símbolos de una sola vez, sin exponer autores."""
    if not ids:
        return {}
    tenant_id, user_id = _identity(db)
    group, item = ThesisCollection, ThesisCollectionItem
    rows = db.execute(
        select(item.collection_id, item.company_id, Company.ticker, item.saved_version,
               item.thesis_version_id, item.created_at)
        .select_from(item)
        .join(group, group.id == item.collection_id)
        .outerjoin(Company, Company.id == item.company_id)
        .where(
            item.collection_id.in_(ids),
            item.tenant_id == group.tenant_id, item.user_id == group.user_id,
            ((group.tenant_id == tenant_id) & (group.user_id == user_id))
            | ((group.tenant_id != tenant_id) & (group.visibility == "public")),
        )
        .order_by(item.collection_id, item.created_at, item.id)
        .execution_options(include_all_tenants=True)
    )
    by_collection: dict[int, list[dict]] = {}
    for row in rows:
        by_collection.setdefault(row.collection_id, []).append({
            "company_id": row.company_id, "ticker": row.ticker or "",
            "saved_version": row.saved_version, "thesis_version_id": row.thesis_version_id,
            "created_at": row.created_at,
        })
    return by_collection


def _collection_out(
    db: Session, row: ThesisCollection, *, mine: bool, items: dict[int, list[dict]] | None = None,
) -> dict:
    if items is None:  # Respuesta de alta o edición de una sola colección.
        items = _collection_items(db, [row.id])
    return {
        "id": row.id,
        "name": row.name,
        "description": row.description,
        "visibility": row.visibility,
        "author": public_alias(row.author_username),
        "mine": mine,
        "items": items.get(row.id, []),
        "created_at": row.created_at,
    }


def _collection_real():
    """Colección real: ni autor/nombre/descripción de prueba ni tenant
    demo. Las colecciones públicas eran la única lista de Comunidad
    sin este filtro: una colección «[E2E] …» o de ``demo_*`` salía en
    la bandeja como actividad de un miembro más."""
    return and_(
        not_demo_author(ThesisCollection.author_username),
        not_demo_title(ThesisCollection.name),
        not_demo_title(ThesisCollection.description),
        not_demo_tenant(ThesisCollection.tenant_id),
    )


def _own_collections(db: Session, tenant_id: int, user_id: str,
                     *, visible_only: bool = False) -> list[ThesisCollection]:
    # visible_only para pintar (bandeja y «guardar en»): lo propio de
    # prueba tampoco se ve sin opt-in, como tus listas E2E. El conteo
    # del máximo sigue sobre todas, para no crear por encima del tope
    # con colecciones ocultas.
    return list(db.scalars(
        select(ThesisCollection)
        .where(ThesisCollection.tenant_id == tenant_id, ThesisCollection.user_id == user_id,
               *(_collection_real(),) if visible_only and not demo_visible() else ())
        .order_by(ThesisCollection.created_at, ThesisCollection.id)
        .execution_options(include_all_tenants=True)
    ).all())


def list_collections(db: Session) -> dict:
    tenant_id, user_id = _identity(db)
    mine = _own_collections(db, tenant_id, user_id, visible_only=True)
    # Sin opt-in, fuera demo/E2E antes del límite (si no, 20 colecciones
    # de prueba recientes tapaban las reales); con opt-in van etiquetadas
    # en la bandeja y detrás de las reales.
    public_rows = db.scalars(
        select(ThesisCollection)
        .where(ThesisCollection.visibility == "public",
               ThesisCollection.tenant_id != tenant_id,
               *(() if demo_visible() else (_collection_real(),)))
        .order_by(case((_collection_real(), 0), else_=1),
                  ThesisCollection.created_at.desc(), ThesisCollection.id.desc())
        .limit(20)
        .execution_options(include_all_tenants=True)
    ).all()
    items = _collection_items(db, [row.id for row in (*mine, *public_rows)])
    return {
        "collections": [_collection_out(db, row, mine=True, items=items) for row in mine],
        "public_collections": [_collection_out(db, row, mine=False, items=items) for row in public_rows],
    }


def create_collection(db: Session, name: object, description: object = "",
                      visibility: object = "private") -> dict:
    tenant_id, user_id = _identity(db)
    clean_name = _clean_text(name, max_len=80,
                             label=message("El nombre de la colección", "The collection name"))
    clean_desc = _clean_text(description or "", max_len=280,
                             label=message("La descripción", "The description"), required=False)
    if visibility not in ("private", "public"):
        raise SocialError(422, message("Visibilidad no válida.", "Invalid visibility setting."))
    if len(_own_collections(db, tenant_id, user_id)) >= MAX_COLLECTIONS:
        raise SocialError(429, message(
            f"Máximo {MAX_COLLECTIONS} colecciones.",
            f"Up to {MAX_COLLECTIONS} collections.",
        ))
    row = ThesisCollection(
        user_id=user_id, name=clean_name, description=clean_desc,
        visibility=visibility, author_username=db.info.get("username"),
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise SocialError(409, message(
            "Ya tienes una colección con ese nombre.",
            "You already have a collection with that name.",
        )) from None
    return _collection_out(db, row, mine=True)


def _own_collection(db: Session, collection_id: int, tenant_id: int, user_id: str) -> ThesisCollection:
    row = db.scalar(
        select(ThesisCollection).where(
            ThesisCollection.id == collection_id,
            ThesisCollection.tenant_id == tenant_id,
            ThesisCollection.user_id == user_id,
        ).execution_options(include_all_tenants=True)
    )
    if row is None:
        raise SocialError(404, message("Colección no encontrada.", "Collection not found."))
    return row


def delete_collection(db: Session, collection_id: int) -> dict:
    tenant_id, user_id = _identity(db)
    row = _own_collection(db, collection_id, tenant_id, user_id)
    db.execute(
        delete(ThesisCollectionItem)
        .where(ThesisCollectionItem.collection_id == row.id)
        .execution_options(include_all_tenants=True)
    )
    db.delete(row)
    db.commit()
    return {"deleted": True, "id": collection_id}


def add_to_collection(db: Session, ticker: str, collection_id: int) -> dict:
    tenant_id, user_id = _identity(db)
    collection = _own_collection(db, collection_id, tenant_id, user_id)
    thesis = _thesis(db, ticker)
    existing = db.scalar(
        select(ThesisCollectionItem).where(
            ThesisCollectionItem.collection_id == collection.id,
            ThesisCollectionItem.company_id == thesis.company_id,
        ).execution_options(include_all_tenants=True)
    )
    if existing is None:
        count = db.scalar(
            select(func.count(ThesisCollectionItem.id))
            .where(ThesisCollectionItem.collection_id == collection.id)
            .execution_options(include_all_tenants=True)
        ) or 0
        if count >= MAX_ITEMS_PER_COLLECTION:
            raise SocialError(429, message(
                f"Máximo {MAX_ITEMS_PER_COLLECTION} tesis por colección.",
                f"Up to {MAX_ITEMS_PER_COLLECTION} theses per collection.",
            ))
        db.add(ThesisCollectionItem(
            user_id=user_id, collection_id=collection.id, company_id=thesis.company_id,
            thesis_version_id=thesis.id, saved_version=thesis.version,
        ))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()  # carrera: ya estaba guardada, mismo resultado
    return _collection_out(db, collection, mine=True)


def remove_from_collection(db: Session, ticker: str, collection_id: int) -> dict:
    tenant_id, user_id = _identity(db)
    collection = _own_collection(db, collection_id, tenant_id, user_id)
    company_id = _company_id_of_ticker(db, ticker)
    db.execute(
        delete(ThesisCollectionItem).where(
            ThesisCollectionItem.collection_id == collection.id,
            ThesisCollectionItem.company_id == company_id,
        ).execution_options(include_all_tenants=True)
    )
    db.commit()
    return _collection_out(db, collection, mine=True)


# ------------------------------------------------------- suscripciones y avisos

def _subscription(db: Session, tenant_id: int, user_id: str, company_id: int):
    return db.scalar(
        select(ThesisSubscription).where(
            ThesisSubscription.tenant_id == tenant_id,
            ThesisSubscription.user_id == user_id,
            ThesisSubscription.company_id == company_id,
        ).execution_options(include_all_tenants=True)
    )


def subscribe(db: Session, ticker: str) -> dict:
    tenant_id, user_id = _identity(db)
    thesis = _thesis(db, ticker)
    if _subscription(db, tenant_id, user_id, thesis.company_id) is None:
        count = db.scalar(
            select(func.count(ThesisSubscription.id)).where(
                ThesisSubscription.tenant_id == tenant_id,
                ThesisSubscription.user_id == user_id,
            ).execution_options(include_all_tenants=True)
        ) or 0
        if count >= MAX_SUBSCRIPTIONS:
            raise SocialError(429, message(
                f"Puedes seguir hasta {MAX_SUBSCRIPTIONS} tesis.",
                f"You can follow up to {MAX_SUBSCRIPTIONS} theses.",
            ))
        db.add(ThesisSubscription(
            user_id=user_id, company_id=thesis.company_id,
            baseline_thesis_version_id=thesis.id, baseline_version=thesis.version,
            last_notified_thesis_version_id=thesis.id,
        ))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
    return {"subscribed": True, "ticker": _ticker_of(db, thesis.company_id),
            "version": thesis.version}


def unsubscribe(db: Session, ticker: str) -> dict:
    tenant_id, user_id = _identity(db)
    company_id = _company_id_of_ticker(db, ticker)
    db.execute(
        delete(ThesisSubscription).where(
            ThesisSubscription.tenant_id == tenant_id,
            ThesisSubscription.user_id == user_id,
            ThesisSubscription.company_id == company_id,
        ).execution_options(include_all_tenants=True)
    )
    db.commit()
    return {"subscribed": False, "ticker": _ticker_of(db, company_id)}


def _notify(db: Session, user_id: str, *, kind: str, dedup_key: str, title: str,
            company_id: int | None = None, thesis_version_id: int | None = None,
            known_keys: set[str] | None = None) -> None:
    """Añade el aviso si no existe; la restricción única resuelve las carreras."""
    if known_keys is not None:
        if dedup_key in known_keys:
            return
        known_keys.add(dedup_key)
    elif db.scalar(
        select(ThesisSocialNotification.id).where(
            ThesisSocialNotification.tenant_id == db.info.get("tenant_id"),
            ThesisSocialNotification.user_id == user_id,
            ThesisSocialNotification.dedup_key == dedup_key,
        ).execution_options(include_all_tenants=True)
    ) is not None:
        return
    db.add(ThesisSocialNotification(
        user_id=user_id, kind=kind, dedup_key=dedup_key, title=title[:200],
        body="", company_id=company_id, thesis_version_id=thesis_version_id,
    ))


def _known_notification_keys(db: Session, tenant_id: int, user_id: str, keys: list[str]) -> set[str]:
    known: set[str] = set()
    for start in range(0, len(keys), 500):
        known.update(db.scalars(
            select(ThesisSocialNotification.dedup_key).where(
                ThesisSocialNotification.tenant_id == tenant_id,
                ThesisSocialNotification.user_id == user_id,
                ThesisSocialNotification.dedup_key.in_(keys[start:start + 500]),
            ).execution_options(include_all_tenants=True)
        ))
    return known


def _notify_subscription_updates(db: Session, tenant_id: int, user_id: str, since: datetime) -> None:
    """Última novedad publicada de cada suscripción, sin cargar informes ni resúmenes."""
    sub, current = ThesisSubscription, ThesisVersion
    baseline, last = aliased(ThesisVersion), aliased(ThesisVersion)
    # El ancla de la suscripción fija tanto la empresa como el autor. Por
    # eso se exige que exista, incluso si hay otra tesis para el mismo ticker.
    # El último aviso solo adelanta el umbral si pertenece a esa misma línea.
    ranked = (
        select(
            sub.id.label("subscription_id"), current.id.label("version_id"), current.version,
            func.row_number().over(
                partition_by=sub.id, order_by=(current.version.desc(), current.id.desc()),
            ).label("position"),
        )
        .select_from(sub)
        .join(baseline, (baseline.id == sub.baseline_thesis_version_id)
              & (baseline.company_id == sub.company_id))
        .outerjoin(last, (last.id == sub.last_notified_thesis_version_id)
                   & (last.company_id == sub.company_id)
                   & last.tenant_id.is_not_distinct_from(baseline.tenant_id))
        .join(current, (current.company_id == sub.company_id)
              & current.tenant_id.is_not_distinct_from(baseline.tenant_id))
        .where(
            sub.tenant_id == tenant_id, sub.user_id == user_id,
            current.status == "published",
            current.version > baseline.version,
            last.id.is_(None) | (current.version > last.version),
            current.created_at >= since, current.created_at > sub.created_at,
        )
        .subquery()
    )
    updates = db.execute(
        select(sub, ranked.c.version_id, ranked.c.version, Company.ticker)
        .select_from(sub)
        .join(ranked, ranked.c.subscription_id == sub.id)
        .join(Company, Company.id == sub.company_id)
        .where(sub.tenant_id == tenant_id, sub.user_id == user_id, ranked.c.position == 1)
        .order_by(sub.id)
        .execution_options(include_all_tenants=True)
    ).all()
    if not updates:
        return
    keys = [f"thesis_update:{row.version_id}" for row in updates]
    known = _known_notification_keys(db, tenant_id, user_id, keys)
    for subscription, version_id, version, ticker in updates:
        _notify(
            db, user_id, kind="thesis_update", dedup_key=f"thesis_update:{version_id}",
            title=notice_title("thesis_update", ticker, version=version),
            company_id=subscription.company_id, thesis_version_id=version_id, known_keys=known,
        )
        subscription.last_notified_thesis_version_id = version_id


def _published_comments():
    return (
        select(ThesisComment)
        .join(ThesisVersion, ThesisVersion.id == ThesisComment.thesis_version_id)
        .where(ThesisComment.status == "visible", ThesisVersion.status == "published",
               ThesisVersion.company_id == ThesisComment.company_id,
               # Un aviso viejo sobre un comentario demo/E2E se retira
               # como no disponible sin opt-in, no se reenseña.
               *(() if demo_visible() else (
                   not_demo_author(ThesisComment.author_username),
                   not_demo_body(ThesisComment.body))))
    )


def _source_ids(rows: Sequence[ThesisSocialNotification], kind: str) -> list[int]:
    """Solo claves canónicas de avisos que no se han anonimizado."""
    ids = []
    suffix = ":(?:accepted|rejected)" if kind == "proposal_decided" else ""
    pattern = re.compile(re.escape(kind) + r":([1-9][0-9]{0,9})" + suffix)
    for row in rows:
        if row.kind != kind or row.title in UNAVAILABLE:
            continue
        match = pattern.fullmatch(row.dedup_key)
        if match and int(match[1]) <= 2_147_483_647:
            ids.append(int(match[1]))
    return ids


def _notified_comments(
    db: Session, rows: Sequence[ThesisSocialNotification],
) -> dict[str, ThesisComment]:
    ids = _source_ids(rows, "author_comment")
    if not ids:
        return {}
    comments = db.scalars(
        _published_comments().where(ThesisComment.id.in_(ids))
        .execution_options(include_all_tenants=True, populate_existing=True)
    )
    return {f"author_comment:{comment.id}": comment for comment in comments}


def _forum_replies(tenant_id: int, user_id: str):
    parent = aliased(CompanyPost)
    return (
        select(CompanyPost)
        .join(parent, CompanyPost.reply_to_id == parent.id)
        .where(parent.tenant_id == tenant_id, parent.user_id == user_id,
               parent.company_id == CompanyPost.company_id, CompanyPost.status == "visible",
               ~((CompanyPost.tenant_id == tenant_id) & (CompanyPost.user_id == user_id)),
               *(() if demo_visible() else (
                   not_demo_author(CompanyPost.author_username),
                   not_demo_body(CompanyPost.body))))
    )


def _published_proposals():
    proposal = ThesisImprovementProposal
    return (
        select(proposal)
        .join(ThesisVersion, ThesisVersion.id == proposal.thesis_version_id)
        .where(ThesisVersion.status == "published",
               ThesisVersion.company_id == proposal.company_id,
               ThesisVersion.tenant_id == proposal.target_tenant_id)
    )


def _incoming_proposals(tenant_id: int):
    return _published_proposals().where(
        ThesisImprovementProposal.target_tenant_id == tenant_id,
        ThesisImprovementProposal.tenant_id != tenant_id,
    )


def _decided_proposals(tenant_id: int, user_id: str):
    return _published_proposals().where(
        ThesisImprovementProposal.tenant_id == tenant_id,
        ThesisImprovementProposal.user_id == user_id,
        ThesisImprovementProposal.status.in_(("accepted", "rejected")),
        ThesisImprovementProposal.decided_at.is_not(None),
    )


def _notified_posts_and_proposals(
    db: Session, rows: Sequence[ThesisSocialNotification], tenant_id: int, user_id: str,
) -> tuple[dict[str, CompanyPost], dict[str, ThesisImprovementProposal]]:
    # Validar la misma relación que generó el aviso. Una consulta por tipo
    # presente en la página, nunca acceso por id sin comprobar el destinatario.
    posts, proposals = {}, {}
    for kind, query in (
        ("forum_reply", _forum_replies(tenant_id, user_id)),
        ("author_forum_post", select(CompanyPost).where(
            CompanyPost.status == "visible",
            *(() if demo_visible() else (
                not_demo_author(CompanyPost.author_username),
                not_demo_body(CompanyPost.body))))),
    ):
        ids = _source_ids(rows, kind)
        if ids:
            for post in db.scalars(query.where(CompanyPost.id.in_(ids))
                                   .execution_options(include_all_tenants=True, populate_existing=True)):
                posts[f"{kind}:{post.id}"] = post
    for kind, query in (
        ("proposal_received", _incoming_proposals(tenant_id)),
        ("proposal_decided", _decided_proposals(tenant_id, user_id)),
    ):
        ids = _source_ids(rows, kind)
        if ids:
            for proposal in db.scalars(query.where(ThesisImprovementProposal.id.in_(ids))
                                       .execution_options(include_all_tenants=True, populate_existing=True)):
                suffix = f":{proposal.status}" if kind == "proposal_decided" else ""
                proposals[f"{kind}:{proposal.id}{suffix}"] = proposal
    return posts, proposals


def _follow_activity(
    db: Session, tenant_id: int, user_id: str, since: datetime,
    source: type[ThesisVersion] | type[ThesisComment] | type[CompanyPost],
):
    """Hasta diez novedades de cada autor, sin cargar los textos en la bandeja."""
    follow = ThesisInvestorFollow
    statement = (
        select(
            follow.id.label("follow_id"), source.id.label("source_id"), source.company_id,
            Company.ticker, func.row_number().over(
                partition_by=follow.id, order_by=(source.created_at.desc(), source.id.desc()),
            ).label("position"),
        )
        .select_from(follow)
        .where(
            follow.tenant_id == tenant_id, follow.user_id == user_id,
            source.created_at >= since, source.created_at >= follow.created_at,
        )
    )
    if source is ThesisVersion:
        # El perfil ha de estar abierto y corresponder a la cuenta seguida.
        statement = (
            statement.join(CommunityProfile,
                           (CommunityProfile.tenant_id == follow.followed_tenant_id)
                           & (CommunityProfile.user_id == follow.followed_user_id))
            .join(ThesisVersion, ThesisVersion.tenant_id == follow.followed_tenant_id)
            .where(CommunityProfile.profile_public.is_(True),
                   CommunityProfile.username.not_like("~%"), ThesisVersion.status == "published",
                   *(() if demo_visible() else (
                       not_demo_author(CommunityProfile.username),)))
            .add_columns(CommunityProfile.username.label("author"), ThesisVersion.version,
                         ThesisVersion.id.label("thesis_version_id"))
        )
    else:
        # El perfil es opcional para los comentarios y mensajes públicos.
        statement = (
            statement.join(source, (source.tenant_id == follow.followed_tenant_id)
                           & (source.user_id == follow.followed_user_id))
            .where(source.status == "visible",
                   *(() if demo_visible() else (
                       not_demo_author(source.author_username),
                       not_demo_body(source.body))))
            .add_columns(source.author_username.label("author"))
        )
        if source is ThesisComment:
            statement = (
                statement.join(ThesisVersion, ThesisVersion.id == ThesisComment.thesis_version_id)
                .where(ThesisVersion.status == "published",
                       ThesisVersion.company_id == ThesisComment.company_id)
                .add_columns(ThesisComment.thesis_version_id)
            )
    ranked = statement.join(Company, Company.id == source.company_id).subquery()
    return db.execute(
        select(ranked).where(ranked.c.position <= 10)
        .order_by(ranked.c.follow_id, ranked.c.position)
        .execution_options(include_all_tenants=True)
    )


def _known_activity_keys(db: Session, tenant_id: int, user_id: str, keys: list[str]) -> set[str]:
    """La misma respuesta ya pudo notificarse por seguimiento o por el hilo."""
    other_kind = {"forum_reply": "author_forum_post", "author_forum_post": "forum_reply"}
    aliases = {}
    for key in keys:
        kind, _, source_id = key.partition(":")
        if kind in other_kind:
            aliases[key] = f"{other_kind[kind]}:{source_id}"
    known = _known_notification_keys(db, tenant_id, user_id, [*keys, *aliases.values()])
    known.update(key for key, alias in aliases.items() if alias in known)
    return known


def _notify_follow_activity(
    db: Session, tenant_id: int, user_id: str, since: datetime, reply_ids: set[int],
) -> None:
    if db.scalar(
        select(ThesisInvestorFollow.id).where(
            ThesisInvestorFollow.tenant_id == tenant_id, ThesisInvestorFollow.user_id == user_id,
        ).limit(1).execution_options(include_all_tenants=True)
    ) is None:
        return

    # Conservar el orden por seguimiento y tipo y la misma clave de deduplicación.
    by_follow: dict[int, list[dict]] = {}
    for kind, source in (
        ("author_thesis", ThesisVersion), ("author_comment", ThesisComment), ("author_forum_post", CompanyPost),
    ):
        for row in _follow_activity(db, tenant_id, user_id, since, source):
            # Para un aviso nuevo, «te respondió» aporta más que «publicó».
            if source is CompanyPost and row.source_id in reply_ids:
                continue
            by_follow.setdefault(row.follow_id, []).append({
                "kind": kind, "dedup_key": f"{kind}:{row.source_id}",
                "title": notice_title(kind, row.ticker, author=row.author, version=getattr(row, "version", None)),
                "company_id": row.company_id, "thesis_version_id": getattr(row, "thesis_version_id", None),
            })
    keys = [item["dedup_key"] for group in by_follow.values() for item in group]
    known = _known_activity_keys(db, tenant_id, user_id, keys)
    for follow_id in sorted(by_follow):
        for item in by_follow[follow_id]:
            _notify(db, user_id, known_keys=known, **item)


def _materialize_notifications(db: Session, tenant_id: int, user_id: str) -> None:
    """Genera los avisos pendientes del destinatario al leer su bandeja.

    Solo hechos publicos o propios: versiones PUBLICADAS posteriores a la
    suscripcion, comentarios visibles de autores seguidos (desde que se les
    sigue), tesis publicadas de inversores seguidos con el perfil abierto
    (solo empresa y version, como en su perfil: nunca el resumen ni la
    cartera), propuestas dirigidas a mi tenant y decisiones sobre las mias.
    """
    since = _now() - timedelta(days=NOTIFICATION_WINDOW_DAYS)
    _notify_subscription_updates(db, tenant_id, user_id, since)

    # Mantener el límite de respuestas sin perder las publicaciones de
    # autores seguidos que queden fuera de esta ventana. No leer el cuerpo.
    replies = db.execute(
        _forum_replies(tenant_id, user_id)
        .with_only_columns(CompanyPost.id, CompanyPost.author_username, CompanyPost.company_id, Company.ticker)
        .join(Company, Company.id == CompanyPost.company_id)
        .where(CompanyPost.created_at >= since)
        .order_by(CompanyPost.created_at.desc(), CompanyPost.id.desc())
        .limit(20)
        .execution_options(include_all_tenants=True)
    ).all()
    _notify_follow_activity(db, tenant_id, user_id, since, {reply.id for reply in replies})
    known = _known_activity_keys(db, tenant_id, user_id, [f"forum_reply:{reply.id}" for reply in replies])
    for reply in replies:
        _notify(
            db, user_id, kind="forum_reply", known_keys=known,
            dedup_key=f"forum_reply:{reply.id}",
            title=notice_title("forum_reply", reply.ticker, author=reply.author_username),
            company_id=reply.company_id,
        )

    incoming = db.scalars(
        _incoming_proposals(tenant_id).where(ThesisImprovementProposal.created_at >= since)
        .order_by(ThesisImprovementProposal.created_at.desc())
        .limit(20)
        .execution_options(include_all_tenants=True)
    ).all()
    for proposal in incoming:
        ticker = _ticker_of(db, proposal.company_id)
        _notify(
            db, user_id, kind="proposal_received",
            dedup_key=f"proposal_received:{proposal.id}",
            title=notice_title("proposal_received", ticker),
            company_id=proposal.company_id,
            thesis_version_id=proposal.thesis_version_id,
        )

    decided = db.scalars(
        _decided_proposals(tenant_id, user_id).where(ThesisImprovementProposal.decided_at >= since)
        .order_by(ThesisImprovementProposal.decided_at.desc())
        .limit(20)
        .execution_options(include_all_tenants=True)
    ).all()
    for proposal in decided:
        ticker = _ticker_of(db, proposal.company_id)
        _notify(
            db, user_id, kind="proposal_decided",
            dedup_key=f"proposal_decided:{proposal.id}:{proposal.status}",
            title=notice_title("proposal_decided", ticker, status=proposal.status),
            company_id=proposal.company_id, thesis_version_id=proposal.thesis_version_id,
        )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()  # otra lectura simultanea ya materializo los mismos avisos


def list_notifications(db: Session) -> dict:
    tenant_id, user_id = _identity(db)
    _materialize_notifications(db, tenant_id, user_id)
    rows = db.scalars(
        select(ThesisSocialNotification)
        .where(ThesisSocialNotification.tenant_id == tenant_id,
               ThesisSocialNotification.user_id == user_id)
        .order_by(ThesisSocialNotification.created_at.desc(), ThesisSocialNotification.id.desc())
        .limit(50)
        .execution_options(include_all_tenants=True)
    ).all()
    unread = db.scalar(
        select(func.count(ThesisSocialNotification.id)).where(
            ThesisSocialNotification.tenant_id == tenant_id,
            ThesisSocialNotification.user_id == user_id,
            ThesisSocialNotification.read_at.is_(None),
        ).execution_options(include_all_tenants=True)
    ) or 0
    notifications = []
    scrubbed = False
    english = current_language_is_english()
    comments = _notified_comments(db, rows)
    posts, proposals = _notified_posts_and_proposals(db, rows, tenant_id, user_id)
    version_ids = {row.thesis_version_id for row in rows
                   if row.kind in ("author_thesis", "thesis_update") and row.thesis_version_id is not None}
    versions = {
        version.id: version for version in db.execute(
            select(ThesisVersion.id, ThesisVersion.company_id, ThesisVersion.tenant_id, ThesisVersion.version)
            .where(ThesisVersion.id.in_(version_ids), ThesisVersion.status == "published")
            .execution_options(include_all_tenants=True)
        )
    } if version_ids else {}
    company_ids = {row.company_id for row in rows if row.company_id is not None}
    symbols = {
        company_id: ticker for company_id, ticker in db.execute(
            select(Company.id, Company.ticker).where(Company.id.in_(company_ids))
            .execution_options(include_all_tenants=True)
        )
    } if company_ids else {}
    for row in rows:
        title, body = row.title, row.body
        ticker = symbols.get(row.company_id, "") if row.company_id else None
        # Solo hechos comprobados abajo. Nunca extraer el alias de un texto
        # antiguo, ni traducir el comentario o la nota del usuario.
        display = None
        forum_post_id = None
        if row.kind in ("thesis_update", "author_thesis"):
            # El resumen vive en el lector, no en una notificación persistida.
            # ON DELETE SET NULL también rompe el vínculo con el autor.
            body = ""
            if row.thesis_version_id is None:
                title = "Una tesis que seguías ya no está publicada"
        if row.kind == "author_comment":
            comment = comments.get(row.dedup_key)
            # El autor puede borrar y volver a comentar en la misma fila.
            # El mensaje nuevo no pertenece a la notificación anterior.
            if (comment is None or comment.company_id != row.company_id
                    or comment.thesis_version_id != row.thesis_version_id
                    or _aware(comment.created_at) > _aware(row.created_at)):
                title, body = "Un comentario que seguías ya no está disponible", ""
            else:
                body = comment.body[:500]
                if ticker:
                    title = notice_title(row.kind, ticker, author=comment.author_username)
                    display = notice_title(row.kind, ticker, author=comment.author_username, english=english)
        elif row.kind in ("forum_reply", "author_forum_post"):
            post = posts.get(row.dedup_key)
            if (post is None or post.company_id != row.company_id
                    or _aware(post.created_at) > _aware(row.created_at)):
                title, body = "Un mensaje del foro ya no está disponible", ""
            else:
                body = post.body[:500]
                if ticker:
                    forum_post_id = post.id
                    title = notice_title(row.kind, ticker, author=post.author_username)
                    display = notice_title(row.kind, ticker, author=post.author_username, english=english)
        elif row.kind in ("thesis_update", "author_thesis") \
                and row.thesis_version_id is not None:
            version = versions.get(row.thesis_version_id)
            if version is None or version.company_id != row.company_id:
                title, body = "Una tesis que seguías ya no está publicada", ""
            elif row.kind == "author_thesis":
                # El titulo lleva el @usuario del autor: si cerro su perfil
                # publico, el aviso no puede seguir nombrándolo.
                profile = db.scalar(
                    select(CommunityProfile).where(
                        CommunityProfile.tenant_id == version.tenant_id,
                        CommunityProfile.profile_public.is_(True),
                        CommunityProfile.username.not_like("~%"),
                    ).execution_options(include_all_tenants=True))
                # Un alias más corto no confirma el anterior (@ana ≠ @ana_123).
                if profile is None or not title.startswith(f"@{profile.username} "):
                    title, body = "Una tesis que seguías ya no está publicada", ""
                elif ticker:
                    display = notice_title(row.kind, ticker, author=profile.username,
                                           version=version.version, english=english)
            elif ticker:
                display = notice_title(row.kind, ticker, version=version.version, english=english)
        elif row.kind in ("proposal_received", "proposal_decided"):
            proposal = proposals.get(row.dedup_key)
            decided = row.kind == "proposal_decided"
            if (proposal is None or proposal.company_id != row.company_id
                    or proposal.thesis_version_id != row.thesis_version_id
                    or _aware(proposal.created_at) > _aware(row.created_at)
                    or (decided and _aware(proposal.decided_at) > _aware(row.created_at))):
                title, body = "Una propuesta ya no está disponible", ""
            else:
                body = (proposal.decision_note or proposal.title)[:500] if decided else proposal.title[:500]
                if ticker:
                    display = notice_title(row.kind, ticker, status=proposal.status, english=english)
        # Los textos de terceros viven en la fuente, no en la bandeja.
        stored_body = "" if row.kind in (
            "author_comment", "author_forum_post", "forum_reply", "proposal_received", "proposal_decided",
        ) else body
        if (title, stored_body) != (row.title, row.body):
            # Purga tambien la copia persistida: enmascarar solo al leer
            # dejaba el texto moderado/borrado en DB, export y backups.
            row.title, row.body = title, stored_body
            scrubbed = True
        # Un aviso ya retirado no recupera datos aunque vuelva a abrirse el perfil.
        unavailable = title in UNAVAILABLE
        if unavailable:
            display = UNAVAILABLE[title] if english else title
        # Un título retirado no debe seguir abriendo la ficha o la tesis
        # del lector. Conservar en base la relación para deduplicar.
        notifications.append({
            "id": row.id, "kind": row.kind, "title": display or title, "body": body,
            "ticker": None if unavailable else ticker,
            "forum_post_id": None if unavailable else forum_post_id,
            "thesis_version_id": None if unavailable else row.thesis_version_id,
            "read": row.read_at is not None, "created_at": row.created_at,
        })
    if scrubbed:
        db.commit()
    return {"unread": int(unread), "notifications": notifications}


def mark_notifications_read(db: Session, notification_id: int | None = None) -> dict:
    tenant_id, user_id = _identity(db)
    stmt = select(ThesisSocialNotification).where(
        ThesisSocialNotification.tenant_id == tenant_id,
        ThesisSocialNotification.user_id == user_id,
        ThesisSocialNotification.read_at.is_(None),
    )
    if notification_id is not None:
        stmt = stmt.where(ThesisSocialNotification.id == notification_id)
    rows = db.scalars(stmt.execution_options(include_all_tenants=True)).all()
    for row in rows:
        row.read_at = _now()
    db.commit()
    return {"marked_read": len(rows)}


# ------------------------------------------------------------------------ fork

def fork_thesis(db: Session, ticker: str) -> dict:
    tenant_id, user_id = _identity(db)
    source = _thesis(db, ticker)
    existing = db.scalar(
        select(ThesisFork).where(
            ThesisFork.tenant_id == tenant_id, ThesisFork.user_id == user_id,
            ThesisFork.source_thesis_version_id == source.id,
        ).execution_options(include_all_tenants=True)
    )
    if existing is not None:
        return {"forked": True, "already": True, "ticker": _ticker_of(db, source.company_id),
                "source_version": existing.source_version,
                "fork_thesis_version_id": existing.fork_thesis_version_id}
    since = _now() - timedelta(days=1)
    today = db.scalar(
        select(func.count(ThesisFork.id)).where(
            ThesisFork.tenant_id == tenant_id, ThesisFork.user_id == user_id,
            ThesisFork.created_at >= since,
        ).execution_options(include_all_tenants=True)
    ) or 0
    if today >= MAX_FORKS_PER_DAY:
        raise SocialError(429, message(
            "Has alcanzado el límite diario de copias de tesis.",
            "You have reached the daily limit for copying theses.",
        ))
    own_max = db.scalar(
        select(func.max(ThesisVersion.version)).where(
            ThesisVersion.tenant_id == tenant_id,
            ThesisVersion.company_id == source.company_id,
        ).execution_options(include_all_tenants=True)
    ) or 0
    symbol = _ticker_of(db, source.company_id)
    note = message(
        f"> Copia de la tesis publicada v{source.version} de {symbol}. Es tu borrador sin publicar. "
        "Revísalo y vuelve a generarlo antes de publicar.\n\n",
        f"> Copy of the published {symbol} thesis (v{source.version}). This is your unpublished draft. "
        "Review and regenerate it before publishing.\n\n",
    )
    draft = ThesisVersion(
        company_id=source.company_id, version=int(own_max) + 1, status="draft",
        thesis_markdown=note + (source.thesis_markdown or ""),
        executive_summary=source.executive_summary, rating=source.rating,
        current_price=source.current_price, bear_value=source.bear_value,
        base_value=source.base_value, bull_value=source.bull_value,
        expected_value=source.expected_value, margin_of_safety=source.margin_of_safety,
        data_confidence_score=source.data_confidence_score,
        source_coverage_score=source.source_coverage_score,
        red_team_score=source.red_team_score,
        valuation_risk_score=source.valuation_risk_score,
        hypothesis=source.hypothesis, catalysts=source.catalysts,
        invalidation_criteria=source.invalidation_criteria,
        invalidation_rules=source.invalidation_rules,
        scenario_probabilities=source.scenario_probabilities,
        narrative_sections=source.narrative_sections,
        valuation_basis=source.valuation_basis,
    )
    db.add(draft)
    db.flush()
    db.add(ThesisFork(
        user_id=user_id, company_id=source.company_id,
        source_thesis_version_id=source.id, source_version=source.version,
        fork_thesis_version_id=draft.id,
    ))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise SocialError(409, message(
            "Ya tienes una copia de esta versión.",
            "You already have a copy of this version.",
        )) from None
    return {"forked": True, "already": False, "ticker": _ticker_of(db, source.company_id),
            "source_version": source.version, "fork_thesis_version_id": draft.id,
            "fork_version": draft.version, "status": "draft"}


# ------------------------------------------------------------------ propuestas

def _proposal_out(row: ThesisImprovementProposal, *, mine: bool, can_decide: bool) -> dict:
    return {
        "id": row.id, "author": public_alias(row.author_username) or message("Inversor", "Investor"),
        "title": row.title, "body": row.body,
        "section_key": row.section_key, "status": row.status,
        "decision_note": row.decision_note, "mine": mine, "can_decide": can_decide,
        "created_at": row.created_at, "decided_at": row.decided_at,
    }


def create_proposal(db: Session, ticker: str, title: object, body: object,
                    section_key: object = None) -> dict:
    tenant_id, user_id = _identity(db)
    if not db.info.get("username"):
        raise SocialError(403, message(
            "Elige un nombre de usuario para proponer mejoras.",
            "Choose a username to suggest improvements.",
        ))
    clean_title = _clean_text(title, max_len=120,
                              label=message("El título de la propuesta", "The proposal title"))
    clean_body = _clean_text(body, max_len=2000, label=message("La propuesta", "The proposal"))
    clean_section = None
    if section_key:
        if not isinstance(section_key, str) or not _SECTION_RE.match(section_key):
            raise SocialError(422, message("Sección no válida.", "Invalid section."))
        clean_section = section_key
    thesis = _thesis(db, ticker)
    if thesis.tenant_id is None:
        raise SocialError(409, message(
            "Esta tesis no tiene un autor que pueda recibir propuestas.",
            "This thesis has no author who can receive proposals.",
        ))
    pending = db.scalar(
        select(ThesisImprovementProposal.id).where(
            ThesisImprovementProposal.tenant_id == tenant_id,
            ThesisImprovementProposal.user_id == user_id,
            ThesisImprovementProposal.thesis_version_id == thesis.id,
            ThesisImprovementProposal.status == "pending",
        ).execution_options(include_all_tenants=True)
    )
    if pending is not None:
        raise SocialError(409, message(
            "Ya tienes una propuesta pendiente en esta versión.",
            "You already have a pending proposal for this version.",
        ))
    since = _now() - timedelta(days=1)
    today = db.scalar(
        select(func.count(ThesisImprovementProposal.id)).where(
            ThesisImprovementProposal.tenant_id == tenant_id,
            ThesisImprovementProposal.user_id == user_id,
            ThesisImprovementProposal.created_at >= since,
        ).execution_options(include_all_tenants=True)
    ) or 0
    if today >= MAX_PROPOSALS_PER_DAY:
        raise SocialError(429, message(
            "Has alcanzado el límite diario de propuestas.",
            "You have reached the daily proposal limit.",
        ))
    row = ThesisImprovementProposal(
        user_id=user_id, author_username=db.info.get("username"),
        company_id=thesis.company_id, thesis_version_id=thesis.id,
        target_tenant_id=thesis.tenant_id, title=clean_title, body=clean_body,
        section_key=clean_section,
    )
    db.add(row)
    db.commit()
    return _proposal_out(row, mine=True, can_decide=thesis.tenant_id == tenant_id)


def decide_proposal(db: Session, proposal_id: int, action: object, note: object = "") -> dict:
    tenant_id, _user_id = _identity(db)
    if action not in ("accept", "reject"):
        raise SocialError(422, message("Acción no válida.", "Invalid action."))
    clean_note = _clean_text(note or "", max_len=500, label=message("La nota", "The note"), required=False)
    row = db.get(ThesisImprovementProposal, proposal_id,
                 execution_options={"include_all_tenants": True})
    # Solo el tenant dueno de la tesis decide; para el resto no existe.
    if row is None or row.target_tenant_id != tenant_id:
        raise SocialError(404, message("Propuesta no encontrada.", "Proposal not found."))
    if row.status != "pending":
        raise SocialError(409, message(
            "Esta propuesta ya tiene una decisión.",
            "A decision has already been made on this proposal.",
        ))
    row.status = "accepted" if action == "accept" else "rejected"
    row.decision_note = clean_note
    row.decided_at = _now()
    db.commit()
    return _proposal_out(row, mine=row.tenant_id == tenant_id, can_decide=True)


def _proposals_for(db: Session, thesis: ThesisVersion, tenant_id: int, user_id: str) -> list[dict]:
    rows = db.scalars(
        select(ThesisImprovementProposal)
        # El límite es por lector. No cargar mensajes ajenos que además
        # desplazarían sus propias propuestas en una tesis muy concurrida.
        .where(
            ThesisImprovementProposal.thesis_version_id == thesis.id,
            (ThesisImprovementProposal.target_tenant_id == tenant_id)
            | ((ThesisImprovementProposal.tenant_id == tenant_id)
               & (ThesisImprovementProposal.user_id == user_id)),
        )
        .order_by(ThesisImprovementProposal.created_at.desc(), ThesisImprovementProposal.id.desc())
        .limit(50)
        .execution_options(include_all_tenants=True)
    ).all()
    out = []
    for row in rows:
        mine = row.tenant_id == tenant_id and row.user_id == user_id
        can_decide = row.target_tenant_id == tenant_id
        # Privacidad: una propuesta solo la ven su autor y el dueno de la tesis.
        if mine or can_decide:
            out.append(_proposal_out(row, mine=mine, can_decide=can_decide))
    return out


# ----------------------------------------------------------------------- likes

def toggle_comment_like(db: Session, comment_id: int) -> dict:
    tenant_id, user_id = _identity(db)
    comment = db.get(ThesisComment, comment_id, execution_options={"include_all_tenants": True})
    mine = comment is not None and comment.tenant_id == tenant_id and comment.user_id == user_id
    if comment is None or comment.status == "removed" or (comment.status == "hidden" and not mine):
        raise SocialError(404, message("Comentario no encontrado.", "Comment not found."))
    if mine:
        raise SocialError(422, message(
            "No puedes marcar «Me gusta» en tu propio comentario.",
            "You cannot like your own comment.",
        ))
    existing = db.scalar(
        select(ThesisCommentLike).where(
            ThesisCommentLike.comment_id == comment_id,
            ThesisCommentLike.tenant_id == tenant_id,
            ThesisCommentLike.user_id == user_id,
        ).execution_options(include_all_tenants=True)
    )
    if existing is not None:
        db.delete(existing)
        liked = False
    else:
        db.add(ThesisCommentLike(user_id=user_id, comment_id=comment_id))
        liked = True
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        liked = True
    count = db.scalar(
        select(func.count(ThesisCommentLike.id))
        .where(ThesisCommentLike.comment_id == comment_id)
        .execution_options(include_all_tenants=True)
    ) or 0
    return {"comment_id": comment_id, "liked": liked, "like_count": int(count)}


# ------------------------------------------------------------- estado e historial

def social_state(db: Session, ticker: str) -> dict:
    tenant_id, user_id = _identity(db)
    thesis = _thesis(db, ticker)
    collections = []
    for row in _own_collections(db, tenant_id, user_id, visible_only=True):
        contains = db.scalar(
            select(ThesisCollectionItem.id).where(
                ThesisCollectionItem.collection_id == row.id,
                ThesisCollectionItem.company_id == thesis.company_id,
            ).execution_options(include_all_tenants=True)
        ) is not None
        collections.append({"id": row.id, "name": row.name,
                            "visibility": row.visibility, "contains": contains})
    fork = db.scalar(
        select(ThesisFork).where(
            ThesisFork.tenant_id == tenant_id, ThesisFork.user_id == user_id,
            ThesisFork.source_thesis_version_id == thesis.id,
        ).execution_options(include_all_tenants=True)
    )
    # Historial social: versiones publicadas del mismo linaje (tenant dueno)
    # con su actividad social por version. El historial completo de
    # versiones/diffs sigue en GET /{ticker}/history.
    versions = db.scalars(
        select(ThesisVersion)
        .where(ThesisVersion.company_id == thesis.company_id,
               ThesisVersion.tenant_id == thesis.tenant_id,
               ThesisVersion.status == "published")
        .order_by(ThesisVersion.version.desc(), ThesisVersion.id.desc())
        .limit(10)
        .execution_options(include_all_tenants=True)
    ).all()
    history = []
    for version in versions:
        votes = db.scalar(select(func.count(ThesisVote.id))
                          .where(ThesisVote.thesis_version_id == version.id)
                          .execution_options(include_all_tenants=True)) or 0
        comments = db.scalar(select(func.count(ThesisComment.id))
                             .where(ThesisComment.thesis_version_id == version.id,
                                    ThesisComment.status == "visible",
                                    not_demo_author(ThesisComment.author_username),
                                    not_demo_body(ThesisComment.body))
                             .execution_options(include_all_tenants=True)) or 0
        forks = db.scalar(select(func.count(ThesisFork.id))
                          .where(ThesisFork.source_thesis_version_id == version.id)
                          .execution_options(include_all_tenants=True)) or 0
        proposals = db.scalar(select(func.count(ThesisImprovementProposal.id))
                              .where(ThesisImprovementProposal.thesis_version_id == version.id)
                              .execution_options(include_all_tenants=True)) or 0
        history.append({
            "thesis_version_id": version.id, "version": version.version,
            "rating": version.rating, "created_at": version.created_at,
            "votes": int(votes), "comments": int(comments),
            "forks": int(forks), "proposals": int(proposals),
            "current": version.id == thesis.id,
        })
    return {
        "ticker": _ticker_of(db, thesis.company_id),
        "thesis_version_id": thesis.id,
        "version": thesis.version,
        "subscribed": _subscription(db, tenant_id, user_id, thesis.company_id) is not None,
        "collections": collections,
        "fork": ({"fork_thesis_version_id": fork.fork_thesis_version_id,
                  "source_version": fork.source_version} if fork else None),
        "proposals": _proposals_for(db, thesis, tenant_id, user_id),
        "history": history,
    }


def social_overview(db: Session) -> dict:
    """Bandeja de Comunidad: avisos, colecciones y tesis seguidas."""
    tenant_id, user_id = _identity(db)
    collections = list_collections(db)
    # list_notifications puede hacer commit. Proyectar los datos evita que
    # SQLAlchemy refresque después una suscripción y una empresa por fila.
    subs = db.execute(
        select(ThesisSubscription.company_id, Company.ticker,
               ThesisSubscription.baseline_version, ThesisSubscription.created_at)
        .outerjoin(Company, Company.id == ThesisSubscription.company_id)
        .where(ThesisSubscription.tenant_id == tenant_id,
               ThesisSubscription.user_id == user_id)
        .order_by(ThesisSubscription.created_at.desc())
        .execution_options(include_all_tenants=True)
    ).all()
    return {
        **collections,
        **list_notifications(db),
        "subscriptions": [
            {"ticker": sub.ticker or "", "company_id": sub.company_id,
             "baseline_version": sub.baseline_version, "created_at": sub.created_at}
            for sub in subs
        ],
    }
