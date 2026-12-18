"""Comunidad de tesis: publicar, adoptar en mi Cerebro y corregir con citas.

- Publicar: la tesis propia ya vive en la biblioteca (``own_thesis``, cualquier
  formato extraíble). La publicación añade visibilidad privada/pública/de
  pago sin tocar el documento ni su privacidad por defecto: solo se comparte
  lo que el autor publica explícitamente aquí.
- Adoptar: copia documento+fragmentos a la biblioteca del adoptante como
  ``third_party_thesis`` con procedencia (autor, publicación, versión). Su
  Cerebro personal lo recupera con el RAG de siempre, sin lecturas
  cross-tenant en el retrieval. Las nuevas versiones y correcciones se
  sincronizan en modo pull desde la sesión del adoptante.
- Corregir: chequeo determinista (sin LLM, sin inventar cifras): PER
  afirmado en la tesis contra el PER calculado de la empresa, y noticias
  materiales posteriores que afectan a la tesis. Cada corrección cita el
  fragmento exacto y la fuente que lo contradice, y viaja a las copias
  adoptadas como fragmento «Correcciones del Cerebro» al sincronizar.
- Pago: preparado, sin cobrar. El checkout no crea derechos ni llama a
  Stripe hasta que existan cuenta de Stripe y revisión legal.
"""

from __future__ import annotations

import hashlib
import logging
import os
from datetime import UTC, datetime, timedelta
from html import unescape
from typing import Any

from sqlalchemy import and_, case, delete, func, or_, select, tuple_
from sqlalchemy.orm import Session, aliased

from app.core.redis_client import redis_client_with_backoff, redis_down
from app.core.tenancy import session_tenant_id
from app.models import (
    CalculatedMetric,
    CommunityProfile,
    Company,
    KnowledgeChunk,
    KnowledgeDocument,
    NewsEvent,
    ThesisInvestorFollow,
)
from app.models.community_thesis import (
    CommunityThesisAdoption,
    CommunityThesisComment,
    CommunityThesisCorrection,
    CommunityThesisEntitlement,
    CommunityThesisLike,
    CommunityThesisPublication,
)
from app.services import thesis_comments as _thesis_comments
from app.services.community_demo_visibility import (
    demo_visible,
    is_demo_author,
    is_demo_tenant,
    is_demo_title,
    not_demo_author,
    not_demo_body,
    not_demo_tenant,
    not_demo_title,
)
from app.services.community_thesis_rules import (
    PAYWALL_PREPARED,
    can_read_full,
    can_see_in_feed,
    correction_fingerprint,
    excerpt,
    extract_per_claim_excerpts,
    per_correction_needed,
    validate_community_ticker,
    validate_visibility_price,
)
from app.services.knowledge_library_service import (
    KnowledgeLibraryService,
    normalize_knowledge_ticker,
    paid_theses_enabled,
)
from app.services.knowledge_rag.withdrawal import detach_document, purge_vectors
from app.services.shared_public_fundamentals import _filter_private_calculated_metrics
from app.services.thesis_social_copy import public_alias

_PER_METRIC_NAMES = ("pe_ratio", "per", "price_earnings", "price_to_earnings", "pe_ttm")
_PRIVATE_NEWS_SOURCES = ("seed", "manual", "test", "dummy", "placeholder")
logger = logging.getLogger(__name__)


class CommunityThesisError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _identity(db: Session) -> tuple[int, str, str | None]:
    tenant_id, user_id = db.info.get("tenant_id"), db.info.get("user_id")
    if type(tenant_id) is not int or tenant_id <= 0 or not user_id:
        raise CommunityThesisError(401, "Inicia sesión para usar la comunidad de tesis.")
    return tenant_id, str(user_id), db.info.get("username")


def _publication(db: Session, publication_id: int, *, for_update: bool = False) -> CommunityThesisPublication:
    if for_update:
        # PostgreSQL serializa las mutaciones sociales del mismo origen.
        # Refresca también la fila si ya estaba cargada en esta sesión.
        pub = db.scalar(select(CommunityThesisPublication)
                        .where(CommunityThesisPublication.id == publication_id)
                        .with_for_update(of=CommunityThesisPublication)
                        .execution_options(include_all_tenants=True, populate_existing=True))
    else:
        pub = db.get(
            CommunityThesisPublication, publication_id,
            execution_options={"include_all_tenants": True},
        )
    if pub is None:
        raise CommunityThesisError(404, "Tesis no encontrada.")
    return pub


def _is_owner(pub: CommunityThesisPublication, tenant_id: int, user_id: str) -> bool:
    return pub.tenant_id == tenant_id and pub.user_id == user_id


def _not_demo(column):
    """Autor real, ni demo ni de prueba: nunca cuenta como actividad
    real en cifras públicas ni en me gusta/comentarios/forks. Un me
    gusta o comentario de una persona real sobre la demo sí cuenta."""
    return not_demo_author(column)


def _author_social(db: Session, pairs: set[tuple[int, str]], tenant_id: int,
                   user_id: str) -> tuple[set[tuple[int, str]], set[tuple[int, str]]]:
    """(autores que sigo, autores con perfil público) en dos consultas.

    Sin esto la tarjeta solo enlazaba @autor a su perfil: si no lo había
    abierto, el enlace caía en el 404 de perfil privado y seguirle era
    imposible desde la tesis que acababas de leer. El par propio se
    excluye: nadie se sigue a sí mismo ni necesita botón.
    """
    others = {pair for pair in pairs if pair != (tenant_id, user_id)}
    if not others:
        return set(), set()
    followed = {
        (ft, fu) for ft, fu in db.execute(
            select(ThesisInvestorFollow.followed_tenant_id,
                   ThesisInvestorFollow.followed_user_id)
            .where(
                ThesisInvestorFollow.tenant_id == tenant_id,
                ThesisInvestorFollow.user_id == user_id,
                tuple_(ThesisInvestorFollow.followed_tenant_id,
                       ThesisInvestorFollow.followed_user_id).in_(sorted(others)),
            ).execution_options(include_all_tenants=True)).all()
    }
    public = {
        (t, u) for t, u in db.execute(
            select(CommunityProfile.tenant_id, CommunityProfile.user_id)
            .where(
                tuple_(CommunityProfile.tenant_id,
                       CommunityProfile.user_id).in_(sorted(others)),
                CommunityProfile.profile_public.is_(True),
                CommunityProfile.username.not_like("~%"),
            ).execution_options(include_all_tenants=True)).all()
    }
    return followed, public


def _has_entitlement(db: Session, pub_id: int, tenant_id: int, user_id: str) -> bool:
    row = db.scalar(
        select(CommunityThesisEntitlement.id).where(
            CommunityThesisEntitlement.publication_id == pub_id,
            CommunityThesisEntitlement.tenant_id == tenant_id,
            CommunityThesisEntitlement.user_id == user_id,
            CommunityThesisEntitlement.revoked_at.is_(None),
        ).execution_options(include_all_tenants=True)
    )
    return row is not None


def _my_adoption(db: Session, pub_id: int, tenant_id: int, user_id: str):
    return db.scalar(
        select(CommunityThesisAdoption).where(
            CommunityThesisAdoption.publication_id == pub_id,
            CommunityThesisAdoption.tenant_id == tenant_id,
            CommunityThesisAdoption.user_id == user_id,
        ).execution_options(include_all_tenants=True)
    )


def _chunks(db: Session, document_id: int) -> list[KnowledgeChunk]:
    return list(db.scalars(
        select(KnowledgeChunk)
        .where(KnowledgeChunk.knowledge_document_id == document_id)
        .order_by(KnowledgeChunk.chunk_index)
        .execution_options(include_all_tenants=True)
    ).all())


def _shared_correction_conditions():
    # Históricamente un lector podía guardar su corrección en una publicación
    # ajena. No compartir filas anteriores sin esta marca de procedencia.
    return (
        CommunityThesisCorrection.tenant_id == CommunityThesisPublication.tenant_id,
        CommunityThesisCorrection.citation["evidence_scope"].as_string() == "community_public_v1",
    )


def _corrections(db: Session, pub_id: int) -> list[CommunityThesisCorrection]:
    # Solo abiertas: una resuelta (la nueva versión retiró la afirmación
    # o el dato ya cuadra) es historia, no una corrección vigente que
    # contar ni enseñar como si siguiera mal.
    return list(db.scalars(
        select(CommunityThesisCorrection)
        .join(CommunityThesisPublication, CommunityThesisPublication.id == CommunityThesisCorrection.publication_id)
        .where(CommunityThesisCorrection.publication_id == pub_id,
               CommunityThesisCorrection.status == "open",
            *(() if demo_visible() else (
                _not_demo(CommunityThesisPublication.author_username),
                not_demo_title(CommunityThesisPublication.title),
                not_demo_tenant(CommunityThesisPublication.tenant_id))),
               *_shared_correction_conditions())
        .order_by(CommunityThesisCorrection.created_at, CommunityThesisCorrection.id)
        .execution_options(include_all_tenants=True)
    ).all())


def _visible_fork_origins(db: Session, ids: set[int]) -> set[int]:
    if not ids:
        return set()
    return set(db.scalars(select(CommunityThesisPublication.id).where(
        CommunityThesisPublication.id.in_(ids), CommunityThesisPublication.visibility.in_(("public", "paid")),
    ).execution_options(include_all_tenants=True)))


