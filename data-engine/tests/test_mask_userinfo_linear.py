"""mask_userinfo: enmascarado lineal de esquema://usuario:clave@host (sustituye a la regex cuadratica)."""

from __future__ import annotations

import random
import re
import time

import pytest

from app.core.errors import redact_secrets
from app.core.log_redaction import REDACTED, mask_userinfo, redact


def keep(text: str) -> str:
    return mask_userinfo(text, keep_user=True, redacted="REDACTED")


def drop(text: str) -> str:
    return mask_userinfo(text, keep_user=False, redacted=REDACTED)


@pytest.mark.parametrize(
    ("text", "kept", "dropped"),
    [
        ("redis://:clave@host:6379/0", "redis://:REDACTED@host:6379/0", "redis://[REDACTED]@host:6379/0"),
        ("postgres://app:pw@db/x", "postgres://app:REDACTED@db/x", "postgres://[REDACTED]@db/x"),
        (
            "a ftp://us:p1@h b http://c:d@e",
            "a ftp://us:REDACTED@h b http://c:REDACTED@e",
            "a ftp://[REDACTED]@h b http://[REDACTED]@e",
        ),
        ("x://u:p@h x://v:q@h", "x://u:REDACTED@h x://v:REDACTED@h", "x://[REDACTED]@h x://[REDACTED]@h"),
        ("amqp+ssl://u:p@h", "amqp+ssl://u:REDACTED@h", "amqp+ssl://[REDACTED]@h"),
    ],
)
def test_masks_password_keeping_or_dropping_user(text, kept, dropped):
    assert keep(text) == kept
    assert drop(text) == dropped


@pytest.mark.parametrize(
    "text",
    [
        "",
        "sin url",
        "no://creds@host",  # sin ':' tras el usuario
        "x://u:@h",  # clave vacia
        "x://u:p/@h",  # '/' corta el userinfo
        "x://u:p h@h",  # espacio corta el userinfo
        "x://u:p",  # sin '@'
        "://u:p@h",  # sin esquema
        "-://u:p@h",  # un esquema necesita una letra
        "1://u:p@h",
        "11ux://u:p@h",  # la letra no esta al inicio de palabra
        "x://",
        "_x://u:p@h",  # "_" es caracter de palabra: no hay inicio de palabra
        "x://a/b:pw@h",  # "/" en el usuario: es una ruta, no userinfo
        "x:/u:p@h",
    ],
)
def test_untouched_inputs(text):
    assert keep(text) == text
    assert drop(text) == text


def test_idempotent_and_userinfo_is_not_an_email():
    for fn in (keep, drop):
        once = fn("x://u:pw@db.example.com/p")
        assert fn(once) == once
    assert "pw" not in redact_secrets("x://u:pw@db.example.com/p")
    assert "pw" not in redact("x://u:pw@db.example.com/p")


def test_second_url_after_a_failed_candidate_is_still_masked():
    text = "x://sinclave@h y://u:pw@h"
    assert keep(text) == "x://sinclave@h y://u:REDACTED@h"


def test_adjacent_replacements_keep_the_text_between():
    text = "[x://a:1@h]|[y://b:2@h]|fin"
    assert keep(text) == "[x://a:REDACTED@h]|[y://b:REDACTED@h]|fin"


# Referencia: la regex antigua sin limites. Para entradas cortas ambas deben coincidir
# (mismo criterio de esquema: letra al inicio de palabra).
_OLD = re.compile(r"(?i)(\b[a-z][a-z0-9+.-]*://)[^/\s:@]*:[^/\s@]+@")
_OLD_KEEP = re.compile(r"(?i)(\b[a-z][a-z0-9+.-]*://[^/\s:@]*):([^@\s/]+)@")


def test_matches_the_old_regex_on_random_short_inputs():
    rng = random.Random(7)
    alphabet = ["x", "ab", "://", ":", "@", "/", " ", "u", "pw", "h", ".", "-", "1", "\n", "_", "é", "+"]
    for _ in range(4000):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 14)))
        assert keep(text) == _OLD_KEEP.sub(r"\1:REDACTED@", text), text
        assert drop(text) == _OLD.sub(lambda m: m.group(1) + REDACTED + "@", text), text


@pytest.mark.parametrize(
    "text",
    [
        "a." * 50_000 + "@b",
        "x://" + "a." * 50_000 + "@b",
        "x://" + "u" * 100_000 + ":" + "p" * 100_000 + "@h",
        "ab://" * 30_000,
        "x://u:" + "p:/" * 30_000,
        "x://" * 30_000,
        "x://u:" * 30_000,
    ],
)
def test_linear_time(text):
    started = time.perf_counter()
    keep(text)
    drop(text)
    assert time.perf_counter() - started < 1.0


@pytest.mark.parametrize("scheme", ["1-b", "1+b", "1.b", "X", "aB9", "a-b"])
def test_scheme_shapes_that_are_masked(scheme):
    assert keep(f"{scheme}://u:pw@h") == f"{scheme}://u:REDACTED@h"


def test_log_filter_drops_the_user_and_errors_keeps_it():
    assert redact("x://u:pw@h") == "x://[REDACTED]@h"
    assert redact_secrets("x://u:pw@h") == "x://u:REDACTED@h"
