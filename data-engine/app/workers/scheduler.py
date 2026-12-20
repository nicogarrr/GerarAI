from __future__ import annotations

import logging
import os
import random
import signal
from datetime import UTC, datetime, timedelta
from functools import partial

from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, EVENT_JOB_MISSED
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.schedulers.blocking import BlockingScheduler

from app.core.config import get_settings
from app.services.etf_holdings import refresh_etf_holdings
from app.services.fund_holders import refresh_fund_holders
from app.services.institutional_holders import refresh_institutional_holders
from app.services.retention_service import run_retention
from app.services.scheduler_heartbeat import HEARTBEAT_FUTURE_TOLERANCE
from app.services.thesis_job_service import reconcile_thesis_dispatches
from app.workers.decision_ledger_actors import refresh_decision_ledger
from app.workers.dramatiq_app import (
    archive_alert_backlog,
    backfill_document_kpis,
    backfill_finnhub_profiles,
    backfill_sec_fundamentals,
    backfill_watchlist_theses,
    coalesced_send,
    collect_analyst_estimates,
    consolidate_memory,
    dispatch_db_connection_watchdog,
    dispatch_earnings_reminders,
    dispatch_insider_alerts,
    dispatch_macro_reminders,
    dispatch_queue_watchdog,
    dispatch_session_briefings,
    dispatch_source_freshness_watchdog,
    dispatch_source_health_watchdog,
    dispatch_tracked_news_alerts,
    enqueue_deep_price_backfills,
    evaluate_alert_rules,
    evaluate_dca_signals,
    evaluate_dca_signals_live,
    freeze_propicks_snapshot,
    ingest_benchmark_etfs,
    ingest_ca_insider_yahoo,
    ingest_class_shares_outstanding,
    ingest_cnmv_nod_daily,
    ingest_cnmv_oir,
    ingest_cnmv_ps_daily,
    ingest_corporate_splits,
    ingest_dtb3_daily,
    ingest_house_ptr,
    ingest_news_strip_etfs_daily,
    ingest_sec_bottleneck_filings,
    ingest_spy_daily,
    ingest_uk_pdmr_filings,
    precompute_research,
    propicks_radar_scan,
    propose_paper_trades,
    recompute_fundamental_metrics,
    recompute_management_alignment,
    reconcile_alert_analyses,
    reconcile_alert_deliveries,
    refresh_bottlenecks,
    refresh_earnings_calendar,
    refresh_esef_fundamentals,
    refresh_ir_pages,
    refresh_macro_context,
    refresh_macro_news,
    refresh_market_pipeline,
    refresh_news,
    refresh_paper_trades,
    refresh_portfolio_moves,
    refresh_portfolio_prices_intraday,
    refresh_propicks_prices,
    refresh_rss_feeds,
    refresh_sec_filings,
    refresh_shorts_watchlist_daily,
    refresh_subtel_decrees,
    refresh_ticker_news,
    refresh_ticker_news_universe,
    refresh_valuation_metrics,
    retry_deferred_tenant_ibkr_connections,
    review_theses,
    run_daily_research,
    run_propicks_funnel,
    scan_contradictions,
    scan_form144_watchlist,
    scan_insider_watchlist,
    scan_schedule13dg_watchlist,
    sweep_tracked_valuations,
    sync_ibkr_flex,
    sync_investor_holdings,
    sync_official_closes,
    sync_paper_dividends,
    sync_portfolio_dividends,
    sync_tenant_ibkr_connections,
    sync_tenant_ibkr_connections_dedicated,
    tenant_contexts,
)
from app.workers.recommendation_history_actors import refresh_recommendation_history
from app.workers.strategy_lab_actors import ejecutar_lote_lab
from app.workers.thesis_track_record_actors import refresh_thesis_track_record

logger = logging.getLogger(__name__)

JOB_DEFAULTS = {
    "replace_existing": True,
    "max_instances": 1,
    "coalesce": True,
    "misfire_grace_time": 900,
}

# Un job semanal/mensual perdido no se recupera solo: el jobstore es en
# memoria, asi que si el scheduler esta parado (deploy, VM, cuelgue) a la
# hora del domingo, al arrancar APScheduler calcula el SIGUIENTE domingo
# y esa semana se pierde entera (splits/class-shares/insider weekly).
# Dos defensas: (1) misfire_grace_time largo para que un executor
# saturado o una pausa breve no descarte la corrida; (2) catch-up al
# arrancar: si la ultima ocurrencia programada cayo dentro de la ventana
# y no consta latido posterior (scheduler_heartbeat), se adelanta una
# corrida escalonada. Los actores semanales son idempotentes/coalescidos,
# asi que el peor caso es una corrida duplicada, no datos corruptos.
WEEKLY_MISFIRE_GRACE_SECONDS = 48 * 3600
MONTHLY_MISFIRE_GRACE_SECONDS = 7 * 86400
_WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


# Un job por intervalo corto (<= 1 h) dispara una vez poco despues de arrancar el
# scheduler. APScheduler guarda el siguiente disparo en memoria y los intervalos
# no disparan al arrancar: con deploys seguidos (cada reinicio reinicia el
# contador) el rss de 15 min llego a pasar mas de una hora sin correr. El
# escalonado evita una rafaga y nunca supera el propio intervalo del job (el de
# 1 min no se retrasa). Es un adelanto best-effort, no una garantia de
# ejecucion unica: un reinicio posterior vuelve a disparar y un job con
# max_instances=1 puede saltarse el disparo.
#
# Los de 2 h o mas (universo completo, noticias seguidas) no disparan al
# arrancar sin mas: son pesados o limitados por la fuente. Pero si consta
# latido, su primer disparo se ancla a la cadencia real (ultima corrida +
# intervalo) en vez de reiniciar el contador en cada deploy: medido
# 2026-12-15, news_refresh (2 h) llevaba 150 min sin correr con readiness
# degradado porque cada despliegue empujaba su siguiente tick otras 2 h y
# nunca llegaba a disparar; con deploys mas frecuentes que el intervalo, un
# job largo sin anclaje queda famelico para siempre. Si la cadencia ya vencio
# durante la parada, se adelanta una corrida escalonada (2-15 min, como el
# catch-up semanal); si aun no toca, dispara cuando tocaba sin reinicio.
# Sin latido legible no se toca el comportamiento clasico de los largos.
STARTUP_FIRE_MAX_INTERVAL_SECONDS = 3600
STARTUP_FIRE_JITTER_SECONDS = (30, 300)  # tope; se recorta al intervalo del job
LONG_INTERVAL_CATCHUP_JITTER_SECONDS = (120, 900)


def _interval_seconds(trigger_args: dict) -> float:
    return (
        trigger_args.get("weeks", 0) * 604800
        + trigger_args.get("days", 0) * 86400
        + trigger_args.get("hours", 0) * 3600
        + trigger_args.get("minutes", 0) * 60
        + trigger_args.get("seconds", 0)
    )


