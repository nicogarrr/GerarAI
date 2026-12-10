"""Derivados cripto por tenant: velas 1 h (Kraken), funding y OI (OKX).

Misma regla de licencia que ``market_bars``: las fuentes son de uso personal
(docs/cripto-terminos.md), asi que cada fila pertenece a un tenant y nunca se
sirve a otro. La fuente es parte de la clave de las velas. Tiempos en UTC: el
de la vela/dato lo publica la fuente; ``leido_utc`` es la hora de la peticion.
Un hueco no se inventa: falta la fila y quien consume decide.
"""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.entities import TimestampMixin


class CriptoVela(Base, TimestampMixin):
    """Vela OHLC + volumen de una moneda del universo (Kraken, 1 h)."""

    __tablename__ = "cripto_velas"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "simbolo", "fuente", "intervalo_min", "ts_utc", name="uq_cripto_vela_serie_ts"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    simbolo: Mapped[str] = mapped_column(String(10))
    fuente: Mapped[str] = mapped_column(String(40))
    intervalo_min: Mapped[int] = mapped_column(Integer)
    ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # apertura, la publica Kraken
    apertura: Mapped[Decimal] = mapped_column(Numeric(20, 6))
    maximo: Mapped[Decimal] = mapped_column(Numeric(20, 6))
    minimo: Mapped[Decimal] = mapped_column(Numeric(20, 6))
    cierre: Mapped[Decimal] = mapped_column(Numeric(20, 6))
    volumen: Mapped[Decimal] = mapped_column(Numeric(28, 8))  # moneda base


class CriptoFunding(Base, TimestampMixin):
    """Tasa de funding de un perpetuo USDT-SWAP de OKX (puede ser negativa)."""

    __tablename__ = "cripto_funding"
    __table_args__ = (
        UniqueConstraint("tenant_id", "simbolo", "ts_funding_utc", name="uq_cripto_funding_ts"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    simbolo: Mapped[str] = mapped_column(String(10))
    tasa: Mapped[Decimal] = mapped_column(Numeric(28, 16))  # tanto por uno, signo libre
    proxima_tasa: Mapped[Decimal | None] = mapped_column(Numeric(28, 16), nullable=True)
    ts_funding_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # cobro, lo publica OKX
    ts_dato_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # ts, lo publica OKX
    leido_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # hora de la peticion


class CriptoOiSnapshot(Base, TimestampMixin):
    """Snapshot de open interest de un perpetuo USDT-SWAP de OKX."""

    __tablename__ = "cripto_oi_snapshots"
    __table_args__ = (
        UniqueConstraint("tenant_id", "simbolo", "ts_dato_utc", name="uq_cripto_oi_ts"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    simbolo: Mapped[str] = mapped_column(String(10))
    contratos: Mapped[Decimal] = mapped_column(Numeric(28, 8))
    usd: Mapped[Decimal] = mapped_column(Numeric(28, 8))  # nocional en USD, lo publica OKX
    ts_dato_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # ts, lo publica OKX
    leido_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # hora de la peticion
