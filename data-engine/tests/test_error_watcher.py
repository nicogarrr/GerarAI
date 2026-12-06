"""Vigilante de error_events: clasificacion, reglas, topes, reloj simulado y job (sin red)."""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import error_events as ee
from app.models.entities import Base, ErrorEvent, ErrorEventBucket, ErrorWatchState
from app.services import error_watcher as ew

VERSIONS = Path(__file__).parents[1] / "alembic/versions"
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
OWN_TB = 'Traceback (most recent call last):\n  File "/app/app/services/x.py", line 3, in f\n    y\nTypeError: boom'
LIB_TB = 'Traceback (most recent call last):\n  File "/usr/lib/site-packages/lib.py", line 3, in f\nTypeError: boom'


@pytest.fixture
def factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def cfg(**over):
    base = dict(
        error_watcher_enabled=True,
        error_watcher_autofix_enabled=False,
        telegram_enabled=True,
        telegram_bot_token="123:abc",
        telegram_chat_id="999",
        telegram_timeout_seconds=10.0,
        telegram_api_base_url="https://api.telegram.org",
    )
    base.update(over)
    return SimpleNamespace(**base)


class Sender:
    def __init__(self, outcome="delivered"):
        self.outcome, self.texts, self.timeouts = outcome, [], []

    def __call__(self, text, timeout=None):
        self.texts.append(text)
        self.timeouts.append(timeout)
        return self.outcome


def add(factory, sig="s1", *, component="back", status="nuevo", first=None, last=None, buckets=(), **over):
    values = dict(
        signature=sig,
        component=component,
        route="/api/x",
        error_type="TypeError",
        message="boom",
        traceback=OWN_TB if component != "front" else "at f (webpack-internal:///./components/a.tsx:1:1)",
        first_seen=first or NOW - timedelta(minutes=5),
        last_seen=last or NOW - timedelta(minutes=1),
        count=1,
        status=status,
    )
    values.update(over)
    with factory() as db:
        db.add(ErrorEvent(**values))
        for start, count in buckets:
            db.add(ErrorEventBucket(signature=sig, bucket_start=start, count=count))
        db.commit()


def run(factory, sender=None, now=NOW, settings=None, **kw):
    sender = sender if sender is not None else Sender()
    with factory() as db:
        result = ew.run_watcher(db, now=now, settings=settings or cfg(), send=sender, **kw)
    return result, sender


def row(factory, sig="s1"):
    with factory() as db:
        return db.scalar(select(ErrorEvent).where(ErrorEvent.signature == sig))


def add_now(factory, sig="s1"):
    """Fila reciente respecto al reloj real (el job usa datetime.now)."""
    real = datetime.now(UTC)
    add(factory, sig, first=real - timedelta(minutes=5), last=real - timedelta(minutes=1))


def ago(**kw):
    return NOW - timedelta(**kw)


# --- clasificacion ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kw", "expected"),
    [
        (dict(component="back", error_type="TypeError", traceback=OWN_TB), "LOGICA"),
        (dict(component="worker", error_type="KeyError", traceback=OWN_TB), "LOGICA"),
        (dict(component="back", error_type="AttributeError", traceback=OWN_TB), "LOGICA"),
        (dict(component="back", error_type="IndexError", traceback=OWN_TB), "LOGICA"),
        (dict(component="back", error_type="ZeroDivisionError", traceback=OWN_TB), "LOGICA"),
        (dict(component="back", error_type="ValidationError", traceback=OWN_TB), "LOGICA"),
        (dict(component="back", error_type="TypeError", traceback=LIB_TB), "NEGOCIO"),
        (dict(component="back", error_type="RuntimeError", traceback=OWN_TB), "NEGOCIO"),
        (
            dict(component="back", error_type="TypeError", traceback=OWN_TB, route="/api/alerts/rules"),
            "NEGOCIO",
        ),
        (
            dict(component="back", error_type="TypeError", traceback=OWN_TB, route="/api/portfolio/import"),
            "NEGOCIO",
        ),
        (
            dict(component="back", error_type="TypeError", traceback=OWN_TB, route="/api/send-digest"),
            "NEGOCIO",
        ),
        (dict(component="back", error_type="TypeError", traceback=OWN_TB, route="/api/payments"), "NEGOCIO"),
        (
            dict(component="back", error_type="TypeError", traceback=OWN_TB, message="quota exceeded"),
            "NEGOCIO",
        ),
        (dict(component="back", error_type="TypeError", traceback=OWN_TB, message="bad price"), "NEGOCIO"),
        (
            dict(
                component="back", error_type="TypeError", traceback=OWN_TB, message="provider said status 403"
            ),
            "NEGOCIO",
        ),
        (dict(component="back", error_type="TypeError", traceback="", message=""), "NEGOCIO"),
        (
            dict(component="front", error_type="TypeError", traceback="at f (./components/a.tsx:1:1)"),
            "LOGICA",
        ),
        (dict(component="front", error_type="ReferenceError", traceback="at f (./hooks/a.ts:1:1)"), "LOGICA"),
        (dict(component="front", error_type="RangeError", traceback="at f (./lib/a.ts:1:1)"), "LOGICA"),
        (
            dict(
                component="front",
                error_type="TypeError",
                traceback="at f (./node_modules/react/components/x.js:1)",
            ),
            "NEGOCIO",
        ),
        (dict(component="front", error_type="Error", traceback="at f (./components/a.tsx:1:1)"), "NEGOCIO"),
        (dict(component="back", error_type="ReadTimeout", traceback=OWN_TB), None),
        (dict(component="back", error_type="ConnectError", traceback=OWN_TB), None),
        (
            dict(component="back", error_type="RuntimeError", traceback="in upstream_network_error_handler"),
            None,
        ),
        (
            dict(
                component="back",
                error_type="HTTPStatusError",
                traceback=OWN_TB,
                message="429 Too Many Requests",
            ),
            None,
        ),
    ],
)
def test_classify(kw, expected):
    base = dict(component="back", route="/api/x", error_type="X", message="boom", traceback="")
    base.update(kw)
    assert ew.classify(**base) == expected


