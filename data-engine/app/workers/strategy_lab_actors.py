"""Actores del Strategy Lab: lote semanal de veredictos y holdout final.

Registrados con ``import app.workers.strategy_lab_actors`` al final de dramatiq_app.py.
El lote es idempotente por huella del panel (``ejecutar_lote`` devuelve
``ya_calculado`` sin recalcular), asi que el scheduler puede encolarlo cada
semana y un reintento no duplica veredictos: sin esa corrida programada la
pagina de Estrategia quedaba vacia para siempre salvo clic manual. El
holdout sigue sin reintentos ni programacion: una sola vez por huella.
"""

from __future__ import annotations

import os
from typing import Any

import dramatiq

from app.workers.dramatiq_app import _handle_actor_error, _session
from app.workers.dramatiq_app import broker as _broker  # noqa: F401


@dramatiq.actor(max_retries=0)
def evaluar_holdout_lab(nombre: str, tenant_id: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    from app.services.strategy_lab_holdout_ledger import HoldoutYaUsado
    from app.services.strategy_lab_holdout_store import evaluar_holdout_persistido

    actor_name = "evaluar_holdout_lab"
    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:
        return _handle_actor_error(actor_name, exc)
    try:
        res = evaluar_holdout_persistido(db, tenant_id, nombre)
        return {**res, "actor": actor_name, "tenant_id": tenant_id}
    except HoldoutYaUsado as exc:
        db.rollback()
        return {"estado": "holdout_ya_usado", "detalle": str(exc), "actor": actor_name, "tenant_id": tenant_id}
    except Exception as exc:
        db.rollback()
        return _handle_actor_error(actor_name, exc)
    finally:
        db.close()


@dramatiq.actor(max_retries=1, min_backoff=60_000, time_limit=600_000)
def ejecutar_lote_lab(tenant_id: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    """Corre el lote de estrategias del tenant (veredictos de /propicks/estrategias).

    A diferencia del POST /runs manual, el lote programado exige el flag
    a 1 tanto al encolarse como al ejecutarse. Con datos
    pendientes el runner devuelve ``datos_pendientes`` y tampoco escribe:
    la pagina sigue declarando que falta, sin veredicto inventado.
    """
    actor_name = "ejecutar_lote_lab"
    if os.getenv("CAVAAI_ENABLE_STRATEGY_LAB") != "1":
        return {"estado": "desactivada", "actor": actor_name, "tenant_id": tenant_id}
    from app.services.strategy_lab_runner import ejecutar_lote

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:
        return _handle_actor_error(actor_name, exc)
    try:
        res = ejecutar_lote(db, tenant_id)
        return {"estado": res.get("estado"), "faltan": res.get("faltan", []),
                "veredictos": len(res.get("veredictos") or []),
                "actor": actor_name, "tenant_id": tenant_id}
    except Exception as exc:
        db.rollback()
        return _handle_actor_error(actor_name, exc)
    finally:
        db.close()
