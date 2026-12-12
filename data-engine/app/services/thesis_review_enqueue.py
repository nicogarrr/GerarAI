"""Enqueue por evento de la revisión de tesis (A22 cableado).

Hasta ahora un ``ThesisChange`` material (noticia, resultados) esperaba al
barrido diario de las 07:00 UTC para que ``review_theses`` generara la
nueva versión: el aviso llegaba en minutos y la tesis tardaba hasta un
día en nutrirse del dato. Este helper encola la revisión del ticker en el
momento de crear el cambio.

Gasto: es la MISMA generación que haría el barrido diario, antes. La
coalescencia del actor (20 h por tenant+ticker, ``_coalesce_on_success``
en ``dramatiq_app.review_theses``) suprime duplicados y hace que el
barrido de la mañana siguiente no repita ese ticker. Best-effort: nunca
lanza; sin contexto de tenant no encola (el barrido diario sigue siendo
la red de seguridad).
"""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def enqueue_thesis_review(db: Session, ticker: str | None) -> bool:
    """Encola ``review_theses`` para un ticker. True si se envió."""
    symbol = (ticker or "").strip().upper()
    tenant_id = db.info.get("tenant_id")
    user_id = db.info.get("user_id")
    if not symbol or type(tenant_id) is not int or not user_id:
        return False
    try:
        from app.workers.dramatiq_app import coalesced_send, review_theses

        coalesced_send(
            review_theses,
            tenant_id=tenant_id,
            user_id=str(user_id),
            ticker=symbol,
        )
        return True
    except Exception:  # noqa: BLE001 - la cola caída no rompe la ingesta
        logger.warning(
            "thesis review no encolada para %s; queda el barrido diario",
            symbol,
            exc_info=True,
        )
        return False
