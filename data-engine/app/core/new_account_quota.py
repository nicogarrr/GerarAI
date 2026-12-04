"""Cupo de tesis LLM para cuentas nuevas (defensa de la autoaprobacion).

Una cuenta autoaprobada puede ser de un atacante: mientras es nueva solo puede
generar ``new_account_theses_per_day`` tesis al dia. "Nueva" = el tenant se creo
hace menos de ``new_account_days`` (``Tenant.created_at``, que se fija en la
primera peticion firmada, es decir, al activarse la cuenta).

Apagado por defecto (``NEW_ACCOUNT_QUOTA_ENABLED=false``): sin activar no cambia
nada. Se activa junto con ``ALLOW_AUTO_APPROVE`` en el front. Falla cerrado: sin
Redis, una cuenta nueva no genera (503). Las cuentas antiguas no tocan Redis.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db

logger = logging.getLogger(__name__)

# Cap atomico: no incrementa si ya esta en el tope (un rechazo no consume cupo).
_SCRIPT = """
local n = tonumber(redis.call('GET', KEYS[1]) or '0')
if n >= tonumber(ARGV[1]) then return 0 end
n = redis.call('INCR', KEYS[1])
if n == 1 then redis.call('EXPIRE', KEYS[1], 172800) end
return n
"""


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def is_new_tenant(created_at: datetime | None, now: datetime, days: int) -> bool:
    # Sin fecha no se puede probar que sea antigua: cuenta como nueva.
    if created_at is None:
        return True
    return now - _as_utc(created_at) < timedelta(days=days)


def _seconds_to_next_utc_day(now: datetime) -> int:
    nxt = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(1, int((nxt - now).total_seconds()))


def reserve_new_account_thesis(db: Session, now: datetime | None = None) -> None:
    settings = get_settings()
    if not settings.new_account_quota_enabled:
        return
    tenant_id = db.info.get("tenant_id")
    if tenant_id is None:
        # Sin tenant no se puede contar ni probar que la cuenta sea antigua.
        raise HTTPException(status_code=403, detail="Tenant context required")
    now = now or datetime.now(UTC)
    from app.models import Tenant

    tenant = db.get(Tenant, tenant_id)
    if tenant is not None and not is_new_tenant(
        tenant.created_at, now, settings.new_account_days
    ):
        return
    from app.core.cache import _redis_client

    client = _redis_client()
    if client is None:
        raise HTTPException(status_code=503, detail="Quota backend unavailable")
    key = f"cavaai:new-account-thesis:{tenant_id}:day:{now:%Y%m%d}"
    try:
        allowed = int(
            client.eval(_SCRIPT, 1, key, settings.new_account_theses_per_day)
        )
    except Exception:
        logger.warning("new_account_quota_backend_error tenant=%s", tenant_id)
        raise HTTPException(status_code=503, detail="Quota backend unavailable") from None
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Cuenta nueva: limite diario de tesis alcanzado",
            headers={"Retry-After": str(_seconds_to_next_utc_day(now))},
        )


def enforce_new_account_thesis_quota(db: Session = Depends(get_db)) -> None:
    reserve_new_account_thesis(db)
