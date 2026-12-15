"""Comunidad de tesis tipo Substack/GitHub.

Cuatro tablas. La publicación envuelve un ``KnowledgeDocument`` propio
(``own_thesis``, subido en cualquier formato que la biblioteca ya extrae:
PDF, DOCX, EPUB, HTML, MD, TXT, XLSX, CSV) con visibilidad
privada/pública/de pago. Adoptar copia documento+fragmentos a la biblioteca
del adoptante (``third_party_thesis``), de modo que su Cerebro personal lo
recupera con el RAG tenant-scoped existente sin abrir lecturas cross-tenant
en el retrieval. Las actualizaciones se sincronizan en modo pull desde la
sesión del adoptante (las escrituras cross-tenant están prohibidas).

Pago: solo preparado. ``price_cents`` y ``paywall_status`` quedan fijados y
``community_thesis_entitlements`` es donde aterrizará el derecho cuando
existan Stripe y revisión legal; hoy ningún checkout cobra ni concede.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.entities import TenantOwnedMixin, TimestampMixin


class CommunityThesisPublication(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "community_thesis_publications"
    __table_args__ = (
        Index("ix_community_thesis_feed", "visibility", "updated_at"),
        Index("ix_community_thesis_author", "tenant_id", "user_id"),
        UniqueConstraint("document_id", name="uq_community_thesis_document"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    author_username: Mapped[str | None] = mapped_column(String(80), nullable=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("knowledge_documents.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(400))
    ticker: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    visibility: Mapped[str] = mapped_column(String(16), default="private", index=True)
    price_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    paywall_status: Mapped[str] = mapped_column(String(32), default="prepared_no_charge")
    version: Mapped[int] = mapped_column(Integer, default=1)
    # Fork: copia propia que diverge de la original (sin sincronización,
    # a diferencia de adoptar). La procedencia queda siempre visible.
    forked_from_publication_id: Mapped[int | None] = mapped_column(
        ForeignKey("community_thesis_publications.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    forked_from_author: Mapped[str | None] = mapped_column(String(80), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CommunityThesisAdoption(TenantOwnedMixin, Base, TimestampMixin):
    """Tesis ajena adoptada en mi Cerebro: copia propia + versión sincronizada."""

    __tablename__ = "community_thesis_adoptions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "publication_id", name="uq_community_adoption"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    publication_id: Mapped[int] = mapped_column(
        ForeignKey("community_thesis_publications.id", ondelete="CASCADE"), index=True
    )
    copied_document_id: Mapped[int | None] = mapped_column(
        ForeignKey("knowledge_documents.id", ondelete="SET NULL"), nullable=True
    )
    adopted_version: Mapped[int] = mapped_column(Integer, default=1)
    updates_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CommunityThesisEntitlement(TenantOwnedMixin, Base, TimestampMixin):
    """Derecho de acceso a una tesis de pago. Hoy solo puede crearlo una
    concesión manual futura; el checkout preparado no crea filas."""

    __tablename__ = "community_thesis_entitlements"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "publication_id", name="uq_community_entitlement"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    publication_id: Mapped[int] = mapped_column(
        ForeignKey("community_thesis_publications.id", ondelete="CASCADE"), index=True
    )
    source: Mapped[str] = mapped_column(String(32), default="manual")
    granted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CommunityThesisCorrection(TenantOwnedMixin, Base, TimestampMixin):
    """Corrección del Cerebro sobre la tesis, siempre con cita verificable:
    fragmento exacto de la tesis y fuente del dato que lo contradice."""

    __tablename__ = "community_thesis_corrections"
    __table_args__ = (
        UniqueConstraint("fingerprint", name="uq_community_correction_fingerprint"),
        Index("ix_community_corrections_pub", "publication_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    publication_id: Mapped[int] = mapped_column(
        ForeignKey("community_thesis_publications.id", ondelete="CASCADE"), index=True
    )
    fingerprint: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(40))  # per_mismatch | news_invalidation
    claim_excerpt: Mapped[str] = mapped_column(Text, default="")
    correction: Mapped[str] = mapped_column(Text, default="")
    citation: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="open")


class CommunityThesisComment(TenantOwnedMixin, Base, TimestampMixin):
    """Comentario de un miembro sobre una tesis subida (no solo generada).

    La fila vive en el tenant del comentarista; el autor de la tesis la lee
    con ``include_all_tenants`` acotado a sus publicaciones (notificaciones
    derivadas, sin escrituras cross-tenant). Solo se guarda el nombre
    público firmado, nunca el user_id en la vista.
    """

    __tablename__ = "community_thesis_comments"
    __table_args__ = (
        Index("ix_community_comments_pub", "publication_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    author_username: Mapped[str] = mapped_column(String(80))
    publication_id: Mapped[int] = mapped_column(
        ForeignKey("community_thesis_publications.id", ondelete="CASCADE"), index=True
    )
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="visible", server_default="visible")


class CommunityThesisCommentReport(TenantOwnedMixin, Base, TimestampMixin):
    """One report per (comment, reporting tenant). Never serialized to the queue."""

    __tablename__ = "community_thesis_comment_reports"
    __table_args__ = (
        UniqueConstraint("comment_id", "tenant_id", name="uq_community_comment_report_tenant"),
        Index("ix_community_comment_report_actor", "tenant_id", "user_id", "created_at"),
        Index("ix_community_comment_report_review", "reviewed_at", "comment_id"),
    )

    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    comment_id: Mapped[int] = mapped_column(ForeignKey("community_thesis_comments.id", ondelete="CASCADE"))
    reason: Mapped[str] = mapped_column(String(20))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CommunityThesisLike(TenantOwnedMixin, Base, TimestampMixin):
    """Me gusta de un miembro sobre una tesis subida: uno por persona."""

    __tablename__ = "community_thesis_likes"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "publication_id",
                         name="uq_community_thesis_like"),
        Index("ix_community_likes_pub", "publication_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    author_username: Mapped[str | None] = mapped_column(String(80), nullable=True)
    publication_id: Mapped[int] = mapped_column(
        ForeignKey("community_thesis_publications.id", ondelete="CASCADE"), index=True
    )
