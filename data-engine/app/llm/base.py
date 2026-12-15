from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any, Protocol

import httpx

from app.llm.contracts import LLMRequest, LLMResponse, ResponseFormat
from app.llm.errors import (
    LLMError,
    ProviderHTTPError,
    ProviderResponseError,
    ProviderTransportError,
    StructuredOutputError,
)
from app.llm.json import parse_json_response
from app.llm.model_aliases import GO_SUBSCRIPTION_MODELS
from app.llm.opencode_usage import parse_retry_after
from app.llm.run_guard import reserve_request

logger = logging.getLogger(__name__)

# OpenCode answers 502 with this fixed message when its free tier is used from outside
# OpenCode. It does not change between attempts, so retrying only burns seconds.
_FREE_TIER_ORIGIN_MARKERS = (
    "free tier can only be used from within",
    # Same deterministic 502 when OpenCode blocks the egress IP of the server.
    "free models aren't available from your current network",
    "abusive traffic from this ip",
)
_FREE_TIER_BREAKER_SECONDS = 120.0
# Cuota agotada sin Retry-After (OpenCode Go manda ~24 h en su reset
# semanal): un cupo semanal/diario no vuelve en 120 s, y prometer "2
# minutos" en el panel es mentira. El tope coincide con
# MAX_RETRY_AFTER_SECONDS de opencode_usage (mas de 24 h = "no vuelvas
# hoy"); al expirar, la siguiente llamada es una sonda real.
_QUOTA_BREAKER_SECONDS = 86_400.0
# Existing origin breaker (all flows). After expiry the next call is a real probe.
_free_tier_breaker: dict[tuple[str, str], float] = {}
_free_tier_breaker_status: dict[tuple[str, str], int] = {}
# Un rate limit interactivo normal solo afecta al chat/debate. El agotamiento
# explícito de la suscripción Go es de una cuenta, también para tesis y jobs.
_InteractiveKey = tuple[str, str] | tuple[str, str, str]
_interactive_quota_breaker: dict[_InteractiveKey, float] = {}
# Cuota gratuita agotada (429 con senal de cuota en el cuerpo, p.ej.
# "weekly exhausted"): un presupuesto semanal/diario no vuelve con el backoff
# de 0,75 s del reintento, y sin breaker cada item de un lote reintentaba 3
# veces contra un proveedor agotado y el siguiente item volvia a sondearlo
# (hallazgo de prod: minutos de 429 "weekly exhausted" en worker-default
# desde clasificadores de fondo). Mismo patron que el breaker de origen 502: cooldown
# por (proveedor, modelo) y una sonda real al expirar. Los proveedores
# interactivos (chat/debate) usan su propio breaker de arriba.
# Clave: (proveedor, modelo, huella de la credencial) - la cuota es de UNA clave.
_free_quota_breaker: dict[tuple[str, str, str], float] = {}
# Sin saldo (HTTP 402, p. ej. la clave Zen sin créditos): ningún reintento lo arregla y cada llamada
# siguiente del mismo job volvía a pagar el viaje para recibir otro 402. Se corta EN el primer 402 y las
# llamadas con la misma clave fallan al instante (sin red) hasta que pase el enfriamiento; después, una
# sonda real. Clave: (proveedor, modelo, huella de la credencial), como la cuota.
_PAYMENT_REQUIRED_BREAKER_SECONDS = 600.0
_payment_required_breaker: dict[tuple[str, str, str], float] = {}

# Marca de pared (epoch UTC) de cuando reabre cada breaker: el monotonic de
# arriba gobierna la logica, estas copias alimentan el panel de uso de
# Ajustes (GET /api/settings/llm/usage) sin depender del reloj monotonico.
_free_tier_breaker_until: dict[tuple[str, str], float] = {}
_interactive_quota_breaker_until: dict[_InteractiveKey, float] = {}
_free_quota_breaker_until: dict[tuple[str, str, str], float] = {}
_payment_required_breaker_until: dict[tuple[str, str, str], float] = {}


