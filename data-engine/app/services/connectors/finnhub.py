from __future__ import annotations

from typing import Any

import httpx

from app.core.config import get_settings
from app.services.connectors.base import (
    UpstreamRateLimited,
    get_with_retry,
    record_connector_http_failures,
)
from app.services.connectors.global_pacing import GlobalPacer
from app.services.data_source_health import get_data_source_registry

# Clave en el registry de salud de fuentes. 400/404 son dato por ticker y NO
# degradan; 401/403 (clave rechazada), 429 y 5xx SI (fuente inutilizable).
REGISTRY_KEY = "finnhub"

# Cuota FREE de Finnhub: 60 llamadas/min COMPARTIDA por todas las claves de
# uso (watchlist, perfiles, metricas, IR). A 1 req/s GLOBAL el ritmo agregado
# de todos los procesos queda en el limite: sin pacing compartido, 2 workers
# con 6 conexiones cada uno generaron 1.077 HTTP 429 en 10 min (medido en
# prod por el piloto, 31-oct-2026).
FINNHUB_MIN_INTERVAL_SECONDS = 1.2  # ~50/min: colchon bajo la cuota FREE de 60/min


def _finnhub_redis_client():
    try:
        import redis as _redis

        from app.core.redis_retry import no_retry

        url = get_settings().redis_url
        if not url:
            return None
        return _redis.from_url(url, socket_connect_timeout=0.5, socket_timeout=1.0, retry=no_retry())
    except Exception:  # noqa: BLE001 - sin Redis: pacing local por proceso
        return None


_pacer = GlobalPacer(
    "finnhub",
    min_interval_seconds=FINNHUB_MIN_INTERVAL_SECONDS,
    redis_client_factory=_finnhub_redis_client,
    # Fallback local ACTIVO: con Redis caido cada proceso mantiene el ritmo
    # ~50/min (peor caso agregado acotado por n_procesos, lejos de la rafaga
    # sin limite de antes). Los tests inyectan reloj/sleep falsos, no
    # desactivan la proteccion.
)


def finnhub_blocked_for() -> float:
    """Segundos de cooldown 429 de Finnhub (compartido entre procesos)."""
    return _pacer.blocked_for()


def finnhub_pacer() -> GlobalPacer:
    """Pacer compartido de Finnhub para consumidores SYNC (backfills).

    Los consumidores async ya pasan por ``FinnhubClient`` (que reserva hueco
    y propaga 429). Un consumidor sync con su propio httpx debe reservar el
    MISMO hueco global (``wait_sync``) y propagar los 429 que vea
    (``cool_down``): si no, su ritmo es invisible para los demas carriles y
    el agregado supera la cuota FREE de 60 llamadas/min.
    """
    return _pacer


def reset_finnhub_pacer() -> None:
    """Solo para tests."""
    _pacer.reset()