def _startup_fire_time(
    trigger_args: dict,
    now: datetime | None = None,
    *,
    last_run_at: datetime | None = None,
    heartbeat_unknown: bool = False,
) -> datetime | None:
    seconds = _interval_seconds(trigger_args)
    if seconds <= 0:
        return None
    base = now or datetime.now(UTC)
    if last_run_at is not None and last_run_at - base > HEARTBEAT_FUTURE_TOLERANCE:
        last_run_at = None  # No anclar el intervalo a un latido que readiness rechaza.
    if last_run_at is not None:
        # Anti-manada de despliegue (medido 2026-12-15: cada reinicio del
        # scheduler re-disparaba TODOS los jobs de intervalo <=1 h en
        # 30-300 s, x18 tenants, contra el pool de BD recien arrancado,
        # aunque hubieran corrido minutos antes). Si el latido dice que
        # el job corrio dentro de su cadencia, el primer disparo es el
        # que tocaria sin reinicio (ultima corrida + intervalo, con un
        # escalonado corto); el adelanto de arranque solo cubre el hueco
        # real (sin latido o cadencia ya vencida durante la parada).
        # El anclaje vale tambien para intervalos largos: sin el, cada
        # deploy reinicia su contador y un job de 2 h puede no disparar
        # nunca si se despliega mas a menudo que su cadencia.
        due = last_run_at + timedelta(seconds=seconds)
        if due > base:
            spread = min(60.0, seconds / 6)
            return due + timedelta(seconds=random.uniform(0, spread))
        if seconds > STARTUP_FIRE_MAX_INTERVAL_SECONDS:
            # Cadencia larga vencida: una corrida de recuperacion
            # escalonada, no una rafaga al arrancar ni otras 2-6 h de
            # espera hasta el siguiente tick en memoria.
            low, high = LONG_INTERVAL_CATCHUP_JITTER_SECONDS
            return base + timedelta(seconds=random.uniform(low, high))
    elif seconds > STARTUP_FIRE_MAX_INTERVAL_SECONDS:
        if heartbeat_unknown:
            # Latido ilegible (Redis aun sin listo al arrancar) no es "sin
            # latido": la cadencia es desconocida y esperar otro intervalo
            # entero repite la famelica de news_refresh si los deploys son
            # mas frecuentes que la cadencia. Una corrida escalonada con
            # actores coalescidos cuesta como mucho un duplicado.
            low, high = LONG_INTERVAL_CATCHUP_JITTER_SECONDS
            return base + timedelta(seconds=random.uniform(low, high))
        # Sin latido no hay cadencia que preservar: los largos pesados o
        # limitados por la fuente no disparan en el primer arranque.
        return None
    low, high = STARTUP_FIRE_JITTER_SECONDS
    high = min(high, seconds)
    low = min(low, high / 2)
    return base + timedelta(seconds=random.uniform(low, high))