def _set_breaker(registry, wallclock, key, seconds: float) -> None:
    registry[key] = time.monotonic() + seconds
    wallclock[key] = time.time() + seconds


def breaker_snapshot(*, fingerprints: Mapping[str, str] | None = None) -> list[dict[str, object]]:
    """Breakers abiertos ahora mismo, en hora de pared, para el panel de uso.

    Cada entrada: kind (quota | interactive_quota | origin | payment_required), provider, model,
    until (epoch UTC) y seconds_remaining. Las llaves de cuota incluyen la
    huella de credencial, que no se expone. En el panel de plataforma,
    filtrar las cuotas por la clave vigente de cada proveedor: la de otra
    cuenta (BYOK, rotación, tesis dedicada) no es un límite de plataforma.
    """
    now_mono = time.monotonic()
    now_wall = time.time()
    out: list[dict[str, object]] = []

    def collect(registry, wallclock, kind: str) -> None:
        for key, mono_until in list(registry.items()):
            if mono_until <= now_mono:
                continue
            if fingerprints is not None and len(key) == 3 and fingerprints.get(key[0]) != key[2]:
                continue
            out.append({
                "kind": kind,
                "provider": key[0],
                "model": key[1],
                "until": wallclock.get(key, now_wall + (mono_until - now_mono)),
                "seconds_remaining": max(0.0, mono_until - now_mono),
            })

    collect(_free_quota_breaker, _free_quota_breaker_until, "quota")
    collect(_interactive_quota_breaker, _interactive_quota_breaker_until, "interactive_quota")
    collect(_free_tier_breaker, _free_tier_breaker_until, "origin")
    collect(_payment_required_breaker, _payment_required_breaker_until, "payment_required")
    return out


def bearer_fingerprint(api_key: str | None) -> str:
    return _credential_fingerprint({"Authorization": f"Bearer {api_key or ''}"})


def credential_breaker_key(provider: str, model: str, fingerprint: str) -> tuple[str, str, str]:
    """La misma clave Go tiene una cuota aunque dos adaptadores la llamen distinto.

    No se agrupan modelos free, proveedores ajenos ni credenciales distintas
    (BYOK, rotación de claves o tesis con suscripción dedicada).
    """
    if provider == "opencode-go" and model in GO_SUBSCRIPTION_MODELS:
        provider = "opencode-go-subscription"
    return provider, model, fingerprint


def _subscription_key(key: tuple[str, str, str]) -> bool:
    return key[0] == "opencode-go-subscription" and key[1] in GO_SUBSCRIPTION_MODELS


def seed_quota_breakers(
    pairs: list[tuple[str, str]], api_key: str, until_epoch: float
) -> None:
    """Siembra breakers de cuota hasta una fecha REAL del proveedor (A14).

    Los breakers viven en memoria: un reinicio del backend (cada deploy)
    los borra y la disponibilidad vuelve a «unverified» con la cuota
    todavía agotada, así que el panel deja enviar, la llamada recibe otro
    429 y la pausa «renace» con el tope de 24 h. Cuando /usage de Go dice
    que la cuota semanal está agotada hasta ``resetsAt``, sembrar los
    breakers de esos (proveedor, modelo) hasta esa fecha restaura la
    pausa honesta sin esperar al 429. Solo EXTIENDE: nunca acorta un
    breaker ya abierto más tiempo, y una fecha pasada no siembra nada.
    """
    seconds = until_epoch - time.time()
    if seconds <= 0 or not api_key.strip():
        return
    fingerprint = bearer_fingerprint(api_key)
    for provider, model in pairs:
        if not provider or not model:
            continue
        deadline = time.monotonic() + seconds
        key = credential_breaker_key(provider, model, fingerprint)
        # Go ya se comprueba por credencial en todas las rutas. No sembrar
        # además una pausa global que afecte a otro tenant con clave propia.
        if not _subscription_key(key) and _interactive_quota_breaker.get((provider, model), 0.0) < deadline:
            _set_breaker(
                _interactive_quota_breaker, _interactive_quota_breaker_until, (provider, model), seconds
            )
        if _free_quota_breaker.get(key, 0.0) < deadline:
            _set_breaker(_free_quota_breaker, _free_quota_breaker_until, key, seconds)