def test_classify_none_route_and_message_markers():
    assert (
        ew.classify(component="back", route=None, error_type="TypeError", message="m", traceback=OWN_TB)
        == "LOGICA"
    )
    assert (
        ew.classify(component="back", route="/ALERTS", error_type="TypeError", message="m", traceback=OWN_TB)
        == "NEGOCIO"
    )
    assert ew.is_external_provider_error("X", "m", "upstream_network_error_handler")
    assert ew.is_external_provider_error("X", "upstream_network_error_handler", "")
    assert not ew.is_external_provider_error("X", "error 4290", "")


WORKER_TB = (
    'Traceback (most recent call last):\n'
    '  File "/app/app/workers/dramatiq_app.py", line 4930, in refresh_macro_news\n'
    '    service.ingest_news_result(db, result)\n'
    '  File "/usr/lib/site-packages/psycopg/cursor.py", line 100, in execute\n'
    'psycopg.errors.IdleInTransactionSessionTimeout: terminating connection due to idle-in-transaction timeout'
)
# Como queda en error_events: recortado, solo frames de librerias.
TRUNCATED_TB = (
    'Traceback (most recent call last):\n'
    '  File "/usr/lib/site-packages/sqlalchemy/engine/base.py", line 1964, in _exec_single_context\n'
    '  File "/usr/lib/site-packages/psycopg/cursor.py", line 100, in execute\n'
    'psycopg.errors.IdleInTransactionSessionTimeout: terminating connection due to idle-in-transaction timeout'
)
EV5007_MSG = (
    "terminating connection due to idle-in-transaction timeout "
    "INSERT INTO documents (company_id, title, source_type, source_url, storage_uri, publ"
)


def test_classify_ev5007_real_truncated_traceback_is_logica():
    for error_type in ("IdleInTransactionSessionTimeout", "InternalError"):
        assert (
            ew.classify(
                component="worker",
                route="actor:refresh_macro_news",
                error_type=error_type,
                message=EV5007_MSG,
                traceback=TRUNCATED_TB,
            )
            == "LOGICA"
        )


def test_classify_txn_lifecycle_with_own_frame_beats_negocio_words():
    assert (
        ew.classify(
            component="worker",
            route="send_digest",
            error_type="InternalError",
            message="idle-in-transaction timeout, provider cost insert",
            traceback=WORKER_TB,
        )
        == "LOGICA"
    )


def test_classify_txn_lifecycle_contrasts_stay_negocio_or_silent():
    actor = dict(component="worker", route="actor:refresh_macro_news", traceback=TRUNCATED_TB)
    assert ew.classify(**actor, error_type="InternalError", message="disk full") == "NEGOCIO"
    assert ew.classify(**actor, error_type="InternalError", message="connection refused") == "NEGOCIO"
    assert ew.classify(**actor, error_type="OperationalError", message=EV5007_MSG) == "NEGOCIO"
    assert ew.classify(**actor, error_type="ReadTimeout", message=EV5007_MSG) is None
    # sin ser actor ni tener frame propio: no hay defecto atribuible
    assert (
        ew.classify(
            component="worker",
            route="/api/x",
            error_type="InternalError",
            message=EV5007_MSG,
            traceback=TRUNCATED_TB,
        )
        == "NEGOCIO"
    )
    assert (
        ew.classify(
            component="front",
            route="actor:x",
            error_type="InternalError",
            message=EV5007_MSG,
            traceback="at f (./components/a.tsx:1:1)",
        )
        == "NEGOCIO"
    )


_ACTOR = dict(component="worker", route="actor:x", traceback=TRUNCATED_TB)


@pytest.mark.parametrize(
    ("error_type", "message"),
    [
        ("InternalError", "terminating connection due to idle-in-transaction timeout"),
        ("InFailedSqlTransaction", "current transaction is aborted, commands ignored until end of transaction block"),
        ("PendingRollbackError", "Can't reconnect until invalid transaction is rolled back (pending rollback)"),
        ("InvalidRequestError", "This Session's transaction has been rolled back due to a previous exception during flush"),
        ("IdleInTransactionSessionTimeout", "cualquier mensaje"),
    ],
)
def test_classify_each_txn_lifecycle_type_and_phrase_is_logica(error_type, message):
    assert ew.classify(**_ACTOR, error_type=error_type, message=message) == "LOGICA"


@pytest.mark.parametrize(
    "message",
    [
        "terminating connection due to idle-in-transaction timeout",
        "current transaction is aborted, commands ignored until end of transaction block",
        "Can't reconnect until invalid transaction is rolled back (pending rollback)",
        "This Session's transaction has been rolled back due to a previous exception during flush",
    ],
)
def test_classify_txn_phrase_with_unlisted_type_stays_negocio(message):
    assert ew.classify(**_ACTOR, error_type="RuntimeError", message=message) == "NEGOCIO"


