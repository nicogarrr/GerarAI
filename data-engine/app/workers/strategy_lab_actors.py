"""Actores del Strategy Lab: lote diario de veredictos y holdout final.

Registrados con ``import app.workers.strategy_lab_actors`` al final de dramatiq_app.py.
El lote es idempotente por huella del panel y, sin sesion nueva en BD,
``ejecutar_lote`` devuelve ``ya_calculado`` sin cargar el panel, asi que
el scheduler lo encola a diario tras las ingestas y al arrancar (catch-up
de despliegue) sin duplicar veredictos: con la cadencia semanal anterior
un despliegue en domingo dejaba la pagina sin veredicto hasta el martes
aunque las series ya estuvieran en BD. El
holdout sigue sin reintentos ni programacion: una sola vez por huella.
"""

from __future__ import annotations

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

    Igual que el POST /runs manual, sin flag: exigirlo solo aqui dejaba
    la pagina sin veredicto salvo clic, porque el flag nace a 0. Con
    datos pendientes el runner devuelve ``datos_pendientes`` y tampoco
    escribe: la pagina sigue declarando que falta, sin veredicto
    inventado. El flag sigue gateando solo los prerregistros.
    """
    actor_name = "ejecutar_lote_lab"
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
