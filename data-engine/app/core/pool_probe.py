"""Sonda de pool de BD: localiza que codigo retiene conexiones.

El 7-oct (18:33-18:39) el pool del backend (5+10) se agoto con 15 conexiones
"sacadas" que nadie devolvia, y el log de peticiones solo sale al terminar, asi
que las colgadas no dejaban rastro. Esta sonda registra, por cada conexion
sacada, cuando y desde que frames de app/ se saco; si el numero de conexiones
fuera del pool llega al umbral, vuelca (con limite de frecuencia) las mas
antiguas. Solo escribe nombres de fichero/funcion/linea del propio codigo y
edades: nunca consultas, parametros ni datos.
"""

from __future__ import annotations

import logging
import math
import re
from collections import deque
import threading
import time
import traceback
from urllib.parse import parse_qsl

from sqlalchemy import event

from app.core.latency_budgets import budget_for_route, evaluate_latency

logger = logging.getLogger(__name__)

_LOCK = threading.Lock()
_OUT: dict[int, tuple[float, str]] = {}
_LAST_DUMP = 0.0
_INSTALLED = False


def _frames() -> str:
    keep = [
        f"{f.filename.split('/app/')[-1]}:{f.lineno}:{f.name}"
        for f in traceback.extract_stack(limit=40)
        if "/app/app/" in f.filename and "pool_probe" not in f.filename
    ]
    return " < ".join(reversed(keep[-4:]))


def outstanding() -> list[tuple[float, str]]:
    now = time.monotonic()
    with _LOCK:
        return sorted(((now - t, where) for t, where in _OUT.values()), reverse=True)


def install(engine, *, threshold: int = 10, min_interval_s: float = 30.0) -> None:
    """Engancha eventos checkout/checkin al pool del engine (idempotente)."""
    global _INSTALLED
    if _INSTALLED:
        return
    _INSTALLED = True

    @event.listens_for(engine, "checkout")
    def _on_checkout(dbapi_conn, _record, _proxy):  # noqa: ANN001
        global _LAST_DUMP
        where = _frames()
        with _LOCK:
            _OUT[id(_record)] = (time.monotonic(), where)
            count = len(_OUT)
            due = count >= threshold and time.monotonic() - _LAST_DUMP >= min_interval_s
            if due:
                _LAST_DUMP = time.monotonic()
        if due:
            top = outstanding()[:5]
            logger.warning(
                "db pool pressure: %d connections out; oldest: %s",
                count,
                " | ".join(f"{age:.0f}s {where or '?'}" for age, where in top),
            )

    @event.listens_for(engine, "checkin")
    def _on_checkin(_dbapi_conn, record):  # noqa: ANN001
        # Clave = connection_record, no la conexion DBAPI: al invalidar, SQLAlchemy
        # entrega dbapi_conn=None y la entrada quedaria como fantasma.
        with _LOCK:
            _OUT.pop(id(record), None)


SLOW_REQUEST_SECONDS = 5.0

# Catalogo CERRADO por campo: solo estos valores salen al log. Cualquier otro
# valor, aunque tenga forma de token, se registra como `?` (un secreto corto bajo
# un nombre permitido no se filtra). Las listas son las de las rutas reales
# (news lane; scope de bottlenecks/knowledge/sources/thesis_track_record; sort de politicians; scope de calendar/feeds y de memory.py:_MEMORY_SCOPES).
_QUERY_CATALOG: dict[str, frozenset[str]] = {
    "lane": frozenset({"empresa", "macro", "gobierno"}),
    "scope": frozenset(
        {"tenant", "shared", "letters", "library", "followed", "all", "watchlist", "portfolio", "company"}
    ),
    "sort": frozenset({"trades", "late", "recent", "on_time"}),
    "press": frozenset({"true", "false", "0", "1"}),
}
_NUMERIC_FIELDS = frozenset({"limit", "offset"})
_NUMERIC_VALUE = re.compile(r"^[0-9]{1,5}$")
_FIELD_NAME = re.compile(r"^[a-z_]{1,30}$")
_QUERY_SUMMARY_MAX = 200


def _summary_part(key: str, value: str) -> str:
    if key in _QUERY_CATALOG:
        return f"{key}={value}" if value in _QUERY_CATALOG[key] else f"{key}=?"
    if key in _NUMERIC_FIELDS:
        return f"{key}={value}" if _NUMERIC_VALUE.match(value) else f"{key}=?"
    # `ticker` (valor libre: un secreto corto con forma de ticker pasaria cualquier
    # formato) NO se emite nunca: cae al final y solo sale el nombre.
    if key == "tickers":
        return f"tickers=n{len([t for t in value.split(',') if t.strip()])}"
    return key


def query_summary(raw: bytes | str | None) -> str:
    """Resumen seguro de la query string: nombres de parametros; valores solo de
    los campos con catalogo cerrado (lane, scope, sort, press), limit/offset
    numericos (<=5 digitos), `tickers` como recuento (`ticker` solo como nombre). Cualquier otro valor -> `?`; de los demas parametros, solo el nombre."""
    if not raw:
        return "-"
    try:
        text = raw.decode("latin-1") if isinstance(raw, bytes) else raw
        parts: list[str] = []
        for name, value in parse_qsl(text, keep_blank_values=True)[:20]:
            key = name.lower()
            parts.append(_summary_part(key, value) if _FIELD_NAME.match(key) else "?")
        return ",".join(parts)[:_QUERY_SUMMARY_MAX] or "-"
    except Exception:  # noqa: BLE001 - observabilidad: jamas rompe la peticion
        return "?"


