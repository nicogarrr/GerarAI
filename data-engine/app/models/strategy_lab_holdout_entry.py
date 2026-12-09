"""Libro del holdout guardado: una fila por evaluacion final (huella) y tenant.

Tabla ``strategy_lab_holdout_entries``. La unicidad (tenant, huella) impide repetir la evaluacion
aunque dos workers coincidan; la unicidad (tenant, orden) impide dos "primeras" evaluaciones.
"""

from __future__ import annotations

from sqlalchemy import JSON, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.entities import TenantOwnedMixin, TimestampMixin


class StrategyLabHoldoutEntry(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "strategy_lab_holdout_entries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "huella", name="uq_strategy_lab_holdout_tenant_huella"),
        UniqueConstraint("tenant_id", "orden", name="uq_strategy_lab_holdout_tenant_orden"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    huella: Mapped[str] = mapped_column(String(64))
    nombre: Mapped[str] = mapped_column(String(160))
    orden: Mapped[int] = mapped_column(Integer)
    estado: Mapped[str] = mapped_column(String(40))
    resultado: Mapped[dict] = mapped_column(JSON, default=dict)
