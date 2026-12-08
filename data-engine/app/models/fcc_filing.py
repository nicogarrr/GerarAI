"""Presentaciones FCC guardadas (fase 1: ECFS, sin clave).

Tabla ``fcc_filings``. Cada fila es una presentación pública de una
compañía ante la FCC leída de la API oficial del ECFS
(``ecfsapi.fcc.gov``, la API JSON que usa la propia web de la FCC; la API
documentada con clave gratuita es ``publicapi.fcc.gov/ecfs``).

Regla de veracidad: una presentación (comment, ex parte, errata, petition)
NO es una aprobación. ``is_decision`` solo es True cuando el tipo de la
presentación es una decisión de la FCC (ORDER / DECISION / AUTHORIZATION);
todo lo demás se presenta como «presentación, no aprobación».

Idempotencia: ``dedupe_key`` = sha256(tenant | source | submission_id),
único. ICFS (aplicaciones de satélite, SAT-MOD) es fase 2: fuente distinta
con riesgo declarado (portal ServiceNow sin API pública documentada).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.entities import TenantOwnedMixin, TimestampMixin


class FccFiling(TenantOwnedMixin, Base, TimestampMixin):
    """Una presentación ante la FCC con su tipo, expediente y enlace oficial."""

    __tablename__ = "fcc_filings"
    __table_args__ = (UniqueConstraint("dedupe_key", name="uq_fcc_filings_dedupe_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"), nullable=True, index=True)
    ticker: Mapped[str] = mapped_column(String(32), index=True)
    source: Mapped[str] = mapped_column(String(20), default="ecfs")
    submission_id: Mapped[str] = mapped_column(String(40))
    filer_name: Mapped[str | None] = mapped_column(String(300), nullable=True)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    filing_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    proceeding: Mapped[str | None] = mapped_column(String(60), nullable=True)
    file_number: Mapped[str | None] = mapped_column(String(60), nullable=True)
    date_received: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_decision: Mapped[bool] = mapped_column(default=False)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
    dedupe_key: Mapped[str] = mapped_column(String(64))
