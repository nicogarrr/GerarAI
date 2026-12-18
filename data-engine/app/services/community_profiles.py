"""Perfil inversor opt-in, seguir inversor y copiar cartera pública.

Privacidad por defecto: sin fila en ``community_profiles`` no hay perfil, y
con fila ambos interruptores nacen apagados. ``profile_public`` abre la
página del inversor (tesis publicadas de su tenant y listas de comunidad
enlazadas); ``portfolio_public`` abre además su cartera en vivo reducida a
símbolos y pesos en porcentaje — nunca importes, cantidades, costes ni la
identidad de cuenta. Cada lectura comprueba el interruptor en esa misma
petición: apagarlo cierra el perfil o la cartera al instante, y un perfil
privado responde el mismo 404 que uno inexistente.

Seguir reutiliza la tabla y los topes del seguimiento desde comentarios
(50 activos, 20 altas al día); aquí el ancla es el username del perfil
público en vez de un comentario. Copiar una cartera pública añade sus
símbolos a la watchlist de quien copia y devuelve los pesos objetivo para
replicarla a mano: nunca crea posiciones ni órdenes, automáticas o no.
"""
from __future__ import annotations

import re
import secrets
from datetime import timedelta

from sqlalchemy import and_, case, delete, func, select, tuple_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    CommunityProfile,
    Company,
    CompanyPost,
    SharedList,
    ThesisCollection,
    ThesisComment,
    ThesisImprovementProposal,
    ThesisInvestorFollow,
    ThesisInvestorFollowEvent,
    ThesisVersion,
    WatchItem,
)
from app.models.community_thesis import (
    CommunityThesisComment,
    CommunityThesisLike,
    CommunityThesisPublication,
)
from app.services import shared_lists
from app.services import thesis_comments as community
from app.services.community_demo_visibility import (
    demo_visible,
    is_demo_author,
    is_demo_tenant,
    not_demo_author,
    not_demo_tenant,
    not_demo_title,
)
from app.services.thesis_comments import CommentError

_USERNAME_RE = re.compile(r"[a-z0-9_]{3,20}")
MAX_THESES = 20
MAX_LISTS = 10
DISCOVER_PAGE = 30
NOT_FOUND = "Perfil no disponible."
# La bio es texto de presentación, no un tablón: sin enlaces ni correos se
# corta el spam de captación y que el titular publique su email sin darse
# cuenta de que el perfil lo ve cualquier miembro.
_BIO_CONTACT_RE = re.compile(
    r"https?://|www\.|[\w.+-]+@[\w-]+\.[\w.-]+"
    r"|\b[\w-]+\.(?:com|es|net|org|io|me|gg|xyz|info|site|online|link"
    r"|app|dev|co|eu|cat|gal|eus)\b",
    re.IGNORECASE)
# Reservados: espejo de lib/auth/username-policy.ts. El alta ya los rechaza,
# pero una cuenta anterior a la política podría firmar uno: «following»
# colisiona con la ruta de seguidos y el resto suplantan al equipo.
_RESERVED_USERNAMES = frozenset({
    "admin", "administrador", "administrator", "soporte", "support",
    "ayuda", "help", "gerarai", "root", "system", "sistema", "moderador",
    "moderator", "mod", "oficial", "official", "equipo", "team", "staff",
    "null", "undefined", "following",
})


def _actor(db: Session) -> tuple[int, str]:
    tenant_id, user_id = community._identity(db)
    return tenant_id, str(user_id)


def _clean_username(username: str) -> str:
    name = (username or "").strip().lower().lstrip("@")
    if _USERNAME_RE.fullmatch(name) is None:
        raise CommentError(404, NOT_FOUND)
    return name


def _mine(db: Session, tenant_id: int, user_id: str) -> CommunityProfile | None:
    return db.scalar(select(CommunityProfile).where(
        CommunityProfile.tenant_id == tenant_id,
        CommunityProfile.user_id == user_id))