def test_classify_admin_shutdown_and_connection_drops_stay_negocio():
    for message in (
        "terminating connection due to administrator command",
        "server closed the connection unexpectedly",
        "connection was terminated",
        "connection refused",
    ):
        assert ew.classify(**_ACTOR, error_type="InternalError", message=message) == "NEGOCIO"


def test_actor_route_only_counts_as_own_code_in_worker_component():
    assert (
        ew.classify(
            component="back",
            route="actor:x",
            error_type="IdleInTransactionSessionTimeout",
            message=EV5007_MSG,
            traceback=TRUNCATED_TB,
        )
        == "NEGOCIO"
    )
    assert ew._is_own_code("worker", "actor:x", "") is True
    assert ew._is_own_code("worker", "/api/x", "") is False
    assert ew._is_own_code("back", "actor:x", "") is False
    assert ew._is_own_code("back", None, WORKER_TB) is True


# --- reglas ---------------------------------------------------------------------------------


def test_new_back_and_worker_signatures_alert_once(factory):
    add(factory, "b", component="back")
    add(factory, "w", component="worker")
    result, sender = run(factory)
    assert result["sent"] == 2 and len(sender.texts) == 2
    assert row(factory, "b").last_notified_at is not None
    result, sender = run(factory, now=NOW + timedelta(minutes=5))
    assert result["sent"] == 0 and sender.texts == []


def test_new_signature_window_is_one_hour(factory):
    add(factory, "in", first=ago(minutes=59), last=ago(minutes=1))
    add(factory, "out", first=ago(minutes=61), last=ago(minutes=1))
    result, sender = run(factory)
    assert result["sent"] == 1 and "EV-1 " in sender.texts[0]


def test_front_needs_three_in_ten_minutes(factory):
    add(factory, "two", component="front", buckets=[(ago(minutes=5), 2)])
    add(factory, "three", component="front", buckets=[(ago(minutes=5), 3)])
    add(factory, "old", component="front", buckets=[(ago(minutes=11), 3)])
    result, sender = run(factory)
    assert result["sent"] == 1 and "EV-2 " in sender.texts[0]
    assert row(factory, "two").last_notified_at is None


def test_front_window_edge_is_ten_minutes(factory):
    add(factory, "edge", component="front", buckets=[(ago(minutes=10), 3)])
    add(factory, "past", component="front", buckets=[(ago(minutes=10, seconds=1), 3)])
    result, sender = run(factory)
    assert result["sent"] == 1 and "EV-1 " in sender.texts[0]


def test_regression_alerts_with_label_and_once(factory):
    add(factory, status="reabierto", first=ago(days=3), resolved_at=ago(hours=2))
    result, sender = run(factory)
    assert result["sent"] == 1 and sender.texts[0].startswith("[REGRESION] EV-1 ")
    result, sender = run(factory, now=NOW + timedelta(hours=7))
    assert result["sent"] == 0


def test_regression_after_a_prior_alert_waits_six_hours_boundary(factory):
    add(
        factory,
        status="reabierto",
        first=ago(days=3),
        last_notified_at=ago(hours=5, minutes=59),
        resolved_at=ago(hours=5),
    )
    result, _ = run(factory)
    assert result["sent"] == 0
    result, sender = run(factory, now=NOW + timedelta(minutes=1))
    assert result["sent"] == 1 and sender.texts[0].startswith("[REGRESION]")


def test_regression_not_repeated_when_notified_after_resolution(factory):
    add(
        factory,
        status="reabierto",
        first=ago(days=3),
        last_notified_at=ago(hours=7),
        resolved_at=ago(hours=9),
    )
    result, _ = run(factory)
    assert result["sent"] == 0


def test_regression_without_resolved_at_and_already_notified_is_quiet(factory):
    add(factory, status="reabierto", first=ago(days=3), last_notified_at=ago(hours=7))
    result, _ = run(factory)
    assert result["sent"] == 0


@pytest.mark.parametrize("status", ["en_curso", "ignorado", "resuelto"])
def test_other_statuses_never_alert(factory, status):
    add(factory, status=status, buckets=[(ago(minutes=5), 50)])
    result, sender = run(factory)
    assert result["sent"] == 0 and sender.texts == []


def test_external_provider_errors_never_alert(factory):
    add(factory, "ext", error_type="ReadTimeout", buckets=[(ago(minutes=5), 50)])
    add(factory, "up", message="x", traceback="upstream_network_error_handler")
    add(factory, "r429", message="HTTP 429 from provider")
    result, _ = run(factory)
    assert result["sent"] == 0


@pytest.mark.parametrize(
    ("hour_count", "baseline", "alert"),
    [
        (9, 0, False),
        (10, 0, True),
        (10, 48, True),
        (10, 51, False),
        (50, 240, True),
        (49, 240, False),
    ],
)
def test_spike_thresholds_10_per_hour_and_5x_mean(factory, hour_count, baseline, alert):
    buckets = [(ago(minutes=30), hour_count)]
    if baseline:
        buckets.append((ago(hours=5), baseline))
    # firma vieja ya avisada hace 7 h: solo el repunte puede avisar
    add(factory, first=ago(days=2), last_notified_at=ago(hours=7), buckets=buckets)
    result, sender = run(factory)
    assert (result["sent"] == 1) is alert
    if alert:
        assert "REPUNTE" in sender.texts[0] and f"{hour_count} en 1 h" in sender.texts[0]


