"""Precalentado de caches en proceso tras arrancar (ficha fria: 28,55 s vs 1,07 s).

Las caches de donante de hechos publicos (shared_public_fundamentals) y de
margen de seguridad (screener_context_metrics) viven en cada proceso: tras un
deploy o reinicio la primera ficha las paga entera. Este hilo las llena una vez
con las MISMAS funciones que usa la peticion, sin pasar por HTTP, sin LLM y sin
peticiones a terceros (solo la base de datos propia).

Fuente del top-N: NO hay visitas por empresa en la BD. Se usan las empresas mas
seguidas: numero de tenants distintos que las tienen en watchlist (WatchItem) o
en cartera (Position), desempate por company_id. Declarado: es un proxy de
"mas visitadas".

Cuota baja: un solo hilo daemon, espera inicial, un tenant cada vez y pausa
entre pasos; maximo ``max_tenants`` tenants. Fail-open: cualquier error se
registra y se sigue; nunca tumba el arranque.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict
from collections.abc import Callable
from typing import Any

from sqlalchemy import select

logger = logging.getLogger(__name__)

DEFAULT_TOP_N = 20  # valor sugerido al activarlo; el defecto de config es 0 (apagado)
DEFAULT_MAX_TENANTS = 5
DEFAULT_DELAY_SECONDS = 90.0
DEFAULT_PAUSE_SECONDS = 2.0


def top_followed_company_ids(db: Any, n: int) -> tuple[list[int], dict[int, int]]:
    """(company_ids top-N, items por tenant) segun watchlist + cartera, todos los tenants."""
    from app.models import Company, Position, WatchItem

    tenants_by_company: dict[int, set[int]] = defaultdict(set)
    items_by_tenant: dict[int, int] = defaultdict(int)
    for tenant_id, company_id in db.execute(
        select(Position.tenant_id, Position.company_id).execution_options(include_all_tenants=True)
    ).all():
        tenants_by_company[int(company_id)].add(int(tenant_id))
        items_by_tenant[int(tenant_id)] += 1
    ticker_ids = {
        str(ticker).upper(): int(cid) for cid, ticker in db.execute(select(Company.id, Company.ticker)).all()
    }
    for tenant_id, symbol in db.execute(
        select(WatchItem.tenant_id, WatchItem.symbol).execution_options(include_all_tenants=True)
    ).all():
        company_id = ticker_ids.get(str(symbol).upper())
        if company_id is None:
            continue
        tenants_by_company[company_id].add(int(tenant_id))
        items_by_tenant[int(tenant_id)] += 1
    ranked = sorted(tenants_by_company, key=lambda cid: (-len(tenants_by_company[cid]), cid))
    return ranked[:n], dict(items_by_tenant)


def warm_caches(
    session_factory: Callable[[], Any],
    *,
    top_n: int = DEFAULT_TOP_N,
    max_tenants: int = DEFAULT_MAX_TENANTS,
    pause_seconds: float = DEFAULT_PAUSE_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, int]:
    """Llena las caches. Devuelve contadores {tenants, companies, errors}."""
    from app.services.screener_context_metrics import _margin_of_safety_cached
    from app.services.shared_public_fundamentals import select_donor_tenants_for_facts_batch

    stats = {"tenants": 0, "companies": 0, "errors": 0}
    if top_n <= 0:
        return stats
    try:
        with session_factory() as db:
            company_ids, items_by_tenant = top_followed_company_ids(db, top_n)
    except Exception:  # noqa: BLE001 - best effort
        logger.warning("Precalentado de caches: no se pudo leer el top-N", exc_info=True)
        stats["errors"] += 1
        return stats
    tenants = sorted(items_by_tenant, key=lambda t: (-items_by_tenant[t], t))[:max_tenants]
    stats["companies"] = len(company_ids)
    for tenant_id in tenants:
        try:
            with session_factory() as db:
                db.info["tenant_id"] = tenant_id
                select_donor_tenants_for_facts_batch(db, company_ids, current_tenant_id=tenant_id)
                sleep(pause_seconds)
                _margin_of_safety_cached(db)
            stats["tenants"] += 1
        except Exception:  # noqa: BLE001 - un tenant que falla no corta a los demas
            logger.warning("Precalentado de caches fallido (tenant %s)", tenant_id, exc_info=True)
            stats["errors"] += 1
        sleep(pause_seconds)
    return stats


def start_cache_prewarm(
    session_factory: Callable[[], Any],
    *,
    top_n: int = DEFAULT_TOP_N,
    delay_seconds: float = DEFAULT_DELAY_SECONDS,
) -> threading.Thread:
    """Lanza el precalentado en un hilo daemon tras ``delay_seconds``."""

    def _run() -> None:
        time.sleep(delay_seconds)
        started = time.perf_counter()
        try:
            stats = warm_caches(session_factory, top_n=top_n)
        except Exception:  # noqa: BLE001 - nunca debe tumbar el proceso
            logger.warning("Precalentado de caches fallido", exc_info=True)
            return
        logger.info(
            "Caches precalentadas: %s tenants, %s empresas, %s errores en %.0f ms",
            stats["tenants"],
            stats["companies"],
            stats["errors"],
            (time.perf_counter() - started) * 1000,
        )

    thread = threading.Thread(target=_run, name="gerarai-cache-prewarm", daemon=True)
    thread.start()
    return thread
