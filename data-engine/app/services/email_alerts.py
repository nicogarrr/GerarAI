"""Correo por usuario: destino propio verificado + opt-in por tipo de evento.

Mismas garantias que Telegram (``subscription_for``) y push
(``preference_for``):

* La direccion sale de ``user_email_bindings`` y SOLO la escribe el backend
  cuando el frontend la firma con el secreto de la identidad (la direccion de
  la sesion better-auth): un usuario no puede hacer que sus alertas salgan a
  la direccion de otro, y nadie recibe las alertas de otro.
* Consentimiento: el usuario activa cada tipo (``EmailPreference.enabled``) y
  lo apaga cuando quiera. Solo se envian alertas creadas tras el alta
  (``enabled_at``), como en Telegram y push.
"""
from __future__ import annotations

import threading
import time
import weakref
from collections import OrderedDict
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import EmailPreference, ResearchAlert, UserEmailBinding

_BINDING_CACHE_TTL_SECONDS = 600.0
_BINDING_CACHE_MAX_ENTRIES = 1024
_BINDING_LOCK = threading.Lock()
_BINDING_CACHES: weakref.WeakKeyDictionary[object, OrderedDict[tuple[int, str], tuple[str, float]]] = (
    weakref.WeakKeyDictionary()
)


def clear_binding_cache(db: Session | None = None, *, tenant_id: int | None = None, user_id: str | None = None) -> None:
    """Limpia la cache de bindings (totalmente o para un bind/usuario concreto)."""
    with _BINDING_LOCK:
        if db is None and tenant_id is None and user_id is None:
            _BINDING_CACHES.clear()
            return
        bind = db.get_bind() if db is not None else None
        targets = [_BINDING_CACHES[bind]] if bind is not None and bind in _BINDING_CACHES else list(_BINDING_CACHES.values())
        for cache in targets:
            if tenant_id is not None and user_id is not None:
                cache.pop((tenant_id, user_id), None)
            else:
                cache.clear()


def _cache_for_db(db: Session) -> OrderedDict[tuple[int, str], tuple[str, float]] | None:
    bind = db.get_bind()
    if bind is None:
        return None
    cache = _BINDING_CACHES.get(bind)
    if cache is None:
        cache = OrderedDict()
        _BINDING_CACHES[bind] = cache
    return cache


@dataclass(frozen=True)
class UserEmailTarget:
    """Destino de correo propio aplicable a una alerta."""

    preference: EmailPreference
    binding: UserEmailBinding


def binding_for(db: Session, tenant_id: int, user_id: str) -> UserEmailBinding | None:
    """Direccion verificada del usuario, si el frontend ya la firmo alguna vez."""
    return db.scalar(
        select(UserEmailBinding).where(
            UserEmailBinding.tenant_id == tenant_id,
            UserEmailBinding.user_id == user_id,
        )
    )


def is_binding_cached(db: Session, tenant_id: int, user_id: str, address: str) -> bool:
    """True si el mismo binding (tenant, user, address) sigue vigente en cache TTL."""
    now = time.monotonic()
    key = (tenant_id, user_id)
    with _BINDING_LOCK:
        cache = _cache_for_db(db)
        if cache is None:
            return False
        hit = cache.get(key)
        if hit is not None:
            cached_address, expires_at = hit
            if expires_at > now and cached_address == address:
                cache.move_to_end(key)
                return True
            cache.pop(key, None)
    return False


def sync_binding(db: Session, tenant_id: int, user_id: str, address: str) -> UserEmailBinding:
    """Crea o actualiza la direccion del usuario (solo con direccion firmada).

    Idempotente: si no cambio, no escribe. Si crea o cambia la fila, hace el
    commit aqui y SOLO despues rellena la cache TTL: una cache anterior al
    commit dejaria el correo sin guardar hasta que expirase.
    """
    row = binding_for(db, tenant_id, user_id)
    changed = False
    if row is not None:
        if row.address != address:
            row.address = address
            changed = True
    else:
        row = UserEmailBinding(tenant_id=tenant_id, user_id=user_id, address=address)
        db.add(row)
        db.flush()
        changed = True
    if changed:
        db.commit()

    now = time.monotonic()
    key = (tenant_id, user_id)
    with _BINDING_LOCK:
        cache = _cache_for_db(db)
        if cache is not None:
            cache[key] = (address, now + _BINDING_CACHE_TTL_SECONDS)
            cache.move_to_end(key)
            while len(cache) > _BINDING_CACHE_MAX_ENTRIES:
                cache.popitem(last=False)
    return row


def preference_for(
    db: Session, alert: ResearchAlert, *, _cache: dict | None = None
) -> UserEmailTarget | None:
    """Destino de correo propio que cubre esta alerta, o None.

    Solo aplica si la alerta es del tenant y del usuario de la sesion que la
    despacha, el tipo tiene opt-in activo y la alerta nacio tras el alta.
    """
    from app.services.outbound_alerts import alert_after_opt_in, alert_category

    category = alert_category(db, alert)
    user = db.info.get("user_id")
    if not category or not user:
        return None
    # _cache (solo dispatch_pending): memoiza por categoria y por usuario las
    # MISMAS consultas de siempre, como hace subscription_for; sin ella una
    # pagina de 100 alertas hacia 100 SELECTs de email_preferences y otros
    # 100 de user_email_bindings. La consulta y sus filtros no cambian; solo
    # se repite menos dentro de UNA llamada. El filtro por alerta
    # (alert_after_opt_in) queda fuera de la memoizacion.
    pref_key = ("email", category)
    row: EmailPreference | None
    if _cache is not None and pref_key in _cache:
        row = _cache[pref_key]
    else:
        row = db.scalar(
            select(EmailPreference).where(
                EmailPreference.tenant_id == alert.tenant_id,
                EmailPreference.user_id == user,
                EmailPreference.event_type == category,
                EmailPreference.enabled.is_(True),
            )
        )
        if _cache is not None:
            _cache[pref_key] = row
    if row is None:
        return None
    if not alert_after_opt_in(alert.created_at, row.enabled_at):
        return None
    bind_key = ("email_binding", user)
    binding: UserEmailBinding | None
    if _cache is not None and bind_key in _cache:
        binding = _cache[bind_key]
    else:
        binding = binding_for(db, alert.tenant_id, user)
        if _cache is not None:
            _cache[bind_key] = binding
    if binding is None:
        return None
    return UserEmailTarget(preference=row, binding=binding)


def opted_out(db: Session, alert: ResearchAlert) -> bool:
    """True si el usuario ya tiene decision sobre este tipo y NO autoriza esta
    alerta (tipo apagado u alerta anterior al alta).

    En ese caso el correo se omite del todo: caer al destino global
    ALERT_EMAIL_TO ignoraria el opt-out. Sin fila todavia no hay decision y
    se mantiene el comportamiento historico (cuenta propietaria).
    """
    from app.services.outbound_alerts import alert_after_opt_in, alert_category

    category = alert_category(db, alert)
    user = db.info.get("user_id")
    if not category or not user:
        return False
    row = db.scalar(
        select(EmailPreference).where(
            EmailPreference.tenant_id == alert.tenant_id,
            EmailPreference.user_id == user,
            EmailPreference.event_type == category,
        )
    )
    if row is None:
        return False
    if not row.enabled:
        return True
    return not alert_after_opt_in(alert.created_at, row.enabled_at)
