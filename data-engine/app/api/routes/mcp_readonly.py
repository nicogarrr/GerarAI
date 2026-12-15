"""POST /api/mcp: servidor MCP de solo lectura, apagado por defecto.

Fail-closed en cada capa:
- Sin MCP_SOLO_LECTURA_ENABLED responde 404, como si no existiera.
- Encendido sin token propio de al menos 32 caracteres responde 503.
- Token Bearer incorrecto o ausente responde 401 (comparacion constante).
- Origen de navegador no declarado responde 403 (rebinding DNS).
- Limite de ritmo por IP y huella del token; cuerpo maximo 64 KB.
- Solo POST: no hay flujo SSE ni metodos mutantes que enrutar.

La cartera exige un segundo permiso en servidor
(MCP_SOLO_LECTURA_CARTERA_ENABLED + MCP_SOLO_LECTURA_CARTERA_TENANT_ID) y los
datos de cuenta (tesis, valoracion, moat, noticias, watchlist, alertas,
DCA, metricas...) otro (MCP_SOLO_LECTURA_CUENTA_ENABLED +
MCP_SOLO_LECTURA_CUENTA_TENANT_ID): sin ellos, esas herramientas ni se
anuncian ni responden. El cliente nunca elige tenant ni puede pedir datos
de otra cuenta. La clave se acepta como Bearer o como X-API-Key.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
from collections import deque

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.rate_limit import public_client_ip
from app.services import mcp_readonly as service
from app.services.mcp_solo_lectura import despachar

router = APIRouter()

MAX_BODY_BYTES = 64 * 1024
_MIN_TOKEN_LENGTH = 32
_WINDOW_SECONDS = 60.0

_rate_lock = threading.Lock()
_rate_hits: dict[str, deque[float]] = {}


def _enforce_rate_limit(key: str, limit: int) -> None:
    """Ventana deslizante por proceso.

    shortcut: contador local por worker, no global en Redis; con varios
    workers el limite efectivo es limite x workers. Revisar si el MCP pasa
    a ser superficie publica con cuota contractual.
    """
    now = time.monotonic()
    with _rate_lock:
        hits = _rate_hits.setdefault(key, deque())
        while hits and hits[0] <= now - _WINDOW_SECONDS:
            hits.popleft()
        if len(hits) >= limit:
            raise HTTPException(429, "Limite de peticiones alcanzado; reintenta en un minuto",
                                headers={"Retry-After": "60"})
        hits.append(now)
        # Poda de claves muertas para que el mapa no crezca sin techo.
        if len(_rate_hits) > 4096:
            for stale in [k for k, v in _rate_hits.items() if not v]:
                del _rate_hits[stale]


def _declared_tenant(settings, flag: str, tenant_field: str) -> int | None:
    if not getattr(settings, flag, False):
        return None
    tenant_id = getattr(settings, tenant_field, None)
    return tenant_id if isinstance(tenant_id, int) and tenant_id > 0 else None


def _portfolio_tenant(settings) -> int | None:
    return _declared_tenant(
        settings, "mcp_solo_lectura_cartera_enabled",
        "mcp_solo_lectura_cartera_tenant_id",
    )


def _account_tenant(settings) -> int | None:
    return _declared_tenant(
        settings, "mcp_solo_lectura_cuenta_enabled",
        "mcp_solo_lectura_cuenta_tenant_id",
    )


@router.post("/api/mcp", include_in_schema=False)
async def mcp_endpoint(request: Request) -> Response:
    settings = get_settings()
    if not getattr(settings, "mcp_solo_lectura_enabled", False):
        raise HTTPException(404, "No encontrado")
    token = getattr(settings, "mcp_solo_lectura_token", None)
    if not token or len(token) < _MIN_TOKEN_LENGTH:
        raise HTTPException(503, "Servidor MCP sin token configurado")

    origin = request.headers.get("origin")
    allowed_origin = getattr(settings, "mcp_solo_lectura_allowed_origin", None)
    if origin and origin != allowed_origin:
        raise HTTPException(403, "Origen no autorizado")

    authorization = request.headers.get("authorization", "")
    # Bearer o X-API-Key: el mismo secreto, dos cabeceras que los clientes
    # MCP saben mandar (Claude/Cursor usan Bearer; otros, X-API-Key).
    presented = authorization[7:] if authorization.lower().startswith("bearer ") else ""
    if not presented:
        presented = request.headers.get("x-api-key", "")
    if not presented or not hmac.compare_digest(presented.encode(), token.encode()):
        raise HTTPException(401, "Clave API no valida: manda Authorization: Bearer <clave> o X-API-Key: <clave>")

    # Misma IP real que la API pública v1: detrás del relay Next (proxy de
    # la allowlist) la XFF que el relay reenvía separa el cubo por cliente;
    # un peer fuera de la allowlist no puede rotar su cubo falsificándola.
    client_ip = public_client_ip(request, settings)
    fingerprint = hashlib.sha256(token.encode()).hexdigest()[:16]
    limit = getattr(settings, "mcp_solo_lectura_rate_limit_per_minute", 60)
    _enforce_rate_limit(f"{client_ip}:{fingerprint}", int(limit))

    body = await request.body()
    if len(body) > MAX_BODY_BYTES:
        raise HTTPException(413, "Cuerpo demasiado grande")
    try:
        message = json.loads(body) if body else None
    except (ValueError, UnicodeDecodeError):
        return JSONResponse(
            {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "JSON no valido"}},
            status_code=400,
        )
    if isinstance(message, list):
        # Sin lotes: cada peticion se autentica, se limita y se audita sola.
        return JSONResponse(
            {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "Peticiones por lote no admitidas"},
            },
            status_code=400,
        )
    with SessionLocal() as db:
        registro = service.build_registry(
            db,
            portfolio_tenant_id=_portfolio_tenant(settings),
            account_tenant_id=_account_tenant(settings),
        )
        # Flag y token ya comprobados arriba: el despacho no relee el entorno.
        response = despachar(registro, message, activado=True)
    if response is None:
        return Response(status_code=202)
    return JSONResponse(response)
