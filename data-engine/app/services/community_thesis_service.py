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

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.models import CalculatedMetric, Company, KnowledgeChunk, KnowledgeDocument, NewsEvent
from app.models.community_thesis import (
    CommunityThesisAdoption,
    CommunityThesisCorrection,
    CommunityThesisEntitlement,
    CommunityThesisPublication,
)
from app.services.community_thesis_rules import (
    PAYWALL_PREPARED,
    can_read_full,
    can_see_in_feed,
    correction_fingerprint,
    excerpt,
    extract_per_claims,
    per_correction_needed,
    validate_visibility_price,
)
from app.services.knowledge_library_service import KnowledgeLibraryService, normalize_knowledge_ticker

_PER_METRIC_NAMES = ("pe_ratio", "per", "price_earnings", "price_to_earnings", "pe_ttm")
_PRIVATE_NEWS_SOURCES = ("seed", "manual", "test", "dummy", "placeholder")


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


def _publication(db: Session, publication_id: int) -> CommunityThesisPublication:
    pub = db.get(
        CommunityThesisPublication, publication_id,
        execution_options={"include_all_tenants": True},
    )
    if pub is None:
        raise CommunityThesisError(404, "Tesis no encontrada.")
    return pub


def _is_owner(pub: CommunityThesisPublication, tenant_id: int, user_id: str) -> bool:
    return pub.tenant_id == tenant_id and pub.user_id == user_id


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


def _corrections(db: Session, pub_id: int) -> list[CommunityThesisCorrection]:
    return list(db.scalars(
        select(CommunityThesisCorrection)
        .where(CommunityThesisCorrection.publication_id == pub_id)
        .order_by(CommunityThesisCorrection.created_at, CommunityThesisCorrection.id)
        .execution_options(include_all_tenants=True)
    ).all())


