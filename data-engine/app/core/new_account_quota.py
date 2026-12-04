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

import hashlib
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


def _charge(*, key_id: str, scope: str, cap: int, label: str, now: datetime) -> None:
    """Reserva un cupo diario atomico; 503 si no se puede contar, 429 si se agoto."""
    from app.core.cache import _redis_client

    client = _redis_client()
    if client is None:
        raise HTTPException(status_code=503, detail="Quota backend unavailable")
    key = f"cavaai:new-account-{scope}:{key_id}:day:{now:%Y%m%d}"
    try:
        allowed = int(client.eval(_SCRIPT, 1, key, cap))
    except Exception:
        logger.warning("new_account_quota_backend_error scope=%s", scope)
        raise HTTPException(status_code=503, detail="Quota backend unavailable") from None
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Cuenta nueva: limite diario de {label} alcanzado",
            headers={"Retry-After": str(_seconds_to_next_utc_day(now))},
        )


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
    _charge(
        key_id=str(tenant_id),
        scope="thesis",
        cap=settings.new_account_theses_per_day,
        label="tesis",
        now=now,
    )


def enforce_new_account_thesis_quota(db: Session = Depends(get_db)) -> None:
    reserve_new_account_thesis(db)


def reserve_new_account_llm_call(
    principal, now: datetime | None = None, *, translation: bool = False
) -> None:
    """Tope diario compartido de llamadas LLM caras (tier expensive) de una cuenta nueva.

    Lo llama ``enforce_rate_limit`` tras el limite por minuto. Con el flag
    apagado no hace nada (ni abre sesion de BD). Un tenant aun sin fila es una
    cuenta recien llegada: cuenta como nueva. Falla cerrado.
    """
    settings = get_settings()
    if not settings.new_account_quota_enabled or principal is None:
        return
    now = now or datetime.now(UTC)
    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.models import Tenant

    try:
        with SessionLocal() as session:
            created_at = session.scalar(
                select(Tenant.created_at).where(
                    Tenant.external_id == principal.tenant_external_id
                )
            )
            row_exists = created_at is not None
    except Exception:
        logger.warning("new_account_quota_tenant_lookup_failed")
        raise HTTPException(status_code=503, detail="Quota backend unavailable") from None
    if row_exists and not is_new_tenant(created_at, now, settings.new_account_days):
        return
    digest = hashlib.sha256(principal.tenant_external_id.encode()).hexdigest()[:24]
    _charge(
        key_id=digest,
        scope="translate" if translation else "llm",
        cap=(
            settings.new_account_translations_per_day
            if translation
            else settings.new_account_llm_calls_per_day
        ),
        label="traducciones" if translation else "llamadas LLM",
        now=now,
    )
