"""Foto diaria permanente de la recomendación compuesta («qué dijimos»).

La recomendación que ve el usuario (veredicto + score + confianza) no se
persistía nunca: el motor es de solo lectura y el GET no muta. Sin foto de
la señal es imposible validar históricamente si «estudiar» bate a «vigilar»
o si un score 80 significa algo distinto de un 55.

Una fila por (tenant, empresa, día): la foto la toma el actor diario sobre
cartera + watchlist, nunca el GET. La señal congelada NO se reescribe; lo
único que se rellena después es el resultado en ``horizons`` (3M/6M/12M)
cuando vence cada horizonte, con revisiones guardadas como en
``ThesisRealizedReturn``.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

# Alias para la columna `snapshot_date`/`price_as_of` de tipo date: misma
# convención que app/models/thesis_realized_return.py.
_DateT = date

from sqlalchemy import (
    JSON,
    Boolean,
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


def utcnow() -> datetime:
    return datetime.now(UTC)


class RecommendationSnapshot(TenantOwnedMixin, Base, TimestampMixin):
    """Señal de UN día para UNA empresa, con su resultado permanente."""

    __tablename__ = "recommendation_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "company_id",
            "snapshot_date",
            name="uq_recommendation_snapshot_tenant_company_day",
        ),
        Index(
            "ix_recommendation_snapshots_verdict_day",
            "tenant_id",
            "verdict",
            "snapshot_date",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    ticker: Mapped[str] = mapped_column(String(20), index=True)
    snapshot_date: Mapped[_DateT] = mapped_column(Date, index=True)
    # cartera | watchlist (la cartera gana, como en followed_companies).
    origin: Mapped[str] = mapped_column(String(20), default="watchlist")

    # --- señal congelada (nunca se reescribe) ---
    verdict: Mapped[str] = mapped_column(String(20), index=True)
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    score_components: Mapped[dict] = mapped_column(JSON, default=dict)
    confidence_blocks_present: Mapped[list] = mapped_column(JSON, default=list)
    confidence_cap: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence_cap_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Versión de pesos/reglas del motor: sin ella un cambio de pesos
    # mezclaría épocas en la misma estadística.
    engine_version: Mapped[str] = mapped_column(String(40), default="")

    # --- tesis y valoración tal como estaban ese día ---
    thesis_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    thesis_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    thesis_as_of: Mapped[str | None] = mapped_column(String(40), nullable=True)
    fair_value: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    fair_value_currency: Mapped[str | None] = mapped_column(String(10), nullable=True)
    fair_value_source: Mapped[str | None] = mapped_column(String(80), nullable=True)
    fair_value_as_of: Mapped[str | None] = mapped_column(String(40), nullable=True)
    fair_value_stale: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    fair_value_publishable: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    price_at_snapshot: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    price_as_of: Mapped[str | None] = mapped_column(String(40), nullable=True)
    upside_pct: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)

    # --- resultado permanente (se rellena al vencer horizontes) ---
    # Mismo formato que thesis_realized_returns.horizons + benchmark/excess.
    horizons: Mapped[list] = mapped_column(JSON, default=list)
    outcome: Mapped[str] = mapped_column(String(20), default="too_early")
    counts_toward_hit_rate: Mapped[bool] = mapped_column(Boolean, default=False)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    revisions: Mapped[list] = mapped_column(JSON, default=list)
    price_fingerprint: Mapped[str] = mapped_column(String(64), default="")
    computed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
