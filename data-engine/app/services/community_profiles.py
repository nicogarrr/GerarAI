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
from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Company,
    CommunityProfile,
    SharedList,
    ThesisInvestorFollow,
    ThesisInvestorFollowEvent,
    ThesisVersion,
    WatchItem,
)
from app.services import shared_lists
from app.services import thesis_comments as community
from app.services.thesis_comments import CommentError

_USERNAME_RE = re.compile(r"[a-z0-9_]{3,20}")
MAX_THESES = 20
MAX_LISTS = 10
DISCOVER_PAGE = 30
NOT_FOUND = "Perfil no disponible."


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


def _public_profile(db: Session, username: str) -> CommunityProfile:
    """Perfil solo si su titular lo abrió; privado e inexistente: mismo 404."""
    row = db.scalar(
        select(CommunityProfile).where(
            CommunityProfile.username == _clean_username(username),
            CommunityProfile.profile_public.is_(True),
        ).execution_options(include_all_tenants=True))
    if row is None:
        raise CommentError(404, NOT_FOUND)
    return row


def _settings(row: CommunityProfile | None, username: str | None) -> dict:
    return {
        "username": row.username if row else username,
        "bio": row.bio if row else "",
        "profile_public": bool(row and row.profile_public),
        "portfolio_public": bool(row and row.portfolio_public),
        "exists": row is not None,
    }


def my_settings(db: Session) -> dict:
    tenant_id, user_id = _actor(db)
    return _settings(_mine(db, tenant_id, user_id), db.info.get("username"))


def update_my_settings(db: Session, bio: str, profile_public: bool,
                       portfolio_public: bool) -> dict:
    """Única vía de opt-in: guardar ajustes. Exige nombre público firmado.

    La cartera pública sin perfil público no tiene dónde verse: se guarda
    tal cual (el titular puede abrir el perfil después), pero ninguna
    lectura la expone mientras el perfil siga cerrado.
    """
    tenant_id, user_id = _actor(db)
    username = db.info.get("username")
    if not username:
        raise CommentError(
            403, "Elige un nombre de usuario para tener perfil inversor.")
    bio = (bio or "").strip()
    if len(bio) > 280:
        raise CommentError(422, "La descripción supera 280 caracteres.")
    row = _mine(db, tenant_id, user_id)
    if row is None:
        row = CommunityProfile(user_id=user_id, username=username)
        db.add(row)
    row.username = username
    row.bio = bio
    row.profile_public = bool(profile_public)
    row.portfolio_public = bool(portfolio_public)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise CommentError(
            409, "Ese nombre de usuario ya tiene un perfil inversor.") from None
    db.refresh(row)
    return _settings(row, username)


def _follow_counts(db: Session, tenant_id: int, user_id: str) -> tuple[int, int]:
    followers = db.scalar(
        select(func.count(ThesisInvestorFollow.id)).where(
            ThesisInvestorFollow.followed_tenant_id == tenant_id,
            ThesisInvestorFollow.followed_user_id == user_id,
        ).execution_options(include_all_tenants=True)) or 0
    following = db.scalar(
        select(func.count(ThesisInvestorFollow.id)).where(
            ThesisInvestorFollow.tenant_id == tenant_id,
            ThesisInvestorFollow.user_id == user_id,
        ).execution_options(include_all_tenants=True)) or 0
    return int(followers), int(following)


def _is_following(db: Session, tenant_id: int, user_id: str,
                  followed_tenant_id: int, followed_user_id: str) -> bool:
    return community._existing_follow(
        db, tenant_id, user_id, followed_tenant_id, followed_user_id) is not None


def _published_theses(db: Session, tenant_id: int) -> list[dict]:
    """Última versión publicada por empresa del tenant del perfil.

    Solo estado ``published``: un borrador nunca sale por el perfil, y el
    enlace lleva a la tesis compartida de esa empresa, no al texto crudo.
    """
    rows = db.execute(
        select(Company.ticker, Company.name, ThesisVersion.version,
               ThesisVersion.rating, ThesisVersion.updated_at)
        .join(Company, Company.id == ThesisVersion.company_id)
        .where(ThesisVersion.tenant_id == tenant_id,
               ThesisVersion.status == "published")
        .order_by(ThesisVersion.version.desc(), ThesisVersion.id.desc())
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
        })
        if len(theses) >= MAX_THESES:
            break
    return theses


def _community_lists(db: Session, row: CommunityProfile) -> list[dict]:
    rows = db.scalars(
        select(SharedList).where(
            SharedList.tenant_id == row.tenant_id,
            SharedList.user_id == row.user_id,
            SharedList.visibility == "community",
            SharedList.revoked_at.is_(None),
        ).order_by(SharedList.id.desc()).limit(MAX_LISTS)
        .execution_options(include_all_tenants=True)).all()
    return [
        {**shared_lists._public(item), "items": (item.items or [])[:10],
         "items_total": len(item.items or [])}
        for item in rows
    ]


