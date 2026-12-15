"""Claves de la API pública v1 (una por usuario/tenant, solo lectura).

La clave en claro se enseña una sola vez al crearla; en base de datos solo
vive su SHA-256 y un prefijo corto para identificarla en la UI y localizar
la fila sin escanear hashes. Revocar = fijar ``revoked_at`` (la fila queda
para auditoría); caducar = ``expires_at`` en el pasado.
"""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.entities import TenantOwnedMixin, TimestampMixin


class ApiKey(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "api_keys"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Usuario que la creó (id de la cuenta, no el tenant): una clave es de
    # una persona aunque el workspace se comparta algún día.
    user_id: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # Prefijo público «gerar_live_<8 hex>»: identifica la clave sin secreto.
    prefix: Mapped[str] = mapped_column(String(32), nullable=False, unique=True, index=True)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    rate_limit_per_minute: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Reservado para claves de prueba futuras; hoy toda clave es de lectura.
    read_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
