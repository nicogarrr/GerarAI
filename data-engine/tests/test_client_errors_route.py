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
    post(env, body(message="Fallo 123 en aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"))
    env.settings.rate_limit_enabled = False  # sin tope por firma en este test
    post(env, body(message="Fallo 456 en ffffffff-aaaa-bbbb-cccc-dddddddddddd"))
    post(env, body(message="Fallo 789 en 0fffffff-eeee-ffff-aaaa-bbbbbbbbbbbb"))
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


def test_route_with_public_link_token_is_redacted_like_the_backend_path(env):
    post(env, body(route="/s/gts_0123456789abcdef0123456789abcdef?x=1"))
    (row,) = rows(env)
    assert "gts_" not in row.route
    assert row.route.startswith("/s/")
    assert ce.clean_route("/l/gls_0123456789abcdef0123456789abcdef") == "/l/gls_0123456789abcdef0123456789abcdef"
    assert ce.redact_secrets(ce.clean_route("/l/gls_0123456789abcdef0123456789abcdef")).startswith("/l/")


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


def test_chunked_body_over_limit_is_413_in_the_handler(monkeypatch):
    app = FastAPI()
    app.include_router(ce.router, prefix="/api")
    settings = SimpleNamespace(rate_limit_enabled=False, app_build_sha="")
    monkeypatch.setattr(ce, "get_settings", lambda: settings)

    def chunks():
        yield b" " * ce.MAX_BODY_BYTES
        yield b" "

    r = TestClient(app).post("/api/client-errors", content=chunks())
    assert r.status_code == 413 and r.content == b""


# Cada exención CSRF lleva aquí su mecanismo de autenticación (o su
# mitigación, si va sin auth a propósito). Quien añada una ruta a
# _EXCLUDED_METHOD_PATHS sin documentar aquí cómo se autentica rompe este
# test: el conjunto exacto viejo quedó en rojo permanente cuando entraron
# telegram/webhook y mcp, y un rojo crónico deja de ser señal.
CSRF_EXEMPTION_AUTH = {
    ("POST", "/api/telegram/link-proof"): (
        "firma HMAC del bot de Asistenta (X-Asistenta-*, TELEGRAM_LINK_SECRET, "
        "ventana de 60 s, token de un solo uso)"
    ),
    ("POST", "/api/telegram/webhook"): (
        "secret_token propio de Telegram (X-Telegram-Bot-Api-Secret-Token, "
        "fail-closed sin secreto)"
    ),
    ("POST", "/api/client-errors"): (
        "sin auth a propósito (sendBeacon no puede firmar); mitigación: tope "
        "de 8 KB, límite por IP, sin auth ni datos de vuelta"
    ),
    ("POST", "/api/mcp"): (
        "Bearer/clave API propia con scopes (cliente no navegador, sin sesión "
        "que proteger con CSRF; flag apagado por defecto)"
    ),
}


def test_every_csrf_exemption_has_its_auth_documented():
    from app.core import csrf

    assert set(CSRF_EXEMPTION_AUTH) == set(csrf._EXCLUDED_METHOD_PATHS)
    assert all(reason.strip() for reason in CSRF_EXEMPTION_AUTH.values())
    assert not any("client-errors" in p for p in csrf._EXCLUDED_PATH_PREFIXES)


def test_main_app_still_requires_csrf_on_other_post_routes(monkeypatch):
    import main

    client = TestClient(main.app)
    assert client.post("/api/client-errors-otra", content=b"{}").status_code == 403
    assert client.post("/api/watchlist", content=b"{}").status_code == 403
    assert client.delete("/api/client-errors").status_code == 403


def test_raw_body_cap_only_lowers_the_limit_for_its_path():
    import asyncio

    seen = []

    async def downstream(scope, receive, send):
        seen.append(scope["path"])

    async def run(path, size):
        sent = []

        async def receive():
            return {"type": "http.request", "body": b"x" * size, "more_body": False}

        async def send(message):
            sent.append(message)

        mw = RawBodyMiddleware(downstream, max_body_bytes_cap_by_path={"/api/client-errors": 100})
        await mw({"type": "http", "path": path, "headers": []}, receive, send)
        return sent

    assert asyncio.run(run("/api/client-errors", 101))[0]["status"] == 413
    assert asyncio.run(run("/api/client-errors", 100)) == []
    assert asyncio.run(run("/api/otra", 101)) == []
    assert seen == ["/api/client-errors", "/api/otra"]