def get_profile(db: Session, username: str) -> dict:
    tenant_id, user_id = _actor(db)
    row = _public_profile(db, username)
    mine = (row.tenant_id, row.user_id) == (tenant_id, user_id)
    followers, following_count = _follow_counts(db, row.tenant_id, row.user_id)
    portfolio = None
    if row.portfolio_public:
        portfolio = {
            "items": shared_lists._model_items(
                db, row.tenant_id, raise_on_empty=False),
            "note": "Pesos en vivo sobre el valor de mercado. Solo símbolos "
                    "y pesos: sin importes ni cantidades.",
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
        "theses": _published_theses(db, row.tenant_id),
        "lists": _community_lists(db, row),
        "updated_at": community._aware(row.updated_at),
    }


def _summary(db: Session, row: CommunityProfile, tenant_id: int,
             user_id: str) -> dict:
    followers, _ = _follow_counts(db, row.tenant_id, row.user_id)
    mine = (row.tenant_id, row.user_id) == (tenant_id, user_id)
    return {
        "username": row.username,
        "bio": row.bio,
        "mine": mine,
        "following": False if mine else _is_following(
            db, tenant_id, user_id, row.tenant_id, row.user_id),
        "followers": followers,
        "portfolio_public": bool(row.portfolio_public),
    }


def discover(db: Session) -> dict:
    """Perfiles abiertos por su titular, recientes primero. Nada privado."""
    tenant_id, user_id = _actor(db)
    rows = db.scalars(
        select(CommunityProfile).where(
            CommunityProfile.profile_public.is_(True))
        .order_by(CommunityProfile.updated_at.desc(), CommunityProfile.id.desc())
        .limit(DISCOVER_PAGE)
        .execution_options(include_all_tenants=True)).all()
    return {"profiles": [_summary(db, row, tenant_id, user_id) for row in rows]}


def following(db: Session) -> dict:
    """Inversores que sigues y cuyo perfil sigue abierto.

    Si alguien cierra su perfil deja de listarse: seguirle no le obliga a
    seguir visible.
    """
    tenant_id, user_id = _actor(db)
    pairs = community._followed_pairs(db, tenant_id, user_id)
    if not pairs:
        return {"profiles": []}
    rows = db.scalars(
        select(CommunityProfile).where(
            CommunityProfile.profile_public.is_(True))
        .execution_options(include_all_tenants=True)).all()
    mine = [row for row in rows if (row.tenant_id, row.user_id) in pairs]
    mine.sort(key=lambda row: row.username)
    return {"profiles": [_summary(db, row, tenant_id, user_id) for row in mine]}


def follow(db: Session, username: str) -> dict:
    tenant_id, user_id = _actor(db)
    row = _public_profile(db, username)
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
    """Idempotente y sin oráculo: siempre 200, exista o no el perfil."""
    tenant_id, user_id = _actor(db)
    try:
        row = _public_profile(db, username)
    except CommentError:
        return {"followed": False}
    db.execute(
        delete(ThesisInvestorFollow).where(
            ThesisInvestorFollow.tenant_id == tenant_id,
            ThesisInvestorFollow.user_id == user_id,
            ThesisInvestorFollow.followed_tenant_id == row.tenant_id,
            ThesisInvestorFollow.followed_user_id == row.user_id,
        ).execution_options(include_all_tenants=True))
    db.commit()
    return {"followed": False}


def copy_portfolio(db: Session, username: str) -> dict:
    """Copia la cartera pública a tu watchlist con sus pesos objetivo.

    Sin órdenes: no crea posiciones ni envía nada a ningún bróker. Los
    pesos viajan en la respuesta para replicarla a mano si quieres.
    """
    _actor(db)
    row = _public_profile(db, username)
    if not row.portfolio_public:
        raise CommentError(404, "Ese inversor no comparte su cartera.")
    items = shared_lists._model_items(db, row.tenant_id, raise_on_empty=False)
    if not items:
        raise CommentError(
            422, "Esa cartera pública no tiene posiciones con valor ahora.")
    existing = set(db.scalars(select(WatchItem.symbol)).all())
    added = 0
    for item in items:
        if item["symbol"] in existing:
            continue
        db.add(WatchItem(symbol=item["symbol"], company=item.get("company")))
        added += 1
    if added:
        db.commit()
    return {
        "added": added,
        "already": len(items) - added,
        "author": row.username,
        "items": items,
        "orders_placed": False,
    }