def _serialize(db: Session, pub: CommunityThesisPublication, tenant_id: int, user_id: str,
               *, full: bool = False,
               stats: dict[str, Any] | None = None) -> dict[str, Any]:
    # ``stats`` viene precargado en lote desde el feed: sin él, cada tesis
    # del feed costaba ~7 consultas (50 tesis = ~350 por carga de página).
    owner = _is_owner(pub, tenant_id, user_id)
    if stats is not None:
        entitled = owner or pub.id in stats["entitlements"]
        adoption = None if owner else stats["adoptions"].get(pub.id)
        like_count = stats["like_counts"].get(pub.id, 0)
        my_like = pub.id in stats["my_likes"]
        comment_count = stats["comment_counts"].get(pub.id, 0)
        fork_count = stats["fork_counts"].get(pub.id, 0)
    else:
        entitled = owner or _has_entitlement(db, pub.id, tenant_id, user_id)
        adoption = None if owner else _my_adoption(db, pub.id, tenant_id, user_id)
        like_count = db.scalar(
            select(func.count()).select_from(CommunityThesisLike).where(
                CommunityThesisLike.publication_id == pub.id,
                _not_demo(CommunityThesisLike.author_username),
                not_demo_tenant(CommunityThesisLike.tenant_id),
            ).execution_options(include_all_tenants=True)) or 0
        my_like = db.scalar(
            select(CommunityThesisLike.id).where(
                CommunityThesisLike.publication_id == pub.id,
                CommunityThesisLike.tenant_id == tenant_id,
                CommunityThesisLike.user_id == user_id,
            ).execution_options(include_all_tenants=True)) is not None
        comment_count = db.scalar(
            select(func.count()).select_from(CommunityThesisComment).where(
                CommunityThesisComment.publication_id == pub.id,
                CommunityThesisComment.status == "visible",
                _not_demo(CommunityThesisComment.author_username),
                not_demo_body(CommunityThesisComment.body),
                not_demo_tenant(CommunityThesisComment.tenant_id),
            ).execution_options(include_all_tenants=True)) or 0
        fork_count = db.scalar(
            select(func.count()).select_from(CommunityThesisPublication).where(
                CommunityThesisPublication.forked_from_publication_id == pub.id,
                _not_demo(CommunityThesisPublication.author_username),
                not_demo_tenant(CommunityThesisPublication.tenant_id),
            ).execution_options(include_all_tenants=True)) or 0
    if stats is not None:
        followed_authors = stats.get("followed_authors", set())
        public_authors = stats.get("public_authors", set())
    elif owner:
        followed_authors, public_authors = set(), set()
    else:
        followed_authors, public_authors = _author_social(
            db, {(pub.tenant_id, pub.user_id)}, tenant_id, user_id)
    author_pair = (pub.tenant_id, pub.user_id)
    readable = can_read_full(pub.visibility, is_owner=owner, has_entitlement=entitled)
    if full:
        corrections = _corrections(db, pub.id) if readable else []
        corrections_count = len(corrections)
    else:
        corrections = []
        corrections_count = (
            stats["correction_counts"].get(pub.id, 0) if stats is not None
            else len(_corrections(db, pub.id)) if readable else 0
        ) if readable else 0
    origin_id = pub.forked_from_publication_id
    origin_visible = origin_id is not None and origin_id in (
        stats["visible_fork_origins"] if stats is not None else _visible_fork_origins(db, {origin_id})
    )
    data: dict[str, Any] = {
        "id": pub.id,
        "title": pub.title,
        "ticker": pub.ticker,
        "summary": pub.summary,
        # Alias aparcado («~…») tras liberar el nombre: interno, no se pinta.
        "author": public_alias(pub.author_username),
        "author_following": not owner and author_pair in followed_authors,
        "author_profile_public": not owner and author_pair in public_authors,
        "visibility": pub.visibility,
        "price_cents": pub.price_cents,
        "currency": pub.currency,
        "paywall_status": pub.paywall_status if pub.visibility == "paid" else None,
        "version": pub.version,
        "mine": owner,
        "can_read_full": readable,
        "adopted": adoption is not None,
        "adopted_version": adoption.adopted_version if adoption else None,
        "update_available": bool(
            adoption and adoption.updates_enabled and pub.version > adoption.adopted_version
        ),
        "corrections_count": corrections_count,
        "like_count": int(like_count),
        "my_like": bool(my_like),
        "comment_count": int(comment_count),
        "fork_count": int(fork_count),
        "forked_from_publication_id": origin_id if origin_visible else None,
        "forked_from_author": public_alias(pub.forked_from_author) if origin_visible else None,
        "updated_at": pub.updated_at.isoformat() if pub.updated_at else None,
    }
    if full:
        data["corrections"] = [{
            "id": c.id, "kind": c.kind, "claim_excerpt": c.claim_excerpt,
            "correction": c.correction, "citation": c.citation, "status": c.status,
            "created_at": c.created_at.isoformat() if c.created_at else None,
        } for c in corrections]
        data["chunks"] = (
            [{"chunk_index": ch.chunk_index, "content": ch.content,
              "page_number": ch.page_number, "section_title": ch.section_title}
             for ch in _chunks(db, pub.document_id)]
            if readable else []
        )
    return data


def _sync_document_visibility(db: Session, document_id: int, visibility: str,
                              price_cents: int | None = None, *, previously_public: bool = False) -> list[int]:
    """La visibilidad de la publicación manda también en Biblioteca.

    Sin esto, una tesis de pago (o privada) cuyo documento quedó
    ``community`` por una subida anterior se leía gratis por la vía de
    documentos compartidos, y una pública no aparecía en Biblioteca.
    """
    document = db.get(KnowledgeDocument, document_id,
                      execution_options={"include_all_tenants": True})
    if document is None:
        return []
    meta = dict(document.metadata_ or {})
    was_shared = previously_public or meta.get("visibility") == "community" or meta.get("public") is True
    withdrawn = detach_document(db, document) if visibility != "public" and was_shared else []
    if visibility == "public":
        meta["visibility"] = "community"
        meta["public"] = True
        meta["public_license"] = (
            "Tesis propia compartida por su autor en la comunidad GerarAI")
    else:
        meta["visibility"] = "tenant_private"
        meta.pop("public", None)
        meta.pop("public_license", None)
    # La monetización de Biblioteca sigue a la publicación: si pasa de
    # pago a pública, el precio viejo no puede seguir cerrando la lectura
    # compartida; si pasa a pago, el precio queda declarado también ahí.
    meta["monetization"] = {
        "price_cents": price_cents if visibility == "paid" else None,
        "currency": "EUR",
        "paid_flag_enabled": paid_theses_enabled(),
        "status": "preparado_sin_cobro" if visibility == "paid" else "gratis",
    }
    document.metadata_ = meta
    return withdrawn


def _reindex_copy(db: Session, document_id: int | None) -> None:
    """Indexa la copia adoptada/forkeada en el RAG del adoptante.

    Copiar fragmentos sin indexar dejaba la tesis fuera de la búsqueda
    vectorial del Cerebro (la vía de Biblioteca sí indexa al adoptar).
    Best-effort: un fallo de Qdrant no rompe adoptar; el backfill
    ``--missing-only`` lo repara.
    """
    if not document_id:
        return
    from app.services.knowledge_rag.library_index import queue_library_document

    queue_library_document(db, document_id)
    if os.getenv("CAVAAI_ENABLE_VECTOR_INGEST") != "1":
        return
    tenant_id = db.info.get("tenant_id")
    document = db.get(KnowledgeDocument, document_id)
    if tenant_id is None or document is None:
        return
    try:
        from app.services.rag import RAGIndex

        index = RAGIndex()
        # Al sincronizar, los fragmentos viejos se sustituyen: fuera sus
        # puntos antes de indexar los nuevos (payload con texto incluido).
        index.delete_knowledge_document_points(int(tenant_id), document_id)
        index.ingest_knowledge_document(db, document)
    except Exception:  # noqa: BLE001 - indexado best-effort
        db.rollback()
        logger.warning("community thesis copy %s not indexed", document_id)


def _delete_copy_points(db: Session, tenant_id: int, document_id: int) -> None:
    if os.getenv("CAVAAI_ENABLE_VECTOR_INGEST") != "1":
        return
    try:
        from app.services.rag import RAGIndex

        RAGIndex().delete_knowledge_document_points(tenant_id, document_id)
    except Exception:  # noqa: BLE001 - borrado best-effort
        logger.warning("community thesis copy %s points not deleted", document_id)


def public_summary(db: Session) -> dict[str, int]:
    """Conteos agregados para la página pública de la comunidad.

    Solo cifras, nunca identidades ni contenido: «pública» en una tesis
    significa visible para miembros, no para internet, así que fuera de
    sesión no sale ni un título. Se cuenta lo que un miembro vería al
    entrar (tesis públicas, sus autores, comentarios visibles sobre
    ellas y perfiles abiertos por su titular); privadas y de pago no
    cuentan, para no anunciar actividad que no se puede leer.
    """
    public = CommunityThesisPublication.visibility == "public"
    not_demo = _not_demo

    theses = db.scalar(
        select(func.count(CommunityThesisPublication.id))
        .where(public, not_demo(CommunityThesisPublication.author_username),
               not_demo_title(CommunityThesisPublication.title),
               not_demo_tenant(CommunityThesisPublication.tenant_id))
        .execution_options(include_all_tenants=True)) or 0
    authors = db.scalar(
        select(func.count(func.distinct(
            CommunityThesisPublication.author_username)))
        .where(public,
               CommunityThesisPublication.author_username.is_not(None),
               not_demo(CommunityThesisPublication.author_username),
               not_demo_title(CommunityThesisPublication.title),
               not_demo_tenant(CommunityThesisPublication.tenant_id))
        .execution_options(include_all_tenants=True)) or 0
    comments = db.scalar(
        select(func.count(CommunityThesisComment.id))
        .join(CommunityThesisPublication,
              CommunityThesisComment.publication_id
              == CommunityThesisPublication.id)
        .where(public, CommunityThesisComment.status == "visible",
               not_demo(CommunityThesisPublication.author_username),
               not_demo_title(CommunityThesisPublication.title),
               not_demo_tenant(CommunityThesisPublication.tenant_id),
               not_demo(CommunityThesisComment.author_username),
               not_demo_body(CommunityThesisComment.body),
               not_demo_tenant(CommunityThesisComment.tenant_id))
        .execution_options(include_all_tenants=True)) or 0
    profiles = db.scalar(
        select(func.count(CommunityProfile.id))
        .where(CommunityProfile.profile_public.is_(True),
               # Un perfil aparcado («~…», nombre liberado y tomado por
               # otra cuenta) no resuelve ni sale en descubrimiento:
               # contarlo anunciaba un perfil abierto que no existe.
               CommunityProfile.username.not_like("~%"),
               not_demo(CommunityProfile.username),
               not_demo_tenant(CommunityProfile.tenant_id))
        .execution_options(include_all_tenants=True)) or 0
    return {
        "public_theses": int(theses),
        "authors": int(authors),
        "comments": int(comments),
        "public_profiles": int(profiles),
    }