def _sync_author_username(db: Session, tenant_id: int, user_id: str,
                          username: str, *, previous: str | None = None) -> None:
    """Actualiza alias visibles, nunca seudónimos anónimos ni citas históricas."""
    for model in (SharedList, ThesisCollection, CompanyPost, ThesisComment,
                  ThesisImprovementProposal, CommunityThesisPublication,
                  CommunityThesisComment, CommunityThesisLike):
        alias = model.author_username
        stmt = update(model).where(model.tenant_id == tenant_id, model.user_id == user_id)
        if previous is not None:
            stmt = stmt.where(alias == previous)
        elif model is ThesisCollection:
            # Compatibilidad: las colecciones pueden recibir el primer alias.
            stmt = stmt.where(alias.is_distinct_from(username))
        else:
            stmt = stmt.where(alias != username)
        db.execute(stmt.values(author_username=username)
                   .execution_options(include_all_tenants=True))


def _park_stale_username_owner(db: Session, username: str,
                               tenant_id: int, user_id: str) -> None:
    """Libera un nombre que ya es de otra cuenta según la firma.

    El username firmado nace de Mongo, donde el índice único manda: si
    quien firma ``username`` no es el dueño de la fila que lo guarda, esa
    fila quedó congelada con un nombre que su titular ya cambió en
    Ajustes. Sin esto, el nombre liberado seguiría resolviendo al perfil
    anterior (bio, cartera y tesis de otra persona bajo el nombre nuevo)
    y su nuevo titular no podría abrir perfil (409 eterno). La fila se
    aparca con un nombre aleatorio que nunca resuelve (``~`` no pasa el formato)
    conservando sus interruptores: cuando su titular vuelva firmando su
    nombre vigente, ``_sync_my_username`` lo restaura.
    """
    stale = db.scalar(
        select(CommunityProfile).where(CommunityProfile.username == username)
        .with_for_update(of=CommunityProfile)
        .execution_options(include_all_tenants=True, populate_existing=True))
    if stale is None or (stale.tenant_id, stale.user_id) == (tenant_id, user_id):
        return
    stale.username = "~" + secrets.token_urlsafe(12)
    # Libera la clave única antes de asignarla en esta misma transacción.
    db.flush([stale])
    _sync_author_username(db, stale.tenant_id, stale.user_id, stale.username, previous=username)


def _sync_my_username(db: Session, tenant_id: int,
                      user_id: str) -> CommunityProfile | None:
    """El perfil sigue al nombre vigente sin esperar a guardar ajustes.

    Cambiar el username en Ajustes no tocaba esta fila: el perfil seguía
    público bajo el nombre anterior hasta el siguiente guardado. Cada
    lectura del titular con su nombre firmado lo pone al día.
    """
    row = _mine(db, tenant_id, user_id)
    username = db.info.get("username")
    if row is None or not username or row.username == username:
        return row
    row.username = username
    try:
        # Una lectura puede renovar el alias propio, pero nunca aparcar otra cuenta.
        db.flush([row])
        _sync_author_username(db, tenant_id, user_id, username)
        db.commit()
    except IntegrityError:
        db.rollback()
        return _mine(db, tenant_id, user_id)
    db.refresh(row)
    return row


def _public_profile(db: Session, username: str,
                    actor: tuple[int, str] | None = None) -> CommunityProfile:
    """Perfil solo si su titular lo abrió; privado e inexistente: mismo 404.

    Sin opt-in demo, el enlace directo a un perfil demo/E2E también es
    ese 404 (descubrir ya lo ocultaba): el seed sigue en la base, no se
    borra en silencio, y su dueño/opt-in lo siguen viendo etiquetado.
    """
    row = db.scalar(
        select(CommunityProfile).where(
            CommunityProfile.username == _clean_username(username),
            CommunityProfile.profile_public.is_(True),
        ).execution_options(include_all_tenants=True))
    if row is None or (not demo_visible()
                       and (is_demo_author(row.username)
                            or is_demo_tenant(db, row.tenant_id))
                       and (row.tenant_id, row.user_id) != actor):
        raise CommentError(404, NOT_FOUND)
    return row


def _settings(row: CommunityProfile | None, username: str | None) -> dict:
    return {
        "username": row.username if row and not row.username.startswith("~") else username,
        "bio": row.bio if row else "",
        "profile_public": bool(row and row.profile_public),
        "portfolio_public": bool(row and row.portfolio_public),
        "exists": row is not None,
    }