def _serialize(db: Session, pub: CommunityThesisPublication, tenant_id: int, user_id: str,
               *, full: bool = False) -> dict[str, Any]:
    owner = _is_owner(pub, tenant_id, user_id)
    entitled = owner or _has_entitlement(db, pub.id, tenant_id, user_id)
    readable = can_read_full(pub.visibility, is_owner=owner, has_entitlement=entitled)
    adoption = None if owner else _my_adoption(db, pub.id, tenant_id, user_id)
    corrections = _corrections(db, pub.id) if readable else []
    data: dict[str, Any] = {
        "id": pub.id,
        "title": pub.title,
        "ticker": pub.ticker,
        "summary": pub.summary,
        "author": pub.author_username,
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
        "corrections_count": len(corrections),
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


def feed(db: Session, *, limit: int = 50) -> dict[str, Any]:
    tenant_id, user_id, _ = _identity(db)
    rows = list(db.scalars(
        select(CommunityThesisPublication)
        .where(or_(
            CommunityThesisPublication.visibility.in_(("public", "paid")),
            (CommunityThesisPublication.tenant_id == tenant_id)
            & (CommunityThesisPublication.user_id == user_id),
        ))
        .order_by(CommunityThesisPublication.updated_at.desc(),
                  CommunityThesisPublication.id.desc())
        .limit(max(1, min(limit, 100)))
        .execution_options(include_all_tenants=True)
    ).all())
    items = [_serialize(db, pub, tenant_id, user_id) for pub in rows
             if can_see_in_feed(pub.visibility, is_owner=_is_owner(pub, tenant_id, user_id))]
    return {"items": items, "paywall_status": PAYWALL_PREPARED}


def detail(db: Session, publication_id: int) -> dict[str, Any]:
    tenant_id, user_id, _ = _identity(db)
    pub = _publication(db, publication_id)
    if not can_see_in_feed(pub.visibility, is_owner=_is_owner(pub, tenant_id, user_id)):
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
    try:
        vis, price = validate_visibility_price(visibility, price_cents)
        normalized_ticker = normalize_knowledge_ticker(ticker)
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
    existing = db.scalar(
        select(CommunityThesisPublication).where(
            CommunityThesisPublication.document_id == document_id
        ).execution_options(include_all_tenants=True)
    )
    if existing is not None:
        if not _is_owner(existing, tenant_id, user_id):
            raise CommunityThesisError(409, "Ese documento ya está publicado por otra cuenta.")
        return _serialize(db, existing, tenant_id, user_id, full=True)
    pub = CommunityThesisPublication(
        user_id=user_id, author_username=username, document_id=document_id,
        title=title.strip()[:400], ticker=normalized_ticker,
        summary=(summary or "").strip()[:2000], visibility=vis, price_cents=price,
        paywall_status=PAYWALL_PREPARED, version=1,
        published_at=datetime.now(UTC) if vis != "private" else None,
    )
    db.add(pub)
    db.commit()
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
    pub.visibility, pub.price_cents = vis, price
    pub.author_username = username or pub.author_username
    if summary is not None:
        pub.summary = summary.strip()[:2000]
    if vis != "private" and pub.published_at is None:
        pub.published_at = datetime.now(UTC)
    db.commit()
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
    result = KnowledgeLibraryService().ingest_bytes(
        db, title=pub.title, document_type="own_thesis", author=username,
        language=language, ticker=pub.ticker, content=content,
        filename=filename, content_type=content_type,
        extra_metadata={"community_thesis": True, "publication_id": pub.id},
    )
    if result["knowledge_document_id"] != pub.document_id:
        pub.document_id = result["knowledge_document_id"]
        pub.version += 1
        db.commit()
        db.refresh(pub)
    return _serialize(db, pub, tenant_id, user_id, full=True)


def checkout_prepared(db: Session, publication_id: int) -> dict[str, Any]:
    """Pago preparado sin cobrar: no crea derecho ni llama a ningún proveedor."""
    tenant_id, user_id, _ = _identity(db)
    pub = _publication(db, publication_id)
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
    copy = None
    if adoption.copied_document_id:
        copy = db.get(KnowledgeDocument, adoption.copied_document_id)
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
    db.refresh(adoption)
    return adoption


def adopt(db: Session, publication_id: int) -> dict[str, Any]:
    tenant_id, user_id, _ = _identity(db)
    pub = _publication(db, publication_id)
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
    _copy_into_my_library(db, pub, adoption)
    return _serialize(db, pub, tenant_id, user_id, full=True)


def sync_adoption(db: Session, publication_id: int) -> dict[str, Any]:
    tenant_id, user_id, _ = _identity(db)
    pub = _publication(db, publication_id)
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
    adoption = _my_adoption(db, publication_id, tenant_id, user_id)
    if adoption is None:
        return {"adopted": False}
    if adoption.copied_document_id:
        db.execute(delete(KnowledgeChunk).where(
            KnowledgeChunk.knowledge_document_id == adoption.copied_document_id))
        copy = db.get(KnowledgeDocument, adoption.copied_document_id)
        if copy is not None:
            db.delete(copy)
    db.delete(adoption)
    db.commit()
    return {"adopted": False}


def _actual_per(db: Session, ticker: str) -> tuple[float | None, dict[str, Any]]:
    company = db.scalar(select(Company).where(func.upper(Company.ticker) == ticker.upper()))
    if company is None:
        return None, {}
    row = db.scalar(
        select(CalculatedMetric)
        .where(CalculatedMetric.company_id == company.id,
               CalculatedMetric.metric.in_(_PER_METRIC_NAMES),
               CalculatedMetric.status == "ok",
               CalculatedMetric.value.is_not(None))
        .order_by(CalculatedMetric.updated_at.desc(), CalculatedMetric.id.desc())
        .execution_options(include_all_tenants=True)
    )
    if row is None or row.value is None:
        return None, {}
    return float(row.value), {
        "metric": row.metric, "period": row.period, "formula": row.formula,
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
    if not can_see_in_feed(pub.visibility, is_owner=owner):
        raise CommunityThesisError(404, "Tesis no encontrada.")
    if not can_read_full(pub.visibility, is_owner=owner,
                         has_entitlement=_has_entitlement(db, pub.id, tenant_id, user_id)):
        # Sin derecho de lectura no se generan correcciones: citarían
        # fragmentos del texto de pago.
        raise CommunityThesisError(403, "Esta tesis es de pago y aún no tienes acceso.")
    chunks = _chunks(db, pub.document_id)
    created = 0

    def add(kind: str, key: str, claim: str, correction: str, citation: dict) -> None:
        nonlocal created
        fingerprint = correction_fingerprint(pub.id, kind, key)
        exists = db.scalar(select(CommunityThesisCorrection.id).where(
            CommunityThesisCorrection.fingerprint == fingerprint
        ).execution_options(include_all_tenants=True))
        if exists is not None:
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
                for claimed in extract_per_claims(chunk.content):
                    if per_correction_needed(claimed, actual_per):
                        add(
                            "per_mismatch", f"v{pub.version}:{claimed}:{round(actual_per, 2)}",
                            chunk.content,
                            (f"La tesis afirma un PER de {claimed:g}x para {pub.ticker}, "
                             f"pero el PER calculado con los datos actuales es "
                             f"{actual_per:.1f}x. Revisa la valoración que dependa de ese múltiplo."),
                            {"thesis_document_id": pub.document_id,
                             "chunk_index": chunk.chunk_index,
                             "page_number": chunk.page_number,
                             "claimed_per": claimed, "actual_per": actual_per,
                             **per_citation},
                        )
        company = db.scalar(select(Company).where(
            func.upper(Company.ticker) == pub.ticker.upper()))
        if company is not None:
            since = pub.published_at or pub.created_at
            news = list(db.scalars(
                select(NewsEvent)
                .where(NewsEvent.company_id == company.id,
                       NewsEvent.date > since,
                       NewsEvent.source.not_in(_PRIVATE_NEWS_SOURCES),
                       or_(NewsEvent.affected_thesis.is_(True),
                           NewsEvent.requires_update.is_(True),
                           NewsEvent.materiality_score >= 70))
                .order_by(NewsEvent.date.desc())
                .limit(5)
                .execution_options(include_all_tenants=True)
            ).all())
            thesis_excerpt = excerpt(chunks[0].content) if chunks else pub.summary
            for item in news:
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
    if created:
        db.commit()
    data = _serialize(db, pub, tenant_id, user_id, full=True)
    data["corrections_created"] = created
    return data
