"""Watchdog de colas dramatiq/Redis: alerta in-app cuando una cola se atasca.

Motivo (Nico, 1-nov-2026): el lunes entra la carga de noticias y precios y no
puede haber colas atascadas silenciosas. Una cola se declara atascada por lo
MEDIDO, no por su profundidad:

- el mensaje listo MAS ANTIGUO lleva >= umbral sin consumir (primer
  avistamiento en la lista ready de los K ids mas viejos, no
  message_timestamp: ese incluye el tiempo de RetryAfter en la cola
  diferida y alertaria en un cooldown normal), y
- la variacion neta de profundidad entre ticks es <= 0: no decrece. Es la
  diferencia de pendientes entre muestras (msgs + DQ.msgs, como
  kpi_queue_depth), NO mensajes completados: si entran 50 y salen 50 la
  variacion neta es 0 y una cola asi, con cabeza vieja, esta atascada.

Una medicion por tick aunque el actor corra por tenant (las colas son
globales): el primer tenant que llega en la ventana del tick toma un lease
global, muestrea, guarda la muestra para el siguiente tick y publica el
resultado en Redis; el resto de tenants del mismo tick reutiliza ese
resultado y solo persiste sus ResearchAlert (idempotentes por tenant, cola y
dia; patron source_health_watchdog). Redis caido o lectura fallida =
fail-open (status skipped).
"""

from __future__ import annotations

import json
import logging
import math
import os
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.services.in_app_alerts import InAppAlert, persist_in_app_alerts

logger = logging.getLogger(__name__)

VERSION = "queue-stuck-v2"
ALERT_TYPE = "queue_stuck"
DEADLETTER_ALERT_TYPE = "queue_deadletter_growth"

# Fallback estatico: todas las colas declaradas en app.workers (dramatiq_app +
# knowledge_rag_actors). En prod se prefiere broker.get_declared_queues().
DEFAULT_QUEUES = (
    "alerts", "computed", "dca-manual", "default", "documents", "externa",
    "finnhub", "gdelt", "ibkr-sync", "knowledge", "kpis", "official-closes",
    "prices", "sec", "thesis", "yahoo",
)

_SAMPLE_PREFIX = "queue_watchdog:sample:"  # {ts, depth} del ultimo tick muestreador
_SEEN_PREFIX = "queue_watchdog:seen:"      # hash ready_id -> primer avistamiento (ms)
# Ventana de avistamiento: los K ids listos MAS ANTIGUOS por cola. La cola es
# FIFO (RPUSH/LPOP), asi que el mas viejo siempre esta dentro; un id sale de
# la ventana al consumirse (o cuando la cola supera K, los mas jovenes, que
# no definen la edad del mas antiguo).
_SEEN_WINDOW = 1000
_TICK_LOCK_KEY = "queue_watchdog:tick_lock"
_RESULT_KEY = "queue_watchdog:last_result"
# Clave publica del ultimo resultado: la lee la sonda de readiness (A15)
# para que una cola atascada se vea desde fuera sin muestrear Redis aqui.
QUEUE_WATCHDOG_RESULT_KEY = _RESULT_KEY

# Ventana del tick: menor que la cadencia del scheduler (5 min) para que el
# siguiente tick vuelva a muestrear; los tenants del mismo tick reutilizan.
TICK_LOCK_SECONDS = 240
_RESULT_TTL_SECONDS = 900
QUEUE_WATCHDOG_RESULT_TTL_SECONDS = _RESULT_TTL_SECONDS


def max_sample_gap_seconds() -> float:
    """Hueco maximo entre muestreos para afirmar presencia continua en ready.

    Pasado este hueco (watchdog apagado, ticks perdidos) el avistamiento
    previo no prueba continuidad: el mensaje pudo consumirse y reinsertarse
    con el mismo id. La edad reinicia en la reanudacion.
    """
    try:
        return max(60.0, float(os.getenv("QUEUE_WATCHDOG_MAX_SAMPLE_GAP_SECONDS", "600")))
    except ValueError:
        return 600.0


def max_age_seconds() -> float:
    """Tiempo en cabeza de la lista ready a partir del cual se evalua atasco."""
    try:
        return max(60.0, float(os.getenv("QUEUE_WATCHDOG_MAX_AGE_SECONDS", "900")))
    except ValueError:
        return 900.0


