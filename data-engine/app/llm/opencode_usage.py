"""Cuota de OpenCode: consulta real de Go (endpoint /usage) y Retry-After.

Medido el 2026-11-01 con la clave Go de GerarAI:

- ``GET {base}/usage`` (p. ej. ``https://opencode.ai/zen/go/v1/usage``)
  responde 200 con ``{"usage": {"rolling": {...}, "weekly": {"status":
  "rate-limited", "percent": 100, "resetsAt": "<ISO-UTC>"}, "monthly":
  {...}}}``. Es dato REAL del proveedor (no estimado).
- La capa free de Zen (``/zen/v1``) NO expone ``/usage`` (404): su consumo
  solo puede estimarse con los contadores propios (BudgetUsage) y el estado
  del breaker de cuota.

Ambos comportamientos son observados, no supuestos; si OpenCode cambia la API
la consulta degrada a ``None`` y el panel marca el dato como no disponible,
nunca inventa cifras.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

logger = logging.getLogger(__name__)

#: Tope de espera derivada de un Retry-After: un proveedor pidiendo mas de
#: 24 h equivale a "no vuelvas hoy"; se respeta como mucho 24 h.
MAX_RETRY_AFTER_SECONDS = 24 * 3600.0

#: Caché en proceso del ``weekly.resetsAt`` de Go (fecha REAL de renovación
#: de la cuota semanal, que el breaker local no conoce: su tope es 24 h).
#: La escribe ``GET /llm/usage`` (que ya consulta /usage) y la lee
#: ``GET /llm/availability`` cuando el motivo es cuota/pago. Solo es una
#: lectura de uso del proveedor (nunca gasta tokens ni genera); TTL corto
#: para no servir una fecha vieja si la cuota se repuso por otro camino.
GO_RESETS_CACHE_TTL_SECONDS = 900.0
_go_resets_cache: dict[str, object] = {"resets_at": None, "at": 0.0}


def _parse_resets_at(value: object) -> str | None:
    """ISO-8601 de ``resetsAt`` validado; None si no es fecha futura legible."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    if moment <= datetime.now(UTC):
        return None
    return value


def remember_go_quota(raw: dict | None) -> str | None:
    """Guarda el ``weekly.resetsAt`` de un payload ``/usage`` ya leído.

    Lo llama ``GET /llm/usage`` tras su consulta real a Go. Devuelve la
    fecha guardada (o None si el payload no trae una válida). Nunca lanza.
    """
    resets_at = None
    try:
        usage = raw.get("usage") if isinstance(raw, dict) else None
        weekly = usage.get("weekly") if isinstance(usage, dict) else None
        resets_at = _parse_resets_at(weekly.get("resetsAt")) if isinstance(weekly, dict) else None
    except Exception:  # noqa: BLE001 - el panel de uso no puede romperse por esto
        resets_at = None
    if resets_at is not None:
        _go_resets_cache["resets_at"] = resets_at
        _go_resets_cache["at"] = time.monotonic()
    return resets_at


def cached_go_weekly_resets_at() -> str | None:
    """``weekly.resetsAt`` recordado por ``/llm/usage``, si sigue vigente."""
    resets_at = _go_resets_cache.get("resets_at")
    at = _go_resets_cache.get("at")
    if not isinstance(resets_at, str) or not isinstance(at, float):
        return None
    if time.monotonic() - at > GO_RESETS_CACHE_TTL_SECONDS:
        return None
    return _parse_resets_at(resets_at)


def fetch_cached_go_weekly_resets_at(
    base_url: str,
    api_key: str,
    *,
    session: str | None = None,
) -> str | None:
    """``weekly.resetsAt`` de Go, con caché de 15 min y sin gastar tokens.

    Solo se llama cuando la disponibilidad ya está en pausa por cuota/pago:
    la primera lectura tras la pausa hace UNA consulta real a ``/usage``
    (timeout 5 s); las siguientes reutilizan la caché. Ante cualquier fallo
    devuelve None y el aviso cae al fallback («al menos N horas»). Síncrono
    a propósito: el endpoint de disponibilidad es ``def`` y FastAPI lo corre
    en threadpool, sin bucle de eventos en curso.
    """
    cached = cached_go_weekly_resets_at()
    if cached is not None:
        return cached
    try:
        raw = asyncio.run(fetch_go_usage(base_url, api_key, session=session))
    except Exception as exc:  # noqa: BLE001 - sin fecha real, fallback honesto
        logger.warning("opencode usage: no se pudo leer resetsAt (%s)", type(exc).__name__)
        return None
    return remember_go_quota(raw)


def parse_retry_after(value: str | None) -> float | None:
    """Segundos de espera de un ``Retry-After`` (segundos o fecha HTTP).

    Devuelve None si la cabecera falta, es ilegible o ya paso; el llamador
    aplica entonces su cooldown por defecto. Siempre acotado por
    MAX_RETRY_AFTER_SECONDS.
    """
    if not value:
        return None
    value = value.strip()
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        seconds = -1.0
    if seconds >= 0:
        return min(seconds, MAX_RETRY_AFTER_SECONDS)
    try:
        moment = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    seconds = (moment - datetime.now(UTC)).total_seconds()
    if seconds <= 0:
        return None
    return min(seconds, MAX_RETRY_AFTER_SECONDS)


async def fetch_go_usage(
    base_url: str,
    api_key: str,
    *,
    session: str | None = None,
    timeout: float = 5.0,
) -> dict | None:
    """GET ``{base_url}/usage`` con la clave Go de la plataforma.

    Devuelve el JSON del proveedor en exito; None ante cualquier fallo
    (transporte, estado no-200, cuerpo ilegible). Nunca lanza: el panel de
    uso no puede romper Ajustes porque OpenCode no responda.
    """
    key = (api_key or "").strip()
    base = (base_url or "").strip().rstrip("/")
    # Only this provider origin may receive the platform credential.
    # No redirects are followed (httpx default). Tenant/custom URLs never enter.
    # La doc oficial publica /usage en /inference/go/v1, distinto de la base de
    # chat (/inference/go/openai/v1); la ruta anterior conserva {base}/usage.
    usage_urls = {
        "https://opencode.ai/inference/go/openai/v1": "https://opencode.ai/inference/go/v1/usage",
        "https://opencode.ai/zen/go/v1": "https://opencode.ai/zen/go/v1/usage",
    }
    usage_url = usage_urls.get(base)
    if usage_url is None:
        return None
    if not key:
        return None
    headers = {"Authorization": f"Bearer {key}", "User-Agent": "GerarAI-usage/1.0"}
    if session:
        headers["x-opencode-session"] = session
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(usage_url, headers=headers)
    except httpx.HTTPError as exc:
        logger.warning("opencode usage: fallo de transporte (%s)", type(exc).__name__)
        return None
    if response.status_code != 200:
        logger.warning("opencode usage: HTTP %s", response.status_code)
        return None
    try:
        data = response.json()
    except ValueError:
        logger.warning("opencode usage: cuerpo no JSON")
        return None
    return data if isinstance(data, dict) else None
