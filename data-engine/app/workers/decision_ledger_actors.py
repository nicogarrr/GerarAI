"""Actor diario del libro de decisiones (30/90/365 días).

Alta de decisiones nuevas (tesis publicadas, cambios de veredicto de la
recomendación, veredictos de expertos) y relleno de evaluaciones vencidas,
calcado del actor de validación histórica. Módulo propio para no tocar
dramatiq_app.py más de una línea; registrado con
``import app.workers.decision_ledger_actors`` al final de dramatiq_app.py.
"""

from __future__ import annotations

from typing import Any

import dramatiq

from app.workers.dramatiq_app import _coalesce_on_success, _handle_actor_error, _session
from app.workers.dramatiq_app import broker as _broker  # noqa: F401


@dramatiq.actor(max_retries=1)
@_coalesce_on_success("refresh_decision_ledger", 20 * 3600, ("tenant_id",))
def refresh_decision_ledger(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Alta + evaluación de vencidos del tenant. Idempotente."""
    from app.services.decision_ledger_service import (
        refresh_decision_ledger as refresh,
    )

    actor_name = "refresh_decision_ledger"
    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:
        return _handle_actor_error(actor_name, exc)
    try:
        result = refresh(db)
        return {**result, "actor": actor_name, "tenant_id": tenant_id}
    except Exception as exc:
        db.rollback()
        return _handle_actor_error(actor_name, exc)
    finally:
        db.close()