_QUOTA_429_BODY_MARKERS = (
    "exhausted", "quota", "insufficient credit", "billing",
    # OpenCode: "GoUsageLimitError: weekly usage limit reached",
    # "FreeUsageLimitError": la cuota semanal/diaria no vuelve con backoff.
    "usage limit", "usagelimiterror",
)


def _is_free_tier_origin_error(response: httpx.Response) -> bool:
    if response.status_code != 502:
        return False
    try:
        text = response.text.lower()
        return any(marker in text for marker in _FREE_TIER_ORIGIN_MARKERS)
    except Exception:
        return False

_CREDENTIAL_HEADERS = ("authorization", "x-api-key", "api-key", "x-goog-api-key")


def _credential_fingerprint(headers: Mapping[str, str]) -> str:
    """Huella corta (sha256) de la credencial de la peticion, nunca la clave.

    La cuota agotada es de UNA clave: el breaker de cuota se indexa tambien
    por esta huella para que la clave propia de un tenant agotada no deje sin
    LLM a la plataforma ni a otros tenants con el mismo proveedor y modelo.
    """
    values = sorted(
        f"{name.lower()}={value}"
        for name, value in headers.items()
        if name.lower() in _CREDENTIAL_HEADERS and value
    )
    return hashlib.sha256("\n".join(values).encode()).hexdigest()[:16]


def _is_quota_exhausted_429(response: httpx.Response) -> bool:
    """429 con senal explicita de cuota agotada en el cuerpo (no rate limit).

    Un "rate limit" plano puede recuperarse en segundos y conserva sus
    reintentos; "weekly exhausted"/"insufficient_quota" no, asi que se corta
    el reintento y se abre el breaker en vez de seguir llamando.
    """
    if response.status_code != 429:
        return False
    try:
        text = response.text.lower()
        return any(marker in text for marker in _QUOTA_429_BODY_MARKERS)
    except Exception:
        return False


_ERROR_BODY_PREVIEW_CHARS = 200
_REDACTED = "[REDACTED]"
_SECRET_PATTERNS = (
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{6,}"),
    re.compile(
        r"(?i)((?:api[_-]?key|x-api-key|authorization|token|secret)[\"']?\s*[:=]\s*[\"']?)"
        r"[^\s\"',;}&]+"
    ),
    re.compile(r"(?i)(incorrect api key provided:\s*)\S+"),
    re.compile(r"(?i)(invalid api key:?\s*)\S+"),
)


def redact_secrets(text: str, known_secrets: Sequence[str] = ()) -> str:
    """Quita credenciales conocidas y patrones habituales antes de truncar o loguear."""
    for secret in sorted({str(x) for x in known_secrets if x}, key=len, reverse=True):
        text = text.replace(secret, _REDACTED)
    for pattern in _SECRET_PATTERNS:
        if pattern.groups:
            text = pattern.sub(lambda m: m.group(1) + _REDACTED, text)
        else:
            text = pattern.sub(_REDACTED, text)
    return text