def test_spike_uses_buckets_not_the_error_events_count(factory):
    # PR2 escribe como mucho 1 vez por firma y minuto: error_events.count es una cota minima.
    add(factory, first=ago(days=2), count=1, last_notified_at=ago(hours=7), buckets=[(ago(minutes=3), 10)])
    result, _ = run(factory)
    assert result["sent"] == 1
    add(
        factory,
        "big",
        first=ago(days=2),
        count=10_000,
        last_notified_at=ago(hours=7),
        buckets=[(ago(minutes=3), 9)],
    )
    result, _ = run(factory, now=NOW + timedelta(minutes=5))
    assert result["sent"] == 0


def test_baseline_window_excludes_the_last_hour_and_older_than_25_hours(factory):
    add(
        factory,
        first=ago(days=2),
        last_notified_at=ago(hours=7),
        buckets=[
            (ago(minutes=30), 10),
            (ago(minutes=59), 400),  # ultima hora: no es linea base
            (ago(hours=25, minutes=1), 400),  # fuera de las 24 h previas
        ],
    )
    result, _ = run(factory)
    assert result["sent"] == 1


def test_spike_ignores_six_hour_cooldown_but_not_the_hourly_one(factory):
    add(factory, first=ago(days=2), last_notified_at=ago(minutes=59), buckets=[(ago(minutes=3), 12)])
    result, _ = run(factory)
    assert result["sent"] == 0
    result, sender = run(factory, now=NOW + timedelta(minutes=1))
    assert result["sent"] == 1 and "REPUNTE" in sender.texts[0]
    add(factory, "two", first=ago(days=2), last_notified_at=ago(hours=2), buckets=[(ago(minutes=3), 12)])
    result, _ = run(factory, now=NOW + timedelta(minutes=2))
    assert result["sent"] == 1


def test_spike_hour_window_edge(factory):
    add(factory, "in", first=ago(days=2), buckets=[(ago(hours=1), 10)])
    add(factory, "out", first=ago(days=2), buckets=[(ago(hours=1, seconds=1), 10)])
    result, sender = run(factory)
    assert result["sent"] == 1 and "EV-1 " in sender.texts[0]


def test_new_signature_alerted_within_six_hours_is_skipped(factory):
    add(factory, last_notified_at=ago(hours=5, minutes=59))
    result, _ = run(factory)
    assert result["sent"] == 0


# --- topes ------------------------------------------------------------------------------------


def test_daily_cap_is_ten_then_one_summary_per_hour(factory):
    for i in range(13):
        add(factory, f"s{i}", last=ago(minutes=i))
    result, sender = run(factory)
    assert result["sent"] == 10 and result["suppressed"] == 3 and result["summary"] == 3
    assert len(sender.texts) == 11
    assert sender.texts[-1].startswith("3 firmas mas")
    assert all(r.last_notified_at is not None for r in [row(factory, f"s{i}") for i in range(13)])
    for i in range(13, 15):
        add(factory, f"s{i}", first=ago(minutes=-5), last=ago(minutes=-5))
    later = NOW + timedelta(minutes=30)
    result, sender = run(factory, now=later)
    assert result["sent"] == 0 and result["suppressed"] == 2 and "summary" not in result
    assert sender.texts == []
    result, sender = run(factory, now=NOW + timedelta(hours=1))
    assert result["summary"] == 2 and sender.texts == [
        "2 firmas mas sin aviso individual (tope de 10 avisos al dia). Revisa error_events."
    ]


def test_exactly_ten_alerts_do_not_trigger_a_summary(factory):
    for i in range(10):
        add(factory, f"s{i}")
    result, sender = run(factory)
    assert result["sent"] == 10 and result["suppressed"] == 0 and len(sender.texts) == 10


def test_cap_resets_the_next_madrid_day(factory):
    for i in range(10):
        add(factory, f"s{i}")
    run(factory)
    tomorrow = NOW + timedelta(days=1)
    add(factory, "next", first=tomorrow - timedelta(minutes=5), last=tomorrow - timedelta(minutes=1))
    result, _ = run(factory, now=tomorrow)
    assert result["sent"] == 1 and result["suppressed"] == 0


def test_cap_day_boundary_uses_madrid_midnight(factory):
    late = datetime(2026, 12, 5, 22, 30, tzinfo=UTC)  # 23:30 Madrid
    for i in range(10):
        add(factory, f"s{i}", first=late - timedelta(minutes=5), last=late - timedelta(minutes=1))
    run(factory, now=late)
    after = datetime(2026, 12, 5, 23, 30, tzinfo=UTC)  # 00:30 Madrid del dia siguiente
    add(factory, "x", first=after - timedelta(minutes=5), last=after - timedelta(minutes=1))
    result, _ = run(factory, now=after)
    assert result["sent"] == 1


def test_priority_regression_then_spike_then_new(factory):
    add(factory, "n", last=ago(minutes=1))
    add(factory, "r", status="reabierto", first=ago(days=3), last=ago(minutes=10))
    add(
        factory,
        "p",
        first=ago(days=3),
        last=ago(minutes=5),
        last_notified_at=ago(hours=7),
        buckets=[(ago(minutes=3), 12)],
    )
    _, sender = run(factory)
    assert [t.split(" ")[0] for t in sender.texts] == ["[REGRESION]", "[LOGICA]", "[LOGICA]"]
    assert "REPUNTE" in sender.texts[1]