def my_settings(db: Session) -> dict:
    tenant_id, user_id = _actor(db)
    return _settings(_sync_my_username(db, tenant_id, user_id),
                     db.info.get("username"))


def update_my_settings(db: Session, bio: str, profile_public: bool,
                       portfolio_public: bool) -> dict:
    """Única vía de opt-in: guardar ajustes. Exige nombre público firmado.

    La cartera pública exige el perfil público en el mismo guardado: si el
    perfil se cierra, la cartera se cierra con él y no queda un opt-in
    latente que exponga los pesos al reabrir el perfil meses después sin
    acordarse de que aquel interruptor seguía encendido.
    """
    tenant_id, user_id = _actor(db)
    username = db.info.get("username")
    if not username:
        raise CommentError(
            403, "Elige un nombre de usuario para tener perfil inversor.")
    if username in _RESERVED_USERNAMES:
        raise CommentError(
            422, "Ese nombre de usuario está reservado: elige otro en Ajustes.")
    # Los alias demo/E2E/prueba son del seed y de las cuentas de
    # prueba: una cuenta real con ese nombre saldría oculta de
    # Comunidad y fuera de los conteos. Solo se tolera si ya era suyo
    # antes de reservarlo (fila existente).
    if is_demo_author(username):
        existing = _mine(db, tenant_id, user_id)
        if existing is None or existing.username != username:
            raise CommentError(
                422, "Ese nombre de usuario está reservado: elige otro en Ajustes.")
    bio = (bio or "").strip()
    if len(bio) > 280:
        raise CommentError(422, "La descripción supera 280 caracteres.")
    if _BIO_CONTACT_RE.search(bio):
        raise CommentError(
            422, "La descripción no puede llevar enlaces ni correos.")
    try:
        _park_stale_username_owner(db, username, tenant_id, user_id)
        row = _mine(db, tenant_id, user_id)
        if row is None:
            row = CommunityProfile(user_id=user_id, username=username)
            db.add(row)
        row.username = username
        row.bio = bio
        row.profile_public = bool(profile_public)
        row.portfolio_public = bool(portfolio_public and profile_public)
        _sync_author_username(db, tenant_id, user_id, username)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise CommentError(
            409, "Ese nombre de usuario ya tiene un perfil inversor.") from None
    db.refresh(row)
    return _settings(row, username)


def _not_demo_follower():
    """Los follows del seed demo (user_id demo-user-*) y de cuentas de
    prueba (e2e-user-*) nunca cuentan como seguidores reales."""
    return and_(
        ~ThesisInvestorFollow.user_id.like("demo-user-%"),
        ~ThesisInvestorFollow.user_id.like("e2e-user-%"),
        not_demo_tenant(ThesisInvestorFollow.tenant_id),
    )


def _follow_counts(db: Session, tenant_id: int, user_id: str) -> tuple[int, int]:
    followers = db.scalar(
        select(func.count(ThesisInvestorFollow.id)).where(
            ThesisInvestorFollow.followed_tenant_id == tenant_id,
            ThesisInvestorFollow.followed_user_id == user_id,
            _not_demo_follower(),
        ).execution_options(include_all_tenants=True)) or 0
    # Sin opt-in, seguir a perfiles demo/E2E no suma como actividad
    # real (la lista de seguidos tampoco los enseña): el contador y
    # la lista tienen que cuadrar. Y los follows sembrados entre
    # perfiles demo/E2E no cuentan ni con opt-in: son seed, no
    # actividad, igual que en el contador de seguidores.
    following_stmt = select(func.count(ThesisInvestorFollow.id)).where(
        ThesisInvestorFollow.tenant_id == tenant_id,
        ThesisInvestorFollow.user_id == user_id,
    )
    if user_id.startswith(("demo-user-", "e2e-user-")) or not demo_visible():
        following_stmt = following_stmt.where(
            ~ThesisInvestorFollow.followed_user_id.like("demo-user-%"),
            ~ThesisInvestorFollow.followed_user_id.like("e2e-user-%"),
            not_demo_tenant(ThesisInvestorFollow.followed_tenant_id))
    following = db.scalar(
        following_stmt.execution_options(include_all_tenants=True)) or 0
    return int(followers), int(following)