#: Capacidades que los adaptadores de ESTA app implementan de verdad.
#:
#: El registro de aliases (`app/llm/model_aliases.py`) declara lo que el
#: MODELO soporta; este conjunto declara lo que el CODIGO hace. Los dos deben
#: quedar en correspondencia: `tests/test_llm_tool_calling.py` falla si
#: un alias activo afirma una capacidad que no esta aqui, y falla tambien si
#: esta lista afirma algo que el adaptador dejo de enviar.
#:
#: - ``text``: toda respuesta pasa por aqui.
#: - ``structured_output``: ``ResponseFormat`` viaja como ``response_format``
#:   (``json_object`` y ``json_schema`` con ``strict``).
#: - ``reasoning``: ``reasoning_effort`` se reenvia al proveedor, pero SOLO
#:   para los modelos de ``reasoning_effort_models``. Es una capacidad del
#:   adaptador con alcance por modelo, no del canal.
#: - ``tool_calling``: ``tools``/``tool_choice`` se envian cuando la peticion
#:   los trae, y ``choices[0].message.tool_calls`` se parsea y valida.
#:
#: - ``vision``: ``Message.images`` se serializa como parte ``image_url``
#:   (data URI) en el sobre OpenAI-compatible y como bloque ``image`` base64
#:   en la Messages API. Que el MODELO elegido por el tenant acepte imagenes
#:   lo decide el proveedor; un rechazo se declara, nunca se finge extraccion.
#:
#: Lo que NO esta aqui y por tanto nadie puede afirmar: batching, streaming
#: y cache de prompts en el proveedor.
ADAPTER_CAPABILITIES: frozenset[str] = frozenset(
    {"text", "structured_output", "reasoning", "tool_calling", "vision"}
)

#: Alias de la capacidad de tool calling, usada por las rutas y los tests.
TOOL_CALLING = "tool_calling"


class ModelRouter(Protocol):
    """Lo unico que el resto del codigo exige de un router: resolver el modelo de una peticion."""

    def resolve(self, request: LLMRequest) -> str: ...