# --- fallo de Telegram -----------------------------------------------------------------------


def test_send_failure_leaves_the_row_untouched_and_retries(factory):
    add(factory)
    result, sender = run(factory, Sender("failed"))
    assert result["failed"] == 1 and result["sent"] == 0
    r = row(factory)
    assert r.last_notified_at is None and r.status == "nuevo"
    result, sender = run(factory, Sender(), now=NOW + timedelta(minutes=5))
    assert result["sent"] == 1 and row(factory).last_notified_at is not None


def test_retries_stop_after_three_failures(factory):
    add(factory)
    for minutes in (0, 5, 10):
        _, sender = run(factory, Sender("failed"), now=NOW + timedelta(minutes=minutes))
        assert len(sender.texts) == 1
    _, sender = run(factory, Sender("failed"), now=NOW + timedelta(minutes=15))
    assert sender.texts == []
    with factory() as db:
        assert db.get(ErrorWatchState, "fail:1").value == "3"


def test_failure_does_not_consume_the_daily_quota(factory):
    add(factory)
    run(factory, Sender("failed"))
    with factory() as db:
        assert db.get(ErrorWatchState, "sent:2026-12-05") is None


def test_failed_summary_keeps_pending_for_next_cycle(factory):
    for i in range(11):
        add(factory, f"s{i}")

    class FailSummary(Sender):
        def __call__(self, text, timeout=None):
            self.texts.append(text)
            return "failed" if text.startswith("1 firmas") else "delivered"

    result, _ = run(factory, FailSummary())
    assert result["sent"] == 10 and "summary" not in result
    result, sender = run(factory, Sender(), now=NOW + timedelta(minutes=5))
    assert result["summary"] == 1 and sender.texts[0].startswith("1 firmas mas")


# --- autoarreglo / flags -----------------------------------------------------------------------


def test_autofix_off_keeps_status_nuevo(factory):
    add(factory)
    run(factory)
    assert row(factory).status == "nuevo"


def test_autofix_on_queues_only_new_logica(factory):
    add(factory, "logica")
    add(factory, "negocio", error_type="RuntimeError")
    add(factory, "reg", status="reabierto", first=ago(days=3))
    add(factory, "spike", first=ago(days=3), last_notified_at=ago(hours=7), buckets=[(ago(minutes=3), 12)])
    result, _ = run(factory, settings=cfg(error_watcher_autofix_enabled=True))
    assert result["sent"] == 4
    assert row(factory, "logica").status == "en_curso"
    assert row(factory, "negocio").status == "nuevo"
    assert row(factory, "reg").status == "reabierto"
    assert row(factory, "spike").status == "nuevo"


def test_disabled_flag_does_nothing(factory):
    add(factory)
    result, sender = run(factory, settings=cfg(error_watcher_enabled=False))
    assert result == {"status": "disabled"} and sender.texts == []


@pytest.mark.parametrize("missing", ["telegram_enabled", "telegram_bot_token", "telegram_chat_id"])
def test_unconfigured_telegram_sends_nothing_and_changes_nothing(factory, missing, caplog):
    add(factory)
    result, sender = run(factory, settings=cfg(**{missing: None}))
    assert result == {"status": "not_configured"} and sender.texts == []
    assert row(factory).last_notified_at is None
    assert "sin configurar" in caplog.text


def test_flags_are_off_by_default():
    from app.core.config import Settings

    fields = Settings.model_fields
    assert fields["error_watcher_enabled"].default is False
    assert fields["error_watcher_autofix_enabled"].default is False


# --- plazo, purga, texto ---------------------------------------------------------------------


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class SlowSender(Sender):
    """Cada envio hace avanzar el reloj ``step`` segundos."""

    def __init__(self, clock, step):
        super().__init__()
        self.clock, self.step = clock, step

    def __call__(self, text, timeout=None):
        out = super().__call__(text, timeout)
        self.clock.t += self.step
        return out


def test_deadline_stops_after_the_send_that_exhausts_the_time(factory):
    for i in range(3):
        add(factory, f"s{i}")
    clock = Clock()
    result, sender = run(factory, SlowSender(clock, 31.0), monotonic=clock)
    assert result["timed_out"] is True and result["sent"] == 1 and len(sender.texts) == 1


def test_deadline_not_reached_sends_everything(factory):
    for i in range(3):
        add(factory, f"s{i}")
    clock = Clock()
    result, sender = run(factory, SlowSender(clock, 9.0), monotonic=clock)
    assert result["timed_out"] is False and result["sent"] == 3


def test_deadline_is_inclusive_at_zero_remaining(factory):
    for i in range(2):
        add(factory, f"s{i}")
    clock = Clock()
    result, _ = run(factory, SlowSender(clock, 30.0), monotonic=clock)
    assert result["timed_out"] is True and result["sent"] == 1


def test_send_timeout_is_bounded_by_remaining_time_and_the_configured_one(factory):
    for i in range(3):
        add(factory, f"s{i}")
    clock = Clock()
    _, sender = run(factory, SlowSender(clock, 25.0), monotonic=clock)
    assert sender.timeouts == [10.0, 5.0]


