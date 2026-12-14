"""CSRF token generation and validation middleware.

Fulfills VAL-SEC-001: CSRF protection on state-changing endpoints.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import time

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import get_settings

logger = logging.getLogger(__name__)

CSRF_TOKEN_MAX_AGE_SECONDS = 86400  # 24 horas
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_EXCLUDED_PATH_PREFIXES = (
    "/docs",
    "/redoc",
    "/openapi.json",
    "/health",
    "/api/health",
    "/api/csrf-token",
)

# Pares (metodo, ruta exacta) exentos: llevan su propia auth HMAC y su emisor
# no puede obtener un token CSRF (no es un navegador con sesion). El metodo va
# en la clave: eximir la ruta para cualquier metodo dejaba PUT/PATCH/DELETE
# saltarse el CSRF hasta un 405 de routing.
# - POST /api/telegram/link-proof: el bot de Asistenta firma con X-Asistenta-*
#   (secreto TELEGRAM_LINK_SECRET, ventana de 60 s, token de un solo uso).
#   Antes NO estaba exenta y el middleware respondia 403 a TODAS las pruebas
#   de vinculacion del bot: la vinculacion de Telegram nunca funcionaba en la
#   app real (los tests montaban el router suelto, sin este middleware).
_EXCLUDED_METHOD_PATHS = frozenset(
    {
        ("POST", "/api/telegram/link-proof"),
        # Webhook directo de Telegram: auth por secret_token propio
        # (X-Telegram-Bot-Api-Secret-Token, fail-closed sin secreto).
        ("POST", "/api/telegram/webhook"),
        # Errores del navegador (sendBeacon no puede llevar cabeceras): ruta sin
        # auth ni datos, con tope de 8KB y limite por IP.
        ("POST", "/api/client-errors"),
        # MCP de solo lectura: cliente no navegador con Bearer propio y
        # flag apagado por defecto; sin sesion que proteger con CSRF.
        ("POST", "/api/mcp"),
    }
)


# Secreto de respaldo por proceso (solo dev/test): en produccion la config
# exige RESEARCH_AUTH_SECRET, asi que este camino nunca se alcanza ahi. Antes
# era una constante publica en el repo: cualquiera podia firmar tokens CSRF
# validos en un entorno mal configurado.
_process_fallback_secret: str | None = None


def _get_csrf_secret() -> str:
    settings = get_settings()
    if settings.research_auth_secret:
        return settings.research_auth_secret
    global _process_fallback_secret
    if _process_fallback_secret is None:
        _process_fallback_secret = secrets.token_hex(32)
    return _process_fallback_secret


def generate_csrf_token() -> str:
    """Genera un token CSRF criptograficamente seguro firmado con HMAC."""
    secret = _get_csrf_secret().encode()
    salt = secrets.token_hex(16)
    timestamp = str(int(time.time()))
    payload = f"{salt}:{timestamp}".encode()
    signature = hmac.new(secret, payload, hashlib.sha256).hexdigest()
    return f"{salt}.{timestamp}.{signature}"


def validate_csrf_token(token: str | None) -> bool:
    """Valida la firma y frescura de un token CSRF."""
    if not token or not isinstance(token, str):
        return False
    parts = token.strip().split(".")
    if len(parts) != 3:
        return False
    salt, timestamp_str, signature = parts
    # compare_digest(str, str) rejects non-ASCII rather than returning False.
    # A malformed client token is a CSRF rejection, never a server error.
    if not signature.isascii():
        return False
    try:
        timestamp = int(timestamp_str)
    except ValueError:
        return False

    now = int(time.time())
    if timestamp > now + 60:  # margen de 1 min por desfase de reloj
        return False
    if now - timestamp > CSRF_TOKEN_MAX_AGE_SECONDS:
        return False

    secret = _get_csrf_secret().encode()
    payload = f"{salt}:{timestamp_str}".encode()
    expected_signature = hmac.new(secret, payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature, expected_signature)


class CSRFMiddleware:
    """Middleware que exige un token CSRF valido en metodos mutantes (POST, PUT, DELETE, PATCH).

    ASGI puro (antes BaseHTTPMiddleware): misma decision y misma respuesta 403,
    sin la tarea y los canales extra que BaseHTTPMiddleware crea en CADA
    peticion (tambien en los GET, que aqui solo pasan de largo).
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in _SAFE_METHODS:
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        path = request.url.path
        if (scope["method"], path) in _EXCLUDED_METHOD_PATHS or any(
            path.startswith(prefix) for prefix in _EXCLUDED_PATH_PREFIXES
        ):
            await self.app(scope, receive, send)
            return

        # Extraer token de cabeceras o cookies
        csrf_token = (
            request.headers.get("x-csrf-token")
            or request.headers.get("x-csrftoken")
            or request.headers.get("x-xsrf-token")
            or request.cookies.get("csrf_token")
            or request.cookies.get("csrftoken")
        )

        if not csrf_token or not validate_csrf_token(csrf_token):
            # Si el request no lleva CSRF valido, verificar si viene con firma interna de servicio (Research OS)
            has_internal_sig = (
                request.headers.get("x-cavaai-signature")
                and request.headers.get("x-cavaai-user")
                and request.headers.get("x-cavaai-timestamp")
            )
            if not has_internal_sig:
                logger.warning(f"CSRF validation failed for {request.method} {path}")
                response = JSONResponse(
                    status_code=403,
                    content={"detail": "Falta el token CSRF o es inválido (403 Forbidden)."},
                )
                await response(scope, receive, send)
                return

        await self.app(scope, receive, send)