def hard_max_age_seconds() -> float:
    """Techo duro de edad de cabeza: ni el trabajo en vuelo lo justifica.

    Por encima se alerta aunque haya trabajo en vuelo de workers con
    heartbeat fresco (posible worker colgado reteniendo acks). El defecto
    (4 h) supera con margen el TimeLimit del actor mas largo declarado
    (refresh_ticker_news, 2 h) mas sus reintentos. Heuristico: la edad
    medida es la de la cabeza READY y un backlog legitimo podria superar
    el techo; no es una prueba universal de atasco.
    """
    try:
        return max(300.0, float(os.getenv("QUEUE_WATCHDOG_HARD_MAX_AGE_SECONDS", str(4 * 3600))))
    except ValueError:
        return float(4 * 3600)


def deadletter_growth_threshold() -> int:
    """Mensajes nuevos en la dead-letter (XQ) entre ticks que disparan aviso.

    La XQ acumulada historica (7.711 medidos en A21) no alerta: solo el
    CRECIMIENTO entre ticks. Un fallo aislado que agota reintentos es
    normal; una rafaga en 5 min es un actor o una fuente rompiendose.
    """
    try:
        return max(1, int(os.getenv("QUEUE_WATCHDOG_DEADLETTER_GROWTH_THRESHOLD", "10")))
    except ValueError:
        return 10


def worker_heartbeat_timeout_ms() -> float:
    """Ventana de frescura del heartbeat del broker para dar vivo a un worker.

    Mismo concepto que heartbeat_timeout del RedisBroker de dramatiq
    (DEFAULT_HEARTBEAT_TIMEOUT = 60_000 ms; BoundedRedisBroker no lo
    sobreescribe): pasada, el mantenimiento del broker reencola sus acks.
    """
    try:
        return max(1000.0, float(os.getenv("QUEUE_WATCHDOG_WORKER_HEARTBEAT_TIMEOUT_MS", "60000")))
    except ValueError:
        return 60_000.0


def watched_queues(broker: Any = None) -> tuple[str, ...]:
    raw = os.getenv("QUEUE_WATCHDOG_QUEUES")
    if raw:
        queues = tuple(q.strip() for q in raw.split(",") if q.strip())
        if queues:
            return queues
    if broker is not None:
        try:
            declared = tuple(sorted(broker.get_declared_queues()))
            if declared:
                return declared
        except Exception:  # noqa: BLE001 - el fallback estatico siempre vale
            logger.warning(
                "queue_watchdog: no se pudieron listar las colas declaradas del broker; "
                "se usa la lista estatica",
                exc_info=True,
            )
    return DEFAULT_QUEUES


@dataclass(frozen=True)
class QueueSample:
    queue: str
    depth: int
    ready_age_seconds: float | None  # None: cola vacia; 0: cabeza vista por primera vez
    in_flight: int = 0  # mensajes fetched-sin-ack en los sets __acks__.<worker>.<queue>
    deadletter: int = 0  # cardinalidad de <cola>.XQ (mensajes que agotaron reintentos)
    # True SOLO si hay evidencia de cola sin consumidor: ningun lease de
    # consumidor fresco (consumer_health) con mensajes pendientes. False =
    # con consumidor, cola vacia, sin medida (Redis fallo) o cola cuyo
    # consumidor es opt-in (ibkr-sync sin overlay: espera por diseno).
    no_consumer: bool = False
    delayed: int = 0  # DQ.msgs ya está incluido en depth


def _live_workers(client: Any, *, namespace: str, now_ms: float) -> list[Any]:
    """Workers con heartbeat fresco: UNA lectura por tick, no por cola.

    Antes cada cola repetia el ZRANGEBYSCORE de heartbeats (16 colas = 16
    lecturas identicas por tick, mas un SCARD suelto por worker y cola)."""
    heartbeats = f"{namespace}:__heartbeats__"
    return list(client.zrangebyscore(
        heartbeats, now_ms - worker_heartbeat_timeout_ms(), "+inf"))