def _default_jitter(trigger: str, trigger_args: dict) -> int:
    """Escalonado anti-manada para el job que no declara jitter propio.

    Sin jitter, todos los jobs de la misma cadencia disparan en el mismo
    segundo (los de 6 h a las :00, los de 1 h a las :00...): la rafaga
    sincronizada satura worker, Redis y proveedores a la vez. MEDIDO
    2026-10-31: 44 de 65 jobs no declaraban jitter. Politica: intervalo/6
    acotado a [1, 600] s para triggers interval (nunca alcanza la mitad de
    la cadencia, asi no solapa el tick vecino) y 300 s para cron (mismo
    orden que los crons diarios que ya lo declaraban). Un job con jitter
    explicito conserva el suyo.
    """
    if trigger == "interval":
        interval = _interval_seconds(trigger_args)
        if interval <= 0:
            return 300
        return max(1, min(600, int(interval // 6)))
    return 300


def _cron_period_seconds(trigger_args: dict) -> int | None:
    """Cadencia de un cron semanal/mensual simple, o None si no aplica.

    Solo formas simples y derivables sin ambiguedad: day_of_week de un
    solo dia (semanal) o day numerico (mensual), con hour/minute enteros.
    Rangos (mon-fri), listas y horas compuestas quedan fuera a proposito.
    """
    if not isinstance(trigger_args.get("hour"), int):
        return None
    if not isinstance(trigger_args.get("minute", 0), int):
        return None
    dow = trigger_args.get("day_of_week")
    if isinstance(dow, str) and dow in _WEEKDAYS:
        return 7 * 86400
    if isinstance(trigger_args.get("day"), int) and "day_of_week" not in trigger_args:
        return 30 * 86400
    return None


def _last_cron_occurrence(trigger_args: dict, now: datetime) -> datetime | None:
    """Ultima ocurrencia programada <= now de un cron semanal/mensual."""
    period = _cron_period_seconds(trigger_args)
    if period is None:
        return None
    tz_name = trigger_args.get("timezone")
    if tz_name is None:
        tz = UTC
    elif isinstance(tz_name, str):
        from zoneinfo import ZoneInfo

        tz = ZoneInfo(tz_name)
    else:
        return None
    local_now = now.astimezone(tz)
    hour, minute = trigger_args["hour"], trigger_args.get("minute", 0)
    if period == 7 * 86400:
        target = _WEEKDAYS[trigger_args["day_of_week"]]
        days_back = (local_now.weekday() - target) % 7
        candidate = (local_now - timedelta(days=days_back)).replace(
            hour=hour, minute=minute, second=0, microsecond=0
        )
        if candidate > local_now:
            candidate -= timedelta(days=7)
        return candidate.astimezone(UTC)
    # Mensual: mismo dia del mes; si aun no ha llegado, el mes anterior.
    day = trigger_args["day"]
    if not 1 <= day <= 28:
        return None
    candidate = local_now.replace(
        day=day, hour=hour, minute=minute, second=0, microsecond=0
    )
    if candidate > local_now:
        year = local_now.year - (1 if local_now.month == 1 else 0)
        month = 12 if local_now.month == 1 else local_now.month - 1
        candidate = candidate.replace(year=year, month=month)
    return candidate.astimezone(UTC)


def _catchup_fire_time(
    job_id: str,
    trigger_args: dict,
    *,
    now: datetime | None = None,
    last_run=None,
) -> datetime | None:
    """Adelanto de arranque si la corrida semanal/mensual se perdio.

    Dispara solo si la ultima ocurrencia cayo dentro de la ventana de
    gracia (48 h semanal / 7 d mensual) y no consta latido posterior a
    ella. El escalonado es determinista por job_id (60-900 s) para que
    varios catch-ups no salgan en rafaga ni dependan del azar en tests.
    """
    period = _cron_period_seconds(trigger_args)
    if period is None:
        return None
    grace = (
        WEEKLY_MISFIRE_GRACE_SECONDS
        if period == 7 * 86400
        else MONTHLY_MISFIRE_GRACE_SECONDS
    )
    base = now or datetime.now(UTC)
    occurrence = _last_cron_occurrence(trigger_args, base)
    if occurrence is None or base - occurrence > timedelta(seconds=grace):
        return None
    if last_run is None:
        from app.services.scheduler_heartbeat import last_run as _last_run

        last_run = _last_run
    seen = last_run(job_id)
    if seen is not None and seen >= occurrence:
        return None
    stagger = 60 + (sum(job_id.encode()) % 841)
    logger.warning(
        "scheduler catch-up: %s perdio su corrida de %s; se adelanta %ss",
        job_id, occurrence.isoformat(), stagger,
    )
    return base + timedelta(seconds=stagger)


def _register(scheduler: BlockingScheduler, func, trigger: str, *, job_id: str, **trigger_args) -> None:
    trigger_args.setdefault("jitter", _default_jitter(trigger, trigger_args))
    defaults = dict(JOB_DEFAULTS)
    if trigger == "cron":
        period = _cron_period_seconds(trigger_args)
        if period == 7 * 86400:
            defaults["misfire_grace_time"] = WEEKLY_MISFIRE_GRACE_SECONDS
        elif period is not None:
            defaults["misfire_grace_time"] = MONTHLY_MISFIRE_GRACE_SECONDS
        if "next_run_time" not in trigger_args:
            catchup = _catchup_fire_time(job_id, trigger_args)
            if catchup is not None:
                trigger_args["next_run_time"] = catchup
    if trigger == "interval" and "next_run_time" not in trigger_args:
        # Latido del job (fail-open): ausencia conocida conserva el
        # comportamiento clasico; ilegibilidad adelanta los largos.
        from app.services.scheduler_heartbeat import last_run_state

        seen, reliable = last_run_state(job_id)
        first = _startup_fire_time(
            trigger_args, last_run_at=seen, heartbeat_unknown=not reliable
        )
        if first is not None:
            trigger_args["next_run_time"] = first
    # Un misfire_grace_time explicito en el registro gana al defecto:
    # **JOB_DEFAULTS, **trigger_args con clave repetida lanzaria TypeError.
    defaults.update(
        {k: trigger_args.pop(k) for k in list(trigger_args) if k in defaults}
    )
    scheduler.add_job(
        func,
        trigger,
        id=job_id,
        **defaults,
        **trigger_args,
    )


def community_alias_sync_job() -> dict:
    """Tick BCT-05: proyeccion de alias por el canal firmado scheduler -> Next.

    El job solo existe cuando el canal esta habilitado (ver build_scheduler);
    el registro durable en Mongo es la fuente de reintentos si el scheduler
    reinicia a mitad de un lote.
    """
    from app.core.config import get_settings
    from app.core.database import SessionLocal
    from app.services.community_alias_sync import run_community_alias_sync

    with SessionLocal() as db:
        return run_community_alias_sync(db, get_settings())


def cripto_escaner_job() -> dict:
    """Tick horario del escaner cripto: el scheduler SOLO encola en worker-alerts.

    El ciclo (24 llamadas externas secuenciales) corre en el actor Dramatiq
    ``run_cripto_escaner`` (cola alerts): medido 2026-12-10, 3,9 s en el
    camino feliz y minutos con reintentos; en el scheduler (128M) ocuparia un
    hilo del pool que dispara el resto de jobs. Apagable por flag sin tocar
    codigo; mientras el mercado cripto siga cerrado, el ciclo corre SOLO para
    el tenant personal del piloto (decision de Nico)."""

    from app.core.config import get_settings

    settings = get_settings()
    if not settings.cripto_escaner_activo:
        return {"skipped": "flag_off"}
    from app.workers.dramatiq_app import run_cripto_escaner

    # coalesced_send, no send() directo: el actor tiene politica de
    # coalescencia y el send() la saltaba, apilando una copia por hora en
    # la cola alerts si el worker se atasca (la dedup de encolado es la
    # que frena el crecimiento; el claim solo salta la ejecucion).
    message = coalesced_send(run_cripto_escaner)
    if message is None:
        return {"enqueued": False, "suppressed": True}
    return {"enqueued": True}


def _now_utc():
    from datetime import UTC, datetime

    return datetime.now(UTC)


def _refresh_instrument_references() -> dict:
    """Wrapper con import perezoso: scripts/ no es paquete de la app."""
    from scripts.sync_instruments import refresh_weekly

    return refresh_weekly()


def _capture_consensus_snapshots() -> dict:
    """Wrapper con import perezoso: evita ciclo scheduler <-> services."""
    from app.services.consensus_snapshots import capture_tracked_consensus

    return capture_tracked_consensus()


def enqueue_insider_scan(*, lookback: int, max_new_fetches: int) -> dict:
    """Fan-out del monitor insider con el alcance propio de cada cadencia."""
    queued = []
    for tenant_id, user_id in tenant_contexts():
        message = coalesced_send(
            scan_insider_watchlist, tenant_id, user_id, lookback, max_new_fetches
        )
        entry = {"tenant_id": tenant_id, "user_id": user_id}
        if message is None:
            entry["suppressed"] = True
        else:
            entry["message_id"] = str(message.message_id)
        queued.append(entry)
    return {
        "actor": scan_insider_watchlist.actor_name,
        "lookback": lookback,
        "max_new_fetches": max_new_fetches,
        "queued": queued,
    }


def enqueue_for_all_tenants(actor, **kwargs) -> dict:
    queued = []
    for tenant_id, user_id in tenant_contexts():
        # Dedup "una copia en vuelo" para actores con politica de coalescencia:
        # un tick suprimido queda cubierto por la copia pendiente del mismo job.
        message = coalesced_send(actor, tenant_id, user_id, **kwargs)
        entry = {"tenant_id": tenant_id, "user_id": user_id}
        if message is None:
            entry["suppressed"] = True
        else:
            entry["message_id"] = str(message.message_id)
        queued.append(entry)
    return {"actor": actor.actor_name, "queued": queued}


def enqueue_strategy_lab() -> dict:
    """Lote diario de Estrategia, sin flag: mismo calculo que el boton.

    Sin esta corrida los veredictos solo existian si alguien pulsaba el
    boton de la pagina (nunca ejecutado en produccion), porque el flag
    CAVAAI_ENABLE_STRATEGY_LAB nace a 0 en compose y solo gateaba la
    corrida programada, no la manual. El lote es idempotente por huella
    del panel y por tenant, como el POST /runs; con datos pendientes
    devuelve datos_pendientes y no escribe. El flag sigue gateando solo
    la creacion de prerregistros.
    """
    return enqueue_for_all_tenants(ejecutar_lote_lab)


def enqueue_benchmark_etfs_daily() -> dict:
    """ETFs del panel de Estrategia a diario.

    Con clave Tiingo BYOK se encola por tenant con clave (Tiingo manda).
    Sin ningun tenant con clave se encola UNA vez: la ingesta cae a Yahoo
    sin clave, la misma fuente que ya alimenta SPY en la misma tabla, y
    los 7 ETF dejan de quedar bloqueados envejeciendo (panel a 7 dic).
    """
    from app.core.database import SessionLocal
    from app.services.benchmark_etf_ingest import tenants_con_clave_tiingo

    with SessionLocal() as db:
        con_clave = set(tenants_con_clave_tiingo(db))
    contexts = tenant_contexts()
    # Sin clave en ningun tenant: un solo encolado global (la tabla es
    # global) para el respaldo Yahoo; con clave, solo los de la clave.
    objetivos = [(t, u) for t, u in contexts if t in con_clave] or contexts[:1]
    queued = []
    for tenant_id, user_id in objetivos:
        message = coalesced_send(ingest_benchmark_etfs, tenant_id, user_id)
        entry = {"tenant_id": tenant_id, "user_id": user_id}
        if message is None:
            entry["suppressed"] = True
        else:
            entry["message_id"] = str(message.message_id)
        queued.append(entry)
    return {"actor": ingest_benchmark_etfs.actor_name, "queued": queued,
            "sin_clave_tiingo": sorted({t for t, _ in contexts} - con_clave)}


def enqueue_research_precompute() -> dict:
    """Check the release flag before enumerating tenants or touching the queue."""
    if not get_settings().research_precompute_enabled:
        return {"actor": precompute_research.actor_name, "queued": [], "reason": "flag_apagado"}
    return enqueue_for_all_tenants(precompute_research)


def enqueue_official_closes_once() -> dict:
    """Prices are global, unlike tenant portfolios: enqueue only one context."""
    return enqueue_once(sync_official_closes)


def enqueue_deep_price_backfills_once() -> dict:
    """Lote diario de backfill de 2 anos: datos globales, un solo contexto."""
    return enqueue_once(enqueue_deep_price_backfills)


def enqueue_once(actor, **kwargs) -> dict:
    """Un solo contexto para jobs de datos GLOBALES (precios/senales publicas).

    Encolar por tenant generaria N-1 corridas skipped por el lease del actor:
    un mensaje basta porque el resultado no es de tenant. Mismo patron que
    los cierres oficiales.
    """
    contexts = list(tenant_contexts())
    if not contexts:
        return {"actor": actor.actor_name, "queued": []}
    tenant_id, user_id = contexts[0]
    message = coalesced_send(actor, tenant_id, user_id, **kwargs)
    if message is None:
        return {"actor": actor.actor_name, "queued": [], "suppressed": True}
    return {"actor": actor.actor_name, "queued": [str(message.message_id)]}


def _heartbeat_listener(event) -> None:
    """Latido tras cada job que TERMINA BIEN (quien vigila al vigilante).

    EVENT_JOB_EXECUTED solo se emite en exito: un job fallido no late y el
    chequeo del host acaba alertando. La escritura es fail-open
    (scheduler_heartbeat.record_job nunca lanza).
    """
    from app.services.scheduler_heartbeat import record_job

    record_job(getattr(event, "job_id", "desconocido"))


def _missed_or_error_listener(event) -> None:
    """Rastro en log de corridas perdidas/fallidas (nunca rompe)."""
    try:
        logger.warning(
            "scheduler job %s: %s (scheduled=%s)",
            getattr(event, "job_id", "desconocido"),
            "missed" if getattr(event, "code", None) == EVENT_JOB_MISSED else "error",
            getattr(event, "scheduled_run_time", None),
        )
    except Exception:  # noqa: BLE001 - observabilidad
        pass


def build_scheduler(*, background: bool = False) -> BlockingScheduler | BackgroundScheduler:
    scheduler_cls = BackgroundScheduler if background else BlockingScheduler
    scheduler = scheduler_cls(timezone="UTC")
    # Latido del planificador: cada job que termina bien lo graba en Redis y
    # scripts/ops/check-scheduler-heartbeat.sh lo vigila desde el host. Los
    # fakes minimos de los tests de cadencia no tienen add_listener.
    add_listener = getattr(scheduler, "add_listener", None)
    if add_listener is not None:
        add_listener(_heartbeat_listener, EVENT_JOB_EXECUTED)
        # Un job perdido/fallido no late (correcto), pero hasta ahora
        # tampoco dejaba rastro: el domingo perdido era invisible.
        add_listener(_missed_or_error_listener, EVENT_JOB_MISSED | EVENT_JOB_ERROR)
    # Direct, short outbox check: must not wait behind ingestion on default.
    _register(scheduler, reconcile_thesis_dispatches, "interval",
              job_id="thesis_dispatch_recovery", minutes=1)

    # BCT-05: solo cuando el canal firmado esta habilitado (config); apagado
    # por defecto, sin job no hay llamadas salientes.
    if get_settings().community_alias_sync_enabled:
        _register(scheduler, community_alias_sync_job, "interval",
                  job_id="community_alias_sync", minutes=2)

    # Ciclo del escaner cripto (PR 11): cada hora (velas de 1 h), SOLO si el
    # flag cripto_escaner_activo esta encendido; el propio job ademas lo
    # limita al tenant personal mientras el mercado siga cerrado.
    _register(scheduler, cripto_escaner_job, "interval",
              job_id="cripto_escaner", minutes=60)

    # Precios a dos velocidades, mismo criterio que news (decision
    # 2026-09-25): cartera+watchlist cada hora; universo completo cada 6 h en
    # background. El screener sirve quotes en vivo por su propia via de
    # vendors (screeners.py), asi que su frescura no depende del barrido de
    # universo; lo que lee market_prices local (movers, alertas fuera de
    # cartera+watchlist) pasa a cadencia de 6 h.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, refresh_market_pipeline, scope="tracked"),
        "interval",
        job_id="market_refresh",
        hours=1,
    )
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, refresh_market_pipeline, scope="universe"),
        "interval",
        job_id="market_refresh_universe",
        hours=6,
    )
    # Local-only reconciliation covers pre-existing ingested letters/chunks/news.
    _register(scheduler, partial(enqueue_for_all_tenants, refresh_bottlenecks),
              "interval", job_id="bottleneck_refresh", hours=1)
    # Texto de filings SEC (8-K/10-K/10-Q) -> documentos: cada 6 h; el refresh
    # horario de cuellos reconcilia lo nuevo como cualquier otro documento.
    _register(scheduler, partial(enqueue_for_all_tenants, ingest_sec_bottleneck_filings),
              "interval", job_id="sec_bottleneck_filings", hours=6)
    # Insiders Canada (Yahoo quoteSummary, no oficial): 2 GET por corrida cada 6 h.
    _register(scheduler, partial(enqueue_for_all_tenants, ingest_ca_insider_yahoo),
              "interval", job_id="ca_insider_yahoo", hours=6)
    # Politicos (PTR de la Camara, STOCK Act): el Clerk publica a diario; cada 6 h.
    _register(scheduler, partial(enqueue_for_all_tenants, ingest_house_ptr),
              "interval", job_id="house_ptr", hours=6)
    _register(scheduler, partial(coalesced_send, refresh_macro_context), "cron", job_id="macro_context_refresh", hour=23, minute=10)
    # Holdings oficiales de ETFs tematicos (UFO, NASA, JEDI): 1 descarga por ETF y semana.
    _register(scheduler, refresh_etf_holdings, "cron", job_id="etf_holdings_refresh", day_of_week="mon", hour=7, minute=20)
    # Cierres diarios de esos mismos ETFs para la tira de noticias (precio y
    # variacion del chip): dato global, tras el cierre de EE.UU. y de Xetra.
    _register(
        scheduler,
        partial(enqueue_once, ingest_news_strip_etfs_daily),
        "cron",
        job_id="news_strip_etfs_daily",
        day_of_week="mon-fri",
        hour=22,
        minute=45,
    )
    # Institucionales de todo el 13F (Form 13F Data Sets de la SEC, trimestral):
    # mira la página una vez por semana y solo descarga si hay ZIP nuevo.
    _register(scheduler, refresh_institutional_holders, "cron", job_id="institutional_holders_refresh",
              day_of_week="wed", hour=6, minute=40)
    # N-PORT: la SEC publica un ZIP por trimestre (~460 MB); solo se descarga si hay uno nuevo.
    _register(scheduler, refresh_fund_holders, "cron", job_id="fund_holders_refresh",
              day_of_week="thu", hour=6, minute=40)
    # instrument_references (nombres 13F por CUSIP, gems smart-money, resolver
    # de renombres por FIGI): semanal; sin el refresco la tabla queda congelada
    # al seed manual y los consumidores degradan en silencio.
    _register(scheduler, _refresh_instrument_references, "cron", job_id="instrument_references_refresh",
              day_of_week="mon", hour=6, minute=15)
    # Cartera real desde IBKR Flex (solo lectura). El actor no hace nada si
    # faltan token, query id o IBKR_FLEX_TENANT_ID; corre una vez al dia, con el
    # extracto del ultimo dia habil ya generado por IBKR.
    _register(scheduler, partial(coalesced_send, sync_ibkr_flex), "cron", job_id="ibkr_flex_sync", hour=6, minute=40)
    # Consenso de analistas (Finnhub): captura diaria solo para el tenant
    # personal; con el flag cerrado el job es un no-op.
    _register(scheduler, _capture_consensus_snapshots, "cron", job_id="consensus_snapshots_daily", hour=7, minute=5)
    # Default behavior stays unchanged until the dedicated consumer is installed.
    ibkr_actor = sync_tenant_ibkr_connections
    if get_settings().ibkr_dedicated_sync_enabled:
        ibkr_actor = sync_tenant_ibkr_connections_dedicated
        _register(scheduler, partial(coalesced_send, ibkr_actor), "cron", job_id="tenant_ibkr_post_close",
                  day_of_week="mon-fri", hour=18, minute=0, timezone="America/New_York")
    _register(scheduler, partial(coalesced_send, ibkr_actor), "cron", job_id="tenant_ibkr_flex_sync", hour=6, minute=50)
    # After the morning retries, only deferred P/L gets one later daily window.
    # The existing consumer still validates every report and bounds its retries.
    _register(scheduler, partial(coalesced_send, retry_deferred_tenant_ibkr_connections),
              "cron", job_id="tenant_ibkr_deferred_recovery", hour=16, minute=50)
    _register(scheduler, partial(coalesced_send, refresh_subtel_decrees), "interval", job_id="subtel_decrees_refresh", hours=24)
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, refresh_rss_feeds),
        "interval",
        job_id="rss_refresh",
        minutes=15,
    )
    # GDELT a goteo (15-dic-2026): el tier gratuito devuelve 429 en casi
    # toda consulta pese al pacing de 5 s (0 exitos en cache de empresa y
    # disyuntor abierto de forma permanente en prod). El barrido de
    # universo (~1.678 consultas/ciclo) era inviable y quemaba la IP; el
    # universo ya lo cubre el carril RSS de abajo. GDELT queda como
    # suplemento de seguidas cada 2 h (cache compartida entre tenants).
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, refresh_news, scope="tracked"),
        "interval",
        job_id="news_refresh",
        hours=2,
    )
    # Carril de noticias por ticker sin GDELT (Yahoo Finance RSS + Google News
    # RSS): GDELT devuelve 429 en la mayoria de las consultas y dejaba a ASTS
    # y SPCX sin titulares. Tracked cada 30 min; universo US cada 6 h.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, refresh_ticker_news, scope="tracked"),
        "interval",
        job_id="ticker_news_refresh",
        minutes=30,
    )
    # Universo US cada 6 h: UNA descarga global por ciclo
    # (refresh_ticker_news_universe cachea cada feed una vez) + persistencia
    # explicita por tenant desde la cache (persist_ticker_news_universe).
    # Antes: enqueue_for_all_tenants(scope="all") repetia la red por tenant
    # (~34 min de red cada uno, cabeza medida ~104 min, 9-nov-2026).
    _register(
        scheduler,
        partial(coalesced_send, refresh_ticker_news_universe),
        "interval",
        job_id="ticker_news_refresh_universe",
        hours=6,
    )
    # Carril macro (temas sin ticker: oro/bancos centrales, tipos, etc.);
    # 13 consultas GDELT con cache por tema entre tenants. Cada 6 h (antes
    # 1 h): mismo motivo GDELT de arriba, el macro oficial/RSS sigue fresco.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, refresh_macro_news),
        "interval",
        job_id="macro_news_refresh",
        hours=6,
    )
    # Durabilidad AlertAnalysis: recupera filas perdidas aunque el evento
    # ya no pase el filtro de elegibilidad de evaluate().
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, reconcile_alert_analyses),
        "interval",
        job_id="alert_analysis_reconcile",
        hours=1,
    )
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, refresh_ir_pages),
        "interval",
        job_id="ir_refresh",
        hours=1,
    )
    # Backpressure KPI: recupera extracciones diferidas cuando la cola
    # kpis vuelve a tener capacidad (ver backfill_document_kpis).
    _register(
        scheduler,
        partial(coalesced_send, backfill_document_kpis),
        "interval",
        job_id="kpi_backfill",
        minutes=5,
    )
    # Cobertura de ratios derivados (roe/margenes/roic/wacc) para todo el
    # universo con hechos: sin este barrido los CalculatedMetric solo se
    # escribian on-demand y los screeners fundamentales no tenian datos.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, recompute_fundamental_metrics),
        "cron",
        job_id="fundamental_metrics_recompute",
        hour=3,
        minute=40,
    )
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, refresh_sec_filings),
        "cron",
        job_id="sec_refresh",
        hour="*/4",
        minute=5,
    )
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, scan_contradictions),
        "cron",
        job_id="contradiction_scan",
        hour="*",
        minute=20,
    )
    # Outbox de alertas: reconcilia claims expirados (sending/unknown/
    # throttled) que nadie volvio a despachar.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, reconcile_alert_deliveries),
        "interval",
        job_id="alert_delivery_reconcile",
        minutes=10,
    )
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, consolidate_memory),
        "cron",
        job_id="memory_consolidation",
        hour=3,
        minute=15,
    )
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, review_theses),
        "cron",
        job_id="thesis_review",
        hour=7,
        minute=0,
    )
    # «Nuestro acierto» (owner 4-nov): puntúa los valores razonables cuyo
    # horizonte de 6/12 meses ya venció, con los cierres de la noche ya dentro.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, refresh_thesis_track_record),
        "cron",
        job_id="thesis_track_record",
        hour=7,
        minute=40,
    )
    # Validación histórica de recomendaciones (P0): foto diaria de la señal
    # compuesta + relleno de horizontes, tras «Nuestro acierto» y con los
    # cierres de la noche ya dentro. Nunca se persiste en el GET.
    # Estrategia (Strategy Lab): lote diario tras las ingestas (SPY
    # 22:40, DTB3 22:45, ETFs 22:50 UTC), no semanal: con cadencia de
    # martes, desplegar en domingo dejaba /propicks/estrategias sin
    # veredicto dos dias aunque las series ya estuvieran en BD (re-test
    # 2026-12-20, auditoria de 13 dias y comprobaciones sin datos), y
    # cada sesion nueva tardaba hasta una semana en juzgarse. Sin flag
    # (con el flag a 0 nunca corria) e idempotente: sin sesion nueva el
    # runner devuelve el veredicto vigente sin cargar el panel. El
    # next_run_time de arranque es el catch-up de despliegue: si falta
    # el veredicto o hay sesiones sin juzgar, se calcula minutos
    # despues de arrancar en vez de esperar al siguiente cron.
    _register(scheduler, enqueue_strategy_lab, "cron", job_id="strategy_lab_daily",
              day_of_week="mon-fri", hour=23, minute=15, jitter=600,
              next_run_time=datetime.now(UTC) + timedelta(minutes=3))
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, refresh_recommendation_history),
        "cron",
        job_id="recommendation_history",
        hour=7,
        minute=50,
    )
    # Libro de decisiones (30/90/365 d): tras la foto de recomendaciones,
    # para que el cambio de veredicto de hoy entre el mismo día.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, refresh_decision_ledger),
        "cron",
        job_id="decision_ledger",
        hour=8,
        minute=0,
    )
    # Valoración determinista de cartera/watchlist sin valor justo fresco
    # (auditoría 14-dic: 1/7 posiciones y 26/55 sin valoración porque solo
    # persistía la tesis, bloqueada sin cuota LLM). Antes del backfill de
    # tesis: el lote de las listas lee corridas persistidas.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, sweep_tracked_valuations),
        "cron",
        job_id="tracked_valuation_coverage",
        hour=6,
        minute=5,
        jitter=600,
    )
    # Tesis de la watchlist que faltan o se quedaron sin datos (owner 3-nov):
    # despues del refresco nocturno de fundamentales, antes de abrir mercado.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, backfill_watchlist_theses),
        "cron",
        job_id="watchlist_thesis_backfill",
        hour=6,
        minute=20,
        jitter=600,
    )
    # Cola de precálculo de investigación (P0, tras flag apagado por
    # defecto): tras el backfill y antes de la revisión de las 07:00,
    # encola solo los tickers de cartera/watchlist sin caché vigente.
    _register(
        scheduler,
        enqueue_research_precompute,
        "cron",
        job_id="research_precompute",
        hour=6,
        minute=40,
        jitter=600,
    )
    # Estimaciones de analistas citadas en prensa (fuentes-1, 8-nov-2026): una vez
    # al día, antes de las tesis, para que el histórico por firma y año crezca y el
    # backtest de precisión de cada firma tenga muestras.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, collect_analyst_estimates),
        "cron",
        job_id="analyst_press_estimates",
        hour=5,
        minute=50,
        jitter=600,
    )
    _register(
        scheduler,
        partial(coalesced_send, run_daily_research),
        "cron",
        job_id="daily_research",
        hour=6,
        minute=30,
    )
    # PR-3 insider monitor: 15 min durante el dia (jittered), catch-up diario
    # mas profundo tras el cierre de EDGAR, reconciliacion semanal completa.
    _register(
        scheduler,
        partial(enqueue_insider_scan, lookback=20, max_new_fetches=25),
        "interval",
        job_id="insider_watchlist_scan",
        minutes=15,
        jitter=120,
    )
    _register(
        scheduler,
        partial(enqueue_insider_scan, lookback=100, max_new_fetches=60),
        "cron",
        job_id="insider_watchlist_daily",
        hour=22,
        minute=30,
        jitter=300,
    )
    _register(
        scheduler,
        partial(enqueue_insider_scan, lookback=500, max_new_fetches=200),
        "cron",
        job_id="insider_watchlist_weekly",
        day_of_week="sun",
        hour=3,
        minute=45,
    )
    # SC 13D/13G (titulares >5%): evento raro, una corrida diaria acotada
    # tras el cierre de EDGAR basta; coste 0 (submissions JSON + presupuesto
    # de descargas por corrida).
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, scan_schedule13dg_watchlist),
        "cron",
        job_id="schedule13dg_watchlist_daily",
        hour=22,
        minute=50,
        jitter=300,
    )
    # Form 144 (aviso de venta PROPUESTA, Rule 144): la venta suele
    # ejecutarse el mismo dia de la presentacion, asi que la cadencia es
    # horaria durante el dia; coste 0 (submissions JSON del emisor +
    # presupuesto de descargas por corrida). Nunca se publica como venta.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, scan_form144_watchlist),
        "interval",
        job_id="form144_watchlist_hourly",
        hours=1,
        jitter=180,
    )
    # Carteras de inversores (13F + Form 4): el 13F es trimestral (plazo de 45
    # dias) y los Form 4 de Trump/Bezos son poco frecuentes; semanal sobra y son
    # ~10-15 peticiones a SEC por tenant.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, sync_investor_holdings),
        "cron",
        job_id="investor_holdings_weekly",
        day_of_week="mon",
        hour=4,
        minute=20,
        jitter=600,
    )
    # Evaluacion de reglas de alerta del usuario: barata (una lectura por
    # regla + emision solo al disparar) y con cooldown por regla, asi que
    # cada 5 minutos es seguro. El estado de cada evaluacion queda en
    # AlertRule.last_result y es visible en /alerts.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, evaluate_alert_rules),
        "interval",
        job_id="alert_rule_evaluation",
        minutes=5,
        jitter=60,
    )
    # Poda diaria del backlog seguro de alertas (baja/info >30 días):
    # sin esto el archivado era solo un botón manual y los hechos
    # abiertos crecían sin drenar (4.646 en la auditoría 2026-12-15).
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, archive_alert_backlog),
        "cron",
        job_id="alert_backlog_archive",
        hour=4,
        minute=35,
        jitter=600,
    )
    # PR-4 insider alert outbox: re-evaluacion frecuente es barata porque
    # la dedupe es por fingerprint (rule_version + tx), nunca por ticker.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, dispatch_insider_alerts),
        "interval",
        job_id="insider_alert_outbox",
        minutes=20,
        jitter=180,
    )
    # Recordatorios macro T-24 h / T-1 h: idempotentes por evento y ventana.
    _register(scheduler, partial(enqueue_for_all_tenants, dispatch_macro_reminders),
              "interval", job_id="macro_event_reminders", minutes=10)
    _register(scheduler, partial(enqueue_for_all_tenants, dispatch_tracked_news_alerts),
              "interval", job_id="tracked_news_in_app", minutes=15)
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, refresh_paper_trades),
        "interval", job_id="paper_trading_quotes", minutes=30, jitter=60,
    )
    # Watchdog de fuentes de datos: alerta in-app al operador (coste 0) cuando
    # una fuente pasa a degradada/caída. Cada 5 min: el circuit breaker es por
    # proceso y este actor lo lee en el worker de alertas.
    _register(scheduler, partial(enqueue_for_all_tenants, dispatch_source_health_watchdog),
              "interval", job_id="source_health_watchdog", minutes=5)
    # Watchdog de colas: alerta in-app si una cola no drena (edad del mas
    # antiguo + tasa de drenaje medida entre ticks). Cada 5 min.
    _register(scheduler, partial(enqueue_for_all_tenants, dispatch_queue_watchdog),
              "interval", job_id="queue_watchdog", minutes=5)
    # Watchdog de frescura de fuentes: alerta in-app cuando una fuente entra
    # en stale segun la politica de edad del panel de salud (FMP/yahoo_intraday
    # estuvieron paradas semanas en oct-2026 sin aviso). Cada 60 min basta:
    # los techos de frescura son de dias.
    _register(scheduler, partial(enqueue_for_all_tenants, dispatch_source_freshness_watchdog),
              "interval", job_id="source_freshness_watchdog", minutes=60)
    # Watchdog de conexiones Postgres: alerta in-app si hay sesiones 'idle in
    # transaction' o consultas activas envejecidas, o si el servidor se acerca
    # a max_connections (el 503 del 15-nov-2026 no lo vio nadie). Cada 5 min.
    _register(scheduler, partial(enqueue_for_all_tenants, dispatch_db_connection_watchdog),
              "interval", job_id="db_connection_watchdog", minutes=5)
    # Vigilante de error_events (Telegram al propietario). Apagado por defecto: sin
    # ERROR_WATCHER_ENABLED no se registra. Directo en el planificador (sin cola):
    # lock Redis + tope de 30 s dentro del job; ver app/services/error_watcher.py.
    if get_settings().error_watcher_enabled:
        from app.services.error_watcher import run_job as run_error_watcher

        _register(scheduler, run_error_watcher, "interval", job_id="error_watcher", minutes=5)
    # Retencion de error_events: encendida por defecto solo en simulacro.
    if get_settings().error_events_retention_enabled:
        from app.services.error_events_retention import run_job as run_error_events_retention

        _register(
            scheduler, run_error_events_retention, "cron", job_id="error_events_retention", hour=4, minute=50, jitter=600
        )
    # Madrid y Londres abren a las 07/08 UTC según horario de verano.
    # Solo se descargan listados de esas plazas con sesión en curso.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, refresh_portfolio_prices_intraday, european_morning=True),
        "cron",
        job_id="portfolio_prices_intraday_europe",
        day_of_week="mon-fri",
        hour="7-12",
        minute="*/15",
        jitter=60,
    )
    # F17: precios intradia de la cartera (Yahoo, retardo ~15 min declarado
    # en la UI) durante la sesion US. Ventana 13-21 UTC cubre EDT y EST.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, refresh_portfolio_prices_intraday),
        "cron",
        job_id="portfolio_prices_intraday",
        day_of_week="mon-fri",
        hour="13-21",
        minute="*/15",
        jitter=60,
    )
    _register(scheduler, partial(enqueue_for_all_tenants, refresh_portfolio_moves),
              "cron", job_id="portfolio_moves_daily", hour=5, minute=15)
    # Dividendos declarados de las posiciones abiertas (ex-date, pago, fuente):
    # alimentan /corporate-actions y las respuestas de Cerebro. Una vez al dia.
    _register(scheduler, partial(enqueue_for_all_tenants, sync_portfolio_dividends),
              "cron", job_id="portfolio_dividends_daily", hour=6, minute=20, jitter=300)
    # Dividendos de los tickers con paper trades vivos: el devengo del track
    # record neto se computa sobre DividendRecord. Misma fuente gratuita.
    _register(scheduler, partial(enqueue_for_all_tenants, sync_paper_dividends),
              "cron", job_id="paper_dividends_daily", hour=6, minute=50, jitter=300)
    # Propuestas LLM automaticas del paper book: UNA pasada diaria con la misma
    # cuota compartida (5/dia) y el mismo guard de modelos EUR0 del endpoint
    # manual: coste LLM nuevo = 0. Tras el refresco de noticias de la manana EU
    # y con el pre-market US ya publicado.
    _register(scheduler, partial(enqueue_for_all_tenants, propose_paper_trades),
              "cron", job_id="paper_proposals_daily", hour=15, minute=30, jitter=600)
    # Splits declarados (Yahoo, FMP de respaldo): sin ellos el modelo no puede
    # ajustar los recuentos historicos de acciones y degrada el CAGR a N/D.
    # Semanal: cartera+watchlist completo; universo en chunks auto-encolados.
    # ESEF semanal: rebuild de snapshots (filings.xbrl.org, gratis) +
    # re-ingesta de emisores reviewed. Sin esto los fundamentales IFRS se
    # quedaban congelados en el snapshot one-off del 25-sep.
    _register(scheduler, partial(enqueue_for_all_tenants, refresh_esef_fundamentals),
              "cron", job_id="esef_weekly_reingest", day_of_week="sat", hour=6, minute=30, jitter=600)
    _register(scheduler, partial(enqueue_for_all_tenants, ingest_class_shares_outstanding),
              "cron", job_id="class_shares_weekly", day_of_week="sun", hour=6, minute=10, jitter=600)
    # PR-D resto: backfill diario presupuestado de perfiles Finnhub
    # (300 companias/run; universo completo en ~1 semana sin pasar el rate
    # limit gratuito). Retoma donde lo dejo via Document finnhub_profile.
    _register(scheduler, partial(enqueue_for_all_tenants, backfill_finnhub_profiles),
              "cron", job_id="finnhub_profile_backfill_daily", hour=4, minute=50, jitter=300)
    _register(scheduler, partial(enqueue_for_all_tenants, recompute_management_alignment),
              "cron", job_id="management_alignment_6h", hour="1,7,13,19", minute=35, jitter=300)
    # Backfill diario presupuestado de fundamentales SEC (100 companias/run;
    # universo US completo en dias-semanas segun su tamano real, luego
    # refresco rodante con frescura 7d). Anti-atasco: pre-filtro de identidad
    # SEC y rotacion por ultimo intento persistido.
    _register(scheduler, partial(enqueue_for_all_tenants, backfill_sec_fundamentals),
              "cron", job_id="sec_fundamentals_backfill_daily", hour=3, minute=40, jitter=300)
    _register(scheduler, partial(enqueue_for_all_tenants, ingest_corporate_splits, scope="tracked"),
              "cron", job_id="splits_tracked_weekly", day_of_week="sun", hour=5, minute=10, jitter=600)
    _register(scheduler, partial(enqueue_for_all_tenants, ingest_corporate_splits, scope="universe"),
              "cron", job_id="splits_universe_weekly", day_of_week="sun", hour=5, minute=50, jitter=600)
    # F1 ProPicks: run diario del embudo completo tras el cierre US. Sin el,
    # la Seleccion IA dependia de un POST manual y quedaba congelada semanas.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, run_propicks_funnel),
        "cron",
        job_id="propicks_funnel_daily",
        hour=21,
        minute=30,
    )
    # F2 ProPicks: precios diarios + momentum de TODAS las aprobadas del
    # ultimo run (tras el run de las 21:30). Tras el cierre de mercado US.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, refresh_propicks_prices, scheduled=True),
        "cron",
        job_id="propicks_prices_daily",
        hour=22,
        minute=0,
    )
    # Snapshot mensual congelado del embudo (dia 1, tras los precios del cierre).
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, freeze_propicks_snapshot),
        "cron",
        job_id="propicks_snapshot_monthly",
        day=1,
        hour=22,
        minute=30,
    )
    # Radar ProPicks+DCA (universo 1.000): barrido nocturno acotado y
    # resumible. Persiste snapshots SOLO con sesiones asentadas: la sesion
    # del dia en curso nunca entra, asi que esta corrida NO usa el cierre
    # de hoy aunque se encole despues de el. El cursor por dia reanuda lo
    # que el presupuesto deje sin completar. Los snapshots son datos
    # publicos globales: un solo encolado (enqueue_once); el lease global
    # del actor sigue frenando solapes entre procesos.
    _register(
        scheduler,
        partial(enqueue_once, propicks_radar_scan, scheduled=True),
        "cron",
        job_id="propicks_radar_scan_daily",
        hour=23,
        minute=0,
    )
    # Serie diaria SPY para el "vs SPY" del track record ProPicks.
    # benchmark_prices es global (sin tenant): una sola copia, no una
    # descarga Yahoo por tenant en el carril computed (lease global en
    # el actor como segunda barrera).
    _register(
        scheduler,
        partial(enqueue_once, ingest_spy_daily),
        "cron",
        job_id="spy_benchmark_daily",
        day_of_week="mon-fri",
        hour=22,
        minute=40,
    )
    # Serie DTB3 (T-bill 3m, FRED publico sin clave) para el panel del
    # Strategy Lab: sin ella no hay auditoria de estrategias aunque los
    # 8 ETF esten. Antes solo entraba si alguien encolaba a mano el actor
    # de ETFs con clave BYOK, y en produccion faltaba. Dato global: un
    # solo encolado, tras el cierre US como SPY.
    _register(
        scheduler,
        partial(enqueue_once, ingest_dtb3_daily),
        "cron",
        job_id="dtb3_benchmark_daily",
        day_of_week="mon-fri",
        hour=22,
        minute=45,
    )
    # ETFs Tiingo del panel de Estrategia: a diario tras SPY/DTB3, solo
    # para tenants con clave BYOK. Sin este job las series envejecian
    # hasta la siguiente carga manual y el veredicto juzgaba datos
    # viejos sin declararlo.
    _register(
        scheduler,
        enqueue_benchmark_etfs_daily,
        "cron",
        job_id="benchmark_etfs_daily",
        day_of_week="mon-fri",
        hour=22,
        minute=50,
    )
    # Metricas de valoracion (P/B, yield TTM) de todo el universo, tras los
    # cierres oficiales de las 22:30 UTC para usar el close del dia asentado.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, refresh_valuation_metrics),
        "cron",
        job_id="valuation_metrics_daily",
        hour=22,
        minute=50,
        jitter=300,
    )
    # PDMR UK (tracefour, 60 req/h/IP): 1 GET por corrida cada 6 h basta y sobra.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, ingest_uk_pdmr_filings),
        "interval",
        job_id="uk_pdmr_filings",
        hours=6,
    )
    # NOD CNMV (operaciones de directivos ES, registro oficial): diario tras
    # el cierre espanol; la ventana de 3 d del actor cubre fines de semana.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, ingest_cnmv_nod_daily),
        "cron",
        job_id="cnmv_nod_daily",
        hour=21,
        minute=35,
        jitter=300,
    )
    # Participaciones significativas CNMV (registro oficial): diario; el
    # actor visita solo emisores con novedades en la ventana (tope 25).
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, ingest_cnmv_ps_daily),
        "cron",
        job_id="cnmv_ps_daily",
        hour=21,
        minute=45,
        jitter=300,
    )
    # Posiciones cortas cartera+seguimiento: diario tras cierre ES/US;
    # el actor sale sin red si SHORTS_WATCHLIST_REFRESH_ENABLED apagado.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, refresh_shorts_watchlist_daily),
        "cron",
        job_id="shorts_watchlist_daily",
        hour=22,
        minute=5,
        jitter=300,
    )
    # Hechos relevantes CNMV (OIR): cada 30 min; el actor sale sin red si
    # CNMV_OIR_INGESTION_ENABLED está apagado (defecto). 1 GET/tenant.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, ingest_cnmv_oir),
        "interval",
        job_id="cnmv_oir_ingestion",
        minutes=30,
        jitter=120,
    )
    # Cierres oficiales de todo el universo (base de Movers/Mercado/watchlist).
    # 22:30 UTC: tras el cierre US tanto en EDT como en EST.
    _register(
        scheduler,
        enqueue_official_closes_once,
        "cron",
        job_id="official_closes_daily",
        day_of_week="mon-fri",
        hour=22,
        minute=30,
    )
    # Automatic recovery after backlog/deploy, not a manual bulk download.
    # Actor's completed-session marker makes successful sessions a cheap skip.
    _register(scheduler, enqueue_official_closes_once, "interval",
              job_id="official_closes_recovery", hours=1)
    # Backfill profundo (2 anos) acotado: 25 companias/dia, escalonadas, fuera
    # de la ventana de los cierres oficiales (22:30 UTC).
    # Composicion final del deploy: el backfill profundo Yahoo queda OFF por
    # defecto (riesgo ToS pendiente de decision de Nico). Activar con
    # CAVAAI_ENABLE_DEEP_PRICE_BACKFILL=1.
    if os.getenv("CAVAAI_ENABLE_DEEP_PRICE_BACKFILL") == "1":
        _register(
            scheduler,
            enqueue_deep_price_backfills_once,
            "cron",
            job_id="deep_price_backfill_daily",
            hour=3,
            minute=10,
        )
    # Senales DCA por niveles (watchlist + cartera): tras los cierres oficiales
    # de las 22:30 UTC, para evaluar con el cierre del dia ya asentado.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, evaluate_dca_signals),
        "cron",
        job_id="dca_signals_daily",
        day_of_week="mon-fri",
        hour=23,
        minute=15,
    )
    # Pasada premercado: a las 12:30 UTC son las 07:30-08:30 ET (premercado US
    # todo el año) y sesion regular en Europa: el nivel oficial incorpora el
    # precio actual etiquetado. La confirmacion con el cierre sigue siendo la
    # pasada de las 23:15 UTC (actor y coalescencia separados).
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, evaluate_dca_signals_live),
        "cron",
        job_id="dca_signals_premarket",
        day_of_week="mon-fri",
        hour=12,
        minute=30,
    )
    # Fechas de resultados (cartera + watchlist): dos veces al dia, las fechas
    # cambian poco. Misma cadencia para todos los tenants.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, refresh_earnings_calendar),
        "cron",
        job_id="earnings_dates_refresh",
        hour="4,16",
        minute=20,
    )
    # Avisos de proximos resultados (7 / 1 / 0 dias antes): una vez al dia por
    # la manana, tras el refresco de fechas de las 4:20. Lee solo la BD.
    _register(
        scheduler,
        partial(enqueue_for_all_tenants, dispatch_earnings_reminders),
        "cron",
        job_id="earnings_reminders_daily",
        hour=7,
        minute=5,
        jitter=600,
    )
    # Retencion de datos personales: opt-in explicito. Encendido por defecto
    # seria un borrado silencioso en el primer deploy; el operador activa
    # RETENTION_JOB_ENABLED y decide cuando salir de RETENTION_DRY_RUN.
    # Briefings de sesión. Apagado por defecto: sin el flag este job no existe
    # y el arranque no cambia. Con SESSION_BRIEFINGS_ENABLED el tick de 15 min
    # deja que el calendario (festivos y medios días) decida la ranura.
    if get_settings().session_briefings_enabled:
        _register(
            scheduler,
            partial(enqueue_for_all_tenants, dispatch_session_briefings),
            "interval",
            job_id="session_briefings",
            minutes=15,
        )
    if get_settings().retention_job_enabled:
        _register(
            scheduler,
            run_retention,
            "cron",
            job_id="privacy_retention",
            hour=4,
            minute=35,
            jitter=600,
        )
    return scheduler


