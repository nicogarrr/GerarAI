"""Pre-registro del Strategy Lab: hipotesis, reglas, rejilla y datos congelados ANTES del backtest.

Tabla ``strategy_lab_preregistrations``. Una fila es inmutable: no hay UPDATE ni DELETE por la ORM
(``strategy_lab_prereg`` los bloquea) y la unicidad (tenant, sha) impide duplicados. Para cambiar una regla
se registra OTRA fila (otra huella) y la anterior queda como evidencia de lo que se probo.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import JSON, Date, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.entities import TenantOwnedMixin, TimestampMixin


class StrategyLabPreregistration(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "strategy_lab_preregistrations"
    __table_args__ = (UniqueConstraint("tenant_id", "sha", name="uq_strategy_lab_prereg_tenant_sha"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    sha: Mapped[str] = mapped_column(String(64))
    nombre: Mapped[str] = mapped_column(String(160), index=True)
    hipotesis: Mapped[str] = mapped_column(Text)
    reglas: Mapped[dict] = mapped_column(JSON, default=dict)
    grid: Mapped[list] = mapped_column(JSON, default=list)
    version: Mapped[str] = mapped_column(String(60))
    panel_huella: Mapped[str] = mapped_column(String(64))
    datos_hasta: Mapped[date] = mapped_column(Date)