def _in_flight_count(client: Any, *, namespace: str, queue: str, now_ms: float,
                     live_workers: list[Any] | None = None) -> int:
    """Mensajes fetched-sin-ack de workers con heartbeat fresco sobre la cola.

    El broker Redis de dramatiq mueve cada id al set
    ``<namespace>:__acks__.<worker_id>.<queue>`` al entregarlo y lo saca al
    ack/nack. Un set de acks NO prueba por si solo trabajo real en marcha
    (revision del auditor, 09-nov-2026): puede ser un ack huerfano de un
    worker muerto aun no reencolado por el mantenimiento. Por eso solo
    cuentan los acks de workers con heartbeat fresco en
    ``<namespace>:__heartbeats__`` (el broker lo refresca en cada dispatch;
    vencido heartbeat_timeout, el mantenimiento reencola sus acks y borra
    el set). Es trabajo en vuelo de workers con heartbeat fresco, no una
    prueba de progreso: una cabeza ready vieja junto a el es compatible
    con un job largo en marcha (p. ej. el barrido yahoo scope=all de ~34
    min medido en prod el 09-nov-2026), y detect_stuck lo absuelve solo
    bajo el techo duro de edad. Sin esta senal el watchdog marcaba
    "atascada" cualquier cola cuyos jobs duran mas que max_age.
    """
    live = live_workers if live_workers is not None else _live_workers(
        client, namespace=namespace, now_ms=now_ms)
    if not live:
        return 0
    pipe = client.pipeline()
    for worker in live:
        pipe.scard(f"{namespace}:__acks__.{_as_str(worker)}.{queue}")
    return sum(int(count) for count in pipe.execute())


# Colas cuyo consumidor es opt-in: sin el overlay de despliegue los
# mensajes esperan en Redis por diseno (docs/workers-colas.md), asi que la
# ausencia de lease no es evidencia de averia y no se afirma.
_OPT_IN_CONSUMER_QUEUES = frozenset({"ibkr-sync"})


def _consumer_absent(client: Any, *, namespace: str, queue: str, now_ms: float) -> bool:
    """Cola con mensajes y ningun consumidor con lease fresco.

    Los heartbeats del broker son por worker, no por cola: un worker vivo de
    otra cola no prueba consumidor. Cada consumidor publica su lease por
    cola (consumer_health.consumer_key), asi que "sin consumidor" es
    medible en cualquier cola desplegada. Redis fallando = no afirmar
    (False). Durante un despliegue con versiones mezcladas, un worker aun
    sin recrear no publica lease: el atasco se sigue detectando igual y
    solo la etiqueta "sin consumidor" puede ser prematura hasta recrear
    todos los workers con la misma imagen."""
    if queue in _OPT_IN_CONSUMER_QUEUES:
        return False
    from app.workers.consumer_health import LEASE_SECONDS, consumer_key

    try:
        fresh = client.zcount(
            consumer_key(namespace, queue), now_ms / 1000 - LEASE_SECONDS, "+inf")
        return int(fresh) == 0
    except Exception:  # noqa: BLE001 - sin medida no se afirma
        return False


def _as_str(raw: Any) -> str:
    return raw.decode() if isinstance(raw, bytes) else str(raw)


