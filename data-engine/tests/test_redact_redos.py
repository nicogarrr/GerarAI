"""redact_secrets / redact: tiempo acotado con entradas adversariales (ReDoS) y limites."""

from __future__ import annotations

import time

import pytest

from app.core import error_events as ee
from app.core import error_reporting as er
from app.core.errors import MAX_REDACT_INPUT, redact_secrets
from app.core.log_redaction import redact

LIMIT_SECONDS = 2.0  # antes: ~16 s con 100 KB; ahora milisegundos

ADVERSARIAL = {
    "userinfo_dots": "a." * 50_000 + "@b",
    "scheme_long": "a" * 100_000,
    "scheme_with_url": "x://" + "a." * 50_000 + "@b",
    "user_colon_pwd": "x://" + "u" * 50_000 + ":" + "p" * 50_000 + "@h",
    "many_schemes": "ab://" * 20_000,
    "emails": "a@b.c " * 20_000,
}


@pytest.mark.parametrize("name", sorted(ADVERSARIAL))
@pytest.mark.parametrize("fn", [redact_secrets, redact], ids=["redact_secrets", "redact_logs"])
def test_adversarial_input_is_fast(name, fn):
    started = time.perf_counter()
    fn(ADVERSARIAL[name])
    assert time.perf_counter() - started < LIMIT_SECONDS


@pytest.mark.parametrize("fn", [redact_secrets, redact], ids=["redact_secrets", "redact_logs"])
def test_userinfo_password_is_still_masked_within_bounds(fn):
    assert "hunter2" not in fn("conexion fallida: postgres://app:hunter2@db.example.com/x")
    assert "hunter2" not in fn("redis://" + "u" * 128 + ":hunter2@host")
    assert "p" * 1024 not in fn("redis://u:" + "p" * 1024 + "@host")


def test_no_length_limits_on_scheme_user_or_password():
    for fn in (redact_secrets, redact):
        assert "pwA" not in fn("a" * 5000 + "://u:pwA@h")
        assert "pwU" not in fn("x://" + "u" * 5000 + ":pwU@h")
        assert "p" * 5000 not in fn("x://u:" + "p" * 5000 + "@h")


def test_event_writers_cap_the_input_before_redacting():
    huge = "a." * 50_000 + "@b"
    started = time.perf_counter()
    exc = RuntimeError(huge)
    event = er.build_event(exc, ref="r", method="GET", path="/x", environment="test")
    assert len(event["exception"]["values"][0]["value"]) <= 500
    assert len(event["extra"]["traceback"]) <= 8000
    assert time.perf_counter() - started < LIMIT_SECONDS


def test_error_events_values_are_capped_before_redaction(monkeypatch):
    seen: list[int] = []
    real = ee.redact_secrets

    def spy(text):
        seen.append(len(text))
        return real(text)

    monkeypatch.setattr(ee, "redact_secrets", spy)

    class Boom(Exception):
        pass

    def session_factory():
        raise Boom  # corta tras redactar; el registro lo traga

    ee.record_error_event(
        component="back",
        error_type="E",
        message="m" * (MAX_REDACT_INPUT * 2),
        traceback_text="t" * (MAX_REDACT_INPUT * 2),
        fingerprint=["f"],
        session_factory=session_factory,
    )
    assert seen == [MAX_REDACT_INPUT, MAX_REDACT_INPUT]


def test_traceback_cap_keeps_the_tail_and_message_cap_keeps_the_head(monkeypatch):
    captured = {}
    real = ee.redact_secrets
    monkeypatch.setattr(ee, "redact_secrets", lambda t: captured.setdefault(len(captured), t) and real(t))
    ee.record_error_event(
        component="back",
        error_type="E",
        message="CABEZA" + "m" * (MAX_REDACT_INPUT * 2),
        traceback_text="t" * (MAX_REDACT_INPUT * 2) + "COLA",
        fingerprint=["f"],
        session_factory=lambda: (_ for _ in ()).throw(RuntimeError()),
    )
    assert captured[0].startswith("CABEZA")
    assert captured[1].endswith("COLA")


def test_cap_is_64_kb():
    assert MAX_REDACT_INPUT == 65536


def test_build_event_caps_message_and_traceback_before_redacting(monkeypatch):
    seen: list[str] = []
    real = er.redact_secrets
    monkeypatch.setattr(er, "redact_secrets", lambda t: seen.append(t) or real(t))
    exc = RuntimeError("CABEZA" + "m" * (MAX_REDACT_INPUT * 2))
    er.build_event(exc, ref="r", method="GET", path="/x", environment="test")
    message_in, traceback_in = seen
    assert len(message_in) == MAX_REDACT_INPUT and message_in.startswith("CABEZA")
    assert len(traceback_in) == MAX_REDACT_INPUT  # el traceback incluye el mensaje largo
