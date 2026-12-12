"""Deals públicos de fusión en efectivo (merger arbitrage, US) desde EDGAR.

Tabla ``public_deals``. Cada fila es un acuerdo de adquisición en efectivo
anunciado en un filing oficial de la SEC (8-K Item 1.01 / SC TO-T): comprador,
objetivo con ticker, precio cash por acción, fecha de anuncio, fecha límite
contractual (outside date) si el filing la declara, condiciones de cierre con
su estado y las fuentes (URL del filing + cita literal que respalda el precio).

Regla de veracidad (fail-closed): un deal sin precio cash verificado en el
texto del filing NO se publica como completo. ``completeness`` es
``"completo"`` solo cuando hay precio cash, ticker del objetivo y cita de la
fuente; en caso contrario es ``"incompleto"`` y ``missing`` declara qué falta.
La lista pública solo sirve completos.

No es por tenant: es dato público oficial, igual para todos (como
``market_prices``). El precio actual NO se guarda aquí: se lee de
``market_prices`` al servir, con su fuente y fecha, para no servir una cifra
vieja como si fuera de hoy.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import JSON, Date, DateTime, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.entities import TimestampMixin

# Estados del deal (declarados por el filing, no inferidos por el precio).
DEAL_STATUSES = ("anunciado", "cerrado", "roto")
# Estados de cada condición de cierre.
CONDITION_STATUSES = ("pendiente", "cumplida", "no_aplica", "desconocida")


class PublicDeal(Base, TimestampMixin):
    """Un deal cash anunciado en EDGAR con su evidencia."""

    __tablename__ = "public_deals"
    __table_args__ = (UniqueConstraint("dedupe_key", name="uq_public_deals_dedupe_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # Identidad del acuerdo: sha256(accession|ticker objetivo). Reingerir el
    # mismo filing actualiza la fila, nunca duplica.
    dedupe_key: Mapped[str] = mapped_column(String(64))
    target_name: Mapped[str | None] = mapped_column(String(300), nullable=True)
    target_ticker: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    target_cik: Mapped[str | None] = mapped_column(String(20), nullable=True)
    buyer_name: Mapped[str | None] = mapped_column(String(300), nullable=True)
    buyer_ticker: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Precio cash por acción en USD tal como lo declara el filing.
    cash_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    currency: Mapped[str] = mapped_column(String(10), default="USD")
    announced_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Fecha límite contractual si el filing la declara; nunca estimada aquí.
    outside_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Texto literal de cierre esperado («expected to close in Spring 2027»).
    expected_close_text: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Fecha estimada de cierre SOLO si se deriva de una declaración con fecha
    # (outside date no es estimación de cierre: no se copia aquí).
    estimated_close_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Cierre del día anterior al anuncio si consta con fuente; base declarada
    # de la pérdida si el deal se rompe. Sin fuente, NULL y no se calcula.
    pre_announcement_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    pre_announcement_source: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="anunciado", index=True)
    completeness: Mapped[str] = mapped_column(String(20), default="incompleto", index=True)
    # Qué falta para ser completo: ["cash_price", "target_ticker", ...].
    missing: Mapped[list] = mapped_column(JSON, default=list)
    # [{"kind": "accionistas"|"regulatorio"|"financiacion"|"minimo_oferta"|
    #   "otras", "status": CONDITION_STATUSES, "quote": str|None}]
    conditions: Mapped[list] = mapped_column(JSON, default=list)
    # [{"form": "8-K", "accession": str, "url": str, "filed_on": str|None,
    #   "quote": str}] — la cita respalda el precio cash.
    sources: Mapped[list] = mapped_column(JSON, default=list)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
