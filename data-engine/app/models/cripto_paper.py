"""Paper trading de senales cripto, por tenant (crypto_paper_trades).

Tabla propia y NO ``paper_trades``: aquella modela propuestas LLM de acciones
con tesis, conviccion, stop y target obligatorios; una senal automatica no
tiene ninguno de esos campos y rellenarlos seria inventar datos. Una fila aqui
es la ejecucion simulada forward-only de UNA senal de ``crypto_signals``:
entrada al precio leido al dispararse, salida por horizonte declarado, comisos
declaradas, PnL neto. Nunca dinero real.
"""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.entities import TimestampMixin


class CriptoPaperTrade(Base, TimestampMixin):
    __tablename__ = "crypto_paper_trades"
    __table_args__ = (
        # Una senal abre como maximo UN paper trade: la apertura es idempotente.
        UniqueConstraint("tenant_id", "signal_id", name="uq_crypto_paper_signal"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    signal_id: Mapped[int] = mapped_column(ForeignKey("crypto_signals.id", ondelete="CASCADE"))
    simbolo: Mapped[str] = mapped_column(String(10))
    direccion: Mapped[str] = mapped_column(String(8))  # long | short
    entrada_precio: Mapped[Decimal] = mapped_column(Numeric(28, 8))
    entrada_ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # ts del dato
    entrada_leido_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    fee_entrada: Mapped[Decimal] = mapped_column(Numeric(28, 8))
    status: Mapped[str] = mapped_column(String(8), default="open")  # open | closed
    salida_precio: Mapped[Decimal | None] = mapped_column(Numeric(28, 8), nullable=True)
    salida_ts_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    salida_motivo: Mapped[str | None] = mapped_column(String(24), nullable=True)
    fee_salida: Mapped[Decimal | None] = mapped_column(Numeric(28, 8), nullable=True)
    pnl_pct_neto: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    cantidad: Mapped[Decimal] = mapped_column(Numeric(28, 8), default=Decimal("1"))
    version_coste: Mapped[str] = mapped_column(String(80))  # supuesto de fee vigente