def _ready_head_age(client: Any, base: str, queue: str, now_ms: float) -> float | None:
    """Segundos que el mensaje listo MAS ANTIGUO lleva sin consumir.

    Primer avistamiento como ready: cada tick se anota el instante en que
    cada id de la ventana (los K mas viejos) se vio por primera vez en la
    lista ready, y la edad es la del avistamiento mas antiguo presente.
    Nunca usa message_timestamp (incluye RetryAfter). Persistir solo la
    cabeza subestimaba la edad real con drenaje parcial: la cabeza avanza
    cada tick y su "edad como cabeza" vuelve a 0 aunque el mensaje que la
    releva llevara minutos listo (medido con scripts/ingest_load_lab: edad
    real 840 s, edad de cabeza 0, alerta NUNCA).

    Cotas honestas. Nunca SOBREestima la edad... salvo que un mensaje salga
    y se reinserte con el mismo id DENTRO de un mismo intervalo de muestreo
    (indistinguible de presencia continua: el avistamiento no se poda entre
    ticks); los avistamientos expiran tras un hueco de muestreo
    (QUEUE_WATCHDOG_MAX_SAMPLE_GAP_SECONDS) para no afirmar "ready continuo"
    durante huecos mas largos. Puede SUBestimar: con backlog <= K, como
    mucho un tick (avistamiento discreto); con backlog > K, ademas el tiempo
    que el id paso fuera de la ventana antes de entrar en los K mas viejos
    (sin cota fija; el id mas viejo siempre esta en la ventana, asi que la
    edad reportada del mas antiguo solo arrastra el lag de su propia entrada
    en ventana).
    """
    ids = client.lrange(base, 0, _SEEN_WINDOW - 1)
    key = f"{_SEEN_PREFIX}{queue}"
    if not ids:
        client.delete(key)
        return None
    seen = client.hgetall(key)
    max_gap_ms = max_sample_gap_seconds() * 1000
    pipe = client.pipeline()
    # Poda O(n) sin reordenar la ventana ni cambiar las marcas de tiempo.
    current = set(ids)
    for mid in seen:
        if mid not in current:
            pipe.hdel(key, mid)  # consumido o fuera de la ventana: se poda
    first_seen: list[float] = []
    for mid in ids:
        raw = seen.get(mid)
        first_ms = None
        if raw is not None:
            first_raw, _, last_raw = _as_str(raw).partition(":")
            first_ms = float(first_raw)
            if now_ms - float(last_raw) > max_gap_ms:
                # Hueco de muestreo: sin evidencia de presencia continua
                # durante el hueco (pudo salir y reinsertarse con el mismo
                # id). El avistamiento reinicia; no se afirma "ready continuo".
                first_ms = None
        if first_ms is None:
            first_ms = now_ms
        pipe.hset(key, mid, f"{int(first_ms)}:{int(now_ms)}")
        first_seen.append(first_ms)
    pipe.execute()
    if all(t == now_ms for t in first_seen):
        # Toda la ventana es nueva en este tick (o reiniciada por hueco).
        return 0.0
    return max(0.0, (now_ms - min(first_seen)) / 1000.0)


# Re-muestreo de in_flight: un 0 transitorio (todos los hilos entre ack y
# fetch en el instante del tick) con profundidad constante legitima (cadena
# SEC auto-encolada) y cabeza vieja declaraba la cola atascada y degradaba
# readiness un tick entero (prod 2026-12-12 12:38 UTC: sec depth 772,
# in_flight muestreado 0, real 2 sostenido; al tick siguiente stuck=[]).
# Si la primera lectura da 0 con mensajes pendientes, se repite una vez tras
# una pausa corta y vale el maximo: un worker realmente muerto sigue dando
# 0 en ambas lecturas y la alerta no se retrasa mas que la pausa.
_IN_FLIGHT_RESAMPLE_DELAY_SECONDS = 2.0


def sample_queues(client: Any, *, namespace: str = "dramatiq", queues: tuple[str, ...] = DEFAULT_QUEUES,
                  now_ms: float | None = None) -> list[QueueSample]:
    """Profundidad (msgs + DQ.msgs) y edad de la cabeza ready por cola."""
    now_ms = now_ms if now_ms is not None else time.time() * 1000
    # Heartbeats una vez por tick para todas las colas (antes: una lectura
    # identica por cola). La confirmacion de un 0 candidato tambien se paga
    # UNA vez por tick: antes cada cola candidata dormia su propia pausa en
    # serie (16 colas candidatas = 32 s de actor bloqueado reteniendo el
    # lease del tick); ahora una sola pausa y re-lectura de las candidatas.
    live = _live_workers(client, namespace=namespace, now_ms=now_ms)
    samples = []
    for queue in queues:
        base = f"{namespace}:{queue}"
        active = int(client.hlen(f"{base}.msgs"))
        delayed = int(client.hlen(f"{base}.DQ.msgs"))
        depth = active + delayed
        deadletter = int(client.zcard(f"{base}.XQ"))
        no_consumer = (depth > 0
                       and _consumer_absent(client, namespace=namespace,
                                            queue=queue, now_ms=now_ms))
        ready_age = _ready_head_age(client, base, queue, now_ms)
        samples.append(QueueSample(queue=queue, depth=depth, delayed=delayed, deadletter=deadletter,
                                   no_consumer=no_consumer,
                                   ready_age_seconds=ready_age,
                                   in_flight=_in_flight_count(
                                       client, namespace=namespace, queue=queue,
                                       now_ms=now_ms, live_workers=live)))
    # Solo se confirma el 0 cuando la cola es candidata a atascada (cabeza
    # sobre el umbral): en el resto el valor no decide nada y no se paga la
    # pausa en cada tick ni en cada cola.
    candidates = [i for i, s in enumerate(samples)
                  if s.in_flight == 0 and s.depth > 0
                  and s.ready_age_seconds is not None
                  and s.ready_age_seconds >= max_age_seconds()]
    if candidates:
        time.sleep(_IN_FLIGHT_RESAMPLE_DELAY_SECONDS)
        live = _live_workers(client, namespace=namespace, now_ms=time.time() * 1000)
        for i in candidates:
            second = _in_flight_count(client, namespace=namespace,
                                      queue=samples[i].queue,
                                      now_ms=time.time() * 1000, live_workers=live)
            if second > samples[i].in_flight:
                samples[i] = replace(samples[i], in_flight=second)
    return samples


