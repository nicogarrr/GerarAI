"""Actor del Strategy Lab: evaluacion final sobre el holdout (una sola vez por huella).

Registrado con ``import app.workers.strategy_lab_actors`` al final de dramatiq_app.py. Sin reintentos:
repetir una evaluacion de holdout no esta permitido. No se programa: solo se encola a mano.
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