def _install_termination_handlers(scheduler) -> None:
    """SIGTERM/SIGINT -> apagado limpio e inmediato (exit 0).

    El contenedor del scheduler corre ``python -m app.workers.scheduler``
    como PID 1 y sin handler el kernel ignora las senales con accion por
    defecto para PID 1: ``docker stop`` (swap de despliegue) esperaba los
    10 s de gracia y acababa en SIGKILL (exit 137 en cada swap medido el
    2026-12-15, OOMKilled=false). Con handler, el swap drena en <1 s y el
    proceso sale con 0; los jobs en curso son encolados (Dramatiq), no se
    pierde trabajo por no esperarlos aqui.
    """

    def _terminate(signum, _frame) -> None:
        logging.getLogger(__name__).info("Senal %s recibida: apagando scheduler", signum)
        try:
            scheduler.shutdown(wait=False)
        except Exception:  # noqa: BLE001 - salir limpio aunque ya este parado
            pass
        raise SystemExit(0)

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, _terminate)
        except (ValueError, OSError):  # hilo no principal / plataforma sin senal
            pass



# --- Singleton: un solo scheduler dispara ---------------------------------
# Nada en codigo impedia dos schedulers a la vez (solape viejo/nuevo en un
# deploy, replica accidental, WORKERS_ENABLED=true en el backend ademas del
# contenedor dedicado): cada tick se encolaba dos veces y solo lo absorbian
# los actores con politica de coalescencia. Lease en Redis con renovacion:
# quien no lo tiene espera en standby (no dispara nada) y si el titular
# muere, el lease caduca y el standby toma el relevo solo. Redis caido es
# fail-open (se arranca igual, con aviso): sin Redis tampoco hay broker al
# que encolar, y frenar el scheduler solo alargaria la caida.
SINGLETON_KEY = "scheduler:singleton"
SINGLETON_TTL_SECONDS = 90
SINGLETON_RENEW_SECONDS = 30
SINGLETON_STANDBY_POLL_SECONDS = 15