def feed(db: Session, *, limit: int = 50, offset: int = 0,
         query: str | None = None) -> dict[str, Any]:
    tenant_id, user_id, _ = _identity(db)
    stmt = select(CommunityThesisPublication).where(or_(
        CommunityThesisPublication.visibility.in_(("public", "paid")),
        (CommunityThesisPublication.tenant_id == tenant_id)
        & (CommunityThesisPublication.user_id == user_id),
    ))
    if not demo_visible():
        # Beta honesta: sin opt-in demo, el feed de una persona real no
        # enseña el seed ni pruebas E2E (lo propio siempre se ve, para
        # que quien prueba con su cuenta no pierda su publicación).
        # El total sale del mismo stmt: contador real, cero si no hay
        # tesis de personas.
        stmt = stmt.where(or_(
            (CommunityThesisPublication.tenant_id == tenant_id)
            & (CommunityThesisPublication.user_id == user_id),
            and_(_not_demo(CommunityThesisPublication.author_username),
                 not_demo_title(CommunityThesisPublication.title),
                 not_demo_tenant(CommunityThesisPublication.tenant_id)),
        ))
    needle = (query or "").strip()[:120]
    if needle:
        # Sin comodines del usuario: % y _ se buscan literales.
        pattern = "%" + needle.replace("\\", "\\\\").replace(
            "%", "\\%").replace("_", "\\_") + "%"
        # También el texto completo, pero solo donde ya puedes leerlo
        # (pública o tuya): buscar en el texto de pago ajeno convertiría
        # el buscador en un oráculo de contenido tras el paywall.
        content_match = (
            select(KnowledgeChunk.id)
            .where(KnowledgeChunk.knowledge_document_id
                   == CommunityThesisPublication.document_id,
                   KnowledgeChunk.content.ilike(pattern, escape="\\"))
            .correlate(CommunityThesisPublication)
            .exists()
        )
        stmt = stmt.where(or_(
            CommunityThesisPublication.title.ilike(pattern, escape="\\"),
            CommunityThesisPublication.summary.ilike(pattern, escape="\\"),
            CommunityThesisPublication.ticker.ilike(pattern, escape="\\"),
            CommunityThesisPublication.author_username.ilike(
                pattern, escape="\\"),
            content_match & or_(
                CommunityThesisPublication.visibility == "public",
                (CommunityThesisPublication.tenant_id == tenant_id)
                & (CommunityThesisPublication.user_id == user_id),
            ),
        ))
    # Seguir a un autor tiene que notarse aquí: sin orden social, seguir
    # solo llenaba la lista de Seguidos y sus tesis nuevas quedaban
    # enterradas por fecha entre las de desconocidos.
    followed_join = aliased(ThesisInvestorFollow)
    stmt = stmt.outerjoin(followed_join, and_(
        followed_join.followed_tenant_id == CommunityThesisPublication.tenant_id,
        followed_join.followed_user_id == CommunityThesisPublication.user_id,
        followed_join.tenant_id == tenant_id,
        followed_join.user_id == user_id,
    ))
    followed_first = case((followed_join.id.is_not(None), 0), else_=1)
    # Búsqueda ambigua: «SAN» casa por subcadena con «santander» o
    # «saneamiento» en cualquier título; la tesis cuyo ticker ES el
    # término buscado va primero, no enterrada por fecha ni por follow.
    # Con opt-in demo, nunca desplaza actividad real: tras el ticker
    # exacto y los autores seguidos (elección expresa del lector), las
    # tesis reales van antes que las del seed aunque re-sembrar las
    # refresque y las pondría arriba por fecha.
    demo_last = case(
        (and_(_not_demo(CommunityThesisPublication.author_username),
              not_demo_tenant(CommunityThesisPublication.tenant_id)), 0),
        else_=1)
    order = (
        (case((func.upper(CommunityThesisPublication.ticker)
               == needle.upper(), 0), else_=1), followed_first, demo_last)
        if needle else (followed_first, demo_last)
    )
    # Paginación como el resto de listas v1 (empresas/watchlist/screen):
    # total real + has_more/next_offset, sin truncar en silencio a 100.
    # El conteo usa el mismo stmt visible; can_see_in_feed no recorta nada
    # que el stmt no haya restringido ya (públicas/de pago + propias).
    page_limit = max(1, min(limit, 100))
    offset = max(0, offset)
    total = db.scalar(
        select(func.count()).select_from(stmt.subquery())
        .execution_options(include_all_tenants=True)
    ) or 0
    # Offset más allá del entero SQL: página vacía, no error de BD.
    rows = list(db.scalars(
        stmt
        .order_by(*order,
                  CommunityThesisPublication.updated_at.desc(),
                  CommunityThesisPublication.id.desc())
        .limit(page_limit)
        .offset(offset)
        .execution_options(include_all_tenants=True)
    ).all()) if offset <= 2**63 - 1 else []
    rows = [pub for pub in rows
            if can_see_in_feed(pub.visibility,
                               is_owner=_is_owner(pub, tenant_id, user_id))]
    stats = _feed_stats(db, [pub.id for pub in rows], tenant_id, user_id)
    stats["followed_authors"], stats["public_authors"] = _author_social(
        db, {(pub.tenant_id, pub.user_id) for pub in rows}, tenant_id, user_id)
    stats["visible_fork_origins"] = _visible_fork_origins(
        db, {pub.forked_from_publication_id for pub in rows if pub.forked_from_publication_id is not None},
    )
    items = [_serialize(db, pub, tenant_id, user_id, stats=stats)
             for pub in rows]
    has_more = offset + len(items) < total
    return {
        "items": items, "paywall_status": PAYWALL_PREPARED,
        "total": total, "returned": len(items),
        "limit": page_limit, "offset": offset,
        "has_more": has_more,
        "next_offset": offset + len(items) if has_more else None,
    }


def _feed_stats(db: Session, pub_ids: list[int], tenant_id: int,
                user_id: str) -> dict[str, Any]:
    """Conteos y estados del feed en lote (6 consultas, no 7 por tesis)."""
    empty: dict[str, Any] = {
        "like_counts": {}, "my_likes": set(), "comment_counts": {},
        "fork_counts": {}, "correction_counts": {}, "adoptions": {},
        "entitlements": set(), "followed_authors": set(),
        "public_authors": set(),
    }
    if not pub_ids:
        return empty

    def counts(column, *filters) -> dict[int, int]:
        return {
            pub_id: int(total) for pub_id, total in db.execute(
                select(column, func.count()).where(column.in_(pub_ids), *filters)
                .group_by(column)
                .execution_options(include_all_tenants=True)).all()
        }

    empty["like_counts"] = counts(
        CommunityThesisLike.publication_id,
        _not_demo(CommunityThesisLike.author_username),
        not_demo_tenant(CommunityThesisLike.tenant_id))
    empty["comment_counts"] = counts(
        CommunityThesisComment.publication_id, CommunityThesisComment.status == "visible",
        _not_demo(CommunityThesisComment.author_username),
        not_demo_body(CommunityThesisComment.body),
        not_demo_tenant(CommunityThesisComment.tenant_id))
    empty["fork_counts"] = counts(
        CommunityThesisPublication.forked_from_publication_id,
        _not_demo(CommunityThesisPublication.author_username),
        not_demo_tenant(CommunityThesisPublication.tenant_id))
    empty["correction_counts"] = dict(db.execute(
        select(CommunityThesisCorrection.publication_id, func.count())
        .join(CommunityThesisPublication, CommunityThesisPublication.id == CommunityThesisCorrection.publication_id)
        .where(CommunityThesisCorrection.publication_id.in_(pub_ids),
               CommunityThesisCorrection.status == "open",
               *_shared_correction_conditions())
        .group_by(CommunityThesisCorrection.publication_id)
        .execution_options(include_all_tenants=True)).all())
    empty["my_likes"] = set(db.scalars(
        select(CommunityThesisLike.publication_id).where(
            CommunityThesisLike.publication_id.in_(pub_ids),
            CommunityThesisLike.tenant_id == tenant_id,
            CommunityThesisLike.user_id == user_id,
        ).execution_options(include_all_tenants=True)).all())
    empty["adoptions"] = {
        row.publication_id: row for row in db.scalars(
            select(CommunityThesisAdoption).where(
                CommunityThesisAdoption.publication_id.in_(pub_ids),
                CommunityThesisAdoption.tenant_id == tenant_id,
                CommunityThesisAdoption.user_id == user_id,
            ).execution_options(include_all_tenants=True)).all()
    }
    empty["entitlements"] = set(db.scalars(
        select(CommunityThesisEntitlement.publication_id).where(
            CommunityThesisEntitlement.publication_id.in_(pub_ids),
            CommunityThesisEntitlement.tenant_id == tenant_id,
            CommunityThesisEntitlement.user_id == user_id,
            CommunityThesisEntitlement.revoked_at.is_(None),
        ).execution_options(include_all_tenants=True)).all())
    return empty