def test_send_timeout_never_below_one_second(factory):
    for i in range(2):
        add(factory, f"s{i}")
    clock = Clock()
    _, sender = run(factory, SlowSender(clock, 29.5), monotonic=clock)
    assert sender.timeouts == [10.0, 1.0]


def test_summary_is_skipped_when_time_is_up(factory):
    for i in range(11):
        add(factory, f"s{i}")
    clock = Clock()
    result, sender = run(factory, SlowSender(clock, 3.1), monotonic=clock)
    assert result["timed_out"] is True and "summary" not in result


def test_purge_removes_buckets_and_state_older_than_48_hours(factory):
    with factory() as db:
        db.add_all(
            [
                ErrorEventBucket(signature="a", bucket_start=ago(hours=48, minutes=1), count=1),
                ErrorEventBucket(signature="a", bucket_start=ago(hours=47, minutes=59), count=1),
                ErrorWatchState(key="old", value="1", updated_at=ago(hours=48, minutes=1)),
                ErrorWatchState(key="new", value="1", updated_at=ago(hours=47)),
            ]
        )
        db.commit()
    run(factory)
    with factory() as db:
        assert [b.bucket_start.replace(tzinfo=UTC) for b in db.scalars(select(ErrorEventBucket))] == [
            ago(hours=47, minutes=59)
        ]
        assert [s.key for s in db.scalars(select(ErrorWatchState))] == ["new"]


def test_message_text_is_redacted_bounded_and_has_no_traceback(factory):
    secret = "sk-" + "a" * 30
    add(
        factory,
        message=("token=" + secret + " " + "y" * 400),
        route="/api/x",
        traceback=OWN_TB + "\nSECRETTRACE",
        count=7,
        first=ago(minutes=30),
        last=ago(minutes=1),
    )
    _, sender = run(factory)
    text = sender.texts[0]
    assert text.startswith("[LOGICA] EV-1 | back | /api/x | TypeError | ")
    assert secret not in text and "SECRETTRACE" not in text and "Traceback" not in text
    assert "n=7" in text and "primera 2026-12-05 11:30Z" in text and "ultima 2026-12-05 11:59Z" in text
    message = text.split(" | ")[4]
    assert len(message) == 200 and message.endswith("...")


def test_short_message_is_kept_whole(factory):
    add(factory, message="a  b\nc", route=None)
    _, sender = run(factory)
    assert " | - | TypeError | a b c | " in sender.texts[0]


# --- cubos --------------------------------------------------------------------------------------


def test_record_error_event_counts_per_five_minute_bucket(factory):
    t0 = datetime(2026, 12, 5, 12, 2, 59, tzinfo=UTC)
    kw = dict(
        component="back",
        error_type="E",
        message="m",
        traceback_text="t",
        fingerprint=["f"],
        session_factory=factory,
    )
    assert ee.record_error_event(now=t0, **kw)
    assert ee.record_error_event(now=t0 + timedelta(minutes=2), **kw)  # 12:04:59 mismo cubo
    assert ee.record_error_event(now=t0 + timedelta(minutes=3), **kw)  # 12:05:59 cubo siguiente
    with factory() as db:
        got = [
            (b.bucket_start.replace(tzinfo=UTC), b.count)
            for b in db.scalars(select(ErrorEventBucket).order_by(ErrorEventBucket.bucket_start))
        ]
    assert got == [
        (datetime(2026, 12, 5, 12, 0, tzinfo=UTC), 2),
        (datetime(2026, 12, 5, 12, 5, tzinfo=UTC), 1),
    ]


def test_bucket_start_floors_to_five_minutes_in_utc():
    madrid = datetime(2026, 12, 5, 13, 7, 30, tzinfo=sa.func.now().type and UTC)
    assert ee.bucket_start(madrid) == datetime(2026, 12, 5, 13, 5, tzinfo=UTC)


def test_bucket_insert_race_falls_back_to_update(factory):
    t0 = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
    with factory() as db:
        calls = {"n": 0}
        real = db.execute

        def execute(statement, *a, **k):
            result = real(statement, *a, **k)
            if calls["n"] == 0 and "UPDATE error_event_buckets" in str(statement):
                calls["n"] = 1
                with factory() as other:
                    other.add(ErrorEventBucket(signature="s", bucket_start=t0, count=1))
                    other.commit()
            return result

        db.execute = execute
        ee._bump_bucket(db, "s", t0)
    with factory() as db:
        assert db.scalar(select(ErrorEventBucket.count)) == 2


# --- envio real (httpx falso) --------------------------------------------------------------------


class FakeHttpx:
    def __init__(self, fail=False):
        self.fail, self.calls = fail, []

    def __call__(self, timeout=None):
        outer = self

        class Client:
            def __enter__(self_inner):
                return self_inner

            def __exit__(self_inner, *a):
                return False

            def post(self_inner, url, json=None):
                outer.calls.append((url, json, timeout))
                if outer.fail:
                    raise RuntimeError("boom 123:abc")
                return SimpleNamespace(raise_for_status=lambda: None)

        return Client()


def test_send_telegram_posts_to_the_owner_chat_with_the_existing_bot():
    fake = FakeHttpx()
    with patch.object(ew.httpx, "Client", fake):
        assert ew.send_telegram(cfg(), "hola", timeout=3.0) == "delivered"
    assert fake.calls == [
        ("https://api.telegram.org/bot123:abc/sendMessage", {"chat_id": "999", "text": "hola"}, 3.0)
    ]


