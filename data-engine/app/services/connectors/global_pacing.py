"""Pacing GLOBAL (Redis) para proveedores con cuota compartida por clave/IP.

Medido en prod (31-oct-2026, piloto): 1.077 HTTP 429 de Finnhub en 10 min con
2 refresh_valuation_metrics en vuelo, y GDELT en rachas de 3-16 429 que abrian
el disyuntor 30 min sin ingesta real. Cada proceso (workers, scheduler, API)
llevaba su propio reloj: el ritmo AGREGADO superaba la cuota aunque cada
proceso se creyera dentro. El estado del ritmo tiene que vivir en Redis, que
es lo unico compartido por todos los procesos.

Sin Redis (dev/tests) degrada a un limitador por proceso: nunca a "sin
pacing". El hueco se reserva de forma atomica ANTES de dormir (claim-first):
dos procesos no pueden salir a la vez y un overrun solo empuja el hueco
siguiente hacia fuera.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Awaitable, Callable
from typing import Any

logger = logging.getLogger(__name__)

# Reserva atomica del siguiente hueco: start = max(ahora, hueco, cooldown);
# guarda start+intervalo y devuelve la espera en ms. Un solo round-trip.
_CLAIM_SLOT_LUA = """
local now = tonumber(ARGV[1])
local interval = tonumber(ARGV[2])
local ttl = tonumber(ARGV[3])
local next_slot = tonumber(redis.call('GET', KEYS[1]) or '0') or 0
local blocked = tonumber(redis.call('GET', KEYS[2]) or '0') or 0
local start = math.max(now, next_slot, blocked)
redis.call('SET', KEYS[1], string.format('%.0f', start + interval), 'PX', ttl)
return math.max(0, start - now)
"""

# Reserva ACOTADA: igual que la anterior, pero si la espera supera el tope
# (ARGV[4], ms) devuelve -1 SIN reservar. Decidir antes de reservar evita que
# los esperadores rechazados empujen el horizonte (colapso bajo sobrecarga).
_CLAIM_SLOT_BOUNDED_LUA = """
local now = tonumber(ARGV[1])
local interval = tonumber(ARGV[2])
local ttl = tonumber(ARGV[3])
local cap = tonumber(ARGV[4])
local next_slot = tonumber(redis.call('GET', KEYS[1]) or '0') or 0
local blocked = tonumber(redis.call('GET', KEYS[2]) or '0') or 0
local start = math.max(now, next_slot, blocked)
if start - now > cap then
  return -1
end
redis.call('SET', KEYS[1], string.format('%.0f', start + interval), 'PX', ttl)
return math.max(0, start - now)
"""

# Cooldown 429 extend-only: una ventana marcada nunca se acorta (dos 429
# seguidos se quedan con la mayor). Devuelve el fin de ventana vigente (ms).
_EXTEND_COOLDOWN_LUA = """
local until_ms = tonumber(ARGV[1])
local ttl = tonumber(ARGV[2])
local current = tonumber(redis.call('GET', KEYS[1]) or '0') or 0
if until_ms > current then
  redis.call('SET', KEYS[1], string.format('%.0f', until_ms), 'PX', ttl)