def _demo_hidden(db: Session, pub: CommunityThesisPublication,
                 tenant_id: int, user_id: str) -> bool:
    """Demo/E2E ajena sin opt-in: el enlace directo no es opt-in. Sin
    esto, el feed la ocultaba pero ?leer=<id> la enseñaba entera. El
    tenant manda aunque autor y título vayan limpios."""
    return (not demo_visible() and not _is_owner(pub, tenant_id, user_id)
            and (is_demo_author(pub.author_username)
                 or is_demo_title(pub.title)
                 or is_demo_tenant(db, pub.tenant_id)))


def detail(db: Session, publication_id: int) -> dict[str, Any]:
    tenant_id, user_id, _ = _identity(db)
    pub = _publication(db, publication_id)
    if _demo_hidden(db, pub, tenant_id, user_id) or not can_see_in_feed(
            pub.visibility, is_owner=_is_owner(pub, tenant_id, user_id)):
        raise CommunityThesisError(404, "Tesis no encontrada.")
    return _serialize(db, pub, tenant_id, user_id, full=True)


def _require_username(username: str | None, visibility: str) -> None:
    if visibility in ("public", "paid") and not username:
        raise CommunityThesisError(
            422, "Elige un nombre público en Comunidad antes de publicar una tesis.")


def publish_upload(db: Session, *, title: str, summary: str, ticker: str | None,
                   visibility: str, price_cents: int | None, language: str,
                   content: bytes, filename: str, content_type: str | None) -> dict[str, Any]:
    """Sube la tesis propia (cualquier formato de la biblioteca) y la publica."""
    tenant_id, user_id, username = _identity(db)
    # Título de espacios y archivo vacío: antes el título quedaba en
    # blanco en el feed y el archivo vacío reventaba dentro de la
    # ingesta sin decir qué faltaba.
    if len((title or "").strip()) < 2:
        raise CommunityThesisError(
            422, "Escribe un título para tu tesis (al menos 2 caracteres).")
    if not content:
        raise CommunityThesisError(422, "Elige el archivo de tu tesis.")
    try:
        vis, price = validate_visibility_price(visibility, price_cents)
        normalized_ticker = validate_community_ticker(
            normalize_knowledge_ticker(ticker))
    except ValueError as exc:
        raise CommunityThesisError(422, str(exc)) from exc
    _require_username(username, vis)
    since = datetime.now(UTC) - timedelta(days=1)
    recent = db.scalar(
        select(func.count()).select_from(CommunityThesisPublication).where(
            CommunityThesisPublication.tenant_id == tenant_id,
            CommunityThesisPublication.user_id == user_id,
            CommunityThesisPublication.created_at >= since,
        ).execution_options(include_all_tenants=True)) or 0
    if recent >= 20:
        raise CommunityThesisError(429, "Límite diario de tesis subidas alcanzado.")
    result = KnowledgeLibraryService().ingest_bytes(
        db, title=title.strip(), document_type="own_thesis", author=username,
        language=language, ticker=normalized_ticker, content=content,
        filename=filename, content_type=content_type,
        extra_metadata={"community_thesis": True},
    )
    document_id = result["knowledge_document_id"]
    document = db.get(KnowledgeDocument, document_id,
                      execution_options={"include_all_tenants": True})
    if document is not None and document.document_type != "own_thesis":
        # Mismo fichero ya en tu biblioteca como libro/tesis ajena: no se
        # republica como propia por la puerta de comunidad.
        raise CommunityThesisError(
            409, "Ese documento ya está en tu biblioteca con otro tipo; "
                 "no se puede publicar como tesis propia.")
    existing = db.scalar(
        select(CommunityThesisPublication).where(
            CommunityThesisPublication.document_id == document_id
        ).execution_options(include_all_tenants=True)
    )
    if existing is not None:
        if not _is_owner(existing, tenant_id, user_id):
            raise CommunityThesisError(409, "Ese documento ya está publicado por otra cuenta.")
        # Re-subir el mismo fichero aplica lo pedido ahora: si eliges
        # privada no puede seguir pública por la subida anterior.
        existing.title = title.strip()[:400]
        existing.ticker = normalized_ticker
        existing.summary = (summary or "").strip()[:2000]
        previously_public = existing.visibility == "public"
        existing.visibility, existing.price_cents = vis, price
        existing.author_username = username or existing.author_username
        if vis != "private" and existing.published_at is None:
            existing.published_at = datetime.now(UTC)
        withdrawn = _sync_document_visibility(db, document_id, vis, price, previously_public=previously_public)
        db.commit()
        purge_vectors(tenant_id, withdrawn)
        db.refresh(existing)
        return _serialize(db, existing, tenant_id, user_id, full=True)
    pub = CommunityThesisPublication(
        user_id=user_id, author_username=username, document_id=document_id,
        title=title.strip()[:400], ticker=normalized_ticker,
        summary=(summary or "").strip()[:2000], visibility=vis, price_cents=price,
        paywall_status=PAYWALL_PREPARED, version=1,
        published_at=datetime.now(UTC) if vis != "private" else None,
    )
    db.add(pub)
    withdrawn = _sync_document_visibility(db, document_id, vis, price)
    db.commit()
    purge_vectors(tenant_id, withdrawn)
    db.refresh(pub)
    return _serialize(db, pub, tenant_id, user_id, full=True)


def update_visibility(db: Session, publication_id: int, *, visibility: str,
                      price_cents: int | None, summary: str | None) -> dict[str, Any]:
    tenant_id, user_id, username = _identity(db)
    pub = _publication(db, publication_id)
    if not _is_owner(pub, tenant_id, user_id):
        raise CommunityThesisError(403, "Solo el autor puede cambiar la visibilidad.")
    try:
        vis, price = validate_visibility_price(visibility, price_cents)
    except ValueError as exc:
        raise CommunityThesisError(422, str(exc)) from exc
    _require_username(username or pub.author_username, vis)
    previously_public = pub.visibility == "public"
    pub.visibility, pub.price_cents = vis, price
    pub.author_username = username or pub.author_username
    if summary is not None:
        pub.summary = summary.strip()[:2000]
    if vis != "private" and pub.published_at is None:
        pub.published_at = datetime.now(UTC)
    withdrawn = _sync_document_visibility(db, pub.document_id, vis, price, previously_public=previously_public)
    db.commit()
    purge_vectors(tenant_id, withdrawn)
    db.refresh(pub)
    return _serialize(db, pub, tenant_id, user_id, full=True)


def publish_new_version(db: Session, publication_id: int, *, content: bytes,
                        filename: str, content_type: str | None,
                        language: str = "es") -> dict[str, Any]:
    """Nueva versión del autor: los adoptantes la reciben al sincronizar."""
    tenant_id, user_id, username = _identity(db)
    pub = _publication(db, publication_id)
    if not _is_owner(pub, tenant_id, user_id):
        raise CommunityThesisError(403, "Solo el autor puede publicar una nueva versión.")
    if not content:
        raise CommunityThesisError(422, "Elige el archivo de la nueva versión.")
    result = KnowledgeLibraryService().ingest_bytes(
        db, title=pub.title, document_type="own_thesis", author=username,
        language=language, ticker=pub.ticker, content=content,
        filename=filename, content_type=content_type,
        extra_metadata={"community_thesis": True, "publication_id": pub.id},
    )
    if result["knowledge_document_id"] != pub.document_id:
        document = db.get(KnowledgeDocument, result["knowledge_document_id"],
                          execution_options={"include_all_tenants": True})
        if document is not None and document.document_type != "own_thesis":
            # Mismo fichero ya en tu biblioteca como libro/tesis ajena: la
            # nueva versión no puede convertirlo en tu tesis publicada
            # (publish_upload ya lo impedía; aquí faltaba).
            raise CommunityThesisError(
                409, "Ese documento ya está en tu biblioteca con otro tipo; "
                     "no se puede publicar como tesis propia.")
        other = db.scalar(
            select(CommunityThesisPublication).where(
                CommunityThesisPublication.document_id
                == result["knowledge_document_id"],
                CommunityThesisPublication.id != pub.id,
            ).execution_options(include_all_tenants=True))
        if other is not None:
            raise CommunityThesisError(
                409, "Ese fichero ya es la tesis de otra publicación.")
        previous_document_id = pub.document_id
        pub.document_id = result["knowledge_document_id"]
        pub.version += 1
        # La ventana de noticias que invalidan arranca en esta versión.
        if pub.visibility != "private":
            pub.published_at = datetime.now(UTC)
        withdrawn = _sync_document_visibility(db, pub.document_id, pub.visibility, pub.price_cents)
        # La versión anterior deja de compartirse: si era pública quedaba
        # community en Biblioteca y se leía gratis aunque la tesis pasara
        # luego a privada o de pago. Solo si ninguna otra publicación la usa.
        still_used = db.scalar(
            select(CommunityThesisPublication.id).where(
                CommunityThesisPublication.document_id == previous_document_id,
                CommunityThesisPublication.id != pub.id,
            ).execution_options(include_all_tenants=True))
        if still_used is None:
            withdrawn.extend(_sync_document_visibility(
                db, previous_document_id, "private", previously_public=pub.visibility == "public",
            ))
        # La nueva versión manda sobre las correcciones PER: si retiró
        # la afirmación, su corrección se resuelve en la misma
        # transacción en vez de quedar abierta contra un texto que ya
        # no existe.
        _resolve_stale_per_corrections(
            db, pub, current_claimed=_claimed_per_values(db, pub.document_id))
        db.commit()
        purge_vectors(tenant_id, withdrawn)
        db.refresh(pub)
    return _serialize(db, pub, tenant_id, user_id, full=True)