class SlowRequestMiddleware:
    """ASGI puro: avisa de las peticiones que tardan mas de `threshold_s`.

    Registra metodo, ruta (sin query string), status, duracion y conexiones del
    pool sacadas al terminar. Nunca cuerpo, cabeceras ni parametros.

    A21: ademas agrega TODAS las peticiones por plantilla de ruta
    (``scope["route"].path``, p. ej. ``/api/propicks/gems``) y vuelca un
    resumen periodico (n, media, p95, maximo, lentas) al log. Hasta ahora
    solo existia el aviso >=5 s: Joyas/deep-value/unified no se podian
    cronometrar desde logs en ninguna ronda de auditoria (A18-A20,
    «NO VERIFICADO» repetido) y una ruta a 4,9 s sostenida era invisible.
    La media sola tampoco basta: una ruta con p50 de 50 ms y p95 de 4 s
    parece sana en media. El p95 sale de las ultimas
    ``SAMPLES_PER_ROUTE`` muestras por ruta (memoria acotada: rutas x 200
    floats), con el mismo nearest-rank que scripts/endpoint_latency_stats.
    La plantilla nunca lleva tickers ni ids; sin ruta casada, ``unmatched``.
    """

    SAMPLES_PER_ROUTE = 200

    def __init__(  # noqa: ANN001
        self,
        app,
        threshold_s: float = SLOW_REQUEST_SECONDS,
        pool_out=None,
        summary_interval_s: float = 300.0,
        summary_every: int = 500,
    ) -> None:
        self.app = app
        self.threshold_s = threshold_s
        self._pool_out = pool_out
        self.summary_interval_s = summary_interval_s
        self.summary_every = summary_every
        # clave "GET /plantilla" -> [n, suma_s, max_s, lentas, muestras]
        self._stats: dict[str, list] = {}
        self._stats_lock = threading.Lock()
        self._window_started = time.monotonic()
        self._window_requests = 0

    def _record(self, scope, elapsed: float) -> None:  # noqa: ANN001
        """Agrega una peticion y vuelca el resumen si toca. Nunca rompe."""
        try:
            route = scope.get("route")
            template = getattr(route, "path", None) or "unmatched"
            key = f"{scope.get('method', '?')} {template}"
            with self._stats_lock:
                row = self._stats.setdefault(
                    key, [0, 0.0, 0.0, 0, deque(maxlen=self.SAMPLES_PER_ROUTE)]
                )
                row[0] += 1
                row[1] += elapsed
                row[2] = max(row[2], elapsed)
                if elapsed >= self.threshold_s:
                    row[3] += 1
                row[4].append(elapsed)
                self._window_requests += 1
                now = time.monotonic()
                due = (
                    self.summary_every > 0 and self._window_requests >= self.summary_every
                ) or (
                    self.summary_interval_s > 0
                    and now - self._window_started >= self.summary_interval_s
                )
                if not due:
                    return
                window_s = now - self._window_started
                rows = sorted(
                    self._stats.items(), key=lambda item: item[1][1], reverse=True
                )[:15]
                self._stats = {}
                self._window_requests = 0
                self._window_started = now
            # P5: cada ruta se clasifica contra su presupuesto p95
            # declarado (latency_budgets); breach en el resumen es la
            # alerta, no se corta ninguna peticion por presupuesto.
            def _budget_part(name: str, samples) -> str:
                verdict = evaluate_latency(
                    (s * 1000 for s in samples), budget_for_route(name)
                )
                return (
                    f"budget_ms={verdict['budget_ms']:.0f} "
                    f"budget={verdict['status']}"
                )

            summary = " | ".join(
                f"{name} n={int(n)} avg_ms={total / n * 1000:.0f} "
                f"p95_ms={self._p95_ms(samples)} "
                f"max_ms={peak * 1000:.0f} slow={int(slow)} "
                f"{_budget_part(name, samples)}"
                for name, (n, total, peak, slow, samples) in rows
            )
            logger.warning("latency summary window_s=%.0f %s", window_s, summary)
        except Exception:  # noqa: BLE001 - observabilidad: jamas rompe la peticion
            return

    @staticmethod
    def _p95_ms(samples) -> str:
        """p95 nearest-rank de las muestras acotadas, en ms enteros."""
        if not samples:
            return "-"
        ordered = sorted(samples)
        rank = max(1, math.ceil(0.95 * len(ordered)))
        return f"{ordered[rank - 1] * 1000:.0f}"

    def _checked_out(self) -> int | str:
        try:
            if self._pool_out is not None:
                return self._pool_out()
            from app.core.database import engine

            return engine.pool.checkedout()
        except Exception:  # noqa: BLE001 - observabilidad: jamas rompe la peticion
            return "?"

    async def __call__(self, scope, receive, send) -> None:  # noqa: ANN001
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        started = time.monotonic()
        state = {"status": 0}

        async def _send(message):  # noqa: ANN001
            if message.get("type") == "http.response.start":
                state["status"] = int(message.get("status") or 0)
            await send(message)

        try:
            await self.app(scope, receive, _send)
        finally:
            elapsed = time.monotonic() - started
            self._record(scope, elapsed)
            if elapsed >= self.threshold_s:
                logger.warning(
                    "slow request: %s %s status=%s %.1fs pool_checkedout=%s query=%s",
                    scope.get("method", "?"),
                    scope.get("path", "?"),
                    state["status"] or "-",
                    elapsed,
                    self._checked_out(),
                    query_summary(scope.get("query_string")),
                )
