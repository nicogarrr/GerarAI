"""POST /api/client-errors: errores del navegador hacia error_events (component="front").

Publica a proposito (sendBeacon no puede llevar firma) y por eso lo mas
estricta posible: nunca devuelve datos (204/413/422/429, sin cuerpo propio),
tope de 8KB (el middleware de body lo corta antes de bufferizar), limite de
20/min por IP (solo su hash, nunca se guarda) y 200/min global, descarte de
ruido sin guardar y redaccion de secretos. No se guarda IP, cabeceras,
cookies ni usuario.

El cuerpo se parsea a mano (no como parametro de FastAPI) para que un 422 no
devuelva el valor recibido.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.core.error_events import record_error_event
from app.core.errors import redact_secrets
from app.core.rate_limit import (
    WINDOW_SECONDS,
    RateLimitBackendUnavailable,
    _local_worker_divisor,
    _record_hit,
    public_client_ip,
)

logger = logging.getLogger("gerarai.client_errors")
router = APIRouter()

MAX_BODY_BYTES = 8 * 1024
MAX_MESSAGE = 500
MAX_STACK = 4000
MAX_ROUTE = 200
PER_IP_PER_MINUTE = 20
GLOBAL_PER_MINUTE = 200
PER_SIGNATURE_PER_MINUTE = 1
STACK_LINES_IN_SIGNATURE = 3


class ClientErrorIn(BaseModel):
    message: str = Field(max_length=MAX_MESSAGE)
    stack: str | None = Field(default=None, max_length=MAX_STACK)
    route: str = Field(max_length=MAX_ROUTE)
    kind: Literal["boundary", "global", "onerror", "unhandledrejection"]
    digest: str | None = Field(default=None, max_length=64)
    build: str = Field(max_length=40)
    ua_class: Literal["mobile", "desktop", "bot"]


_NOISE_MARKERS = ("chrome-extension://", "moz-extension://")
_HEX_RE = re.compile(r"\b[0-9a-fA-F]{8,}\b")
_UUID_RE = re.compile(r"\b[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\b")
_NUM_RE = re.compile(r"\d+")
_COLUMNS_RE = re.compile(r"(:\d+):\d+(?=\)?\s*$)")


def clean_route(route: str) -> str:
    """Solo el pathname: sin esquema, host, query ni hash."""
    path = urlsplit(route).path
    return path if path.startswith("/") else "/" + path


def normalize_message(message: str) -> str:
    text = _UUID_RE.sub("<id>", message)
    text = _HEX_RE.sub("<id>", text)
    return _NUM_RE.sub("<n>", text).strip()


def stack_head(stack: str | None) -> list[str]:
    lines = [ln.strip() for ln in (stack or "").splitlines() if ln.strip()]
    return [_COLUMNS_RE.sub(r"\1", ln) for ln in lines[:STACK_LINES_IN_SIGNATURE]]


def is_noise(payload: ClientErrorIn, current_build: str) -> bool:
    if payload.ua_class == "bot":
        return True
    haystack = payload.message + "\n" + (payload.stack or "")
    if any(marker in haystack for marker in _NOISE_MARKERS):
        return True
    if "ResizeObserver loop" in payload.message:
        return True
    if payload.message.strip() == "Script error." and not (payload.stack or "").strip():
        return True
    if "ChunkLoadError" in haystack and current_build and payload.build != current_build:
        return True
    return False


def signature_fingerprint(payload: ClientErrorIn, message: str, stack: str) -> list[str]:
    return [payload.kind, normalize_message(message), *stack_head(stack)]


async def _hit(bucket: str, ident: str, limit: int) -> bool:
    """True si la peticion cabe en el limite. Falla cerrado si el contador no responde."""
    settings = get_settings()
    digest = hashlib.sha256(f"client-errors:{bucket}:{ident}".encode()).hexdigest()
    try:
        count, _, degraded = await _record_hit(
            f"cavaai:rate:{digest}",
            window_seconds=WINDOW_SECONDS,
            use_redis=not settings.is_local_environment,
            redis_url=settings.redis_url,
            degrade_to_local=not settings.is_production,
        )
    except RateLimitBackendUnavailable:
        return False
    effective = max(1, limit // _local_worker_divisor()) if degraded else limit
    return count <= effective


def _empty(status: int, headers: dict[str, str] | None = None) -> Response:
    return Response(status_code=status, headers=headers)


@router.post("/client-errors", status_code=204, include_in_schema=True)
async def client_errors(request: Request) -> Response:
    settings = get_settings()
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        return _empty(413)
    raw = getattr(request.state, "raw_body", None)
    if raw is None:
        raw = await request.body()
    if len(raw) > MAX_BODY_BYTES:
        return _empty(413)
    try:
        payload = ClientErrorIn.model_validate(json.loads(raw))
    except (ValueError, ValidationError):
        return _empty(422)

    if settings.rate_limit_enabled:
        ip = public_client_ip(request, settings)
        if not await _hit("ip", ip, PER_IP_PER_MINUTE) or not await _hit("global", "all", GLOBAL_PER_MINUTE):
            return _empty(429, {"Retry-After": str(WINDOW_SECONDS)})

    if is_noise(payload, settings.app_build_sha):
        return _empty(204)

    message = redact_secrets(payload.message)
    stack = redact_secrets(payload.stack or "")
    fingerprint = signature_fingerprint(payload, message, stack)
    sig_key = hashlib.sha256("|".join(fingerprint).encode()).hexdigest()
    # Maximo una escritura por firma y minuto: una rafaga del mismo error no
    # martillea la BD (el contador sube con la primera del minuto).
    if settings.rate_limit_enabled and not await _hit("sig", sig_key, PER_SIGNATURE_PER_MINUTE):
        return _empty(204)

    try:
        await run_in_threadpool(
            record_error_event,
            component="front",
            error_type=payload.kind,
            message=message,
            traceback_text=stack,
            fingerprint=fingerprint,
            # BPS-03 (cierre): la limpieza conserva el pathname y un enlace
            # público (/s/gts_..., /l/gls_...) viajaría crudo a error_events;
            # misma redacción que la vía del backend (error_reporting).
            route=redact_secrets(clean_route(payload.route)),
            build=payload.build,
            ua_class=payload.ua_class,
            digest=payload.digest,
        )
    except Exception:  # noqa: BLE001 - nunca rompe la UI
        logger.warning("client_errors write failed")
    return _empty(204)