def load_previous(client: Any, queue: str) -> dict[str, float] | None:
    raw = client.get(f"{_SAMPLE_PREFIX}{queue}")
    if raw is None:
        return None
    try:
        data = json.loads(raw)
        previous = {"ts": float(data["ts"]), "depth": float(data["depth"])}
        if "deadletter" in data:
            previous["deadletter"] = float(data["deadletter"])
        # NaN/inf en la muestra (JSON los acepta) envenenarian las
        # comparaciones: toda comparacion con NaN es False y el atasco o la
        # rafaga se afirmarian o negarian sin medida. Corrupta = primera vez.
        if not all(math.isfinite(value) for value in previous.values()):
            return None
        return previous
    except (KeyError, TypeError, ValueError):
        return None


def save_sample(client: Any, queue: str, *, ts: float, depth: int, deadletter: int = 0) -> None:
    # Doble de la cadencia del scheduler (5 min): una muestra expirada cuenta
    # como primera (sin variacion medible, no alerta), nunca como drenaje falso.
    client.set(f"{_SAMPLE_PREFIX}{queue}",
               json.dumps({"ts": ts, "depth": depth, "deadletter": deadletter}), ex=1800)


def detect_stuck(samples: list[QueueSample], previous: dict[str, dict[str, float] | None],
                 *, max_age: float, now: float,
                 hard_max_age: float = 4 * 3600) -> list[dict[str, Any]]:
    """Colas atascadas: cabeza vieja, profundidad que no decrece y sin trabajo
    en vuelo de workers con heartbeat fresco.

    El trabajo en vuelo solo absuelve bajo el techo duro hard_max_age: por
    encima se alerta aunque exista (posible worker colgado reteniendo acks).
    Funcion pura.
    """
    stuck = []
    for sample in samples:
        age = sample.ready_age_seconds
        prev = previous.get(sample.queue)
        if age is None or age < max_age or prev is None:
            continue
        if sample.in_flight > 0 and age < hard_max_age:
            # Hay trabajo en vuelo de workers con heartbeat fresco y la
            # cabeza no supera el techo: compatible con un job largo en
            # marcha (p. ej. barrido yahoo de ~34 min) que retiene la cabeza
            # ready. "Atascada" exige ausencia de ese trabajo en vuelo o
            # una cabeza mas vieja que cualquier job legitimo.
            continue
        elapsed = max(1.0, now - prev["ts"])
        # Variacion neta de profundidad (mensajes/s); <= 0: no decrece.
        net_rate = (prev["depth"] - sample.depth) / elapsed
        if net_rate > 0:
            continue
        stuck.append({
            "queue": sample.queue,
            "depth": sample.depth,
            "ready_age_seconds": round(age, 1),
            "net_rate_per_s": round(net_rate, 4),
            "in_flight": sample.in_flight,
            "no_consumer": sample.no_consumer,
        })
    return stuck


# Ventana maxima para llamar "rafaga" al crecimiento de la dead-letter:
# tres ticks del scheduler (5 min). Con el watchdog parado 25 min, 10
# mensajes acumulados a goteo no son una rafaga de un tick; sin ventana se
# alertaba igual y degradaba readiness al reanudar. La muestra se rebasea
# en sample_tick de todos modos, asi que no se pierde la siguiente rafaga.
DEADLETTER_GROWTH_MAX_WINDOW_SECONDS = 900.0


