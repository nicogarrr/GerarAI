"""Actor diario de validación histórica de recomendaciones (P0).

Foto diaria de la señal compuesta (cartera + watchlist) y relleno de los
horizontes vencidos, calcado del actor de «Nuestro acierto». Módulo propio
para no tocar dramatiq_app.py más de una línea; registrado con
``import app.workers.recommendation_history_actors`` al final de
dramatiq_app.py.
"""

from __future__ import annotations

from typing import Any

import dramatiq

from app.workers.dramatiq_app import _coalesce_on_success, _handle_actor_error, _session
from app.workers.dramatiq_app import broker as _broker  # noqa: F401


@dramatiq.actor(max_retries=1)
@_coalesce_on_success("refresh_recommendation_history", 20 * 3600, ("tenant_id",))
def refresh_recommendation_history(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Foto de hoy + resultado de horizontes vencidos del tenant. Idempotente."""
    from app.services.recommendation_history_service import (
        refresh_recommendation_history as refresh,
    )

    actor_name = "refresh_recommendation_history"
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