class FinnhubClient:
    """Finnhub connector.

    429 y 5xx se reintentan con backoff y respetando Retry-After. El plan FREE
    de Finnhub son 60 llamadas/minuto (fuente: finnhub.io/pricing, consultada
    2026-09-26) y el consumo normal ya lo ronda: el
    refresco de precios hace fan-out sobre todo el universo de empresas del
    tenant con 6 conexiones simultaneas, y la lectura de multiples paginas de
    IR suma mas. Antes un 429 era un fallo definitivo y el llamante lo
    registraba como proveedor no disponible, con lo que los precios de esa
    corrida se perdian sin reintento.
    """

    base_url = "https://finnhub.io/api/v1"

    def __init__(self, api_key: str | None = None) -> None:
        self.settings = get_settings()
        self._api_key_override = (api_key or "").strip() or None

    def _api_key(self) -> str:
        """Clave efectiva: la explicita (tenant) o la global de ajustes."""
        return self._api_key_override or self.settings.finnhub_api_key or ""

    def configured(self) -> bool:
        return bool(self._api_key())

    async def _get(self, path: str, params: dict[str, Any], *, max_retries: int | None = None) -> Any:
        if not self.configured():
            raise RuntimeError("FINNHUB_API_KEY is not configured")
        url = f"{self.base_url}{path}"
        query = {**params, "token": self._api_key()}
        retry_kwargs = {} if max_retries is None else {"max_retries": max_retries}
        registry = get_data_source_registry()
        # Pacing global en CADA intento HTTP: los reintentos inline tambien
        # gastan cuota, asi que pasan por el mismo hueco compartido de ~50/min
        # (aplicar el pacer una sola vez fuera los dejaba eludir el limite).
        # Jitter en esos reintentos: sin el, los workers que reciben 429 a la
        # vez reintentan en el mismo segundo.
        try:
            with record_connector_http_failures(registry, REGISTRY_KEY):
                async with httpx.AsyncClient(timeout=30) as client:

                    async def _paced_attempt():
                        await _pacer.wait()
                        return await client.get(url, params=query)

                    response = await get_with_retry(
                        _paced_attempt, jitter=True, **retry_kwargs
                    )
                    payload = response.json()
        except UpstreamRateLimited as exc:
            registry.record_failure(REGISTRY_KEY, "HTTP 429: cuota/rate limit agotada")
            # La ventana que pidio Finnhub la respetan TODOS los procesos, no
            # solo esta corrida (suelo 60s si no mando Retry-After util).
            _pacer.cool_down(exc.retry_after or 60.0)
            raise
        # Finnhub responde a clave inválida o símbolo con error como un 200
        # {"error": "..."}: es un dict y colaría como payload válido.
        if isinstance(payload, dict) and payload.get("error"):
            registry.record_failure(REGISTRY_KEY, f"payload con error: {payload['error']}")
            raise RuntimeError(f"Finnhub devolvió un error: {payload['error']}")
        # Sin éxito aquí: _get es genérico y un 200 no basta. Cada endpoint
        # valida su forma (objeto/lista) y registra el éxito tras validar.
        return payload

    async def quote(self, ticker: str, *, max_retries: int | None = None) -> dict[str, Any]:
        payload = await self._get("/quote", {"symbol": ticker.upper()}, max_retries=max_retries)
        if not isinstance(payload, dict):
            get_data_source_registry().record_failure(REGISTRY_KEY, "quote no objeto (parse failed)")
            raise RuntimeError("Finnhub returned an invalid quote")
        get_data_source_registry().record_success(REGISTRY_KEY)
        return payload

    async def profile(self, ticker: str) -> dict[str, Any]:
        """Company profile (/stock/profile2): real name, market cap, IR url.

        Raises RuntimeError without API key or on invalid payloads so the
        caller can degrade to the existing Company master seed.
        """
        payload = await self._get("/stock/profile2", {"symbol": ticker.upper()})
        if not isinstance(payload, dict):
            get_data_source_registry().record_failure(REGISTRY_KEY, "profile no objeto (parse failed)")
            raise RuntimeError("Finnhub returned an invalid profile")
        get_data_source_registry().record_success(REGISTRY_KEY)
        return payload

    async def us_symbols(self) -> list[dict[str, Any]]:
        """Universo US completo (/stock/symbol?exchange=US, tier gratis).

        Cada entrada: symbol, description, mic, type, currency... Sirve para
        crear fichas Company en bulk sin llamadas por simbolo.
        """
        payload = await self._get("/stock/symbol", {"exchange": "US"})
        if not isinstance(payload, list):
            get_data_source_registry().record_failure(
                REGISTRY_KEY, "universo de símbolos no lista (parse failed)"
            )
            raise RuntimeError("Finnhub returned an invalid symbol universe")
        get_data_source_registry().record_success(REGISTRY_KEY)
        return [row for row in payload if isinstance(row, dict)]

    async def metric(self, ticker: str, *, max_retries: int | None = None) -> dict[str, Any]:
        """Basic financials (/stock/metric?metric=all): margenes, crecimiento,
        per-share, valoracion. Devuelve el dict "metric" tal cual (sin
        normalizar); el caller decide que hechos deriva y como los etiqueta.
        """
        payload = await self._get(
            "/stock/metric", {"symbol": ticker.upper(), "metric": "all"}, max_retries=max_retries
        )
        if not isinstance(payload, dict) or not isinstance(payload.get("metric"), dict):
            get_data_source_registry().record_failure(
                REGISTRY_KEY, "metrics sin objeto 'metric' (parse failed)"
            )
            raise RuntimeError("Finnhub returned invalid metrics")
        get_data_source_registry().record_success(REGISTRY_KEY)
        return payload["metric"]

    async def recommendation(self, ticker: str) -> list[dict[str, Any]]:
        """Tendencia de recomendaciones de analistas (/stock/recommendation).

        Lista de periodos mensuales (mas reciente primero), cada uno con el
        recuento de firmas en strongBuy/buy/hold/sell/strongSell. Dato bajo
        licencia de uso PERSONAL de Finnhub: quien lo persiste y lo sirve
        (app.services.consensus_snapshots) lo limita al tenant autorizado y
        guarda la atribucion; no redistribuir fuera de ese perimetro.
        """
        payload = await self._get("/stock/recommendation", {"symbol": ticker.upper()})
        if not isinstance(payload, list):
            get_data_source_registry().record_failure(
                REGISTRY_KEY, "recommendation no lista (parse failed)"
            )
            raise RuntimeError("Finnhub returned invalid recommendations")
        get_data_source_registry().record_success(REGISTRY_KEY)
        return [row for row in payload if isinstance(row, dict)]


def client_for_tenant(db: object, tenant_id: int, *, settings: object = None) -> FinnhubClient:
    """FinnhubClient con la clave del tenant (BYOK pieza 6e) o la global.

    Con clave de tenant guardada en tenant_provider_settings, las peticiones
    llevan ESA clave en ``?token=``. Sin clave de tenant, el cliente global
    de siempre: comportamiento identico al anterior. El pacer global
    compartido se mantiene para TODOS los carriles (conservador: nunca
    excede la cuota de ninguna clave); la cuota por clave la enforcea
    Finnhub con 429 + Retry-After, ya gestionado con cooldown compartido.
    """
    from app.services.tenant_provider_settings_service import resolve_provider_key

    key, _namespace = resolve_provider_key(db, tenant_id, "finnhub", settings)
    if key is None:
        return FinnhubClient()
    return FinnhubClient(api_key=key)