end
return math.max(current, until_ms)
"""


class GlobalPacer:
    """Separador global entre peticiones a un proveedor (todos los procesos).

    - ``wait()``: reserva el siguiente hueco global y duerme lo que falte.
    - ``cool_down(seconds)``: marca un cooldown 429 extend-only (Retry-After).
    - ``blocked_for()``: segundos de cooldown restantes (0 si no hay).
    """

    def __init__(
        self,
        key: str,
        *,
        min_interval_seconds: float,
        redis_client_factory: Callable[[], Any | None] | None = None,
        wall_clock: Callable[[], float] = time.time,
        slot_ttl_ms: int = 120_000,
        fallback_local: bool = True,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        sleep_async: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        if min_interval_seconds <= 0:
            raise ValueError(f"min_interval_seconds debe ser > 0, recibido {min_interval_seconds}")
        self.key = key
        self.min_interval_seconds = float(min_interval_seconds)
        self._factory = redis_client_factory
        self._wall = wall_clock
        self._slot_ttl_ms = slot_ttl_ms
        self._fallback_local = fallback_local
        # Reloj/sleep inyectables: los tests fijan el comportamiento con Redis
        # caido SIN desactivar el fallback local (proteccion de prod).
        self._monotonic = monotonic
        self._sleep = sleep
        # sleep ASYNC inyectable: el conector lo cablea resolviendo
        # asyncio.sleep EN CADA LLAMADA desde SU modulo, para que un test
        # que sustituye el reloj del conector cubra tambien esta espera
        # (con Redis real la espera era real y el fake_clock no la veia:
        # cluster gdelt rojo en CI, 31-oct).
        self._sleep_async = sleep_async
        self._local_next = 0.0
        self._local_blocked_until = 0.0
        self._local_lock = threading.Lock()

    @property
    def _slot_key(self) -> str:
        return f"global_pacer:{self.key}:next"

    @property
    def _cooldown_key(self) -> str:
        return f"global_pacer:{self.key}:blocked_until"

    def _client(self) -> Any | None:
        if self._factory is None:
            return None
        try:
            return self._factory()
        except Exception:  # noqa: BLE001 - fail-open al pacing local
            return None

    def _log_local_fallback(self, sin_cliente: bool) -> None:
        """Aviso (como mucho 1 por minuto) de que se usa el pacing local.

        `_client` traga excepciones y una fabrica None entra aqui sin rastro:
        sin este log no se puede saber si prod cae al fallback local."""
        ahora = time.monotonic()
        ultimo = getattr(self, "_last_fallback_log", None)
        if ultimo is not None and ahora - ultimo < 60.0:
            return
        self._last_fallback_log = ahora
        logger.warning(
            "global pacer %s: usando pacing local (%s)",
            self.key,
            "sin cliente Redis" if sin_cliente else "error de Redis",
        )

    async def wait(self) -> None:
        """Bloquea (async) hasta el siguiente hueco global del proveedor."""
        interval_ms = int(self.min_interval_seconds * 1000)
        client = self._client()
        if client is not None:
            try:
                dormir = self._sleep_async if self._sleep_async is not None else asyncio.sleep
                while True:
                    now_ms = int(self._wall() * 1000)
                    # El cliente Redis es sincrono: fuera del event loop para que un
                    # Redis lento (hasta socket_timeout) no pare todas las rutas.
                    wait_ms = await asyncio.to_thread(
                        client.eval,
                        _CLAIM_SLOT_LUA, 2, self._slot_key, self._cooldown_key,
                        now_ms, interval_ms, self._slot_ttl_ms,
                    )
                    wait = max(0.0, float(wait_ms) / 1000.0)
                    if wait <= 0:
                        return
                    await dormir(wait)
                    # El hueco se reservo ANTES de dormir: si durante la espera
                    # llego un Retry-After (cool_down), el hueco viejo ya no vale.
                    # Se RE-RESERVA un hueco nuevo (el Lua lo calcula tras el
                    # cooldown y detras de los huecos ya reservados): reutilizar
                    # el viejo soltaria a todos los durmientes a la vez al
                    # expirar el cooldown, perdiendo la separacion global.
                    if await asyncio.to_thread(self.blocked_for) <= 0:
                        return
            except Exception as exc:  # noqa: BLE001 - Redis caido: pacing local
                logger.warning("global pacer %s: Redis unavailable, fallback local: %s", self.key, exc)
        if not self._fallback_local:
            # Proveedor SIN pacing previo (Finnhub): con Redis caido se mantiene
            # el comportamiento actual (ninguno) en vez de degradar dev/tests
            # con esperas que en prod no protegen nada (alli Redis existe).
            return
        # Espera ASYNC fuera del lock (con `time.sleep` el event loop entero se
        # paraba). Tras cada espera se REVALIDA el cooldown local: un
        # cool_down() (Retry-After) que llegue mientras se duerme debe
        # respetarse, como hacia el bucle bloqueante original.
        dormir = self._sleep_async if self._sleep_async is not None else asyncio.sleep
        self._log_local_fallback(client is None)
        while True:
            with self._local_lock:
                now = self._monotonic()
                start = max(now, self._local_next, self._local_blocked_until)
                self._local_next = start + self.min_interval_seconds
                wait = start - now
            if wait > 0:
                await dormir(wait)
            with self._local_lock:
                if self._monotonic() >= self._local_blocked_until:
                    return

    async def wait_within(self, max_wait: float) -> bool:
        """Reserva un hueco SOLO si la espera cabe en ``max_wait`` s.

        True: el hueco es suyo y ya durmio lo que faltaba. False: no cabia (o
        hay cooldown mayor que el tope) y NO se reservo nada, asi que un
        rechazo no retrasa a nadie mas. Sin Redis usa el reloj local.
        """
        client = self._client()
        if client is not None:
            try:
                now_ms = int(self._wall() * 1000)
                wait_ms = await asyncio.to_thread(
                    client.eval,
                    _CLAIM_SLOT_BOUNDED_LUA, 2, self._slot_key, self._cooldown_key,
                    now_ms, int(self.min_interval_seconds * 1000), self._slot_ttl_ms, int(max_wait * 1000),
                )
                if float(wait_ms) < 0:
                    return False
                dormir = self._sleep_async if self._sleep_async is not None else asyncio.sleep
                if float(wait_ms) > 0:
                    await dormir(float(wait_ms) / 1000.0)
                return True
            except Exception as exc:  # noqa: BLE001 - Redis caido: pacing local
                logger.warning("global pacer %s: Redis unavailable, fallback local: %s", self.key, exc)
        if not self._fallback_local:
            return True
        self._log_local_fallback(client is None)
        with self._local_lock:
            now = self._monotonic()
            start = max(now, self._local_next, self._local_blocked_until)
            wait = start - now
            if wait > max_wait:
                return False
            self._local_next = start + self.min_interval_seconds
        if wait > 0:
            dormir = self._sleep_async if self._sleep_async is not None else asyncio.sleep
            await dormir(wait)
        return True

    def wait_sync(self) -> None:
        """Synchronous consumers reserve the SAME Redis slots as async ones."""
        client = self._client()
        if client is not None:
            try:
                while True:
                    wait_ms = client.eval(
                        _CLAIM_SLOT_LUA, 2, self._slot_key, self._cooldown_key,
                        int(self._wall() * 1000), int(self.min_interval_seconds * 1000), self._slot_ttl_ms,
                    )
                    if float(wait_ms) <= 0:
                        return
                    self._sleep(float(wait_ms) / 1000.0)
                    # Mismo motivo que en wait(): un cooldown llegado durante la
                    # espera invalida el hueco; se re-reserva uno nuevo para
                    # conservar la separacion entre esperadores.
                    if self.blocked_for() <= 0:
                        return
            except Exception:
                logger.warning("global pacer %s: Redis unavailable, fallback local", self.key, exc_info=True)
        if self._fallback_local:
            # Reserva el hueco bajo el lock y duerme fuera para no bloquear
            # cool_down() ni wait(). Revalida el cooldown al despertar por si
            # llego un Retry-After durante la espera.
            while True:
                with self._local_lock:
                    now = self._monotonic()
                    start = max(now, self._local_next, self._local_blocked_until)
                    self._local_next = start + self.min_interval_seconds
                    wait = start - now
                if wait > 0:
                    self._sleep(wait)
                with self._local_lock:
                    if self._monotonic() >= self._local_blocked_until:
                        return

    def wait_sync_within(self, max_wait: float) -> bool:
        """Sync twin of wait_within: reserve only if the wait fits the cap.

        False means no slot was reserved (cooldown or queue longer than the
        cap), so a rejected caller neither calls the provider nor pushes
        other callers further out. Used by the synchronous Yahoo lanes
        (market routes, crumb sessions) that previously bypassed pacing.
        """
        client = self._client()
        if client is not None:
            try:
                wait_ms = client.eval(
                    _CLAIM_SLOT_BOUNDED_LUA, 2, self._slot_key, self._cooldown_key,
                    int(self._wall() * 1000), int(self.min_interval_seconds * 1000),
                    self._slot_ttl_ms, int(max_wait * 1000),
                )
                if float(wait_ms) < 0:
                    return False
                if float(wait_ms) > 0:
                    self._sleep(float(wait_ms) / 1000.0)
                return True
            except Exception:
                logger.warning("global pacer %s: Redis unavailable, fallback local", self.key, exc_info=True)
        if not self._fallback_local:
            return True
        self._log_local_fallback(client is None)
        with self._local_lock:
            now = self._monotonic()
            start = max(now, self._local_next, self._local_blocked_until)
            wait = start - now
            if wait > max_wait:
                return False
            self._local_next = start + self.min_interval_seconds
        if wait > 0:
            self._sleep(wait)
        return True

    def cool_down(self, seconds: float) -> None:
        """Marca un cooldown 429 (extend-only) visible por TODOS los procesos."""
        if seconds <= 0:
            return
        with self._local_lock:
            until = self._monotonic() + seconds
            if until > self._local_blocked_until:
                self._local_blocked_until = until
        client = self._client()
        if client is None:
            return
        try:
            until_ms = int((self._wall() + seconds) * 1000)
            client.eval(_EXTEND_COOLDOWN_LUA, 1, self._cooldown_key, until_ms, int(seconds * 1000) + 5000)
        except Exception:  # noqa: BLE001 - best-effort, el cooldown local ya quedo
            logger.warning("global_pacing: no se pudo extender el cooldown en Redis; el local ya quedo", exc_info=True)

    def blocked_for_remote(self) -> float:
        """Segundos de cooldown leidos SOLO de Redis (0 si no hay o no responde).

        Para consumidores con reloj propio (GDELT usa time.monotonic y los
        tests lo sustituyen): el cooldown LOCAL del pacer vive en otro reloj
        y no debe mezclarse en su espera; el valor de Redis llega como
        duracion en segundos, comparable con deltas de monotonic.
        """
        client = self._client()
        if client is None:
            return 0.0
        try:
            raw = client.get(self._cooldown_key)
            if raw is None:
                return 0.0
            return max(0.0, float(raw) / 1000.0 - self._wall())
        except Exception:  # noqa: BLE001 - sonda best-effort
            return 0.0

    def blocked_for(self) -> float:
        """Segundos de cooldown restantes (0 si no hay)."""
        remaining = 0.0
        with self._local_lock:
            remaining = max(0.0, self._local_blocked_until - self._monotonic())
        client = self._client()
        if client is not None:
            try:
                raw = client.get(self._cooldown_key)
                if raw is not None:
                    remaining = max(remaining, float(raw) / 1000.0 - self._wall())
            except Exception:  # noqa: BLE001 - sonda best-effort
                logger.warning("global_pacing: sonda Redis de cooldown fallo; se usa el valor local", exc_info=True)
        return max(0.0, remaining)

    def reset(self) -> None:
        """Solo para tests: olvida el pacing local (el de Redis expira por TTL)."""
        with self._local_lock:
            self._local_next = 0.0
            self._local_blocked_until = 0.0