def test_send_telegram_default_timeout_and_failure_never_raises_nor_leaks_token(caplog):
    fake = FakeHttpx(fail=True)
    with patch.object(ew.httpx, "Client", fake):
        assert ew.send_telegram(cfg(telegram_timeout_seconds=7.0), "hola") == "failed"
    assert fake.calls[0][2] == 7.0
    assert "123:abc" not in caplog.text


def test_send_telegram_unconfigured_does_not_touch_the_network():
    with patch.object(ew.httpx, "Client", side_effect=AssertionError("red")):
        assert ew.send_telegram(cfg(telegram_chat_id=None), "x") == "not_configured"


def test_run_watcher_default_sender_uses_telegram(factory):
    add(factory)
    fake = FakeHttpx()
    with factory() as db, patch.object(ew.httpx, "Client", fake):
        result = ew.run_watcher(db, now=NOW, settings=cfg())
    assert result["sent"] == 1 and len(fake.calls) == 1


# --- job del planificador -------------------------------------------------------------------------


class FakeLock:
    def __init__(self, acquire=True, fail=False):
        self.acquire, self.fail, self.deleted, self.value, self.sets = acquire, fail, 0, None, []

    def set(self, key, token, nx=False, ex=None):
        self.sets.append((key, nx, ex))
        if self.fail:
            raise RuntimeError("redis down")
        if self.acquire:
            self.value = token
        return self.acquire

    def get(self, key):
        return self.value

    def delete(self, key):
        self.deleted += 1


@pytest.fixture(autouse=True)
def _reset_down(monkeypatch):
    monkeypatch.setattr(ew, "_last_down_alert", None)


def test_job_takes_and_releases_the_lock_and_runs(factory):
    add_now(factory)
    lock, sender = FakeLock(), Sender()
    result = ew.run_job(lock_client=lock, session_factory=factory, settings=cfg(), send=sender)
    assert result["sent"] == 1 and lock.sets == [("error_watcher:lock", True, 60)] and lock.deleted == 1


def test_job_skips_when_the_lock_is_held(factory):
    add(factory)
    lock, sender = FakeLock(acquire=False), Sender()
    assert ew.run_job(lock_client=lock, session_factory=factory, settings=cfg(), send=sender) == {
        "status": "locked"
    }
    assert sender.texts == [] and lock.deleted == 0


def test_job_does_not_delete_a_lock_taken_by_someone_else(factory):
    lock = FakeLock()
    ew.run_job(lock_client=lock, session_factory=factory, settings=cfg(), send=Sender())
    assert lock.deleted == 1
    lock2 = FakeLock()
    lock2.get = lambda key: "otro"
    ew.run_job(lock_client=lock2, session_factory=factory, settings=cfg(), send=Sender())
    assert lock2.deleted == 0


def test_job_with_bytes_token_releases(factory):
    lock = FakeLock()
    lock.get = lambda key: lock.value.encode()
    ew.run_job(lock_client=lock, session_factory=factory, settings=cfg(), send=Sender())
    assert lock.deleted == 1


def test_job_runs_without_lock_when_redis_fails(factory):
    add_now(factory)
    result = ew.run_job(
        lock_client=FakeLock(fail=True), session_factory=factory, settings=cfg(), send=Sender()
    )
    assert result["sent"] == 1


def test_job_disabled_does_nothing(factory):
    assert ew.run_job(
        lock_client=FakeLock(), session_factory=factory, settings=cfg(error_watcher_enabled=False)
    ) == {"status": "disabled"}


def test_job_without_injected_lock_uses_the_redis_helper(factory, monkeypatch):
    lock = FakeLock()
    monkeypatch.setattr("app.workers.dramatiq_app._redis_client", lambda: lock)
    ew.run_job(session_factory=factory, settings=cfg(), send=Sender())
    assert lock.sets


def test_job_survives_a_missing_redis_helper(factory, monkeypatch):
    def boom():
        raise RuntimeError("no redis")

    monkeypatch.setattr("app.workers.dramatiq_app._redis_client", boom)
    add_now(factory)
    assert ew.run_job(session_factory=factory, settings=cfg(), send=Sender())["sent"] == 1


def test_job_failure_alerts_watcher_down_once_per_hour_and_reraises(factory):
    def broken():
        raise RuntimeError("db down")

    sender = Sender()
    for expected in (1, 1):
        with pytest.raises(RuntimeError):
            ew.run_job(lock_client=FakeLock(), session_factory=broken, settings=cfg(), send=sender)
        assert len(sender.texts) == expected
    assert sender.texts == ["vigilante caido: RuntimeError en error_watcher"]


def test_watcher_down_alert_repeats_after_an_hour_and_retries_on_send_failure():
    t0 = NOW
    assert ew.alert_watcher_down(cfg(), ValueError("x"), now=t0, send=Sender("failed")) is False
    sender = Sender()
    assert ew.alert_watcher_down(cfg(), ValueError("x"), now=t0, send=sender) is True
    assert ew.alert_watcher_down(cfg(), ValueError("x"), now=t0 + timedelta(minutes=59), send=sender) is False
    assert ew.alert_watcher_down(cfg(), ValueError("x"), now=t0 + timedelta(minutes=60), send=sender) is True
    assert len(sender.texts) == 2