_RENEW_LUA = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then"
    " return redis.call('expire', KEYS[1], ARGV[2]) else return 0 end"
)
_RELEASE_LUA = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then"
    " return redis.call('del', KEYS[1]) else return 0 end"
)


def _singleton_client(redis_url: str):
    """Cliente Redis del lease (mismo patron que scheduler_heartbeat)."""
    import redis as _redis

    from app.core.redis_retry import no_retry

    return _redis.from_url(
        redis_url, socket_connect_timeout=2, socket_timeout=2, retry=no_retry()
    )


class _SingletonLease:
    """Lease renovable; ``lost`` se activa si otro proceso toma el relevo."""

    def __init__(self, client, token: str) -> None:
        self._client = client
        self._token = token
        self.lost = False
        self._stop = None
        self._thread = None

    def renew_once(self) -> bool:
        """True si seguimos siendo titulares; False si el lease es de otro."""
        try:
            ok = bool(
                self._client.eval(
                    _RENEW_LUA, 1, SINGLETON_KEY, self._token, SINGLETON_TTL_SECONDS
                )
            )
        except Exception:  # noqa: BLE001 - Redis caido: fail-open, se reintenta
            logger.warning("scheduler singleton: renovacion fallida", exc_info=True)
            return True
        if not ok:
            self.lost = True
        return ok

    def start_renewal(self, on_lost) -> None:
        import threading

        self._stop = threading.Event()

        def _loop() -> None:
            while not self._stop.wait(SINGLETON_RENEW_SECONDS):
                if not self.renew_once():
                    logger.error(
                        "scheduler singleton: lease perdido, otro scheduler "
                        "dispara; este se apaga para no duplicar ticks"
                    )
                    on_lost()
                    return

        self._thread = threading.Thread(
            target=_loop, name="scheduler-singleton-renew", daemon=True
        )
        self._thread.start()

    def release(self) -> None:
        if self._stop is not None:
            self._stop.set()
        try:
            self._client.eval(_RELEASE_LUA, 1, SINGLETON_KEY, self._token)
        except Exception:  # noqa: BLE001 - caduca solo por TTL
            pass


