"""Pruebas de presencia de cabeceras de seguridad HTTP (VAL-SEC-006).

Fulfills: VAL-SEC-006
Expected Behavior:
- All HTTP responses include X-Frame-Options, X-Content-Type-Options, etc.
- Headers are present across root, health, and API endpoints
- Security headers configured via middleware
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture(scope="module")
def client():
    # The real lifespan shuts these down. Own this module's pools rather
    # than poisoning readiness tests that run later in the same process.
    names = ("_HEALTH_REQUIRED_EXECUTOR", "_HEALTH_PROBE_EXECUTOR", "_HEALTH_LLM_EXECUTOR")
    originals = {name: getattr(main, name) for name in names}
    owned = []
    with pytest.MonkeyPatch.context() as patch:
        for name, workers in zip(names, (2, 4, 1)):
            pool = ThreadPoolExecutor(max_workers=workers)
            owned.append(pool)
            patch.setattr(main, name, pool)
        try:
            with TestClient(main.app) as test_client:
                yield test_client
            # Observe the real lifespan shutdown before fallback cleanup.
            assert all(pool._shutdown for pool in owned)
        finally:
            for pool in owned:
                pool.shutdown(wait=True)
    # Preserve real shutdown coverage AND prove parent-process pools survive.
    assert all(pool._shutdown for pool in owned)
    for name, original in originals.items():
        assert getattr(main, name) is original
        assert original.submit(lambda: "alive").result(timeout=2) == "alive"


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/health",
        "/api/csrf-token",
    ],
)
def test_security_headers_present_on_routes(client, path: str):
    """VAL-SEC-006: Comprueba que las cabeceras de seguridad esten presentes en las rutas."""
    res = client.get(path)
    assert res.headers.get("x-content-type-options") == "nosniff"
    assert res.headers.get("x-frame-options") in {"DENY", "SAMEORIGIN"}
    assert res.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    assert "camera=()" in res.headers.get("permissions-policy", "")


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/ruta-que-no-existe"),  # 404
        ("GET", "/api/calendar/feed/gfc_token_mal_formado.ics"),  # 404 publico
        ("GET", "/api/admin/memory-diagnostics"),  # 404 (gate apagado, sin oraculo)
    ],
)
def test_security_headers_also_on_error_responses(client, method: str, path: str):
    """Las cabeceras de seguridad tambien van en los errores (404).

    Un middleware que solo las estampa en 2xx deja los rechazos sin
    X-Content-Type-Options: suficiente para que un navegador snifee un
    error con cuerpo controlable (reflejo de path) como HTML.
    """
    res = client.request(method, path)
    assert res.status_code == 404
    assert res.headers.get("x-content-type-options") == "nosniff"
    assert res.headers.get("x-frame-options") in {"DENY", "SAMEORIGIN"}
    assert res.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    assert "camera=()" in res.headers.get("permissions-policy", "")


def test_public_health_contract_is_closed(client):
    """El contrato de /api/health (publico) es CERRADO: sin claves nuevas.

    Es el unico readiness sin firma que detalla el servicio; una clave
    futura (entorno, rutas del host, texto de excepcion) colaria aqui sin
    que nadie lo midiera. La version solo admite la forma main-<sha corto>,
    main-unknown o el pin de despliegue (sin rutas ni espacios).
    """
    import re

    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert set(body) == {"status", "database", "scheduler", "version", "schema"}
    version = body["version"]
    assert isinstance(version, str)
    assert re.fullmatch(r"[A-Za-z0-9._-]+", version), f"version con caracteres raros: {version!r}"
    assert "/" not in version and "\\" not in version
    # El cuerpo entero no puede llevar rutas absolutas del host ni claves de entorno.
    raw = res.text
    assert "/home/" not in raw and "/app/" not in raw.replace('"/api/', "")
    assert "DATABASE_URL" not in raw and "SECRET" not in raw.upper().replace("SECRET_KEY_BASE", "")