def _is_following(db: Session, tenant_id: int, user_id: str,
                  followed_tenant_id: int, followed_user_id: str) -> bool:
    return community._existing_follow(
        db, tenant_id, user_id, followed_tenant_id, followed_user_id) is not None


def _published_theses(db: Session, tenant_id: int, user_id: str,
                      *, include_demo: bool = False) -> list[dict]:
    """Tesis publicadas del titular: generadas y subidas a Comunidad.

    Generadas: solo estado ``published`` (un borrador nunca sale por el
    perfil), última versión por empresa resuelta en SQL. Subidas:
    publicaciones de comunidad ``public``/``paid`` del titular — sin
    ellas, quien solo sube tesis (y los perfiles demo del seed) llegaba
    a un perfil «sin tesis» aunque el feed las enseñara, un callejón
    sin salida autor → perfil → tesis. Una publicación ``private`` no
    sale ni en el perfil propio: el perfil es la vista de miembro.
    De pago solo viajan metadatos (título/ticker), como en el feed.
    Todo acotado a ``MAX_THESES`` recientes entre ambas fuentes.
    """
    latest = (
        select(ThesisVersion.company_id,
               func.max(ThesisVersion.version).label("version"))
        .where(ThesisVersion.tenant_id == tenant_id,
               ThesisVersion.status == "published")
        .group_by(ThesisVersion.company_id)
        .subquery())
    rows = db.execute(
        select(Company.ticker, Company.name, ThesisVersion.version,
               ThesisVersion.rating, ThesisVersion.updated_at)
        .join(Company, Company.id == ThesisVersion.company_id)
        .join(latest, (latest.c.company_id == ThesisVersion.company_id)
              & (latest.c.version == ThesisVersion.version))
        .where(ThesisVersion.tenant_id == tenant_id,
               ThesisVersion.status == "published")
        .order_by(ThesisVersion.updated_at.desc(), ThesisVersion.id.desc())
        .limit(MAX_THESES * 2)
        .execution_options(include_all_tenants=True)).all()
    seen: set[str] = set()
    theses = []
    for ticker, name, version, rating, updated_at in rows:
        if ticker in seen:
            continue
        seen.add(ticker)
        theses.append({
            "ticker": ticker, "company": name, "version": version,
            "rating": rating, "updated_at": community._aware(updated_at),
            "title": None, "publication_id": None, "visibility": None,
        })
        if len(theses) >= MAX_THESES:
            break
    publications = db.scalars(
        select(CommunityThesisPublication).where(
            CommunityThesisPublication.tenant_id == tenant_id,
            CommunityThesisPublication.user_id == user_id,
            CommunityThesisPublication.visibility.in_(("public", "paid")),
            # Una tesis «E2E …» de una cuenta real no sale por su perfil
            # sin opt-in, igual que no sale en el feed.
            *(() if include_demo or demo_visible() else (
                not_demo_title(CommunityThesisPublication.title),)),
        ).order_by(CommunityThesisPublication.updated_at.desc(),
                   CommunityThesisPublication.id.desc())
        .limit(MAX_THESES)
        .execution_options(include_all_tenants=True)).all()
    theses.extend({
        "ticker": pub.ticker, "company": None, "version": pub.version,
        "rating": "", "updated_at": community._aware(pub.updated_at),
        "title": pub.title, "publication_id": pub.id,
        "visibility": pub.visibility,
    } for pub in publications)
    theses.sort(key=lambda item: item["updated_at"], reverse=True)
    return theses[:MAX_THESES]


def _community_lists(db: Session, row: CommunityProfile,
                     *, include_demo: bool = False) -> list[dict]:
    rows = db.scalars(
        select(SharedList).where(
            SharedList.tenant_id == row.tenant_id,
            SharedList.user_id == row.user_id,
            SharedList.visibility == "community",
            SharedList.revoked_at.is_(None),
            *(() if include_demo or demo_visible() else (
                not_demo_author(SharedList.author_username),
                not_demo_title(SharedList.title),
                not_demo_title(SharedList.description),
                not_demo_tenant(SharedList.tenant_id))),
        ).order_by(SharedList.id.desc()).limit(MAX_LISTS)
        .execution_options(include_all_tenants=True)).all()
    return [
        {**shared_lists._public(item), "author": row.username,
         "items": (item.items or [])[:10],
         "items_total": len(item.items or [])}
        for item in rows
    ]


