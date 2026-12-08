"""Veredictos del Strategy Lab guardados (DSR, PBO, avisos de overfitting).

Tabla ``strategy_lab_verdicts``. Hoy el Laboratorio es puro (sin BD): el
veredicto se calcula en memoria y se pierde. Esta tabla es la persistencia
de servidor, no editable por el usuario, que el propio modulo de validacion
anunciaba («llega con la API»).

Verdad antes que comodidad: ``dsr``/``psr``/``sr_periodo`` ausentes o no
finitos se guardan como NULL y el veredicto queda en ``no_calculable``;
nunca se materializa un 0 inventado. Los umbrales del veredicto son
constantes SIN calibrar (declarado en ``strategy_lab_overfitting``) y los
avisos del motor se guardan verbatim en ``avisos``.

Idempotencia: ``dedupe_key`` = sha256(tenant | run_key), unico: regrabar el
mismo run no duplica la fila.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.entities import TenantOwnedMixin, TimestampMixin


class StrategyLabVerdict(TenantOwnedMixin, Base, TimestampMixin):
    """El veredicto de un run del Laboratorio con sus avisos verbatim."""

    __tablename__ = "strategy_lab_verdicts"
    __table_args__ = (UniqueConstraint("dedupe_key", name="uq_strategy_lab_verdicts_dedupe_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_key: Mapped[str] = mapped_column(String(120))
    strategy_key: Mapped[str] = mapped_column(String(160), index=True)
    as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    n_trials: Mapped[int | None] = mapped_column(Integer, nullable=True)
    n_obs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sr_periodo: Mapped[float | None] = mapped_column(Float, nullable=True)
    sr0_periodo: Mapped[float | None] = mapped_column(Float, nullable=True)
    dsr: Mapped[float | None] = mapped_column(Float, nullable=True)
    veredicto: Mapped[str | None] = mapped_column(String(60), nullable=True)
    estado: Mapped[str] = mapped_column(String(40))
    avisos: Mapped[list] = mapped_column(JSON, default=list)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
    dedupe_key: Mapped[str] = mapped_column(String(64))
