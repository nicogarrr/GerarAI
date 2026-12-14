"""Libro de decisiones («qué dijimos y qué pasó»).

Una fila por decisión del sistema ya persistida en otra parte: una versión
de tesis publicada, un cambio de veredicto de la recomendación compuesta o
un veredicto del equipo de expertos. La fila congela lo que se dijo ese día
(postura, convicción, precio, benchmark, horizonte declarado, tesis, disenso,
invalidación y citas) y solo se rellena después ``evaluations`` con el
resultado determinista a 30/90/365 días. La señal congelada nunca se
reescribe; si los precios consumidos cambian, la revisión anterior queda en
``revisions`` (mismo patrón que ``RecommendationSnapshot``).

No confundir con ``DecisionJournalEntry``: ese es el diario de operaciones
del usuario. Este libro es de decisiones de investigación del sistema.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

_DateT = date

from sqlalchemy import (
    JSON,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.entities import TenantOwnedMixin, TimestampMixin


class DecisionLedgerEntry(TenantOwnedMixin, Base, TimestampMixin):
    """Decisión congelada de tesis/recomendación/experto y su resultado."""

    __tablename__ = "decision_ledger_entries"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "source_ref", name="uq_decision_ledger_tenant_source"
        ),
        Index(
            "ix_decision_ledger_tenant_type_date",
            "tenant_id",
            "decision_type",
            "decision_date",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    ticker: Mapped[str] = mapped_column(String(20), index=True)
    # thesis_version:<id> | recommendation_snapshot:<id>. La unicidad por
    # tenant hace la sincronización idempotente sin reescribir historia.
    source_ref: Mapped[str] = mapped_column(String(80))
    # thesis | recommendation | expert
    decision_type: Mapped[str] = mapped_column(String(20), index=True)
    # Estado de la fuente al registrar (published/draft/snapshot): un
    # veredicto de expertos nace como borrador y se declara como tal.
    source_status: Mapped[str] = mapped_column(String(40), default="")
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decision_date: Mapped[_DateT] = mapped_column(Date, index=True)

    # --- lo que se dijo (congelado) ---
    stance: Mapped[str] = mapped_column(String(40), default="")
    # 0..1 o None si la fuente no declara convicción numérica; nunca se
    # inventa a partir de otra métrica. ``conviction_basis`` dice de dónde sale.
    conviction: Mapped[float | None] = mapped_column(Float, nullable=True)
    conviction_basis: Mapped[str] = mapped_column(String(60), default="not_declared")
    # Horizonte que declaró la fuente, si declaró alguno. La evaluación
    # 30/90/365 es fija y no depende de este campo.
    declared_horizon_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    thesis_summary: Mapped[str] = mapped_column(Text, default="")
    dissent: Mapped[str] = mapped_column(Text, default="")
    invalidation: Mapped[list] = mapped_column(JSON, default=list)
    citations: Mapped[list] = mapped_column(JSON, default=list)

    price_at_decision: Mapped[Decimal | None] = mapped_column(
        Numeric(20, 6), nullable=True
    )
    price_currency: Mapped[str | None] = mapped_column(String(10), nullable=True)
    price_as_of: Mapped[str | None] = mapped_column(String(40), nullable=True)
    benchmark_ticker: Mapped[str] = mapped_column(String(20), default="SPY")
    # Último cierre del benchmark en o antes del día de la decisión (≤7 d):
    # foto del momento, sin mirar precios posteriores.
    benchmark_price_at_decision: Mapped[Decimal | None] = mapped_column(
        Numeric(20, 6), nullable=True
    )

    # --- lo que pasó (se rellena al vencer 30/90/365 días) ---
    evaluations: Mapped[list] = mapped_column(JSON, default=list)
    outcome: Mapped[str] = mapped_column(String(20), default="too_early")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    revisions: Mapped[list] = mapped_column(JSON, default=list)
    price_fingerprint: Mapped[str] = mapped_column(String(64), default="")
    computed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