def get_profile(db: Session, username: str) -> dict:
    tenant_id, user_id = _actor(db)
    _sync_my_username(db, tenant_id, user_id)
    row = _public_profile(db, username, actor=(tenant_id, user_id))
    mine = (row.tenant_id, row.user_id) == (tenant_id, user_id)
    followers, following_count = _follow_counts(db, row.tenant_id, row.user_id)
    portfolio = None
    if row.portfolio_public:
        try:
            items, items_total = shared_lists._model_items_with_total(
                db, row.tenant_id, raise_on_empty=False)
            portfolio = {
                "items": items,
                "items_total": items_total,
                "truncated": items_total > len(items),
                "note": "Pesos en vivo sobre la exposición bruta en posiciones "
                        "(largos en positivo, cortos en negativo; el efectivo y "
                        "la deuda de margen quedan fuera). Solo símbolos y "
                        "pesos: sin importes ni cantidades.",
            }
        except shared_lists.MixedValuationBases as exc:
            portfolio = {
                "items": [], "items_total": 0, "truncated": False,
                "note": str(exc),
                "weights_unavailable_reason": "mixed_valuation_bases",
            }
    return {
        "username": row.username,
        "bio": row.bio,
        "mine": mine,
        "following": False if mine else _is_following(
            db, tenant_id, user_id, row.tenant_id, row.user_id),
        "followers": followers,
        "following_count": following_count,
        "portfolio_public": bool(row.portfolio_public),
        "portfolio": portfolio,
        "theses": _published_theses(db, row.tenant_id, row.user_id,
                                    include_demo=mine),
        # Listas de prueba fuera también en tu perfil sin opt-in.
        "lists": _community_lists(db, row),
        "updated_at": community._aware(row.updated_at),
    }


def _follower_counts(db: Session, pairs: set[tuple[int, str]]) -> dict[tuple[int, str], int]:
    if not pairs:
        return {}
    follow = ThesisInvestorFollow
    rows = db.execute(
        select(follow.followed_tenant_id, follow.followed_user_id, func.count(follow.id))
        .where(tuple_(follow.followed_tenant_id, follow.followed_user_id).in_(sorted(pairs)),
               _not_demo_follower())
        .group_by(follow.followed_tenant_id, follow.followed_user_id)
        .execution_options(include_all_tenants=True)
    )
    return {(tenant, user): int(total) for tenant, user, total in rows}


def _latest_comment_aliases(db: Session, pairs: set[tuple[int, str]]) -> dict[tuple[int, str], str]:
    if not pairs:
        return {}
    comment = ThesisComment
    ranked = select(comment.tenant_id, comment.user_id, comment.author_username,
                    func.row_number().over(partition_by=(comment.tenant_id, comment.user_id),
                                           order_by=comment.id.desc()).label("rank")) \
        .where(tuple_(comment.tenant_id, comment.user_id).in_(sorted(pairs)),
               comment.author_username.is_not(None), comment.status == "visible").subquery()
    return {(tenant, user): alias for tenant, user, alias in db.execute(
        select(ranked.c.tenant_id, ranked.c.user_id, ranked.c.author_username)
        .where(ranked.c.rank == 1).execution_options(include_all_tenants=True)
    ) if alias}


def _summary(row: CommunityProfile, *, own_pair: tuple[int, str],
             followed: set[tuple[int, str]], followers: dict[tuple[int, str], int]) -> dict:
    pair = (row.tenant_id, row.user_id)
    return {
        "username": row.username,
        "bio": row.bio,
        "mine": pair == own_pair,
        "following": pair != own_pair and pair in followed,
        "followers": followers.get(pair, 0),
        "portfolio_public": bool(row.portfolio_public),
    }