# --- limites del contrato con numeros literales (no con las constantes del codigo) ---


@pytest.mark.parametrize(
    ("over", "status"),
    [
        ({"message": "m" * 500}, 204),
        ({"message": "m" * 501}, 422),
        ({"stack": "s" * 4000}, 204),
        ({"stack": "s" * 4001}, 422),
        ({"route": "/" + "r" * 199}, 204),
        ({"route": "/" + "r" * 200}, 422),
        ({"digest": "d" * 64}, 204),
        ({"digest": "d" * 65}, 422),
        ({"build": "b" * 40}, 204),
        ({"build": "b" * 41}, 422),
    ],
)
def test_contract_size_limits_with_literal_numbers(env, over, status):
    assert post(env, body(**over)).status_code == status


def test_contract_body_limit_is_8192_bytes(env):
    base = json.dumps(body())
    assert post(env, raw=base + " " * (8192 - len(base))).status_code == 204
    assert post(env, raw=base + " " * (8193 - len(base))).status_code == 413


def test_contract_rate_limits_are_20_per_ip_and_200_global(env):
    codes = [post(env, body(message="ip " + chr(97 + i) * 3)).status_code for i in range(21)]
    assert codes == [204] * 20 + [429]
    rate_limit._local_hits.clear()
    codes = []
    for i in range(201):
        client = TestClient(env.client.app, client=(f"10.2.{i // 100}.{i % 100}", 1))
        codes.append(
            client.post("/api/client-errors", content=json.dumps(body(message="g" * (i + 1)))).status_code
        )
    assert codes == [204] * 200 + [429]


def test_contract_signature_uses_three_stack_lines(env):
    env.settings.rate_limit_enabled = False
    post(env, body(stack="E\n a (x.js:1:1)\n b (y.js:1:1)\n c (z.js:1:1)"))
    post(env, body(stack="E\n a (x.js:1:1)\n b (y.js:1:1)\n OTRA (q.js:9:9)"))
    assert [r.count for r in rows(env)] == [2]
    post(env, body(stack="E\n a (x.js:1:1)\n DISTINTA (y.js:1:1)\n c (z.js:1:1)"))
    assert len(rows(env)) == 2


def test_contract_per_signature_throttle_allows_exactly_one_per_minute(env):
    post(env)
    post(env)
    assert len(env.calls) == 1


def test_route_checks_ip_and_global_buckets_with_literal_limits(env, monkeypatch):
    seen = []

    async def spy(bucket, ident, limit):
        seen.append((bucket, limit))
        return True

    monkeypatch.setattr(ce, "_hit", spy)
    assert post(env).status_code == 204
    assert seen[:2] == [("ip", 20), ("global", 200)]


def test_hit_allows_exactly_the_limit_then_refuses():
    import asyncio

    rate_limit._local_hits.clear()
    settings = SimpleNamespace(
        is_local_environment=True, is_production=False, redis_url="", rate_limit_enabled=True
    )
    original = rate_limit.get_settings
    rate_limit.get_settings = lambda: settings
    ce_get = ce.get_settings
    ce.get_settings = lambda: settings
    try:
        results = [asyncio.run(ce._hit("global", "all", 200)) for _ in range(201)]
    finally:
        rate_limit.get_settings = original
        ce.get_settings = ce_get
        rate_limit._local_hits.clear()
    assert results == [True] * 200 + [False]


@pytest.mark.parametrize(("declared", "status"), [("8192", 422), ("8193", 413), ("99999", 413), ("abc", 422)])
def test_declared_content_length_over_8192_is_413_before_reading_the_body(monkeypatch, declared, status):
    import asyncio

    from starlette.requests import Request

    monkeypatch.setattr(
        ce, "get_settings", lambda: SimpleNamespace(rate_limit_enabled=False, app_build_sha="")
    )

    async def receive():
        return {"type": "http.request", "body": b"{}", "more_body": False}

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/client-errors",
        "headers": [(b"content-length", declared.encode())],
        "query_string": b"",
    }
    response = asyncio.run(ce.client_errors(Request(scope, receive)))
    assert response.status_code == status
