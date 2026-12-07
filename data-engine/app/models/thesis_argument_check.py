"""Estado y prueba medible de cada argumento bull/bear de una empresa.

Se guarda por empresa (no por version de tesis) para que el seguimiento
sobreviva a regenerar la tesis. El estado es una afirmacion de Nico con
fuente y fecha; sin ellas el servicio lo degrada a ``no_evaluable``.
"""

from __future__ import annotations

from datetime import date

_DateT = date

from sqlalchemy import Date, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.entities import TenantOwnedMixin, TimestampMixin


class ThesisArgumentCheck(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "thesis_argument_checks"
    __table_args__ = (Index("ix_thesis_argument_checks_company_side", "company_id", "side"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    side: Mapped[str] = mapped_column(String(8))
    argument: Mapped[str] = mapped_column(Text)
    test_metric: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="no_evaluable")
    source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    source_date: Mapped[_DateT | None] = mapped_column(Date, nullable=True)
    what_to_watch: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_check_date: Mapped[_DateT | None] = mapped_column(Date, nullable=True)
