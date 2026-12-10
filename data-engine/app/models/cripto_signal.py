"""Senales del escaner cripto (crypto_signals), por tenant.

Una fila es un EVENTO: la regla se disparo con ese valor contra ese umbral en
ese dato. Nunca se recalcula ni se edita: si el dato cambia, es otra senal.
La clave unica (tenant, simbolo, tipo, ts del dato) hace la grabacion
idempotente: reevaluar la misma lectura no duplica la senal.
"""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.entities import TimestampMixin


class CriptoSignal(Base, TimestampMixin):
    __tablename__ = "crypto_signals"
    __table_args__ = (
        UniqueConstraint("tenant_id", "simbolo", "tipo", "ts_dato_utc", name="uq_crypto_signal"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    simbolo: Mapped[str] = mapped_column(String(10))
    tipo: Mapped[str] = mapped_column(String(40))  # rsi_sobreventa, volumen_anomalo, ...
    valor: Mapped[Decimal] = mapped_column(Numeric(28, 8))  # valor medido que disparo
    umbral: Mapped[Decimal] = mapped_column(Numeric(28, 8))  # umbral declarado violado
    fuente: Mapped[str] = mapped_column(String(40))  # Kraken / OKX
    ts_dato_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # hora del dato
    leido_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # hora de la lectura