def test_watcher_down_default_sender_goes_through_telegram():
    fake = FakeHttpx()
    with patch.object(ew.httpx, "Client", fake):
        assert ew.alert_watcher_down(cfg(), ValueError("x"), now=NOW) is True
    assert "vigilante caido" in fake.calls[0][1]["text"]


# --- scheduler ---------------------------------------------------------------------------------------


def _jobs(enabled):
    from app.workers import scheduler as sched

    jobs = []

    class Fake:
        def add_job(self, func, trigger, id=None, **kw):
            jobs.append((id, trigger, kw, func))

        def add_listener(self, *a, **k):
            pass

    settings = sched.get_settings().model_copy(update={"error_watcher_enabled": enabled})
    with (
        patch.object(sched, "BlockingScheduler", return_value=Fake()),
        patch.object(sched, "tenant_contexts", return_value=[]),
        patch("app.workers.dramatiq_app._redis_client", return_value=None),
        patch.object(sched, "get_settings", return_value=settings),
    ):
        sched.build_scheduler()
    return {j[0]: j for j in jobs}


def test_scheduler_registers_the_watcher_only_when_the_flag_is_on():
    assert "error_watcher" not in _jobs(False)
    job = _jobs(True)["error_watcher"]
    assert job[1] == "interval" and job[2]["minutes"] == 5 and job[3] is ew.run_job
    assert 0 < job[2]["jitter"] <= 150


# --- migracion 0158 --------------------------------------------------------------------------------------


def _load(name):
    spec = importlib.util.spec_from_file_location(name, VERSIONS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migration_0158_up_down_maps_statuses_and_matches_models():
    mods = [_load(n) for n in ("0156_error_events", "0157_error_events_front_meta", "0158_error_watcher")]
    assert mods[2].down_revision == "0157_error_events_front_meta"
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        ops = Operations(MigrationContext.configure(conn))
        for m in mods:
            m.op = ops
            m.upgrade()
        insp = sa.inspect(conn)
        assert {t for t in insp.get_table_names()} >= {"error_event_buckets", "error_watch_state"}
        for table, model in (
            ("error_events", ErrorEvent),
            ("error_event_buckets", ErrorEventBucket),
            ("error_watch_state", ErrorWatchState),
        ):
            assert {c["name"]: c["nullable"] for c in insp.get_columns(table)} == {
                c.name: c.nullable for c in model.__table__.columns
            }
        for status in ("nuevo", "en_curso", "resuelto", "reabierto", "ignorado"):
            conn.execute(
                sa.text(
                    "insert into error_events (signature, component, error_type, status) values (:s,'back','E',:s)"
                ),
                {"s": status},
            )
        with pytest.raises(sa.exc.IntegrityError):
            conn.execute(
                sa.text(
                    "insert into error_events (signature, component, error_type, status) values ('z','back','E','otro')"
                )
            )
    with engine.begin() as conn:
        mods[2].op = Operations(MigrationContext.configure(conn))
        mods[2].downgrade()
        assert {r[0]: r[1] for r in conn.execute(sa.text("select signature, status from error_events"))} == {
            "nuevo": "nuevo",
            "en_curso": "en_curso",
            "resuelto": "resuelto",
            "reabierto": "nuevo",
            "ignorado": "resuelto",
        }
        assert "error_watch_state" not in sa.inspect(conn).get_table_names()
        with pytest.raises(sa.exc.IntegrityError):
            conn.execute(
                sa.text(
                    "insert into error_events (signature, component, error_type, status) values ('y','back','E','reabierto')"
                )
            )


def test_foreign_frames_are_not_own_code():
    tb = 'File "/opt/other/x.py", line 1\n  File "/usr/lib/dist-packages/y.py", line 2\nTypeError: x'
    assert (
        ew.classify(component="back", route="/x", error_type="TypeError", message="m", traceback=tb)
        == "NEGOCIO"
    )
    own = 'File "app/core/x.py", line 1\nTypeError: x'
    assert (
        ew.classify(component="back", route="/x", error_type="TypeError", message="m", traceback=own)
        == "LOGICA"
    )


def test_job_survives_a_failing_lock_release(factory):
    lock = FakeLock()

    def broken(key):
        raise RuntimeError("redis down")

    lock.get = broken
    assert (
        ew.run_job(lock_client=lock, session_factory=factory, settings=cfg(), send=Sender())["status"] == "ok"
    )


def test_new_signature_window_edge_is_inclusive_at_exactly_one_hour(factory):
    add(factory, "edge", first=ago(hours=1), last=ago(minutes=1))
    add(factory, "past", first=ago(hours=1, seconds=1), last=ago(minutes=1))
    result, sender = run(factory)
    assert result["sent"] == 1 and "EV-1 " in sender.texts[0]


def test_regression_notified_at_the_same_instant_as_resolved_is_not_repeated(factory):
    add(
        factory,
        status="reabierto",
        first=ago(days=3),
        last_notified_at=ago(hours=8),
        resolved_at=ago(hours=8),
    )
    result, _ = run(factory)
    assert result["sent"] == 0


def test_summary_is_not_sent_with_exactly_zero_time_left(factory):
    add(factory)
    with factory() as db:
        db.add(ErrorWatchState(key="summary_pending", value="2", updated_at=NOW))
        db.commit()
    clock = Clock()
    result, sender = run(factory, SlowSender(clock, 30.0), monotonic=clock)
    assert result["sent"] == 1 and "summary" not in result and len(sender.texts) == 1
