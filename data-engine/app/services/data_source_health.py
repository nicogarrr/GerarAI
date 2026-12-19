"""Servicio de monitorización de salud y circuit breaker para fuentes de datos externas.

Fulfills: VAL-DATA-004 (y complementa VAL-DATA-001, VAL-DATA-002, VAL-DATA-003)
Expected Behavior:
- Endpoint de comprobación de salud de fuentes de datos externas
- Patrón Circuit Breaker para fuentes con fallos consecutivos
- Conmutación automática por error (failover) a fuentes secundarias
- Registro y trazabilidad de fallos en fuentes de datos
- Una fuente nunca sondeada o con solo fallos iniciales no acredita salud
- La salud se comparte entre procesos por Redis (2026-12-15): la ingesta
  corre en los workers y el backend HTTP nunca registraba un exito, asi que
  /estado decia "Proveedores de datos (sin comprobar)" y degradaba el
  agregado para siempre (15/16) con los proveedores funcionando. Cada
  record_success/record_failure publica el estado de su fuente en un hash
  Redis con marca de tiempo; overall_status lo lee si el registro local no
  ha sondeado nada. Sin Redis o sin entradas frescas: "unknown", como antes.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

logger = logging.getLogger(__name__)

# Fuentes suplementarias: su fallo NO degrada el agregado ``providers``
# (siguen visibles en el detalle autenticado de /api/data-sources).
# GDELT devuelve 429 en casi toda consulta del tier gratuito pese al
# pacing, su disyuntor vive abierto y tiene fallback automatico
# (Yahoo/Google RSS por ticker); el componente ``news`` ya degrada si la
# ingesta real se queda stale. #9424 excluyo su FRENO del agregado en
# health.py, pero el registro (local y compartido por Redis) seguia
# degradando por la misma fuente: una sola definicion para ambos caminos.
SUPPLEMENTARY_SOURCES = frozenset({"gdelt"})

# El agregado ``providers`` de /estado promete «precios y fundamentales de
# Inicio, Cartera, ficha y Watchlist», pero se calculaba sobre las ~50
# fuentes del registro: una fuente macro, regional o sin consumidores
# (Alpha Vantage agota su cuota diaria de 25 llamadas sin que nadie la
# consuma; SUBTEL/Tracefour/AMF son carriles de nicho) con el circuito
# abierto marcaba TODO el componente degradado y la banda global
# «se actualizan con limitaciones» quedaba permanente en cada pantalla
# con precios y fundamentales sanos. Solo degradan (y solo prueban
# salud) los carriles que alimentan precios/fundamentales/FX de cartera;
# el resto sigue visible con su estado real en el detalle autenticado
# de /api/data-sources, y las noticias tienen su propio componente.
# Stooq queda FUERA del agregado: es un carril de respaldo (hay fallbacks
# Finnhub/FMP para precio/fundamentales), no una fuente primaria; su
# circuito abierto degradaba «providers» y pintaba la banda aunque el
# resto sirviera dato fresco. Sigue en el registro y en el detalle de
# /api/data-sources con su estado real; ni degrada ni prueba salud.
AGGREGATE_SOURCES = frozenset(
    {"yahoo_finance", "sec_edgar", "esef", "ecb", "ecb_data"}
)


class CircuitState(StrEnum):
    CLOSED = "closed"  # Operativo normal
    OPEN = "open"  # Cortocircuitado tras fallos consecutivos (usa fallback)
    HALF_OPEN = "half_open"  # Probando recuperación


@dataclass
class DataSourceStatus:
    name: str
    is_primary: bool
    state: CircuitState = CircuitState.CLOSED
    consecutive_failures: int = 0
    failure_threshold: int = 3
    cooldown_seconds: float = 60.0
    last_failure_time: float = 0.0
    # None hasta la primera comprobación real: la fuente nunca se ha sondeado.
    last_checked_at: str | None = None
    fallback_source: str | None = None
    # True solo si hay codigo que EJECUTA el respaldo al fallar la fuente
    # (medido 2026-10-31): sec_edgar->hf_snapshot (mirror en 401/403),
    # esef->esef_snapshot (ingesta desde snapshot local), qdrant->keyword_search
    # (modo lexical_only cuando el vector no responde), damodaran->settings_erp
    # (WACC vuelve al ERP de settings declarando procedencia). False cuando es
    # solo una intencion declarada: yahoo->alpha_vantage (AV sin consumidores),
    # ecb->cached_fx (mecanismo inexistente), redis->in_memory_lru (cached es
    # fail-open: sin Redis ejecuta la funcion, no hay LRU en memoria).
    fallback_automatic: bool = False
    response_time_ms: float = 0.0
    # Instante (perf_counter) en que salio la unica sonda de HALF_OPEN; None si no hay.
    probe_started: float | None = field(default=None, repr=False, compare=False)
    _transition_lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)
    _has_success: bool = field(default=False, init=False, repr=False, compare=False)

    def record_success(self, elapsed_ms: float = 0.0) -> None:
        with self._transition_lock:
            self.consecutive_failures = 0
            self.state = CircuitState.CLOSED
            self.probe_started = None
            self.last_checked_at = datetime.now(UTC).isoformat()
            self.response_time_ms = elapsed_ms
            self._has_success = True

    def record_failure(self, error: str) -> None:
        with self._transition_lock:
            self.consecutive_failures += 1
            self.probe_started = None
            self.last_failure_time = time.perf_counter()
            self.last_checked_at = datetime.now(UTC).isoformat()
            if self.consecutive_failures >= self.failure_threshold:
                self.state = CircuitState.OPEN
                logger.warning(
                    "Circuit breaker abierto para fuente '%s' tras %d fallos consecutivos. Error: %s",
                    self.name,
                    self.consecutive_failures,
                    error,
                )
            else:
                logger.info(
                    "Fallo registrado en fuente '%s' (%d/%d): %s",
                    self.name,
                    self.consecutive_failures,
                    self.failure_threshold,
                    error,
                )

    def can_attempt(self) -> bool:
        """CLOSED: si. OPEN: no hasta el enfriamiento. HALF_OPEN: UNA sola sonda.

        Al vencer el enfriamiento pasa una llamada (la sonda); las demas, hasta
        que la sonda responda (record_success/record_failure/record_reachable),
        siguen en "no". Si la sonda muere sin informar (cancelada, timeout), tras
        otro enfriamiento sale una nueva: el circuito no se queda cerrado a cal y canto.
        """
        with self._transition_lock:
            now = time.perf_counter()
            if self.state == CircuitState.OPEN:
                if now - self.last_failure_time > self.cooldown_seconds:
                    self.state = CircuitState.HALF_OPEN
                    self.probe_started = now
                    return True
                return False
            if self.state == CircuitState.HALF_OPEN:
                if self.probe_started is None or now - self.probe_started > self.cooldown_seconds:
                    self.probe_started = now
                    return True
                return False
            return True

    def release_probe(self) -> None:
        """La sonda de HALF_OPEN no llego a salir (p. ej. rechazada por el pacer):
        se devuelve para que la siguiente llamada pueda ser la sonda."""
        with self._transition_lock:
            if self.state == CircuitState.HALF_OPEN:
                self.probe_started = None

    def record_reachable(self) -> None:
        """La fuente respondio (p. ej. 400/404 por un simbolo): cierra un HALF_OPEN.

        No es un exito de datos: no toca el contador de fallos en CLOSED, para que
        un 404 intercalado no borre una racha de 429.
        """
        with self._transition_lock:
            if self.state == CircuitState.HALF_OPEN:
                self.consecutive_failures = 0
                self.state = CircuitState.CLOSED
                self.probe_started = None
                self.last_checked_at = datetime.now(UTC).isoformat()

    def _health_status(self) -> str:
        if self.last_checked_at is None:
            # Nunca sondeada: no se afirma salud que no se ha comprobado.
            return "unknown"
        if self.state == CircuitState.CLOSED:
            # CLOSED permite otro intento, pero no prueba que una fuente que
            # solo ha fallado haya funcionado. Tras un éxito sí se conserva
            # la tolerancia a fallos aislados hasta que se abra el circuito.
            if self.consecutive_failures and not self._has_success:
                return "unknown"
            return "healthy"
        if self.state == CircuitState.HALF_OPEN:
            return "degraded"
        return "failing"

    def as_dict(self) -> dict[str, Any]:
        status = self._health_status()
        return {
            "name": self.name,
            "is_primary": self.is_primary,
            "status": status,
            "circuit_state": self.state.value,
            "consecutive_failures": self.consecutive_failures,
            "last_checked_at": self.last_checked_at,
            "fallback_source": self.fallback_source,
            "fallback_automatic": self.fallback_automatic,
            "response_time_ms": round(self.response_time_ms, 2),
        }


class DataSourceHealthRegistry:
    """Registro global singleton para la salud de fuentes externas."""

    _instance: DataSourceHealthRegistry | None = None
    _lock = threading.Lock()

    def __new__(cls) -> DataSourceHealthRegistry:
        with cls._lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._init_registry()
            return cls._instance

    def _init_registry(self) -> None:
        self._last_published: dict[str, float] = {}
        self._publish_lock = threading.Lock()
        self.sources: dict[str, DataSourceStatus] = {
            "yahoo_finance": DataSourceStatus(
                name="Yahoo Finance",
                is_primary=True,
                fallback_source="alpha_vantage",
            ),
            # Carril quoteSummary (crumb: insiders CA, fechas, sector): su
            # 429 es del flujo de crumb, no de la chart API de precios.
            # Compartir "yahoo_finance" hacia que un crumb limitado
            # degradara el banner de precios y bloqueara el chart aunque
            # este respondiera (medido 19-dic-2026). Fuera del agregado:
            # ni degrada ni prueba la salud de precios/fundamentales.
            "yahoo_quotesummary": DataSourceStatus(
                name="Yahoo Finance (quoteSummary)",
                is_primary=False,
                fallback_source=None,
            ),
            "alpha_vantage": DataSourceStatus(
                name="Alpha Vantage",
                is_primary=False,
                fallback_source=None,
            ),
            "ecb": DataSourceStatus(
                name="European Central Bank (ECB)",
                is_primary=True,
                fallback_source="cached_fx",
            ),
            "eurostat": DataSourceStatus(
                name="Eurostat",
                is_primary=True,
                fallback_source=None,
            ),
            "cot_cftc": DataSourceStatus(
                name="CFTC COT (posicionamiento en futuros)",
                is_primary=True,
                fallback_source=None,
            ),
            "bea": DataSourceStatus(
                name="BEA NIPA (PIB de EE. UU.)",
                is_primary=True,
                fallback_source=None,
            ),
            "census": DataSourceStatus(
                name="US Census ACS (población, ingresos y vivienda)",
                is_primary=True,
                fallback_source=None,
            ),
            "fng_alternative": DataSourceStatus(
                name="Fear & Greed Index cripto (alternative.me)",
                is_primary=True,
                fallback_source=None,
            ),
            "kraken_market": DataSourceStatus(
                name="Kraken (precio y volumen spot cripto)",
                is_primary=True,
                fallback_source=None,
            ),
            "coinbase_market": DataSourceStatus(
                name="Coinbase Exchange (precio spot cripto, contraste)",
                is_primary=False,
                fallback_source=None,
            ),
            "okx_derivados": DataSourceStatus(
                name="OKX (funding y open interest de perpetuos cripto)",
                is_primary=False,
                fallback_source=None,
            ),
            "treasury": DataSourceStatus(
                name="Curva de tipos del Tesoro de EE. UU. (CSV diario)",
                is_primary=True,
                fallback_source=None,
            ),
            "fed_h41": DataSourceStatus(
                name="Balance semanal de la Reserva Federal (H.4.1)",
                is_primary=True,
                fallback_source=None,
            ),
            "nyfed": DataSourceStatus(
                name="SOFR y medias SOFR (Reserva Federal de Nueva York)",
                is_primary=True,
                fallback_source=None,
            ),
            "bls": DataSourceStatus(
                name="BLS (Public Data API)",
                is_primary=True,
                fallback_source=None,
            ),
            "worldbank": DataSourceStatus(
                name="World Development Indicators (Banco Mundial)",
                is_primary=True,
                fallback_source=None,
            ),
            "oecd": DataSourceStatus(
                name="Tasa de paro armonizada (OCDE)",
                is_primary=True,
                fallback_source=None,
            ),
            "bis": DataSourceStatus(
                name="Tipos oficiales de bancos centrales (BIS WS_CBPOL)",
                is_primary=False,
                fallback_source=None,
            ),
            "boe": DataSourceStatus(
                name="Bank Rate del Reino Unido (Bank of England IUDBEDR)",
                is_primary=False,
                fallback_source=None,
            ),
            "bundesbank": DataSourceStatus(
                name="Rendimiento del Bund a 10 años (Bundesbank BBSIS)",
                is_primary=False,
                fallback_source=None,
            ),
            "dbnomics": DataSourceStatus(
                name="Deuda pública FMI WEO vía DBnomics",
                is_primary=False,
                fallback_source=None,
            ),
            "ecb_data": DataSourceStatus(
                name="BCE (Data Portal)",
                is_primary=True,
                fallback_source=None,
            ),
            "stooq": DataSourceStatus(
                name="Stooq",
                is_primary=False,
                fallback_source=None,
            ),
            "finnhub": DataSourceStatus(
                name="Finnhub",
                is_primary=False,
                fallback_source=None,
            ),
            "fmp": DataSourceStatus(
                name="Financial Modeling Prep",
                is_primary=False,
                fallback_source=None,
            ),
            "damodaran": DataSourceStatus(
                name="Damodaran (NYU Stern)",
                is_primary=False,
                fallback_source="settings_erp",
                fallback_automatic=True,
            ),
            "sec_edgar": DataSourceStatus(
                name="SEC EDGAR",
                is_primary=False,
                fallback_source="hf_snapshot",
                fallback_automatic=True,
            ),
            "esef": DataSourceStatus(
                name="ESEF (filings.xbrl.org)",
                is_primary=False,
                fallback_source="esef_snapshot",
                fallback_automatic=True,
            ),
            "openfigi": DataSourceStatus(
                name="OpenFIGI",
                is_primary=False,
                fallback_source=None,
            ),
            "cnmv": DataSourceStatus(
                name="CNMV",
                is_primary=False,
                fallback_source=None,
            ),
            "esma_firds": DataSourceStatus(
                name="ESMA FIRDS (identidad ISIN/MIC, tras flag)",
                is_primary=False,
                fallback_source=None,
            ),
            "bde": DataSourceStatus(
                name="Banco de España (series, tras flag)",
                is_primary=False,
                fallback_source=None,
            ),
            "ine": DataSourceStatus(
                name="INE (Tempus, tras flag)",
                is_primary=False,
                fallback_source=None,
            ),
            "nasdaq": DataSourceStatus(
                name="Nasdaq (calendario API)",
                is_primary=False,
                fallback_source=None,
            ),
            "finra": DataSourceStatus(
                name="FINRA",
                is_primary=False,
                fallback_source=None,
            ),
            "qdrant": DataSourceStatus(
                name="Qdrant Vector Database",
                is_primary=True,
                fallback_source="keyword_search",
                fallback_automatic=True,
            ),
            "redis": DataSourceStatus(
                name="Redis Cache",
                is_primary=True,
                fallback_source="in_memory_lru",
            ),
            "rss": DataSourceStatus(
                name="Feeds RSS/Atom",
                is_primary=False,
                fallback_source=None,
            ),
            "ir": DataSourceStatus(
                name="Páginas de relación con inversores (IR)",
                is_primary=False,
                fallback_source=None,
            ),
            "fred": DataSourceStatus(
                name="FRED (St. Louis Fed)",
                is_primary=False,
                fallback_source=None,
            ),
            "gdelt": DataSourceStatus(
                name="GDELT Project",
                is_primary=False,
                # Suplementaria (SUPPLEMENTARY_SOURCES): el carril RSS
                # Yahoo/Google cubre las noticias por ticker sin GDELT.
                fallback_source="rss",
                fallback_automatic=True,
            ),
            "fomc_calendar": DataSourceStatus(
                name="Federal Reserve (calendario FOMC)",
                is_primary=False,
                fallback_source=None,
            ),
            "bls_calendar": DataSourceStatus(
                name="BLS (calendario de publicaciones)",
                is_primary=False,
                fallback_source=None,
            ),
            "tracefour": DataSourceStatus(
                name="Tracefour (PDMR UK)",
                is_primary=False,
                fallback_source=None,
            ),
            "subtel": DataSourceStatus(
                name="SUBTEL Chile (registro de decretos)",
                is_primary=False,
                fallback_source=None,
            ),
            "fca_nsm": DataSourceStatus(
                name="FCA NSM (National Storage Mechanism)",
                is_primary=False,
                fallback_source=None,
            ),
            "companies_house": DataSourceStatus(
                name="Companies House (UK)",
                is_primary=False,
                fallback_source=None,
            ),
            "official_fx": DataSourceStatus(
                name="Tipos de cambio oficiales (NBG Georgia, CBC Taiwán)",
                is_primary=False,
                fallback_source=None,
            ),
            "house_ptr": DataSourceStatus(
                name="US House PTR (clerk.house.gov)",
                is_primary=False,
                fallback_source=None,
            ),
            "form13f_dataset": DataSourceStatus(
                name="SEC 13F bulk dataset",
                is_primary=False,
                fallback_source=None,
            ),
            "form_nport_dataset": DataSourceStatus(
                name="SEC N-PORT bulk dataset",
                is_primary=False,
                fallback_source=None,
            ),
            # Alta 2026-12-12 (equipo datos): fichas que existian con
            # health_key=None y conectores que registraban en el vacio
            # (amf_vad) o ni registraban (fed_iorb, treasury_auctions,
            # twelvedata): su caida era invisible en el panel de salud.
            "fed_iorb": DataSourceStatus(
                name="Federal Reserve (IORB, H.15/PRATES)",
                is_primary=False,
                fallback_source=None,
            ),
            "treasury_auctions": DataSourceStatus(
                name="TreasuryDirect (subastas)",
                is_primary=False,
                fallback_source=None,
            ),
            "twelvedata": DataSourceStatus(
                name="Twelve Data (FX BYOK)",
                is_primary=False,
                fallback_source=None,
            ),
            "amf_vad": DataSourceStatus(
                name="AMF (ventas en corto, Francia)",
                is_primary=False,
                fallback_source=None,
            ),
        }

    def get_status(self, source_key: str) -> DataSourceStatus:
        return self.sources.get(
            source_key,
            DataSourceStatus(name=source_key, is_primary=False),
        )

    def record_success(self, source_key: str, elapsed_ms: float = 0.0) -> None:
        if source_key in self.sources:
            self.sources[source_key].record_success(elapsed_ms)
            self._publish_shared(source_key)
        else:
            # Clave no catalogada: antes era un no-op silencioso y el olvido
            # de catalogar una fuente nueva quedaba invisible (la salud de esa
            # fuente nunca se registraba). Se deja constancia, sin romper al caller.
            logger.warning("data_source_health: record_success de clave no catalogada: %r", source_key)

    def record_failure(self, source_key: str, error: str) -> None:
        if source_key in self.sources:
            self.sources[source_key].record_failure(error)
            # Un fallo se publica siempre (sin throttle): es la senal que
            # degrada /estado y no puede esperar al siguiente exito.
            self._publish_shared(source_key, force=True)
        else:
            logger.warning("data_source_health: record_failure de clave no catalogada: %r", source_key)

    def should_use_fallback(self, source_key: str) -> tuple[bool, str | None]:
        """Indica si el circuit breaker está abierto y cuál es la fuente de contingencia."""
        status = self.get_status(source_key)
        if not status.can_attempt():
            return True, status.fallback_source
        return False, None

    # --- Salud compartida entre procesos (Redis) -------------------------
    # Hash fuente -> "estado|circuito|epoch". Fresco = observado hace
    # <=2 h: las cadencias de ingesta van de minutos (precios/noticias) a
    # horas; una entrada mas vieja ya no prueba nada y se ignora, igual
    # que un latido viejo del scheduler. Para afirmar "healthy" hacen
    # falta >=3 fuentes distintas frescas y ninguna fresca degradada:
    # una sola fuente viva no prueba que los proveedores esten bien.
    SHARED_KEY = "providers:health:v1"
    SHARED_FRESH_SECONDS = 7_200.0
    SHARED_MIN_HEALTHY = 3
    PUBLISH_THROTTLE_SECONDS = 60.0

    def _publish_shared(self, source_key: str, *, force: bool = False) -> None:
        """Publica el estado de una fuente para los demas procesos.

        Fail-open y con throttle en exitos (la ingesta puede registrar
        cientos por minuto): un Redis caido nunca rompe una ingesta.
        """
        now = time.time()
        with self._publish_lock:
            if force:
                # Un fallo interrumpe la racha de éxitos. La primera
                # recuperación debe reemplazarlo aunque llegue en segundos:
                # sin otra consulta, Redis podría conservar el fallo 2 h.
                self._last_published.pop(source_key, None)
            else:
                last = self._last_published.get(source_key)
                if last is not None and 0 <= now - last < self.PUBLISH_THROTTLE_SECONDS:
                    return
                self._last_published[source_key] = now
        status = self.sources[source_key]
        try:
            client = _shared_client()
            if client is None:
                return
            client.hset(
                self.SHARED_KEY,
                source_key,
                f"{status._health_status()}|{status.state.value}|{now:.0f}",
            )
            client.expire(self.SHARED_KEY, 86_400)
        except Exception:  # noqa: BLE001 - publicar salud nunca rompe la ingesta
            logger.debug("data_source_health: no se pudo publicar %s", source_key, exc_info=True)

    def _shared_entries(self, *, now: float | None = None) -> list[tuple[str, str, str]]:
        """Entradas frescas del agregado publicadas por otros procesos.

        Devuelve (clave, estado, circuito) solo de AGGREGATE_SOURCES y
        dentro de la ventana de frescura; sin Redis, lista vacia (no
        consta, nunca sano por omision).
        """
        try:
            client = _shared_client()
            if client is None:
                return []
            raw = client.hgetall(self.SHARED_KEY) or {}
        except Exception:  # noqa: BLE001 - sin Redis no consta
            return []
        moment = time.time() if now is None else now
        entries: list[tuple[str, str, str]] = []
        for key, value in raw.items():
            if isinstance(key, bytes):
                key = key.decode("utf-8", "replace")
            # Fuera del agregado (suplementaria o carril que no alimenta
            # precios/fundamentales): ni degrada ni prueba salud.
            if str(key) not in AGGREGATE_SOURCES:
                continue
            if isinstance(value, bytes):
                value = value.decode("utf-8", "replace")
            parts = str(value).split("|")
            if len(parts) != 3:
                continue
            state, circuit, epoch = parts
            try:
                age = moment - float(epoch)
            except ValueError:
                continue
            if not -60.0 <= age <= self.SHARED_FRESH_SECONDS:
                continue
            entries.append((str(key), state, circuit))
        return entries

    def _shared_status(self, *, now: float | None = None) -> str | None:
        """Agregado de lo publicado por otros procesos: degraded|healthy|None."""
        healthy = 0
        for _key, state, circuit in self._shared_entries(now=now):
            if circuit in (CircuitState.OPEN.value, CircuitState.HALF_OPEN.value) or state in (
                "degraded",
                "failing",
            ):
                return "degraded"
            if state == "healthy" and circuit == CircuitState.CLOSED.value:
                healthy += 1
        return "healthy" if healthy >= self.SHARED_MIN_HEALTHY else None

    def aggregate_affected(self) -> list[dict[str, str]]:
        """Proveedores del agregado degradados, con nombre y motivo.

        Es el detalle que /estado y la banda global necesitan para no
        decir solo «con limitaciones»: QUE proveedor es y POR QUE
        (circuito abierto tras fallos, o probando recuperacion). Sin
        TTL, sin conteo de fallos y sin texto de error: eso es recon
        para agotar la fuente y sigue solo en el detalle autenticado.
        Fusiona lo local con lo compartido por Redis (la ingesta corre
        en workers); si una fuente consta sana en un sitio y degradada
        en otro, manda la degradada, igual que en overall_status.
        """
        affected: dict[str, dict[str, str]] = {}

        def note(key: str, reason: str) -> None:
            status = self.sources.get(key)
            if status is None:
                return
            current = affected.get(key)
            # circuit_open manda sobre probing: es el estado peor.
            if current is None or (current["reason"] == "probing" and reason == "circuit_open"):
                affected[key] = {"key": key, "name": status.name, "reason": reason}

        for key, status in self.sources.items():
            if key not in AGGREGATE_SOURCES:
                continue
            if status.state == CircuitState.OPEN:
                note(key, "circuit_open")
            elif status.state == CircuitState.HALF_OPEN:
                note(key, "probing")
        for key, state, circuit in self._shared_entries():
            if circuit == CircuitState.OPEN.value or state == "failing":
                note(key, "circuit_open")
            elif circuit == CircuitState.HALF_OPEN.value or state == "degraded":
                note(key, "probing")
        return [affected[key] for key in sorted(affected)]

    def overall_status(self) -> str:
        """Solo el estado agregado, sin serializar fuentes (carril anonimo)."""
        # Solo los carriles de precios/fundamentales entran en el
        # agregado, en los dos sentidos: el circuito abierto de una
        # fuente macro/regional/sin consumidores no degrada el
        # componente y su exito en solitario no afirma que los
        # proveedores de precios esten sanos.
        states = [
            status
            for key, status in self.sources.items()
            if key in AGGREGATE_SOURCES
        ]
        if any(s.state == CircuitState.OPEN for s in states) or any(
            s.state == CircuitState.HALF_OPEN for s in states
        ):
            return "degraded"
        # Lo observado por otros procesos (workers de ingesta) cuenta:
        # degradado fresco degrada aunque este proceso no haya visto nada,
        # y sano fresco basta para afirmar salud sin sondeo local.
        shared = self._shared_status()
        if shared == "degraded":
            return "degraded"
        if all(s._health_status() == "unknown" for s in states):
            return "healthy" if shared == "healthy" else "unknown"
        return "healthy"

    def summary(self) -> dict[str, Any]:
        all_sources = [s.as_dict() for s in self.sources.values()]
        # Una sola fuente de verdad (incluye la salud compartida en Redis):
        # recalcular aqui solo con lo local divergia de overall_status().
        overall = self.overall_status()
        return {
            "overall_status": overall,
            "checked_at": datetime.now(UTC).isoformat(),
            "sources": all_sources,
        }


def _shared_client() -> Any | None:
    """Cliente Redis compartido (el de cache, con backoff); None si no hay.

    Import perezoso: data_source_health lo importan los conectores y
    app.core.cache arrastra settings; ademas asi los tests pueden
    sustituir esta funcion sin Redis real.
    """
    try:
        from app.core.cache import _redis_client

        return _redis_client()
    except Exception:  # noqa: BLE001 - sin cliente no hay salud compartida
        return None


def get_data_source_registry() -> DataSourceHealthRegistry:
    return DataSourceHealthRegistry()
