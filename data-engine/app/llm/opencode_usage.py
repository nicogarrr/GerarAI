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

import logging
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

from app.services.async_bridge import run_from_any_context

logger = logging.getLogger(__name__)

#: Tope de espera derivada de un Retry-After: un proveedor pidiendo mas de
#: 24 h equivale a "no vuelvas hoy"; se respeta como mucho 24 h.
MAX_RETRY_AFTER_SECONDS = 24 * 3600.0

#: Caché en proceso del estado de cuota de Go: ``resets_at`` solo
#: cuando alguna ventana (rolling/weekly/monthly) está AGOTADA de verdad
#: (``status`` rate-limited o ``percent`` >= 100); ``checked`` marca que
#: hubo una lectura válida, para
#: no reconsultar /usage en cada apertura del panel cuando NO está agotada.
#: La escribe ``GET /llm/usage`` (que ya consulta /usage) y la lee
#: ``GET /llm/availability``. Solo es una lectura de uso del proveedor
#: (nunca gasta tokens ni genera); TTL corto para no servir una fecha vieja
#: si la cuota se repuso por otro camino.
GO_RESETS_CACHE_TTL_SECONDS = 900.0
#: Tras un fallo de /usage (transporte, HTTP no-200, payload ilegible) no se
#: reconsulta durante este margen: sin el, cada apertura del panel y cada
#: «Volver a comprobar» pagaba el timeout de 5 s y martilleaba al proveedor
#: caido, porque la cache negativa solo cubria lecturas validas (A15).
GO_USAGE_FAILURE_CACHE_SECONDS = 60.0
_go_resets_cache: dict[str, object] = {
    "resets_at": None, "at": 0.0, "checked": False, "failed_at": None,
}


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


#: Ventanas de cuota que expone ``/usage`` de Go. Cualquiera agotada bloquea
#: igual: mirar solo ``weekly`` dejaba la disponibilidad en «unverified»
#: con la cuota MENSUAL al 100 % (vuelta ~11 días), el Cerebro llamaba al
#: proveedor, la cadena tardaba >20 s y devolvía un error genérico en
#: móvil (2026-12-14) en vez de la pausa honesta con fecha.
GO_QUOTA_WINDOWS = ("rolling", "weekly", "monthly")


def _window_exhausted(window: object) -> bool:
    if not isinstance(window, dict):
        return False
    percent = window.get("percent")
    return window.get("status") == "rate-limited" or (
        isinstance(percent, (int, float))
        and not isinstance(percent, bool)
        and percent >= 100
    )


def go_weekly_exhausted_resets_at(raw: dict | None) -> str | None:
    """``resetsAt`` SOLO si alguna ventana de cuota está agotada de verdad.

    ``resetsAt`` existe siempre (es el fin de cada ventana, también al
    30 % de uso): devolverlo sin mirar ``status``/``percent`` hacía que una
    pausa por OTRO proveedor se anunciara como «Cuota agotada. Se renueva
    el domingo» con la fecha normal de Go (A14). Con varias ventanas
    agotadas manda la renovación MÁS TARDE: hasta que no vuelvan todas la
    cuota sigue bloqueada. None si ninguna está agotada, si el payload no
    es el esperado o si las fechas ya pasaron. (Nombre histórico: nació
    mirando solo la ventana semanal.)
    """
    try:
        usage = raw.get("usage") if isinstance(raw, dict) else None
        if not isinstance(usage, dict):
            return None
        dates = [
            parsed
            for name in GO_QUOTA_WINDOWS
            if _window_exhausted(usage.get(name))
            for parsed in [_parse_resets_at(usage[name].get("resetsAt"))]
            if parsed is not None
        ]
        if not dates:
            return None
        return max(dates, key=lambda value: datetime.fromisoformat(value.replace("Z", "+00:00")))
    except Exception:  # noqa: BLE001 - el panel de uso no puede romperse por esto
        return None


