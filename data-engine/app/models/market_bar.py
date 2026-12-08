"""Barras intradia de mercado (forex, indices, materias primas) por tenant.

Licencia: las fuentes gratuitas son de uso personal, asi que cada fila
pertenece a un tenant y nunca se sirve a otro. La fuente es parte de la clave:
dos fuentes para el mismo simbolo son series distintas y no se mezclan. Tiempos
siempre en UTC. Un hueco de cotizacion es una fila de ``market_gaps``, nunca un
valor inventado.
"""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.entities import TimestampMixin


class MarketBar(Base, TimestampMixin):
    __tablename__ = "market_bars"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "symbol", "source", "interval", "ts_utc", name="uq_market_bar_series_ts"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    symbol: Mapped[str] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(40))
    interval: Mapped[str] = mapped_column(String(8))
    ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    open: Mapped[Decimal] = mapped_column(Numeric(20, 6))
    high: Mapped[Decimal] = mapped_column(Numeric(20, 6))
    low: Mapped[Decimal] = mapped_column(Numeric(20, 6))
    close: Mapped[Decimal] = mapped_column(Numeric(20, 6))


class MarketGap(Base, TimestampMixin):
    """Intervalo sin cotizacion entre dos barras consecutivas de una serie.

    Incluye cierres normales (fines de semana, festivos): la tabla dice que no
    hay dato, no por que. Quien consume decide que huecos le importan.
    """

    __tablename__ = "market_gaps"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "symbol", "source", "interval", "gap_start_utc", name="uq_market_gap_series_start"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    symbol: Mapped[str] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(40))
    interval: Mapped[str] = mapped_column(String(8))
    gap_start_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    gap_end_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    seconds: Mapped[int] = mapped_column(Integer)