class LLMProvider(ABC):
    name: str
    #: Quien paga las llamadas: "platform" (GerarAI) o "tenant" (clave propia).
    billing_scope: str = "platform"
    #: Lo que ESTE adaptador implementa. Vacio por defecto: un adaptador que no
    #: lo declare no puede afirmar ninguna capacidad (fail closed).
    supported_capabilities: frozenset[str] = frozenset()
    #: True para destinos elegidos por un usuario (proveedor ``custom``): la
    #: conexion solo se abre a IPs publicas validadas al conectar y se ignora
    #: cualquier cliente HTTP inyectado (ver app/llm/egress_guard.py).
    public_only: bool = False
    #: Si es obligatorio, tampoco un respaldo puede salir sin guard activo.
    guard_required: bool = False

    def __init__(
        self,
        *,
        model_router: ModelRouter,
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if max_retries < 0:
            raise ValueError("max_retries cannot be negative")
        self.model_router = model_router
        self._client = client
        self._timeout = httpx.Timeout(timeout_seconds)
        self._max_retries = max_retries

    @abstractmethod
    async def complete(self, request: LLMRequest) -> LLMResponse:
        raise NotImplementedError

    async def evict_cached(self, response: Any) -> None:
        """Borra de la cache la entrada de ``response`` si la hay (no-op por defecto).

        Una respuesta que el llamador RECHAZA (JSON invalido, guard de salida)
        no debe seguir sirviendose desde cache: el reintento y la siguiente
        peticion identica tienen que llegar al proveedor. Los envoltorios
        (cadenas de respaldo) delegan en los proveedores que contienen.
        """
        if not getattr(response, "cache_key", None):
            return
        for value in vars(self).values():
            children = value if isinstance(value, (tuple, list)) else (value,)
            for child in children:
                if isinstance(child, tuple):
                    child = child[0] if child else None
                if isinstance(child, LLMProvider) and child is not self:
                    await child.evict_cached(response)

    async def generate_json(
        self,
        request: LLMRequest,
        *,
        schema: Mapping[str, Any] | None = None,
        schema_name: str = "response",
    ) -> Any:
        response_format = (
            ResponseFormat.json_schema(schema, name=schema_name)
            if schema is not None
            else ResponseFormat.json_object()
        )
        response = await self.complete(replace(request, response_format=response_format))
        try:
            return parse_json_response(response.text)
        except StructuredOutputError:
            await self.evict_cached(response)
            raise

    async def _post_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        payload: Mapping[str, Any],
    ) -> httpx.Response:
        breaker_key = (str(self.name), str(payload.get("model")))
        if _free_tier_breaker.get(breaker_key, 0.0) > time.monotonic():
            raise ProviderHTTPError(self.name, _free_tier_breaker_status.get(breaker_key, 502))
        quota_key = credential_breaker_key(*breaker_key, _credential_fingerprint(headers))
        if max(
            _free_quota_breaker.get(quota_key, 0.0),
            _interactive_quota_breaker.get(quota_key, 0.0),
        ) > time.monotonic():
            raise ProviderHTTPError(self.name, 429)
        if _payment_required_breaker.get(quota_key, 0.0) > time.monotonic():
            raise ProviderHTTPError(self.name, 402)
        interactive_quota = getattr(self, "interactive_quota_breaker", False)
        if interactive_quota and _interactive_quota_breaker.get(breaker_key, 0.0) > time.monotonic():
            raise ProviderHTTPError(self.name, 429)
        for attempt in range(self._max_retries + 1):
            try:
                response = await self._send(url, headers=headers, payload=payload)
            except httpx.HTTPError as exc:
                if attempt >= self._max_retries:
                    # Persist only a fixed category, never the exception message,
                    # request URL, headers or body. Jobs expose this text to users.
                    categories = ((httpx.ReadTimeout, "read_timeout"), (httpx.ConnectTimeout, "connect_timeout"),
                                  (httpx.WriteTimeout, "write_timeout"), (httpx.PoolTimeout, "pool_timeout"),
                                  (httpx.TimeoutException, "timeout"), (httpx.ConnectError, "connect_error"),
                                  (httpx.ProtocolError, "protocol_error"))
                    reason = next((label for kind, label in categories if isinstance(exc, kind)), "transport_error")
                    raise ProviderTransportError(self.name, reason, attempt + 1) from None
                await asyncio.sleep(0.25 * (2**attempt))
                continue

            if response.status_code < 400:
                return response
            self._log_http_error(response, headers, payload, attempt)
            if response.status_code == 402:
                cooldown = parse_retry_after(response.headers.get("retry-after")) or _PAYMENT_REQUIRED_BREAKER_SECONDS
                _set_breaker(_payment_required_breaker, _payment_required_breaker_until, quota_key, cooldown)
                raise ProviderHTTPError(self.name, 402)
            # Una tesis sin reintentos también tiene que dejar constancia
            # de un cupo Go agotado. Un 429 puntual NO pausa otros flujos.
            if _subscription_key(quota_key) and _is_quota_exhausted_429(response):
                cooldown = parse_retry_after(response.headers.get("retry-after")) or _QUOTA_BREAKER_SECONDS
                if interactive_quota:
                    _set_breaker(_interactive_quota_breaker, _interactive_quota_breaker_until, quota_key, cooldown)
                else:
                    _set_breaker(_free_quota_breaker, _free_quota_breaker_until, quota_key, cooldown)
                raise ProviderHTTPError(self.name, 429)
            if response.status_code == 429 and not getattr(self, "retry_rate_limited", True):
                # Quien lo pide (la tesis v2: llamadas de minutos) se para en el primer 429 y lo dice, en vez
                # de reintentar contra un límite que no ha vuelto en 0,25 s.
                raise ProviderHTTPError(self.name, 429)
            if interactive_quota and response.status_code == 429:
                # Cuota agotada: sin reintentos hasta el reset/ventana. El
                # Retry-After del proveedor (OpenCode Go manda ~24 h en su
                # reset semanal) fija el cooldown; sin cabecera, el fallback
                # largo de cuota (24 h) y una sonda real al expirar. Un 429
                # plano de rate limit conserva el corto de 120 s: no es un
                # cupo agotado y no debe bloquear el chat un dia entero.
                quota = _is_quota_exhausted_429(response)
                cooldown = parse_retry_after(response.headers.get("retry-after")) or (
                    _QUOTA_BREAKER_SECONDS if quota else _FREE_TIER_BREAKER_SECONDS
                )
                _set_breaker(_interactive_quota_breaker, _interactive_quota_breaker_until, breaker_key, cooldown)
                raise ProviderHTTPError(self.name, 429)
            if _is_quota_exhausted_429(response):
                cooldown = parse_retry_after(response.headers.get("retry-after")) or _QUOTA_BREAKER_SECONDS
                _set_breaker(_free_quota_breaker, _free_quota_breaker_until, quota_key, cooldown)
                raise ProviderHTTPError(self.name, 429)
            if _is_free_tier_origin_error(response):
                _free_tier_breaker_status[breaker_key] = 502
                _set_breaker(_free_tier_breaker, _free_tier_breaker_until, breaker_key, _FREE_TIER_BREAKER_SECONDS)
                raise ProviderHTTPError(self.name, 502)
            if response.status_code not in {408, 409, 429} and response.status_code < 500:
                raise ProviderHTTPError(self.name, response.status_code)
            if attempt >= self._max_retries:
                raise ProviderHTTPError(self.name, response.status_code)
            await asyncio.sleep(0.25 * (2**attempt))

        raise LLMError(f"{self.name} request failed")

    def _log_http_error(
        self,
        response: httpx.Response,
        headers: Mapping[str, str],
        payload: Mapping[str, Any],
        attempt: int,
    ) -> None:
        """Deja evidencia del rechazo (estado, modelo, inicio del cuerpo) sin credenciales."""
        known = [str(getattr(self, "_api_key", "") or "")]
        try:
            for value in headers.values():
                value = str(value)
                known.append(value)
                parts = value.split(None, 1)
                if len(parts) == 2 and parts[0].lower() in {"bearer", "basic", "token"}:
                    known.append(parts[1])
            body = redact_secrets(response.text, known)[:_ERROR_BODY_PREVIEW_CHARS]
        except Exception:  # pragma: no cover - cuerpo ilegible
            body = "<unreadable>"
        logger.warning(
            "LLM provider %s HTTP %s model=%s attempt=%s body=%r",
            redact_secrets(str(self.name), known),
            response.status_code,
            redact_secrets(str(payload.get("model")), known),
            attempt + 1,
            body,
        )

    async def _send(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        payload: Mapping[str, Any],
    ) -> httpx.Response:
        from app.llm.free_only import enforce_free_only
        enforce_free_only(url, payload)
        # Tope duro por corrida (inactivo salvo que haya un guard en el
        # contexto): reserva cupo ANTES de la red; ver app/llm/run_guard.py.
        reserve_request(url, payload, guard_required=bool(getattr(self, "guard_required", False)))
        from app.llm.thesis_inference_quota import reserve_request as reserve_thesis_inference

        reserve_thesis_inference(url, payload)
        if self.public_only:
            from app.llm.egress_guard import public_only_client

            async with public_only_client(self._timeout) as guarded:
                return await guarded.post(url, headers=dict(headers), json=dict(payload))
        if self._client is not None:
            return await self._client.post(
                url,
                headers=dict(headers),
                json=dict(payload),
                timeout=self._timeout,
            )
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            return await client.post(url, headers=dict(headers), json=dict(payload))

    def _response_json(self, response: httpx.Response) -> Mapping[str, Any]:
        try:
            payload = response.json()
        except ValueError:
            raise ProviderResponseError(f"{self.name} returned a non-JSON response") from None
        if not isinstance(payload, dict):
            raise ProviderResponseError(f"{self.name} returned an invalid response envelope")
        return payload