def discover(db: Session) -> dict:
    """Perfiles abiertos por su titular, recientes primero. Nada privado.

    Sin opt-in demo, los perfiles del seed y de pruebas no salen: con
    cero personas, descubrir era una lista de perfiles demo. Con
    opt-in se ven etiquetados tras los reales.
    """
    tenant_id, user_id = _actor(db)
    _sync_my_username(db, tenant_id, user_id)
    stmt = select(CommunityProfile).where(
        CommunityProfile.profile_public.is_(True),
        CommunityProfile.username.not_like("~%"))
    if not demo_visible():
        stmt = stmt.where(not_demo_author(CommunityProfile.username),
                          not_demo_tenant(CommunityProfile.tenant_id))
    rows = db.scalars(
        stmt
        # Por alta, no por edición: guardar la bio cada hora no debe
        # mantener un perfil clavado arriba del descubrimiento (spam).
        .order_by(
            case((and_(not_demo_author(CommunityProfile.username),
                       not_demo_tenant(CommunityProfile.tenant_id)), 0),
                 else_=1),
            CommunityProfile.created_at.desc(), CommunityProfile.id.desc())
        .limit(DISCOVER_PAGE)
        .execution_options(include_all_tenants=True)).all()
    if not rows:
        return {"profiles": []}
    followers = _follower_counts(db, {(row.tenant_id, row.user_id) for row in rows})
    followed = community._followed_pairs(db, tenant_id, user_id)
    return {"profiles": [_summary(row, own_pair=(tenant_id, user_id), followed=followed,
                                  followers=followers) for row in rows]}


def following(db: Session) -> dict:
    """Inversores que sigues y cuyo perfil sigue abierto.

    Si alguien cierra su perfil deja de listarse: seguirle no le obliga a
    seguir visible. Quien nunca abrio perfil pero se le sigue desde un
    comentario si se lista con su nombre publico (ya lo viste al seguirle):
    sin eso el follow era invisible e imposible de deshacer desde aqui.
    """
    tenant_id, user_id = _actor(db)
    _sync_my_username(db, tenant_id, user_id)
    pairs = community._followed_pairs(db, tenant_id, user_id)
    if not pairs:
        return {"profiles": []}
    rows = db.scalars(
        select(CommunityProfile).where(
            tuple_(CommunityProfile.tenant_id, CommunityProfile.user_id)
            .in_(sorted(pairs)))
        .execution_options(include_all_tenants=True)).all()
    by_pair = {(row.tenant_id, row.user_id): row for row in rows}
    aliases = _latest_comment_aliases(db, pairs - by_pair.keys())
    public_profiles = {pair: row for pair, row in by_pair.items() if row.profile_public and not row.username.startswith("~")}
    if not demo_visible():
        # Sin opt-in, seguidos tampoco enseña identidad demo/E2E/prueba
        # (perfil ni alias de comentario): era la lista donde la
        # cuenta de prueba seguía visible como persona real.
        public_profiles = {pair: row for pair, row in public_profiles.items()
                           if not is_demo_author(row.username)
                           and not is_demo_tenant(db, row.tenant_id)}
        aliases = {pair: alias for pair, alias in aliases.items()
                   if not is_demo_author(alias)
                   and not is_demo_tenant(db, pair[0])}
    followers = _follower_counts(db, set(public_profiles) | aliases.keys())
    profiles = [_summary(row, own_pair=(tenant_id, user_id), followed=pairs,
                         followers=followers) for row in public_profiles.values()]
    profiles.extend({
        "username": alias, "bio": "", "mine": False, "following": True,
        "followers": followers.get(pair, 0), "portfolio_public": False,
    } for pair, alias in aliases.items())
    profiles.sort(key=lambda item: item["username"])
    return {"profiles": profiles}


def follow(db: Session, username: str) -> dict:
    tenant_id, user_id = _actor(db)
    row = _public_profile(db, username, actor=(tenant_id, user_id))
    if (row.tenant_id, row.user_id) == (tenant_id, user_id):
        raise CommentError(422, "No puedes seguirte a ti mismo.")
    if _is_following(db, tenant_id, user_id, row.tenant_id, row.user_id):
        return {"followed": True, "author": row.username}
    active = db.scalar(
        select(func.count(ThesisInvestorFollow.id)).where(
            ThesisInvestorFollow.tenant_id == tenant_id,
            ThesisInvestorFollow.user_id == user_id,
        ).execution_options(include_all_tenants=True)) or 0
    if active >= community.MAX_ACTIVE_FOLLOWS:
        raise CommentError(
            429, f"Maximo {community.MAX_ACTIVE_FOLLOWS} inversores seguidos.")
    since = community._now() - timedelta(days=1)
    today = db.scalar(
        select(func.count(ThesisInvestorFollowEvent.id)).where(
            ThesisInvestorFollowEvent.tenant_id == tenant_id,
            ThesisInvestorFollowEvent.user_id == user_id,
            ThesisInvestorFollowEvent.created_at >= since,
        ).execution_options(include_all_tenants=True)) or 0
    if today >= community.MAX_NEW_FOLLOWS_PER_DAY:
        raise CommentError(429, "Demasiados follows nuevos hoy.")
    db.add(ThesisInvestorFollowEvent(user_id=user_id))
    db.add(ThesisInvestorFollow(
        user_id=user_id, followed_tenant_id=row.tenant_id,
        followed_user_id=row.user_id))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()  # carrera: el par ya existe, mismo resultado
    return {"followed": True, "author": row.username}