def detect_deadletter_growth(samples: list[QueueSample],
                             previous: dict[str, dict[str, float] | None],
                             *, threshold: int, now: float) -> list[dict[str, Any]]:
    """Colas cuya dead-letter crecio >= threshold desde el tick anterior.

    Sin muestra previa (o muestra antigua sin el campo) no se afirma nada:
    el acumulado historico no es una rafaga. Tampoco si la muestra previa
    es mas vieja que la ventana de rafaga (watchdog parado: el crecimiento
    pudo ser a goteo) o futura (reloj): no hay ventana medida. Funcion pura.
    """
    growth = []
    for sample in samples:
        prev = previous.get(sample.queue)
        if prev is None or "deadletter" not in prev:
            continue
        window = now - prev["ts"]
        if not math.isfinite(window) or window < 0 \
                or window > DEADLETTER_GROWTH_MAX_WINDOW_SECONDS:
            continue
        delta = sample.deadletter - int(prev["deadletter"])
        if delta >= threshold:
            growth.append({"queue": sample.queue, "deadletter": sample.deadletter,
                           "growth": delta, "window_seconds": round(window, 1)})
    return growth


def sample_tick(client: Any, *, namespace: str, queues: tuple[str, ...], now: datetime) -> dict[str, Any]:
    """Muestrea, detecta y guarda la muestra para el siguiente tick."""
    now_ms = now.timestamp() * 1000
    samples = sample_queues(client, namespace=namespace, queues=queues, now_ms=now_ms)
    previous = {sample.queue: load_previous(client, sample.queue) for sample in samples}
    stuck = detect_stuck(samples, previous, max_age=max_age_seconds(),
                         hard_max_age=hard_max_age_seconds(), now=now.timestamp())
    deadletter_growth = detect_deadletter_growth(
        samples, previous, threshold=deadletter_growth_threshold(),
        now=now.timestamp())
    for sample in samples:
        save_sample(client, sample.queue, ts=now.timestamp(), depth=sample.depth,
                    deadletter=sample.deadletter)
    result: dict[str, Any] = {"ts": now.timestamp(), "queues": len(samples),
                              "stuck": stuck, "deadletter_growth": deadletter_growth}
    try:
        result["queue_metrics"] = _queue_metrics(samples)
    except Exception:  # noqa: BLE001 - los diagnósticos nunca deben silenciar las alertas
        logger.warning("queue_watchdog: informe privado omitido; se conserva el resultado del tick")
    return result


def _queue_metrics(samples: list[QueueSample]) -> dict[str, Any]:
    """Solo contadores ya medidos, en el mismo SET y con el mismo TTL.

    No publicar en readiness ni copiar IDs, detalles de trabajos o de tenants.
    """
    return {
        s.queue: {"depth": s.depth, "delayed": s.delayed, "in_flight": s.in_flight,
                  "deadletter": s.deadletter, "ready_age_seconds": s.ready_age_seconds,
                  "no_consumer": s.no_consumer}
        for s in samples
    }


def tick_result(client: Any, *, namespace: str, queues: tuple[str, ...], now: datetime,
                tick_lock_seconds: int = TICK_LOCK_SECONDS) -> dict[str, Any]:
    """Una medicion por tick aunque el actor corra una vez por tenant.

    El primero de la ventana toma el lease global y muestrea; los demas
    reutilizan el resultado cacheado (y no pisan la muestra: sin el lease, el
    segundo tenant media contra la muestra de hace milisegundos).
    """
    if client.set(_TICK_LOCK_KEY, "1", nx=True, ex=tick_lock_seconds):
        result = sample_tick(client, namespace=namespace, queues=queues, now=now)
        client.set(_RESULT_KEY, json.dumps(result), ex=_RESULT_TTL_SECONDS)
        result["sampled"] = True
        return result
    raw = client.get(_RESULT_KEY)
    deferred = {"ts": now.timestamp(), "queues": 0, "stuck": [],
                "deadletter_growth": [], "sampled": False, "deferred": True}
    if raw is None:
        # El muestreador aun no publica (tick en curso): este tenant alertara
        # en el siguiente tick; el fingerprint por dia lo mantiene idempotente.
        return deferred
    try:
        result = json.loads(raw)
        age = now.timestamp() - float(result["ts"])
    except (ValueError, KeyError, TypeError):
        # Resultado corrupto: diferir, no tumbar el tick entero a fail-open.
        return deferred
    # Solo se reutiliza el resultado DE ESTE tick. Si el muestreador murio
    # tras tomar el lease, el resultado cacheado es del tick anterior (TTL
    # 900 s > lease 240 s) y reutilizarlo alertaba con datos caducados
    # (atasco ya resuelto o rafaga ya avisada) como si fueran de ahora.
    # Un ts futuro mas alla del skew tampoco es de este tick.
    if not math.isfinite(age) or age > tick_lock_seconds or age < -60:
        return deferred
    result["sampled"] = False
    return result


