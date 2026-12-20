"""POST /api/mcp: servidor MCP de solo lectura, encendido por defecto.

Autoservicio: cualquier usuario crea su clave API en Ajustes (la misma de
la API pública v1, ``gerar_live_...``) y la usa aquí como Bearer o
X-API-Key. La clave manda: solo se anuncian las herramientas cuyo scope
tenga (research/valuation/thesis/watchlist/screener/portfolio:read) y
solo sobre datos del tenant dueño de la clave. El cliente nunca elige
tenant ni puede pedir datos de otra cuenta.

El token de operador (MCP_SOLO_LECTURA_TOKEN) queda como acceso de
mantenimiento al maestro de empresas: ya NO concede cuenta ni cartera de
un tenant fijo declarado en servidor (las variables *_TENANT_ID dejan de
usarse en esta ruta).

Fail-closed: con MCP_SOLO_LECTURA_ENABLED=false responde 404; clave ausente o
inválida 401; origen de navegador no declarado 403 (rebinding DNS);
límite de ritmo por IP y clave (el de la fila de la clave de usuario);
cuerpo máximo 64 KB; solo POST.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
from collections import deque

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from app.core.config import Settings, get_settings
from app.core.database import SessionLocal
from app.core.rate_limit import RateLimitBackendUnavailable, public_client_ip, record_mcp_hit
from app.services import mcp_readonly as service
from app.services.mcp_solo_lectura import despachar

router = APIRouter()

MAX_BODY_BYTES = 64 * 1024
_MIN_TOKEN_LENGTH = 32
# User keys are ~70 chars; the operator token is free-form but bounded.
# Anything longer is not a credential we issued: reject before hashing,
# comparing or reading the body.
_MAX_TOKEN_LENGTH = 1024
_WINDOW_SECONDS = 60.0

# Códigos JSON-RPC del transporte (los de método/herramienta viven en
# despachar): -32600 petición inválida, -32603 error interno y el rango
# de servidor -32000..-32099 para flag/auth/origen/límite. El status
# HTTP sigue diciendo lo mismo que antes; lo que cambia es que el
# cuerpo ya no alterna entre {detail} de FastAPI y {error} JSON-RPC.
_RPC_CODES = {400: -32600, 401: -32001, 403: -32003, 404: -32004,
              413: -32600, 429: -32029, 503: -32603}


class McpTransportError(Exception):
    """Fallo del transporte con status HTTP y cuerpo JSON-RPC."""

    def __init__(self, status: int, message: str,
                 headers: dict | None = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.headers = headers or {}

    @property
    def status_code(self) -> int:
        return self.status

    def response(self, request_id: object = None) -> JSONResponse:
        headers = {"Cache-Control": "no-store", **self.headers}
        if self.status == 401:
            headers.setdefault("WWW-Authenticate", "Bearer")
        return JSONResponse(
            {"jsonrpc": "2.0", "id": request_id,
             "error": {"code": _RPC_CODES.get(self.status, -32603),
                       "message": self.message}},
            status_code=self.status, headers=headers)


_rate_lock = threading.Lock()
_rate_hits: dict[str, deque[float]] = {}


def _enforce_rate_limit(key: str, limit: int) -> tuple[int, int]:
    """Ventana local acotada para desarrollo y pruebas sin Redis.

    Devuelve (cuenta en ventana, segundos hasta que sale el hit más viejo)
    para las cabeceras X-RateLimit-*.
    """
    now = time.monotonic()
    with _rate_lock:
        # Techo duro del mapa ANTES de insertar: con IPs/claves rotando,
        # las entradas nunca se vacian solas (solo se podan al revisitar
        # la clave) y el dict crecia sin limite en memoria. Se podan las
        # expiradas y, si aun asi esta lleno, una clave nueva espera en
        # vez de crecer. (BPS-04: el setdefault previo hacia que el
        # chequeo «key not in _rate_hits» fuera siempre falso.)
        if key not in _rate_hits and len(_rate_hits) >= 8192:
            for stale in [k for k, v in _rate_hits.items()
                          if not v or v[-1] <= now - _WINDOW_SECONDS]:
                del _rate_hits[stale]
            if len(_rate_hits) >= 8192:
                raise McpTransportError(
                    429, "Limite de peticiones alcanzado; reintenta en un minuto",
                    headers={"Retry-After": "60"})
        hits = _rate_hits.setdefault(key, deque())
        while hits and hits[0] <= now - _WINDOW_SECONDS:
            hits.popleft()
        if len(hits) >= limit:
            retry_after = max(1, int(hits[0] + _WINDOW_SECONDS - now) + 1)
            raise McpTransportError(429, "Limite de peticiones alcanzado; reintenta en un minuto",
                                headers={"Retry-After": str(retry_after)})
        hits.append(now)
        retry_after = max(1, int(hits[0] + _WINDOW_SECONDS - now) + 1)
        return len(hits), retry_after


async def _read_body_capped(request: Request) -> bytes:
    """Read the JSON-RPC body enforcing the 64 KB cap while streaming.

    ``await request.body()`` buffered the whole payload before the size
    check, so a direct caller (bypassing the Next relay cap) could force
    the backend to hold an arbitrarily large body in memory (BPS-05
    pattern, backend side). Reject on the declared length first, then
    stop as soon as the streamed total crosses the cap.
    """
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            if int(declared) > MAX_BODY_BYTES:
                raise McpTransportError(413, "Cuerpo demasiado grande")
        except ValueError:
            raise McpTransportError(400, "Content-Length no válido") from None
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_BODY_BYTES:
            raise McpTransportError(413, "Cuerpo demasiado grande")
        chunks.append(chunk)
    return b"".join(chunks)


def _rate_headers(limit: int, count: int, retry_after: int) -> dict:
    """Cabeceras del último cubo medido, como en la API pública v1."""
    return {
        "X-RateLimit-Limit": str(limit),
        "X-RateLimit-Remaining": str(max(0, limit - count)),
        "X-RateLimit-Reset": str(int(time.time()) + retry_after),
    }


async def _check_budget(settings: Settings, key: str, limit: int) -> dict:
    """Cuenta un hit y devuelve las cabeceras X-RateLimit-* del cubo.

    El endpoint MCP es el costoso (39 herramientas sobre la cuenta): el
    cliente debe ver cuánto presupuesto le queda sin tener que chocar
    con el 429, igual que en la v1.
    """
    if not settings.is_production:
        try:
            count, retry_after = _enforce_rate_limit(key, limit)
        except McpTransportError as exc:
            exc.headers = {**_rate_headers(limit, limit, 60), **exc.headers}
            raise
        return _rate_headers(limit, count, retry_after)
    try:
        count, retry_after = await record_mcp_hit(key, redis_url=settings.redis_url, limit=limit)
    except RateLimitBackendUnavailable:
        raise McpTransportError(
            503, "Servicio de límites temporalmente no disponible",
            headers={"Retry-After": "60"},
        ) from None
    headers = _rate_headers(limit, count, retry_after)
    if count > limit:
        raise McpTransportError(
            429, "Límite de peticiones alcanzado",
            headers={**headers, "Retry-After": str(retry_after)},
        )
    return headers


@router.post("/api/mcp", include_in_schema=False)
async def mcp_endpoint(request: Request) -> Response:
    try:
        return await _mcp_endpoint(request)
    except McpTransportError as exc:
        # Si el cuerpo ya se parseó, el error lleva el id de la petición
        # (JSON-RPC lo exige; null solo cuando no se pudo detectar).
        exc.headers = {**getattr(request.state, "mcp_rate_headers", {}), **exc.headers}
        return exc.response(getattr(request.state, "mcp_request_id", None))


async def _mcp_endpoint(request: Request) -> Response:
    settings = get_settings()
    if not getattr(settings, "mcp_solo_lectura_enabled", False):
        raise McpTransportError(404, "No encontrado")
    origin = request.headers.get("origin")
    allowed_origin = getattr(settings, "mcp_solo_lectura_allowed_origin", None)
    if origin and origin != allowed_origin:
        raise McpTransportError(403, "Origen no autorizado")
    # Presupuesto por IP antes de autenticar: los intentos con clave mala
    # también cuentan (antes solo contaban las claves válidas).
    client_ip = public_client_ip(request, settings)
    request.state.mcp_rate_headers = await _check_budget(settings, f"ip:{client_ip}", 300)

    authorization = request.headers.get("authorization", "")
    presented = authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""
    if not presented:
        presented = request.headers.get("x-api-key", "").strip()
    if not presented:
        raise McpTransportError(
            401, "Crea tu clave API en Ajustes y mándala como "
                 "Authorization: Bearer <clave> o X-API-Key: <clave>")
    if len(presented) > _MAX_TOKEN_LENGTH:
        raise McpTransportError(
            401, "Clave API no válida: crea la tuya en Ajustes y mándala "
                 "como Authorization: Bearer <clave> o X-API-Key: <clave>")

    body = await _read_body_capped(request)
    try:
        message = json.loads(body) if body else None
    except (ValueError, UnicodeDecodeError):
        return JSONResponse(
            {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "JSON no valido"}},
            status_code=400,
            headers=getattr(request.state, "mcp_rate_headers", {}),
        )
    if isinstance(message, dict):
        request.state.mcp_request_id = message.get("id")
    if isinstance(message, list):
        return JSONResponse(
            {"jsonrpc": "2.0", "id": None,
             "error": {"code": -32600, "message": "Peticiones por lote no admitidas"}},
            status_code=400,
            headers=getattr(request.state, "mcp_rate_headers", {}),
        )

    operator_token = (getattr(settings, "mcp_solo_lectura_token", "") or "").strip()
    with SessionLocal() as db:
        if presented.startswith("gerar_live_"):
            # Clave de usuario: scopes y tenant salen de su fila, nunca del
            # cliente. Revocada/caducada/inválida: 401 genérico.
            from app.services import public_api

            try:
                key = public_api.authenticate(db, presented)
            except public_api.PublicApiError:
                raise McpTransportError(
                    401, "Clave API no válida, revocada o caducada. "
                         "Crea una nueva en Ajustes.") from None
            scopes = set(key.scopes or [])
            request.state.mcp_rate_headers = await _check_budget(
                settings, f"{client_ip}:key:{key.id}",
                int(key.rate_limit_per_minute or 60))
            registro = service.build_registry(
                db,
                portfolio_tenant_id=key.tenant_id if "portfolio:read" in scopes else None,
                account_tenant_id=key.tenant_id,
                scopes=scopes,
            )
        elif (len(operator_token) >= _MIN_TOKEN_LENGTH
              and hmac.compare_digest(presented.encode(), operator_token.encode())):
            # Mantenimiento del operador: solo maestro, sin tenant fijo.
            fingerprint = hashlib.sha256(operator_token.encode()).hexdigest()[:16]
            limit = getattr(settings, "mcp_solo_lectura_rate_limit_per_minute", 60)
            request.state.mcp_rate_headers = await _check_budget(
                settings, f"{client_ip}:{fingerprint}", int(limit))
            registro = service.build_registry(
                db, portfolio_tenant_id=None, account_tenant_id=None)
        else:
            raise McpTransportError(
                401, "Clave API no válida: crea la tuya en Ajustes y mándala "
                     "como Authorization: Bearer <clave> o X-API-Key: <clave>")
        response = despachar(registro, message, activado=True)
    headers = {"Cache-Control": "no-store",
               **getattr(request.state, "mcp_rate_headers", {})}
    if response is None:
        return Response(status_code=202, headers=headers)
    return JSONResponse(response, headers=headers)
