"""Sonda estructural (auditor 1): las dependencias transversales de las rutas
privadas estan en la cadena de CADA ruta no publica, y hay masa de rutas
comprobada.

get_research_principal lo cubre la sonda de test_pentest_recon_injection
(PR #6971); aqui van las otras cuatro de private_dependencies: sin ellas un
include sin private_dependencies perderia rate limit, idioma de la peticion,
aislamiento de cache LLM por tenant y ajustes LLM por tenant, y ningun test
conductual lo veria.

Standalone respecto a #6971: trae su propio walker minimo para no depender
del merge de aquella rama.
"""

from __future__ import annotations

import main
from app.core.i18n import bind_request_language
from app.core.llm_tenant_scope import bind_llm_cache_tenant
from app.core.rate_limit import enforce_rate_limit
from app.services.tenant_llm_settings_service import bind_tenant_llm_settings

REQUIRED = (
    enforce_rate_limit,
    bind_request_language,
    bind_llm_cache_tenant,
    bind_tenant_llm_settings,
)

# Misma lista de prefijos publicos que la sonda de auth (mantener sincronia).
PUBLIC_PREFIXES = (
    "/api/health",
    "/health",
    "/api/csrf-token",
    "/docs",
    "/redoc",
    "/openapi.json",
    "/api/telegram/link-proof",
    "/api/calendar/feed",
    "/api/thesis/share/",
    "/api/admin/memory-diagnostics",  # flag apagada = 404; token propio
    "/api/client-errors",
    "/api/data-sources",  # salud de proveedores, publica por diseno (ops)
)

MIN_PRIVATE_ROUTES = 300


def _walk_routes(routes):
    """Routers incluidos de FastAPI 0.14x, perezosos o ya materializados."""
    stack = list(routes)
    while stack:
        route = stack.pop()
        candidates = getattr(route, "effective_candidates", None)
        if callable(candidates):
            try:
                stack.extend(candidates())
            except Exception:  # pragma: no cover - defensa ante upgrades
                continue
            low = getattr(route, "effective_low_priority_routes", None)
            if callable(low):
                try:
                    stack.extend(low())
                except Exception:  # pragma: no cover
                    continue
        else:
            children = getattr(route, "routes", None)
            if children:
                stack.extend(children)
            else:
                yield route


def _dependency_calls(dependant):
    seen = set()
    stack = [dependant]
    while stack:
        current = stack.pop()
        call = getattr(current, "call", None)
        if call is not None and call not in seen:
            seen.add(call)
            yield call
        stack.extend(getattr(current, "dependencies", None) or [])


def _private_dependants():
    for route in _walk_routes(main.app.routes):
        path = getattr(route, "path", None)
        dependant = getattr(route, "dependant", None)
        if not path or dependant is None:
            continue  # rutas Starlette planas (docs, root): sin dependant
        if path == "/" or any(path.startswith(p) for p in PUBLIC_PREFIXES):
            continue
        yield path, dependant


def test_hay_masa_de_rutas_privadas_comprobadas():
    # Sin este minimo, un cambio que deje la app con 3 rutas haria pasar la
    # sonda de cadena sobre un conjunto vacio.
    paths = [path for path, _ in _private_dependants()]
    assert len(paths) > MIN_PRIVATE_ROUTES, f"solo {len(paths)} rutas privadas comprobadas"


def test_cada_ruta_privada_lleva_las_dependencias_transversales():
    missing: dict[str, list[str]] = {}
    for path, dependant in _private_dependants():
        calls = list(_dependency_calls(dependant))
        absent = [f.__name__ for f in REQUIRED if f not in calls]
        if absent:
            missing[path] = absent
    assert not missing, f"rutas sin dependencias transversales: {missing}"