def checkout_prepared(db: Session, publication_id: int) -> dict[str, Any]:
    """Pago preparado sin cobrar: no crea derecho ni llama a ningún proveedor."""
    tenant_id, user_id, _ = _identity(db)
    pub = _publication(db, publication_id)
    if not can_see_in_feed(pub.visibility, is_owner=_is_owner(pub, tenant_id, user_id)):
        # Misma respuesta que el detalle: un 422 aquí confirmaba que la
        # tesis privada ajena existe (oráculo de enumeración por id).
        raise CommunityThesisError(404, "Tesis no encontrada.")
    if _is_owner(pub, tenant_id, user_id):
        raise CommunityThesisError(422, "Ya es tu tesis: no necesitas comprarla.")
    if pub.visibility != "paid":
        raise CommunityThesisError(422, "Esta tesis no es de pago; puedes adoptarla directamente.")
    return {
        "status": PAYWALL_PREPARED,
        "charged": False,
        "entitlement_granted": _has_entitlement(db, pub.id, tenant_id, user_id),
        "price_cents": pub.price_cents,
        "currency": pub.currency,
        "message": ("El pago está preparado pero aún no se cobra: falta conectar "
                    "Stripe y completar la revisión legal. No se te ha cobrado nada."),
    }


def _copy_into_my_library(db: Session, pub: CommunityThesisPublication,
                          adoption: CommunityThesisAdoption | None) -> CommunityThesisAdoption:
    """Copia (o re-sincroniza) la tesis en la biblioteca del adoptante.

    La copia es un documento propio del adoptante: su Cerebro la recupera y
    cita como cualquier lectura, con la procedencia en los metadatos. Las
    correcciones abiertas viajan como fragmento final para que el Cerebro
    no repita el error corregido.
    """
    source = db.get(KnowledgeDocument, pub.document_id,
                    execution_options={"include_all_tenants": True})
    if source is None:
        raise CommunityThesisError(404, "El documento de la tesis ya no existe.")
    if adoption is None:
        adoption = CommunityThesisAdoption(
            user_id=str(db.info.get("user_id")), publication_id=pub.id,
            adopted_version=pub.version, updates_enabled=True,
        )
        db.add(adoption)
        db.flush()
    from app.services.knowledge_rag.withdrawal import detach_document, purge_vectors

    copy = None
    withdrawn = []
    if adoption.copied_document_id:
        copy = db.get(KnowledgeDocument, adoption.copied_document_id)
    if copy is not None:
        withdrawn = detach_document(db, copy)
    if copy is None:
        copy = KnowledgeDocument(
            title=pub.title, author=pub.author_username,
            document_type="third_party_thesis", ticker=pub.ticker,
            language=source.language, status="ready",
            publication_date=source.publication_date,
            metadata_={},
        )
        db.add(copy)
        db.flush()
        adoption.copied_document_id = copy.id
    copy.title, copy.author, copy.ticker = pub.title, pub.author_username, pub.ticker
    copy.metadata_ = {
        "visibility": "tenant_private",
        "adopted_from_publication_id": pub.id,
        "adopted_version": pub.version,
        "author_username": pub.author_username,
        "visibility_at_adoption": pub.visibility,
    }
    db.execute(delete(KnowledgeChunk).where(
        KnowledgeChunk.knowledge_document_id == copy.id))
    chunks = _chunks(db, pub.document_id)
    for index, chunk in enumerate(chunks):
        db.add(KnowledgeChunk(
            knowledge_document_id=copy.id, chunk_index=index, content=chunk.content,
            page_number=chunk.page_number, section_title=chunk.section_title,
            token_count=chunk.token_count,
            source_locator={"adopted_from_publication_id": pub.id,
                            "source_chunk_index": chunk.chunk_index,
                            "page": chunk.page_number},
            metadata_={"adopted": True, "author_username": pub.author_username},
        ))
    corrections = [c for c in _corrections(db, pub.id) if c.status == "open"]
    if corrections:
        lines = ["Correcciones del Cerebro sobre esta tesis adoptada:"]
        for c in corrections:
            lines.append(f"- {c.correction} Cita: {c.citation}")
        db.add(KnowledgeChunk(
            knowledge_document_id=copy.id, chunk_index=len(chunks),
            content="\n".join(lines), section_title="Correcciones del Cerebro",
            token_count=len(" ".join(lines).split()),
            source_locator={"adopted_from_publication_id": pub.id, "corrections": True},
            metadata_={"adopted": True, "corrections": True},
        ))
    adoption.adopted_version = pub.version
    adoption.last_synced_at = datetime.now(UTC)
    db.commit()
    purge_vectors(session_tenant_id(db), withdrawn)
    db.refresh(adoption)
    _reindex_copy(db, adoption.copied_document_id)
    return adoption


def adopt(db: Session, publication_id: int) -> dict[str, Any]:
    tenant_id, user_id, _ = _identity(db)
    pub = _publication(db, publication_id, for_update=True)
    if _is_owner(pub, tenant_id, user_id):
        raise CommunityThesisError(422, "Ya es tu tesis: tu Cerebro ya la tiene en tu biblioteca.")
    if not can_read_full(pub.visibility, is_owner=False,
                         has_entitlement=_has_entitlement(db, pub.id, tenant_id, user_id)):
        if pub.visibility == "paid":
            raise CommunityThesisError(
                402, "Tesis de pago: el cobro está preparado pero aún no activo, "
                     "así que todavía no se puede adoptar.")
        raise CommunityThesisError(404, "Tesis no encontrada.")
    adoption = _my_adoption(db, pub.id, tenant_id, user_id)
    if (adoption is not None and adoption.adopted_version == pub.version
            and adoption.copied_document_id is not None
            and db.get(KnowledgeDocument, adoption.copied_document_id) is not None):
        data = _serialize(db, pub, tenant_id, user_id, full=True)
        db.rollback()  # suelta el bloqueo sin reescribir ni reindexar
        return data
    _copy_into_my_library(db, pub, adoption)
    return _serialize(db, pub, tenant_id, user_id, full=True)


def sync_adoption(db: Session, publication_id: int) -> dict[str, Any]:
    tenant_id, user_id, _ = _identity(db)
    pub = _publication(db, publication_id, for_update=True)
    adoption = _my_adoption(db, pub.id, tenant_id, user_id)
    if adoption is None:
        raise CommunityThesisError(404, "No has adoptado esta tesis.")
    if not can_read_full(pub.visibility, is_owner=False,
                         has_entitlement=_has_entitlement(db, pub.id, tenant_id, user_id)):
        raise CommunityThesisError(
            403, "El autor ha retirado el acceso público; tu copia queda como estaba.")
    _copy_into_my_library(db, pub, adoption)
    return _serialize(db, pub, tenant_id, user_id, full=True)


def unadopt(db: Session, publication_id: int) -> dict[str, Any]:
    tenant_id, user_id, _ = _identity(db)
    try:
        _publication(db, publication_id, for_update=True)
    except CommunityThesisError as exc:
        if exc.status != 404:
            raise
        return {"adopted": False}
    adoption = _my_adoption(db, publication_id, tenant_id, user_id)
    if adoption is None:
        db.rollback()
        return {"adopted": False}
    from app.services.knowledge_rag.withdrawal import detach_document, purge_vectors

    withdrawn = []
    if adoption.copied_document_id:
        copy = db.get(KnowledgeDocument, adoption.copied_document_id)
        if copy is not None:
            withdrawn = detach_document(db, copy)
        _delete_copy_points(db, tenant_id, adoption.copied_document_id)
        db.execute(delete(KnowledgeChunk).where(
            KnowledgeChunk.knowledge_document_id == adoption.copied_document_id))
        if copy is not None:
            db.delete(copy)
    db.delete(adoption)
    db.commit()
    purge_vectors(tenant_id, withdrawn)
    return {"adopted": False}


def _resolve_stale_per_corrections(
        db: Session, pub: CommunityThesisPublication, *,
        current_claimed: set[float], actual_per: float | None = None,
        keep_fingerprints: set[str] | None = None) -> int:
    """Cierra las correcciones PER que la versión vigente ya no sostiene.

    Antes una corrección quedaba ``open`` para siempre aunque la nueva
    versión retirara la afirmación: el detalle y el contador la seguían
    enseñando y el adoptante recibía aviso de un error ya retirado.
    Se resuelve si el PER afirmado ya no aparece en el texto vigente,
    si con el dato actual ya no hace falta corregir, o si un chequeo
    nuevo la sustituyó por la de esta versión (misma afirmación, huella
    de versión anterior). Sin dato actual y con la afirmación presente
    se conserva: no se declara resuelto lo que no se puede comprobar.
    """
    resolved = 0
    for correction in _corrections(db, pub.id):
        if correction.kind != "per_mismatch":
            continue
        if keep_fingerprints is not None and correction.fingerprint in keep_fingerprints:
            continue
        claimed = (correction.citation or {}).get("claimed_per")
        try:
            claimed_value = float(claimed) if claimed is not None else None
        except (TypeError, ValueError):
            claimed_value = None
        retired = claimed_value is None or claimed_value not in current_claimed
        now_correct = (
            claimed_value is not None and actual_per is not None
            and not per_correction_needed(claimed_value, actual_per))
        superseded = (
            keep_fingerprints is not None and claimed_value is not None
            and claimed_value in current_claimed and actual_per is not None
            and per_correction_needed(claimed_value, actual_per))
        if retired or now_correct or superseded:
            correction.status = "resolved"
            correction.citation = {
                **(correction.citation or {}),
                "resolved_reason": (
                    "claim_retired" if retired else
                    "now_correct" if now_correct else "superseded"),
                "resolved_in_version": pub.version,
            }
            resolved += 1
    return resolved


