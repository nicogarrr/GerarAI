"""POST /api/client-errors: validacion, limites, redaccion, upsert, ruido y tasa."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import client_errors as ce
from app.core import error_events as ee
from app.core import rate_limit
from app.core.raw_body import RawBodyMiddleware
from app.models.entities import Base, ErrorEvent


@pytest.fixture
def env(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    settings = SimpleNamespace(
        rate_limit_enabled=True,
        app_build_sha="build-actual",
        is_local_environment=True,
        is_production=False,
        redis_url="",
        forwarded_allow_ips="",
    )
    monkeypatch.setattr(ce, "get_settings", lambda: settings)
    monkeypatch.setattr(rate_limit, "get_settings", lambda: settings)
    calls = []

    def record(**kw):
        calls.append(kw)
        return ee.record_error_event(session_factory=factory, **kw)

    monkeypatch.setattr(ce, "record_error_event", record)
    rate_limit._local_hits.clear()
    app = FastAPI()
    app.add_middleware(
        RawBodyMiddleware, max_body_bytes_cap_by_path={"/api/client-errors": ce.MAX_BODY_BYTES}
    )
    app.include_router(ce.router, prefix="/api")
    client = TestClient(app, client=("10.0.0.1", 5000))
    yield SimpleNamespace(client=client, factory=factory, calls=calls, settings=settings)
    rate_limit._local_hits.clear()


def body(**over):
    data = {
        "message": "Cannot read properties of undefined (reading 'x')",
        "stack": "TypeError: x\n    at f (app.js:10:5)\n    at g (app.js:20:7)",
        "route": "/companies/AAPL",
        "kind": "boundary",
        "build": "build-actual",
        "ua_class": "desktop",
    }
    data.update(over)
    return data


def post(env, data=None, raw=None, **kw):
    content = raw if raw is not None else json.dumps(data if data is not None else body())
    return env.client.post(
        "/api/client-errors", content=content, headers={"content-type": "text/plain"}, **kw
    )


def rows(env):
    with env.factory() as db:
        return list(db.scalars(select(ErrorEvent)))


def test_valid_payload_returns_204_without_body_and_saves_front_row(env):
    r = post(env)
    assert r.status_code == 204 and r.content == b""
    (row,) = rows(env)
    assert (row.component, row.error_type, row.route, row.count) == (
        "front",
        "boundary",
        "/companies/AAPL",
        1,
    )
    assert (row.build, row.ua_class) == ("build-actual", "desktop")


@pytest.mark.parametrize(
    "over",
    [
        {"kind": "otra"},
        {"ua_class": "tablet"},
        {"message": "m" * (ce.MAX_MESSAGE + 1)},
        {"stack": "s" * (ce.MAX_STACK + 1)},
        {"route": "/" + "r" * ce.MAX_ROUTE},
        {"digest": "d" * 65},
        {"build": "b" * 41},
        {"message": 5},
    ],
)
def test_invalid_payload_is_422_without_echo(env, over):
    r = post(env, body(**over))
    assert r.status_code == 422 and r.content == b""
    assert rows(env) == []


def test_limits_are_inclusive(env):
    r = post(
        env,
        body(
            message="m" * ce.MAX_MESSAGE,
            stack="s" * ce.MAX_STACK,
            route="/" + "r" * (ce.MAX_ROUTE - 1),
            digest="d" * 64,
            build="b" * 40,
        ),
    )
    assert r.status_code == 204
    assert len(rows(env)) == 1


@pytest.mark.parametrize("raw", ["no es json", "[1,2]", "null", ""])
def test_malformed_body_is_422(env, raw):
    assert post(env, raw=raw).status_code == 422


def test_body_over_8kb_is_413_and_8kb_exactly_is_not(env):
    over = json.dumps(body())
    padded = over + " " * (ce.MAX_BODY_BYTES - len(over) + 1)
    assert len(padded) == ce.MAX_BODY_BYTES + 1
    r = post(env, raw=padded)
    assert r.status_code == 413
    assert rows(env) == []
    exact = over + " " * (ce.MAX_BODY_BYTES - len(over))
    assert len(exact) == ce.MAX_BODY_BYTES
    assert post(env, raw=exact).status_code == 204


def test_route_handler_rejects_large_body_without_the_middleware(monkeypatch):
    app = FastAPI()
    app.include_router(ce.router, prefix="/api")
    settings = SimpleNamespace(rate_limit_enabled=False, app_build_sha="")
    monkeypatch.setattr(ce, "get_settings", lambda: settings)
    c = TestClient(app)
    assert c.post("/api/client-errors", content=b" " * (ce.MAX_BODY_BYTES + 1)).status_code == 413
    assert c.post("/api/client-errors", content=b"{}").status_code == 422


def test_secrets_are_redacted_in_message_and_stack(env):
    secret = "https://api.example.com/x?apikey=SECRETO123"
    post(
        env,
        body(
            message=f"fallo {secret}",
            stack=f"Error\n    at {secret}",
        ),
    )
    (row,) = rows(env)
    assert "SECRETO123" not in row.message + row.traceback
    assert "SECRETO123" not in json.dumps(env.calls[0], default=str)


def test_same_signature_upserts_and_different_numbers_share_it(env):
    post(env, body(message="Fallo 123 en 550e8400-e29b-41d4-a716-446655440000"))
    env.settings.rate_limit_enabled = False  # sin tope por firma en este test
    post(env, body(message="Fallo 456 en 123e4567-e89b-12d3-a456-426614174000"))
    post(env, body(message="Fallo 789 en 0fffffff-e89b-12d3-a456-426614174000"))
    (row,) = rows(env)
    assert row.count == 3


def test_signature_differs_by_kind_message_and_stack(env):
    env.settings.rate_limit_enabled = False
    post(env)
    post(env, body(kind="global"))
    post(env, body(message="otro error distinto"))
    post(env, body(stack="TypeError: x\n    at otra (app.js:1:1)"))
    assert len(rows(env)) == 4


def test_signature_ignores_columns_and_lines_after_the_third(env):
    env.settings.rate_limit_enabled = False
    post(env, body(stack="E\n at a (x.js:10:5)\n at b (y.js:2:9)\n at c (z.js:1:1)"))
    post(env, body(stack="E\n at a (x.js:10:99)\n at b (y.js:2:1)\n at c (z.js:1:1)\n at d (w.js:5:5)"))
    (row,) = rows(env)
    assert row.count == 2
    post(env, body(stack="E\n at a (x.js:11:5)\n at b (y.js:2:9)\n at c (z.js:1:1)"))
    assert len(rows(env)) == 2


def test_stack_head_uses_only_three_lines_and_drops_columns():
    assert ce.stack_head("a:1:2\n\nb:3:4\nc (f.js:5:6)\nd:7:8") == ["a:1", "b:3", "c (f.js:5)"]
    assert ce.stack_head(None) == []


def test_route_query_and_hash_are_trimmed(env):
    post(env, body(route="/companies/AAPL?token=abc#seccion"))
    (row,) = rows(env)
    assert row.route == "/companies/AAPL"
    assert ce.clean_route("https://x.com/a/b?q=1#h") == "/a/b"
    assert ce.clean_route("sin-barra?x=1") == "/sin-barra"
    assert ce.clean_route("?solo=query") == "/"


def test_stored_row_has_no_ip_headers_or_cookies(env):
    env.client.post(
        "/api/client-errors",
        content=json.dumps(body()),
        headers={"cookie": "sid=COOKIE999", "authorization": "Bearer HDR888", "x-forwarded-for": "9.9.9.9"},
    )
    dump = json.dumps(
        [[getattr(r, c.name) for c in ErrorEvent.__table__.columns] for r in rows(env)], default=str
    )
    for leaked in ("COOKIE999", "HDR888", "9.9.9.9", "10.0.0.1"):
        assert leaked not in dump
    assert "ip" not in {c.name for c in ErrorEvent.__table__.columns}


@pytest.mark.parametrize(
    "over",
    [
        {"ua_class": "bot"},
        {"message": "x at chrome-extension://abc/content.js:1"},
        {"stack": "E\n at moz-extension://abc/c.js:1:1"},
        {"message": "ResizeObserver loop completed with undelivered notifications."},
        {"message": "Script error.", "stack": None},
        {"message": "Script error.", "stack": "  "},
        {"message": "ChunkLoadError: Loading chunk 5 failed", "build": "build-viejo"},
    ],
)
def test_noise_is_discarded_with_204_and_not_saved(env, over):
    r = post(env, body(**over))
    assert r.status_code == 204
    assert rows(env) == [] and env.calls == []


def test_noise_rules_keep_real_errors(env):
    env.settings.rate_limit_enabled = False
    for over in (
        {"message": "Script error.", "stack": "E\n at a (x.js:1:1)"},
        {"message": "ChunkLoadError: Loading chunk 5 failed", "build": "build-actual"},
        {"ua_class": "mobile"},
    ):
        assert post(env, body(**over)).status_code == 204
    assert len(rows(env)) == 3


def test_chunk_error_is_kept_when_current_build_is_unknown(env):
    env.settings.app_build_sha = ""
    post(env, body(message="ChunkLoadError: x", build="cualquiera"))
    assert len(rows(env)) == 1


def test_per_ip_limit_is_20_per_minute_and_429_does_not_count(env):
    env.settings.rate_limit_enabled = True
    for i in range(ce.PER_IP_PER_MINUTE):
        assert post(env, body(message=f"error distinto {chr(97 + i) * 3}")).status_code == 204
    saved = len(rows(env))
    r = post(env, body(message="uno mas totalmente nuevo"))
    assert r.status_code == 429 and r.content == b"" and r.headers["retry-after"]
    assert len(rows(env)) == saved
    assert all(row.count == 1 for row in rows(env))


def test_other_ip_is_not_limited_by_the_first(env):
    for i in range(ce.PER_IP_PER_MINUTE + 1):
        post(env, body(message=f"distinto {chr(97 + i % 26) * (i + 3)}"))
    other = TestClient(env.client.app, client=("10.0.0.2", 5000))
    r = other.post("/api/client-errors", content=json.dumps(body(message="desde otra ip")))
    assert r.status_code == 204


def test_global_limit_is_200_per_minute(env, monkeypatch):
    monkeypatch.setattr(ce, "PER_IP_PER_MINUTE", 10_000)
    codes = []
    for i in range(ce.GLOBAL_PER_MINUTE + 1):
        client = TestClient(env.client.app, client=(f"10.1.{i // 250}.{i % 250}", 1))
        codes.append(
            client.post("/api/client-errors", content=json.dumps(body(message="g" * (i + 1)))).status_code
        )
    assert codes[: ce.GLOBAL_PER_MINUTE] == [204] * ce.GLOBAL_PER_MINUTE
    assert codes[-1] == 429


def test_same_signature_writes_at_most_once_per_minute(env):
    for _ in range(5):
        assert post(env).status_code == 204
    assert len(env.calls) == 1
    assert rows(env)[0].count == 1


def test_rate_limit_backend_down_fails_closed_with_429(env, monkeypatch):
    async def down(*a, **k):
        raise rate_limit.RateLimitBackendUnavailable("x")

    monkeypatch.setattr(ce, "_record_hit", down)
    assert post(env).status_code == 429
    assert rows(env) == []


def test_write_failure_never_breaks_the_response(env, monkeypatch):
    def boom(**kw):
        raise RuntimeError("db caida")

    monkeypatch.setattr(ce, "record_error_event", boom)
    assert post(env).status_code == 204


def test_rate_limit_disabled_skips_counters(env):
    env.settings.rate_limit_enabled = False
    for _ in range(ce.PER_IP_PER_MINUTE + 5):
        assert post(env).status_code == 204
    assert rows(env)[0].count == ce.PER_IP_PER_MINUTE + 5


def test_main_app_serves_the_route_without_csrf_or_auth(monkeypatch):
    import main

    settings = SimpleNamespace(rate_limit_enabled=False, app_build_sha="")
    monkeypatch.setattr(ce, "get_settings", lambda: settings)
    seen = []
    monkeypatch.setattr(ce, "record_error_event", lambda **kw: seen.append(kw) or True)
    client = TestClient(main.app)
    r = client.post("/api/client-errors", content=json.dumps(body()))
    assert r.status_code == 204 and r.content == b"" and len(seen) == 1
    big = client.post("/api/client-errors", content=b" " * (ce.MAX_BODY_BYTES + 1))
    assert big.status_code == 413
    assert client.put("/api/client-errors", content=b"{}").status_code in (401, 403, 405)