def _message(item: dict[str, Any]) -> tuple[str, str, str]:
    title = f"Cola {item['queue']} atascada"
    if item.get("no_consumer"):
        # Tambien con lo medido, como la rama generica: la variacion neta es
        # uno de los dos criterios del atasco y el operador la necesita para
        # distinguir cola parada de cola que crece sin consumidor.
        message = (
            f"La cola {item['queue']} tiene {item['depth']} mensajes pendientes y NINGUN "
            f"consumidor activo (sin lease de consumo reciente); el mensaje en cabeza lleva "
            f"{item['ready_age_seconds']:.0f} s listo y la variacion neta de profundidad "
            f"entre ticks es {item['net_rate_per_s']} msg/s. Comprobar que el worker de "
            "esa cola esta arrancado y sano (docker ps / logs)."
        )
        return "high", f"Cola {item['queue']} sin consumidor", message
    message = (
        f"La cola {item['queue']} no decrece: {item['depth']} mensajes pendientes, "
        f"el mensaje en cabeza lleva {item['ready_age_seconds']:.0f} s listo sin "
        f"consumirse y la variacion neta de profundidad entre ticks es "
        f"{item['net_rate_per_s']} msg/s. Revisar workers de esa cola (cuota IP, "
        "errores o proceso caido)."
    )
    return "high", title, message


def emit_queue_stuck_alerts(
    db: Session,
    *,
    client: Any = None,
    namespace: str = "dramatiq",
    now: datetime | None = None,
    tick_lock_seconds: int = TICK_LOCK_SECONDS,
) -> dict[str, Any]:
    """Detecta colas atascadas y persiste ResearchAlert in-app por tenant."""
    tenant_id = db.info.get("tenant_id")
    if tenant_id is None:
        raise ValueError("Tenant context required")
    if client is None:
        from app.workers.dramatiq_app import _redis_client, broker

        client = _redis_client()
        namespace = broker.namespace
        if client is None:
            return {"status": "skipped", "reason": "redis_unavailable", "created": []}
        queues = watched_queues(broker)
    else:
        queues = watched_queues()
    now = (now or datetime.now(UTC)).astimezone(UTC)
    try:
        result = tick_result(client, namespace=namespace, queues=queues, now=now,
                             tick_lock_seconds=tick_lock_seconds)
    except Exception:  # noqa: BLE001 - Redis caido o lectura corrupta: fail-open
        return {"status": "skipped", "reason": "redis_unavailable", "created": []}
    prepared: list[InAppAlert] = []
    for item in result["stuck"]:
        severity, title, message = _message(item)
        prepared.append(
            InAppAlert(
                fingerprint=f"{VERSION}:{tenant_id}:{item['queue']}:{now.date().isoformat()}",
                alert_type=ALERT_TYPE,
                severity=severity,
                title=title,
                message=message,
                metadata={"rule_version": VERSION, "audience": "internal_ops", **item},
            )
        )
    for item in result.get("deadletter_growth", []):
        prepared.append(
            InAppAlert(
                fingerprint=f"{VERSION}:{tenant_id}:{item['queue']}:dlq:{now.date().isoformat()}",
                alert_type=DEADLETTER_ALERT_TYPE,
                severity="high",
                title=f"Dead-letter de {item['queue']} creciendo",
                message=(
                    f"La dead-letter de la cola {item['queue']} crecio en "
                    f"{item['growth']} mensajes en "
                    f"{item.get('window_seconds', 300):.0f} s "
                    f"(acumulado {item['deadletter']}): hay un actor o una fuente "
                    "agotando reintentos en rafaga. Inspeccionar la XQ de la cola."
                ),
                metadata={"rule_version": VERSION, "audience": "internal_ops", **item},
            )
        )
    created, existing = persist_in_app_alerts(db, tenant_id=tenant_id, now=now, alerts=prepared)
    return {
        "status": "ok",
        "queues": result["queues"],
        "sampled": result["sampled"],
        "deferred": result.get("deferred", False),
        "stuck": len(result["stuck"]),
        "deadletter_growth": len(result.get("deadletter_growth", [])),
        "created": created,
        "existing": existing,
    }