def _acquire_singleton_lease(client=None, *, sleep=None) -> _SingletonLease | None:
    """Espera en standby hasta ser el unico scheduler; None = fail-open."""
    import time
    import uuid

    if client is None:
        try:
            client = _singleton_client(get_settings().redis_url)
        except Exception:  # noqa: BLE001 - fail-open documentado arriba
            logger.warning(
                "scheduler singleton: sin cliente Redis, arranco sin lease",
                exc_info=True,
            )
            return None
    token = uuid.uuid4().hex
    wait = sleep or time.sleep
    while True:
        try:
            claimed = bool(
                client.set(SINGLETON_KEY, token, nx=True, ex=SINGLETON_TTL_SECONDS)
            )
        except Exception:  # noqa: BLE001 - fail-open documentado arriba
            logger.warning(
                "scheduler singleton: Redis no responde, arranco sin lease",
                exc_info=True,
            )
            return None
        if claimed:
            logger.info("scheduler singleton: lease adquirido, este proceso dispara")
            return _SingletonLease(client, token)
        logger.warning(
            "scheduler singleton: otro scheduler tiene el lease; standby "
            "(sin disparar) y reintento en %ss",
            SINGLETON_STANDBY_POLL_SECONDS,
        )
        wait(SINGLETON_STANDBY_POLL_SECONDS)


def main() -> None:
    # Sin basicConfig el contenedor era mudo (0 lineas en produccion el
    # 2026-12-15): ni catch-ups ni jobs perdidos dejaban rastro visible.
    logging.basicConfig(
        level=logging.INFO,
        format="[%(asctime)s] [%(name)s] [%(levelname)s] %(message)s",
    )
    # El lease solo donde puede haber dos schedulers (produccion/staging);
    # en local/test hay un proceso y esperar en standby solo colgaria tests.
    lease = None
    if get_settings().app_env.lower() not in {"local", "test", "ci", "dev", "development"}:
        lease = _acquire_singleton_lease()
    scheduler = build_scheduler(background=False)
    _install_termination_handlers(scheduler)
    if lease is not None:
        lease.start_renewal(on_lost=lambda: scheduler.shutdown(wait=False))
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        try:
            scheduler.shutdown(wait=False)
        except Exception:  # noqa: BLE001 - el handler ya lo apago
            pass
    finally:
        if lease is not None:
            lease.release()


if __name__ == "__main__":
    main()