def remember_go_quota(raw: dict | None) -> str | None:
    """Guarda el estado de cuota de un payload ``/usage`` ya leído.

    Lo llama ``GET /llm/usage`` tras su consulta real a Go. Devuelve la
    fecha de renovación si la cuota está agotada (o None si no lo está o el
    payload no trae una válida). Una lectura válida sin agotamiento LIMPIA
    la fecha anterior: la cuota volvió y el aviso no debe seguir
    anunciando la renovación vieja. Nunca lanza.
    """
    usage = raw.get("usage") if isinstance(raw, dict) else None
    if not isinstance(usage, dict) or not any(
        isinstance(usage.get(name), dict) for name in GO_QUOTA_WINDOWS
    ):
        return None
    resets_at = go_weekly_exhausted_resets_at(raw)
    _go_resets_cache["resets_at"] = resets_at
    _go_resets_cache["at"] = time.monotonic()
    _go_resets_cache["checked"] = True
    _go_resets_cache["failed_at"] = None
    return resets_at


def go_quota_cache_fresh() -> bool:
    """True si no toca reconsultar /usage: lectura valida dentro del TTL
    (agotada o no) o fallo reciente dentro de su margen corto."""
    at = _go_resets_cache.get("at")
    if (
        _go_resets_cache.get("checked") is True
        and isinstance(at, float)
        and time.monotonic() - at <= GO_RESETS_CACHE_TTL_SECONDS
    ):
        return True
    failed_at = _go_resets_cache.get("failed_at")
    return (
        isinstance(failed_at, float)
        and time.monotonic() - failed_at <= GO_USAGE_FAILURE_CACHE_SECONDS
    )


def cached_go_weekly_resets_at() -> str | None:
    """``weekly.resetsAt`` recordado por ``/llm/usage``, si sigue vigente."""
    resets_at = _go_resets_cache.get("resets_at")
    at = _go_resets_cache.get("at")
    if not isinstance(resets_at, str) or not isinstance(at, float):
        return None
    if time.monotonic() - at > GO_RESETS_CACHE_TTL_SECONDS:
        # Con /usage caido se sirve la ultima fecha conocida si aun es
        # futura (_parse_resets_at descarta las pasadas): perderla
        # des-sembraria la pausa honesta por un fallo de red ajeno.
        failed_at = _go_resets_cache.get("failed_at")
        if not (
            isinstance(failed_at, float)
            and time.monotonic() - failed_at <= GO_USAGE_FAILURE_CACHE_SECONDS
        ):
            return None
    return _parse_resets_at(resets_at)


def last_known_go_quota_resets_at() -> str | None:
    """Ultima fecha de renovacion conocida si aun es futura.

    A diferencia de ``cached_go_weekly_resets_at`` no exige que la lectura
    siga dentro del TTL: la cuota mensual puede renovarse dentro de dias y
    el estado publico no debe pasar a «operativo» solo porque la cache de
    15 min caduco entre dos lecturas de /usage. Solo sirve para declarar
    degradacion (nunca para sembrar breakers: eso sigue exigiendo lectura
    vigente); una fecha pasada se descarta en ``_parse_resets_at``.
    """
    resets_at = _go_resets_cache.get("resets_at")
    return _parse_resets_at(resets_at) if isinstance(resets_at, str) else None


def fetch_cached_go_weekly_resets_at(
    base_url: str,
    api_key: str,
    *,
    session: str | None = None,
) -> str | None:
    """Fecha de renovación de Go si su cuota está agotada, caché de 15 min.

    La primera lectura hace UNA consulta real a ``/usage`` (timeout 5 s);
    las siguientes reutilizan la caché, también cuando la cuota NO está
    agotada (caché negativa: sin ella cada apertura del panel consultaría
    al proveedor). Ante cualquier fallo devuelve None y el aviso cae al
    fallback («al menos N horas»). Síncrono a propósito: el endpoint de
    disponibilidad es ``def`` y FastAPI lo corre en threadpool, sin bucle
    de eventos en curso.
    """
    if go_quota_cache_fresh():
        return cached_go_weekly_resets_at()
    try:
        raw = run_from_any_context(fetch_go_usage(base_url, api_key, session=session))
    except Exception as exc:  # noqa: BLE001 - sin fecha real, fallback honesto
        logger.warning("opencode usage: no se pudo leer resetsAt (%s)", type(exc).__name__)
        raw = None
    usage = raw.get("usage") if isinstance(raw, dict) else None
    if not isinstance(usage, dict) or not any(
        isinstance(usage.get(name), dict) for name in GO_QUOTA_WINDOWS
    ):
        # Fallo de lectura: margen corto sin reconsultar (A15) y se
        # conserva la ultima fecha futura conocida, si la habia.
        _go_resets_cache["failed_at"] = time.monotonic()
        return cached_go_weekly_resets_at()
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