def unfollow(db: Session, username: str) -> dict:
    """Idempotente y sin oráculo: siempre 200, exista o no el perfil.

    Borra el follow aunque el titular haya cerrado su perfil: antes se
    respondía «ya no le sigues» sin borrar nada, y al reabrir el perfil el
    follow resucitaba con su contador y sus avisos. La respuesta es la
    misma exista, esté cerrado o no exista, así que no filtra nada.
    """
    tenant_id, user_id = _actor(db)
    try:
        name = _clean_username(username)
    except CommentError:
        return {"followed": False}
    row = db.scalar(
        select(CommunityProfile).where(CommunityProfile.username == name)
        .execution_options(include_all_tenants=True))
    if row is not None:
        followed = (row.tenant_id, row.user_id)
    else:
        # Sin fila de perfil (seguido desde un comentario): el nombre
        # publico firmado en sus comentarios resuelve la identidad, igual
        # que al seguir. La respuesta no cambia exista o no.
        comment = db.scalar(
            select(ThesisComment).where(
                ThesisComment.author_username == name,
                ThesisComment.status == "visible",
            ).order_by(ThesisComment.id.desc()).limit(1)
            .execution_options(include_all_tenants=True))
        if comment is None:
            return {"followed": False}
        followed = (comment.tenant_id, comment.user_id)
    db.execute(
        delete(ThesisInvestorFollow).where(
            ThesisInvestorFollow.tenant_id == tenant_id,
            ThesisInvestorFollow.user_id == user_id,
            ThesisInvestorFollow.followed_tenant_id == followed[0],
            ThesisInvestorFollow.followed_user_id == followed[1],
        ).execution_options(include_all_tenants=True))
    db.commit()
    return {"followed": False}


def copy_portfolio(db: Session, username: str) -> dict:
    """Copia la cartera pública a tu watchlist con sus pesos objetivo.

    Sin órdenes: no crea posiciones ni envía nada a ningún bróker. Los
    pesos viajan en la respuesta para replicarla a mano si quieres.
    """
    tenant_id, user_id = _actor(db)
    row = _public_profile(db, username, actor=(tenant_id, user_id))
    if not row.portfolio_public:
        raise CommentError(404, "Ese inversor no comparte su cartera.")
    items, items_total = shared_lists._model_items_with_total(
        db, row.tenant_id, raise_on_empty=False)
    if not items:
        raise CommentError(
            422, "Esa cartera pública no tiene posiciones con valor ahora.")
    existing = {symbol.upper()
                for symbol in db.scalars(select(WatchItem.symbol)).all()}
    added = 0
    for item in items:
        if item["symbol"].upper() in existing:
            continue
        existing.add(item["symbol"].upper())
        db.add(WatchItem(symbol=item["symbol"], company=item.get("company")))
        added += 1
    if added:
        try:
            db.commit()
        except IntegrityError:
            # Otra copia simultánea ganó la carrera: mismo resultado que
            # copiar dos veces, sin duplicar ni responder 500.
            db.rollback()
            added = 0
    return {
        "added": added,
        "already": len(items) - added,
        "author": row.username,
        "items": items,
        # Truncado declarado: con >100 posiciones se copian las 100 de
        # mayor peso y se dice cuántas quedaron fuera, sin fingir la
        # cartera completa.
        "items_total": items_total,
        "truncated": items_total > len(items),
        "omitted": items_total - len(items),
        "orders_placed": False,
    }
