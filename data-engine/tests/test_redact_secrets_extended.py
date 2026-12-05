"""redact_secrets (seguimiento de errores): cabeceras, Bearer, DSN sin usuario, JWT, AWS, emails."""

from __future__ import annotations

import pytest

from app.core.errors import redact_secrets

JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcDEF123_-xyz"


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("Authorization: Bearer abc123tok.en-x", "abc123tok"),
        ("fallo con Bearer abcdefghij12 en la peticion", "abcdefghij12"),
        ("Authorization=Basic dXNlcjpwdw==", "dXNlcjpwdw"),
        ("redis://:clave-secreta@host:6379/0", "clave-secreta"),
        ("redis://usuario:clave-secreta@host:6379/0", "clave-secreta"),
        ("apikey: valor-secreto-1", "valor-secreto-1"),
        ("API_KEY: valor-secreto-2", "valor-secreto-2"),
        (f"token roto {JWT} fin", "abcDEF123_-xyz"),
        (f"token roto {JWT} fin", "eyJzdWIiOiIxMjM0NTY3ODkwIn0"),
        ("clave AKIAIOSFODNN7EXAMPLE fin", "AKIAIOSFODNN7EXAMPLE"),
        ("clave ASIAIOSFODNN7EXAMPLE fin", "ASIAIOSFODNN7EXAMPLE"),
        ("Cookie: session=abc123; csrf=def456", "abc123"),
        ("Cookie: session=abc123; csrf=def456", "def456"),
        ("Set-Cookie: sid=zzz999; Path=/; HttpOnly", "zzz999"),
        ("x-cavaai-signature: deadbeef0123", "deadbeef0123"),
        ("{'x-cavaai-signature': 'deadbeef0123'}", "deadbeef0123"),
        ("usuario juan.perez@example.com no encontrado", "juan.perez"),
    ],
)
def test_secret_is_masked(text: str, secret: str) -> None:
    out = redact_secrets(text)
    assert secret not in out
    assert redact_secrets(out) == out  # idempotente


@pytest.mark.parametrize(
    "text",
    [
        "KeyError: 'id' en app/x.py linea 10",
        "duplicate key value violates unique constraint",
        "redis://host:6379/0 no responde",
        "postgres://u@db.example.com/x",
        "fallo en /api/companies/AAPL/facts?limit=5",
        "eyJ sin forma de jwt",
        "AKIA corta",
    ],
)
def test_ordinary_text_is_untouched(text: str) -> None:
    assert redact_secrets(text) == text


def test_context_around_the_secret_is_kept() -> None:
    assert redact_secrets("a redis://:pw@cache:6379/0 b") == "a redis://:REDACTED@cache:6379/0 b"
    assert redact_secrets("mail juan@example.com ok") == "mail [EMAIL] ok"
    assert redact_secrets("got Bearer abcdefghij12 here") == "got Bearer [REDACTED] here"
    assert redact_secrets("Cookie: a=b\nsiguiente linea") == "Cookie: [REDACTED]\nsiguiente linea"


def test_url_userinfo_is_not_taken_for_an_email() -> None:
    out = redact_secrets("postgres://app:pw@db.example.com/x")
    assert out == "postgres://app:REDACTED@db.example.com/x"
