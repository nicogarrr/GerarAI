"""Snapshots punto-en-el-tiempo del consenso de recomendaciones de analistas.

Fuente: Finnhub /stock/recommendation. La licencia FREE de Finnhub es de uso
PERSONAL (finnhub.io/terms-of-service, consultada 4-dic-2026): las filas se
guardan por tenant y solo se sirven al tenant autorizado (la guarda vive en
app.services.consensus_snapshots). Abrir el dato a mas tenants o a perfiles
publicos requiere licencia comercial: decision de producto de Nico, no un
cambio casual de flag.
"""
from datetime import date

from sqlalchemy import JSON, Date, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.entities import TenantOwnedMixin, TimestampMixin

FINNHUB_ATTRIBUTION = "Fuente: Finnhub (finnhub.io) - uso personal"


class AnalystConsensusSnapshot(TenantOwnedMixin, Base, TimestampMixin):
    """Una fila por (tenant, empresa, periodo, fuente). Inmutable tras crearla:
    es el registro punto-en-el-tiempo de que vio el usuario y cuando, y la
    rotacion de periodos nuevos no reescribe la historia."""

    __tablename__ = "analyst_consensus_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "company_id", "period", "source",
            name="uq_analyst_consensus_snapshot",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    period: Mapped[date] = mapped_column(Date)  # primer dia del mes que publica Finnhub
    strong_buy: Mapped[int] = mapped_column(Integer, default=0)
    buy: Mapped[int] = mapped_column(Integer, default=0)
    hold: Mapped[int] = mapped_column(Integer, default=0)
    sell: Mapped[int] = mapped_column(Integer, default=0)
    strong_sell: Mapped[int] = mapped_column(Integer, default=0)
    source: Mapped[str] = mapped_column(String(40), default="finnhub")
    attribution: Mapped[str] = mapped_column(String(255), default=FINNHUB_ATTRIBUTION)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)  # fila cruda de la fuente