def _claimed_per_values(db: Session, document_id: int) -> set[float]:
    return {
        claimed
        for chunk in _chunks(db, document_id)
        for claimed, _sentence in extract_per_claim_excerpts(chunk.content)
    }


def _actual_per(db: Session, ticker: str) -> tuple[float | None, dict[str, Any]]:
    company = db.scalar(select(Company).where(func.upper(Company.ticker) == ticker.upper()))
    if company is None:
        return None, {}
    row = db.scalar(
        select(CalculatedMetric)
        .where(CalculatedMetric.company_id == company.id,
               CalculatedMetric.metric.in_(_PER_METRIC_NAMES),
               CalculatedMetric.status == "ok",
               CalculatedMetric.value.is_not(None),
               CalculatedMetric.tenant_id.is_(None))
        .order_by(CalculatedMetric.updated_at.desc(), CalculatedMetric.id.desc())
        .limit(1)
        .execution_options(include_all_tenants=True)
    )
    if row is None or row.value is None:
        return None, {}
    # Una métrica del catálogo solo es cita comunitaria si TODOS sus
    # antecedentes pasan el filtro público ya usado para compartir fundamentales;
    # sin eso, la fórmula/ID podría filtrar un hecho manual o privado.
    fact_ids = row.source_fact_ids
    if (not isinstance(fact_ids, list) or not fact_ids
            or any(type(fid) is not int or fid < 1 for fid in fact_ids)
            or row not in _filter_private_calculated_metrics(db, [row])):
        return None, {}
    return float(row.value), {
        "metric": row.metric, "period": row.period,
        "source_fact_ids": row.source_fact_ids,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def check_corrections(db: Session, publication_id: int) -> dict[str, Any]:
    """Chequeo del Cerebro: PER contra el calculado y noticias que invalidan.

    Determinista y con citas; si falta el dato bueno no se corrige nada.
    Idempotente por huella: repetir el chequeo no duplica correcciones.
    """
    tenant_id, user_id, _ = _identity(db)
    pub = _publication(db, publication_id)
    owner = _is_owner(pub, tenant_id, user_id)
    if owner:
        # Serializa dos revisiones del autor sin bloquear vistas previas.
        pub = _publication(db, publication_id, for_update=True)
        owner = _is_owner(pub, tenant_id, user_id)
    if not can_see_in_feed(pub.visibility, is_owner=owner):
        raise CommunityThesisError(404, "Tesis no encontrada.")
    if not can_read_full(pub.visibility, is_owner=owner,
                         has_entitlement=_has_entitlement(db, pub.id, tenant_id, user_id)):
        # Sin derecho de lectura no se generan correcciones: citarían
        # fragmentos del texto de pago.
        raise CommunityThesisError(403, "Esta tesis es de pago y aún no tienes acceso.")
    chunks = _chunks(db, pub.document_id)
    created = 0
    preview: dict[str, dict[str, Any]] = {}
    seen: set[str] = set()

    def add(kind: str, key: str, claim: str, correction: str, citation: dict) -> None:
        nonlocal created
        fingerprint = correction_fingerprint(pub.id, kind, f"public-v1:{tenant_id}:{key}")
        if fingerprint in seen:
            return
        seen.add(fingerprint)
        citation = {**citation, "evidence_scope": "community_public_v1"}
        if not owner:
            preview[fingerprint] = {
                "id": -len(preview) - 1, "kind": kind, "claim_excerpt": excerpt(claim),
                "correction": correction, "citation": citation, "status": "open", "created_at": None,
            }
            return
        existing = db.scalar(select(CommunityThesisCorrection).where(
            CommunityThesisCorrection.fingerprint == fingerprint,
            CommunityThesisCorrection.publication_id == pub.id,
            CommunityThesisCorrection.tenant_id == tenant_id,
        ).execution_options(include_all_tenants=True))
        if existing is not None:
            # La misma afirmación con el dato bueno actualizado (el PER
            # calculado se mueve con el precio): se refresca la corrección
            # existente en vez de acumular una nueva por cada chequeo.
            if existing.status == "open":
                existing.claim_excerpt = excerpt(claim)
                existing.correction = correction
                existing.citation = citation
            return
        db.add(CommunityThesisCorrection(
            publication_id=pub.id, fingerprint=fingerprint, kind=kind,
            claim_excerpt=excerpt(claim), correction=correction, citation=citation,
            status="open",
        ))
        created += 1

    if pub.ticker:
        actual_per, per_citation = _actual_per(db, pub.ticker)
        if actual_per is not None:
            for chunk in chunks:
                for claimed, claim_sentence in extract_per_claim_excerpts(chunk.content):
                    if per_correction_needed(claimed, actual_per):
                        add(
                            "per_mismatch", f"v{pub.version}:{claimed}",
                            claim_sentence,
                            (f"La tesis afirma un PER de {claimed:g}x para {pub.ticker}, "
                             f"pero el PER calculado con los datos actuales es "
                             f"{actual_per:.1f}x. Revisa la valoración que dependa de ese múltiplo."),
                            {"thesis_document_id": pub.document_id,
                             "chunk_index": chunk.chunk_index,
                             "page_number": chunk.page_number,
                             "claimed_per": claimed, "actual_per": actual_per,
                             **per_citation},
                        )
        if owner:
            # Mismo cierre que al publicar versión, con el dato actual:
            # afirmación retirada, ya correcta o sustituida por la
            # huella de esta versión dejan de contar como abiertas.
            _resolve_stale_per_corrections(
                db, pub,
                current_claimed=_claimed_per_values(db, pub.document_id),
                actual_per=actual_per, keep_fingerprints=seen)
        company = db.scalar(select(Company).where(
            func.upper(Company.ticker) == pub.ticker.upper()))
        if company is not None:
            since = pub.published_at or pub.created_at
            news = list(db.scalars(
                select(NewsEvent)
                .where(NewsEvent.company_id == company.id,
                       NewsEvent.date > since,
                       NewsEvent.source.not_in(_PRIVATE_NEWS_SOURCES),
                       or_(NewsEvent.tenant_id == pub.tenant_id, NewsEvent.tenant_id.is_(None)),
                       or_(NewsEvent.affected_thesis.is_(True),
                           NewsEvent.requires_update.is_(True),
                           NewsEvent.materiality_score >= 70))
                .order_by(NewsEvent.date.desc())
                .limit(100)
                .execution_options(include_all_tenants=True)
            ).all())
            thesis_excerpt = excerpt(chunks[0].content) if chunks else pub.summary
            accepted = 0
            for item in news:
                meta = item.metadata_ if isinstance(item.metadata_, dict) else {}
                if ((item.source or "").strip().lower() in _PRIVATE_NEWS_SOURCES
                        or (item.tenant_id is not None and meta.get("public") is not True)
                        or meta.get("public") is False
                        or str(meta.get("visibility") or "").strip().lower() == "tenant_private"):
                    continue
                add(
                    "news_invalidation", f"news:{item.id}",
                    thesis_excerpt,
                    (f"Noticia posterior a la publicación que puede invalidar parte de "
                     f"la tesis de {pub.ticker}: «{item.title}». El Cerebro la marca "
                     f"para revisar los supuestos afectados antes de seguir usándola."),
                    {"thesis_document_id": pub.document_id,
                     "news_id": item.id, "news_title": item.title,
                     "news_url": item.url, "news_source": item.source,
                     "news_date": item.date.isoformat() if item.date else None},
                )
                accepted += 1
                if accepted >= 5:
                    break
    if owner and not pub.ticker:
        _resolve_stale_per_corrections(
            db, pub, current_claimed=_claimed_per_values(db, pub.document_id))
    if owner:
        db.commit()
    data = _serialize(db, pub, tenant_id, user_id, full=True)
    if not owner:
        data["corrections"] = list(preview.values())
        data["corrections_count"] = len(preview)
    data["corrections_created"] = created
    data["preview_only"] = not owner
    return data


# --- Social sobre tesis subidas: comentarios, likes, fork, avisos -------
# Las filas sociales viven en el tenant de quien actúa. El autor las lee
# acotadas a sus publicaciones (include_all_tenants + filtro por autor):
# notificaciones derivadas, sin escrituras cross-tenant. El aviso externo
# (correo/push) solo sale si el autor activó el tipo «community_activity»
# en ese canal y el canal está configurado; sin opt-in, solo bandeja en app.

COMMUNITY_EVENT_TYPE = "community_activity"
MAX_COMMENT_CHARS = 2000
MAX_COMMENTS_PER_DAY = 30


def _visible_publication(db: Session, publication_id: int,
                         tenant_id: int, user_id: str, *, for_update: bool = False) -> CommunityThesisPublication:
    pub = _publication(db, publication_id, for_update=for_update)
    # Comentar/me gusta/fork/adopción sobre demo oculta: mismo 404 que
    # el detalle, para no interactuar con lo que no se puede ver.
    if _demo_hidden(db, pub, tenant_id, user_id) or not can_see_in_feed(
            pub.visibility, is_owner=_is_owner(pub, tenant_id, user_id)):
        raise CommunityThesisError(404, "Tesis no encontrada.")
    return pub


def _comment_out(row: CommunityThesisComment, tenant_id: int, user_id: str,
                 pub: CommunityThesisPublication,
                 followed_authors: set[tuple[int, str]] | None = None,
                 public_authors: set[tuple[int, str]] | None = None,
                 ) -> dict[str, Any]:
    mine = row.tenant_id == tenant_id and row.user_id == user_id
    pair = (row.tenant_id, row.user_id)
    return {
        "id": row.id,
        "author": public_alias(row.author_username),
        "author_following": not mine and pair in (followed_authors or set()),
        "author_profile_public": not mine and pair in (public_authors or set()),
        "body": row.body,
        "mine": mine,
        "can_delete": mine or _is_owner(pub, tenant_id, user_id),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def list_comments(db: Session, publication_id: int, *, limit: int = 100,
                  offset: int = 0) -> dict[str, Any]:
    tenant_id, user_id, _ = _identity(db)
    pub = _visible_publication(db, publication_id, tenant_id, user_id)
    page_limit = max(1, min(limit, 200))
    page_offset = max(0, offset)
    visible = [
        CommunityThesisComment.publication_id == pub.id,
        CommunityThesisComment.status == "visible",
    ]
    if not demo_visible():
        # Comentarios demo/E2E sobre una tesis real: fuera de la lista y
        # de su total (el contador del feed ya los excluía). Lo propio
        # se ve para poder borrarlo.
        visible.append(or_(
            and_(CommunityThesisComment.tenant_id == tenant_id,
                 CommunityThesisComment.user_id == user_id),
            and_(_not_demo(CommunityThesisComment.author_username),
                 not_demo_body(CommunityThesisComment.body),
                 not_demo_tenant(CommunityThesisComment.tenant_id)),
        ))
    # Total real + has_more/next_offset como el feed: sin esto, el
    # comentario 101 en adelante no existía para quien leía la
    # conversación (truncado silencioso a los 100 primeros).
    total = db.scalar(
        select(func.count()).select_from(CommunityThesisComment)
        .where(*visible)
        .execution_options(include_all_tenants=True)
    ) or 0
    rows = list(db.scalars(
        select(CommunityThesisComment)
        .where(*visible)
        .order_by(CommunityThesisComment.created_at, CommunityThesisComment.id)
        .limit(page_limit)
        .offset(page_offset)
        .execution_options(include_all_tenants=True)
    ).all()) if page_offset <= 2**63 - 1 else []
    followed, public = _author_social(
        db, {(r.tenant_id, r.user_id) for r in rows}, tenant_id, user_id)
    has_more = page_offset + len(rows) < total
    return {
        "items": [_comment_out(r, tenant_id, user_id, pub, followed, public)
                  for r in rows],
        "total": int(total), "returned": len(rows),
        "limit": page_limit, "offset": page_offset,
        "has_more": has_more,
        "next_offset": page_offset + len(rows) if has_more else None,
    }


def create_comment(db: Session, publication_id: int, body: str) -> dict[str, Any]:
    tenant_id, user_id, username = _identity(db)
    pub = _visible_publication(db, publication_id, tenant_id, user_id)
    clean = " ".join((body or "").split())
    if not clean or len(clean) > MAX_COMMENT_CHARS:
        raise CommunityThesisError(
            422, f"El comentario debe tener entre 1 y {MAX_COMMENT_CHARS} caracteres.")
    # Misma moderacion que comentarios de tesis y foro: aqui solo se
    # comprobaba la longitud y entraban correos, telefonos, IBAN, enlaces
    # de captacion y promesas de rentabilidad a la vista de la comunidad.
    if _thesis_comments._EMAIL_RE.search(clean) or _thesis_comments._IBAN_RE.search(clean) \
            or _thesis_comments._PHONE_RE.search(clean):
        raise CommunityThesisError(
            422, "Sin datos personales (correo, telefono o IBAN) en los comentarios.")
    if _thesis_comments._PROMISE_RE.search(clean):
        raise CommunityThesisError(
            422, "Sin promesas de rentabilidad: comparte tu razonamiento, no una garantia.")
    if _thesis_comments._LINK_RE.search(clean) or _thesis_comments._MENTION_RE.search(clean):
        raise CommunityThesisError(
            422, "Sin enlaces ni menciones: solo texto.")
    if _thesis_comments._MARKUP_RE.search(unescape(clean)):
        raise CommunityThesisError(422, "Sin marcado: solo texto.")
    if not username:
        raise CommunityThesisError(
            422, "Elige un nombre público en Comunidad antes de comentar.")
    since = datetime.now(UTC) - timedelta(days=1)
    recent = db.scalar(
        select(func.count()).select_from(CommunityThesisComment).where(
            CommunityThesisComment.tenant_id == tenant_id,
            CommunityThesisComment.user_id == user_id,
            CommunityThesisComment.created_at >= since,
        ).execution_options(include_all_tenants=True)) or 0
    if recent >= MAX_COMMENTS_PER_DAY:
        raise CommunityThesisError(429, "Límite diario de comentarios alcanzado.")
    row = CommunityThesisComment(
        user_id=user_id, author_username=username,
        publication_id=pub.id, body=clean,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    _notify_author(db, pub, kind="comment", actor=username)
    return _comment_out(row, tenant_id, user_id, pub)


def delete_comment(db: Session, publication_id: int, comment_id: int) -> dict[str, Any]:
    tenant_id, user_id, _ = _identity(db)
    pub = _visible_publication(db, publication_id, tenant_id, user_id)
    row = db.scalar(
        select(CommunityThesisComment)
        .where(CommunityThesisComment.id == comment_id,
               CommunityThesisComment.publication_id == pub.id)
        .with_for_update()
        .execution_options(include_all_tenants=True)
    )
    if row is None:
        raise CommunityThesisError(404, "Comentario no encontrado.")
    mine = row.tenant_id == tenant_id and row.user_id == user_id
    if not mine and not _is_owner(pub, tenant_id, user_id):
        raise CommunityThesisError(
            403, "Solo quien comentó o el autor de la tesis puede borrarlo.")
    if mine:
        db.delete(row)
    else:
        # El dueño ya puede moderar solo su propia publicación. Conserva
        # el incidente para cuotas, sin retener el texto ni mostrar avisos.
        row.status, row.body = "removed", ""
    db.commit()
    return {"deleted": True, "id": comment_id}


def toggle_like(db: Session, publication_id: int) -> dict[str, Any]:
    tenant_id, user_id, username = _identity(db)
    pub = _visible_publication(db, publication_id, tenant_id, user_id, for_update=True)
    row = db.scalar(
        select(CommunityThesisLike).where(
            CommunityThesisLike.publication_id == pub.id,
            CommunityThesisLike.tenant_id == tenant_id,
            CommunityThesisLike.user_id == user_id,
        ).execution_options(include_all_tenants=True))
    if row is not None:
        db.delete(row)
        db.commit()
        liked = False
    elif _is_owner(pub, tenant_id, user_id):
        # El contador de likes es señal de otros lectores: el autor no
        # puede inflar el de su propia tesis (un like propio antiguo sí
        # se puede retirar por la rama de arriba).
        raise CommunityThesisError(
            422, "No puedes dar me gusta a tu propia tesis.")
    else:
        db.add(CommunityThesisLike(
            user_id=user_id, author_username=username, publication_id=pub.id))
        db.commit()
        liked = True
        _notify_author(db, pub, kind="like", actor=username)
    count = db.scalar(
        select(func.count()).select_from(CommunityThesisLike).where(
            CommunityThesisLike.publication_id == pub.id,
            _not_demo(CommunityThesisLike.author_username),
            not_demo_tenant(CommunityThesisLike.tenant_id),
        ).execution_options(include_all_tenants=True)) or 0
    return {"liked": liked, "like_count": int(count)}


def fork(db: Session, publication_id: int) -> dict[str, Any]:
    """Fork tipo GitHub: copia propia editable que diverge de la original.

    Nace privada (el forkero decide si la publica), con procedencia
    visible (``forked_from_*``) y sin sincronización: adoptar sigue siendo
    la vía que sigue las versiones del autor. De pago solo con derecho.
    Idempotente: un fork por persona y publicación de origen.
    """
    tenant_id, user_id, username = _identity(db)
    pub = _visible_publication(db, publication_id, tenant_id, user_id, for_update=True)
    if _is_owner(pub, tenant_id, user_id):
        raise CommunityThesisError(422, "Ya es tu tesis: no necesitas hacer fork.")
    if not can_read_full(pub.visibility, is_owner=False,
                         has_entitlement=_has_entitlement(db, pub.id, tenant_id, user_id)):
        raise CommunityThesisError(
            402, "Tesis de pago: el cobro está preparado pero aún no activo, "
                 "así que todavía no se puede hacer fork.")
    existing = db.scalar(
        select(CommunityThesisPublication).where(
            CommunityThesisPublication.forked_from_publication_id == pub.id,
            CommunityThesisPublication.tenant_id == tenant_id,
            CommunityThesisPublication.user_id == user_id,
        ).execution_options(include_all_tenants=True))
    if existing is not None:
        data = _serialize(db, existing, tenant_id, user_id, full=True)
        db.rollback()  # suelta el bloqueo en el camino idempotente
        return data
    source = db.get(KnowledgeDocument, pub.document_id,
                    execution_options={"include_all_tenants": True})
    if source is None:
        raise CommunityThesisError(404, "El documento de la tesis ya no existe.")
    copy = KnowledgeDocument(
        title=pub.title, author=username, document_type="own_thesis",
        ticker=pub.ticker, language=source.language, status="ready",
        publication_date=source.publication_date,
        metadata_={"visibility": "tenant_private",
                   "forked_from_publication_id": pub.id,
                   "forked_from_author": pub.author_username,
                   "forked_from_version": pub.version},
    )
    db.add(copy)
    db.flush()
    for index, chunk in enumerate(_chunks(db, pub.document_id)):
        db.add(KnowledgeChunk(
            knowledge_document_id=copy.id, chunk_index=index,
            content=chunk.content, page_number=chunk.page_number,
            section_title=chunk.section_title, token_count=chunk.token_count,
            source_locator={"forked_from_publication_id": pub.id,
                            "source_chunk_index": chunk.chunk_index,
                            "page": chunk.page_number},
            metadata_={"forked": True, "author_username": pub.author_username},
        ))
    forked = CommunityThesisPublication(
        user_id=user_id, author_username=username, document_id=copy.id,
        title=pub.title, ticker=pub.ticker, summary=pub.summary,
        visibility="private", price_cents=None,
        paywall_status=PAYWALL_PREPARED, version=1,
        forked_from_publication_id=pub.id,
        forked_from_author=pub.author_username,
    )
    db.add(forked)
    db.commit()
    db.refresh(forked)
    _reindex_copy(db, copy.id)
    _notify_author(db, pub, kind="fork", actor=username)
    return _serialize(db, forked, tenant_id, user_id, full=True)


def _channel_opt_ins(db: Session, tenant_id: int, user_id: str) -> dict[str, bool]:
    """Opt-in del autor para actividad de comunidad, por canal."""
    from app.models import EmailPreference, PushPreference

    email = db.scalar(
        select(EmailPreference.id).where(
            EmailPreference.tenant_id == tenant_id,
            EmailPreference.user_id == user_id,
            EmailPreference.event_type == COMMUNITY_EVENT_TYPE,
            EmailPreference.enabled.is_(True),
        ).execution_options(include_all_tenants=True)) is not None
    push = db.scalar(
        select(PushPreference.id).where(
            PushPreference.tenant_id == tenant_id,
            PushPreference.user_id == user_id,
            PushPreference.event_type == COMMUNITY_EVENT_TYPE,
            PushPreference.enabled.is_(True),
        ).execution_options(include_all_tenants=True)) is not None
    return {"email": email, "push": push}


def notifications(db: Session, *, limit: int = 50) -> dict[str, Any]:
    """Bandeja: actividad ajena sobre mis tesis y correcciones en adoptadas.

    Sin filas de notificación que sincronizar: se lee la actividad social
    sobre mis publicaciones. ``channels`` dice si además saldría correo o
    push (opt-in «community_activity»); sin opt-in no sale nada externo.
    """
    tenant_id, user_id, _ = _identity(db)
    cap = max(1, min(limit, 100))
    origin = aliased(CommunityThesisPublication)
    items: list[dict[str, Any]] = []
    # Une con las publicaciones del destinatario en SQL. No hidrata toda su
    # biblioteca ni replica un IN sin límite en las tres consultas de actividad.
    for kind, model, origin_id, filters in (
        ("comment", CommunityThesisComment, CommunityThesisComment.publication_id,
         (CommunityThesisComment.status == "visible",
          *(() if demo_visible() else (
              not_demo_body(CommunityThesisComment.body),)))),
        ("like", CommunityThesisLike, CommunityThesisLike.publication_id, ()),
        ("fork", CommunityThesisPublication, CommunityThesisPublication.forked_from_publication_id, ()),
    ):
        rows = db.execute(
            select(model, origin.title).join(origin, origin.id == origin_id)
            .where(origin.tenant_id == tenant_id, origin.user_id == user_id,
                   ~((model.tenant_id == tenant_id) & (model.user_id == user_id)),
                   # Actividad demo/E2E sobre mis tesis no es bandeja real.
                   *(() if demo_visible() else (
                       _not_demo(model.author_username),
                       not_demo_tenant(model.tenant_id))),
                   *filters)
            .order_by(model.created_at.desc(), model.id.desc()).limit(cap + 1)
            .execution_options(include_all_tenants=True)
        )
        for row, title in rows:
            items.append({
                "kind": kind, "actor": public_alias(row.author_username),
                "publication_id": row.forked_from_publication_id if kind == "fork" else row.publication_id,
                "publication_title": title,
                "excerpt": excerpt(row.body, 160) if kind == "comment" else None,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            })
    # Correcciones nuevas sobre tesis que adopté: aviso interno derivado
    # (sin escrituras cross-tenant ni correo/push). Sin esto, una
    # corrección no llegaba al adoptante hasta que sincronizaba a ciegas:
    # la copia de su Cerebro seguía citando el dato corregido. El aviso
    # vive mientras la corrección sea posterior a la última sincronización
    # y desaparece al sincronizar (last_synced_at avanza).
    correction_rows = db.execute(
        select(CommunityThesisCorrection, origin.title, origin.author_username)
        .join(origin, origin.id == CommunityThesisCorrection.publication_id)
        .join(CommunityThesisAdoption,
              CommunityThesisAdoption.publication_id == origin.id)
        .where(
            CommunityThesisAdoption.tenant_id == tenant_id,
            CommunityThesisAdoption.user_id == user_id,
            CommunityThesisAdoption.updates_enabled.is_(True),
            CommunityThesisCorrection.status == "open",
            # Misma procedencia compartida que _corrections, sobre el alias.
            CommunityThesisCorrection.tenant_id == origin.tenant_id,
            CommunityThesisCorrection.citation["evidence_scope"].as_string()
            == "community_public_v1",
            func.coalesce(CommunityThesisCorrection.updated_at,
                          CommunityThesisCorrection.created_at)
            > func.coalesce(CommunityThesisAdoption.last_synced_at,
                            CommunityThesisAdoption.created_at),
        )
        .order_by(CommunityThesisCorrection.created_at.desc(),
                  CommunityThesisCorrection.id.desc())
        .limit(cap + 1)
        .execution_options(include_all_tenants=True)
    )
    for row, title, author in correction_rows:
        items.append({
            "kind": "correction", "actor": public_alias(author),
            "publication_id": row.publication_id,
            "publication_title": title,
            "excerpt": excerpt(row.correction, 160),
            "created_at": (row.updated_at or row.created_at).isoformat()
            if (row.updated_at or row.created_at) else None,
        })
    items.sort(key=lambda item: item["created_at"] or "", reverse=True)
    # has_more declarado: cortar a cap sin decirlo hacía desaparecer
    # la actividad anterior como si la bandeja estuviera completa.
    return {"items": items[:cap], "has_more": len(items) > cap,
            "channels": _channel_opt_ins(db, tenant_id, user_id)}


_NOTIFY_REDIS: dict[str, Any] = {"client": None, "down_until": 0.0}
_NOTIFY_COOLDOWN_SECONDS = 60
_NOTIFY_DEDUP_SECONDS = 600
_NOTIFY_CLAIM = """
if redis.call('EXISTS', KEYS[1], KEYS[2]) > 0 then
    return 0
end
redis.call('SET', KEYS[1], '1', 'EX', ARGV[1])
redis.call('SET', KEYS[2], '1', 'EX', ARGV[2])
return 1
"""


def _claim_external_activity(db: Session, pub: CommunityThesisPublication, kind: str) -> bool:
    # Hash tags mantienen ambas claves en la misma ranura del cluster Redis.
    target = hashlib.sha256(f"{pub.tenant_id}:{pub.user_id}".encode()).hexdigest()
    sender = hashlib.sha256(f"{db.info.get('tenant_id')}:{db.info.get('user_id')}".encode()).hexdigest()
    key = f"community-alert:v1:{{{target}}}"
    client = redis_client_with_backoff(_NOTIFY_REDIS, connect_timeout=0.25, socket_timeout=0.4)
    if client is None:
        return False  # La bandeja en app se deriva de actividad y no depende de Redis.
    try:
        return bool(client.eval(
            _NOTIFY_CLAIM, 2, f"{key}:recipient", f"{key}:{sender}:{pub.id}:{kind}",
            _NOTIFY_COOLDOWN_SECONDS, _NOTIFY_DEDUP_SECONDS,
        ))
    except Exception:  # noqa: BLE001 - nunca enviar sin poder aplicar el límite
        redis_down(_NOTIFY_REDIS)
        return False


def _notify_author(db: Session, pub: CommunityThesisPublication, *,
                   kind: str, actor: str | None) -> None:
    """Aviso externo al autor, solo si el canal existe y tiene opt-in.

    Best-effort: un fallo de correo/push nunca rompe comentar/like/fork.
    Sin opt-in «community_activity» del autor no se lee ni su dirección ni
    sus dispositivos, y jamás se usa el destino global de alertas.
    """
    if pub.tenant_id is None or (actor and actor == pub.author_username
                                 and pub.user_id == str(db.info.get("user_id"))):
        return
    if _is_owner(pub, int(db.info.get("tenant_id") or 0),
                 str(db.info.get("user_id") or "")):
        return
    try:
        channels = _channel_opt_ins(db, pub.tenant_id, pub.user_id)
        if not any(channels.values()) or not _claim_external_activity(db, pub, kind):
            return
        from app.core.config import get_settings

        settings = get_settings()
        who = f"@{actor}" if actor else "Un miembro"
        verb = {"comment": "ha comentado", "like": "ha dado me gusta a",
                "fork": "ha hecho fork de"}[kind]
        title = "Actividad en tu tesis de la comunidad"
        text = f"{who} {verb} tu tesis «{pub.title}». Míralo en Comunidad."
        if channels["email"]:
            from app.models import UserEmailBinding
            from app.services.email_delivery import (
                EmailContent,
                send_email,
                smtp_host_configured,
            )

            binding = db.scalar(
                select(UserEmailBinding).where(
                    UserEmailBinding.tenant_id == pub.tenant_id,
                    UserEmailBinding.user_id == pub.user_id,
                ).execution_options(include_all_tenants=True))
            if binding is not None and smtp_host_configured(settings):
                send_email(settings, EmailContent(subject=title, text=text),
                           to=[binding.address])
        if channels["push"]:
            from app.services import web_push

            web_push.send_community_payload(
                db, settings, tenant_id=pub.tenant_id, user_id=pub.user_id,
                title=title, body=text, url="/comunidad")
    except Exception:  # noqa: BLE001 - aviso best-effort, nunca rompe la acción
        db.rollback()
