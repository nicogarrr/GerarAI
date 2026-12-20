"""Smoke local: proceso stdio real → HTTP loopback → ruta MCP → SQLite."""

import http.client
import json
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn
from jsonschema import Draft202012Validator

from app.models import Company
from tests.test_mcp_readonly import _user_key, client, seed
from tests.test_mcp_stdio_instalacion import FakeResponse, stdio
from tests.test_outbound_alerts import db  # noqa: F401

BRIDGE = Path(__file__).resolve().parents[1] / "scripts" / "mcp_stdio.py"


def _request(id_, method, **params):
    return {"jsonrpc": "2.0", "id": id_, "method": method, "params": params}


@contextmanager
def _loopback(app):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_config=None, access_log=False))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 5
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(0.01)
            assert server.started, "local MCP server did not start"

            yield f"http://127.0.0.1:{port}/api/mcp"
        finally:
            server.should_exit = True
            thread.join(timeout=5)
            assert not thread.is_alive(), "local MCP server did not shut down"


def _bridge(url, key, *args, messages=()):
    return subprocess.run(
        [sys.executable, str(BRIDGE), *args],
        input="".join(json.dumps(message) + "\n" for message in messages),
        text=True, capture_output=True, timeout=10,
        env={
            "GERARAI_MCP_URL": url,
            "GERARAI_MCP_TOKEN": key,
            "PYTHONUTF8": "1",
            "NO_PROXY": "*",
        },
    )


def test_stdio_real_process_discovers_and_reads_mcp(db, monkeypatch):
    seed(db)
    db.add(Company(ticker="NOCLOSE", name="No close", exchange="NYSE",
                   company_type="stock", valuation_model="dcf"))
    db.commit()
    key = _user_key(db, ["research:read"])
    app = client(db, monkeypatch).app

    messages = [
        _request(1, "initialize", protocolVersion="2025-06-18", capabilities={},
                 clientInfo={"name": "stdio-smoke", "version": "1"}),
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        _request(2, "tools/list"),
        _request(3, "tools/call", name="consultar_ultimo_cierre", arguments={"ticker": "SAN"}),
        _request(4, "tools/call", name="consultar_ultimo_cierre", arguments={"ticker": "NOCLOSE"}),
    ]
    with _loopback(app) as url:
        result = _bridge(url, key, messages=messages)
    assert result.returncode == 0
    assert not result.stderr
    replies = [json.loads(line) for line in result.stdout.splitlines()]
    assert [reply["id"] for reply in replies] == [1, 2, 3, 4]
    init, discovery, dated, missing = [reply["result"] for reply in replies]
    assert init["protocolVersion"] == "2025-06-18"
    assert "tools" in init["capabilities"]
    tools = {tool["name"]: tool for tool in discovery["tools"]}
    assert "consultar_watchlist" not in tools
    schema = tools["consultar_ultimo_cierre"]["outputSchema"]
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    for result in (dated, missing):
        validator.validate(result["structuredContent"])
        assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
    close = dated["structuredContent"]
    assert (close["price"], close["currency"], close["date"], close["source"]) == (
        8.25, "EUR", "2026-12-12", "Yahoo Finance",
    )
    assert missing["structuredContent"] == {"ticker": "NOCLOSE", "price": None, "date": None, "source": None}



def test_stdio_check_fails_if_ping_works_but_listing_is_rate_limited(db, monkeypatch):
    seed(db)
    key = _user_key(db, ["research:read"], rate_limit_per_minute=1)
    with _loopback(client(db, monkeypatch).app) as url:
        result = _bridge(url, key, "--check")

    assert result.returncode == 1
    assert not result.stdout
    assert "limite de peticiones" in result.stderr
    assert key not in result.stderr


def test_stdio_check_reports_healthy_tool_listing(db, monkeypatch):
    seed(db)
    key = _user_key(db, ["research:read"])
    with _loopback(client(db, monkeypatch).app) as url:
        result = _bridge(url, key, "--check")

    assert result.returncode == 0
    assert result.stdout.startswith("GerarAI MCP responde. Herramientas disponibles: ")
    assert "consultar_ultimo_cierre" not in result.stdout
    assert url not in result.stdout
    assert not result.stderr


def test_stdio_check_accepts_a_valid_empty_listing(db, monkeypatch):
    from app.api.routes import mcp_readonly as routes
    from app.services.mcp_solo_lectura import RegistroMCP

    seed(db)
    key = _user_key(db, ["research:read"])
    monkeypatch.setattr(routes.service, "build_registry", lambda *_args, **_kwargs: RegistroMCP())
    with _loopback(client(db, monkeypatch).app) as url:
        result = _bridge(url, key, "--check")

    assert result.returncode == 0
    assert result.stdout == "GerarAI MCP responde. Herramientas disponibles: 0\n"
    assert not result.stderr


def test_stdio_check_reports_protocol_error_without_remote_detail(db, monkeypatch):
    from app.api.routes import mcp_readonly as routes

    seed(db)
    key = _user_key(db, ["research:read"])

    def reply(_registry, request, **_kwargs):
        envelope = {"jsonrpc": "2.0", "id": request["id"]}
        if request["method"] == "ping":
            return {**envelope, "result": {}}
        return {**envelope, "error": {"code": -32603, "message": f"do not print {key}"}}

    monkeypatch.setattr(routes, "despachar", reply)
    with _loopback(client(db, monkeypatch).app) as url:
        result = _bridge(url, key, "--check")

    assert result.returncode == 1
    assert not result.stdout
    assert "error JSON-RPC" in result.stderr
    assert key not in result.stderr


def test_stdio_check_invalid_authentication_stays_distinct(db, monkeypatch):
    seed(db)
    key = "invalid-test-token-not-issued-by-gerarai"
    with _loopback(client(db, monkeypatch).app) as url:
        result = _bridge(url, key, "--check")

    assert result.returncode == 1
    assert not result.stdout
    assert "falló ping" in result.stderr
    assert "clave API no valida" in result.stderr
    assert key not in result.stderr


def test_stdio_check_unavailable_service_does_not_blame_credentials(db, monkeypatch):
    from app.api.routes import mcp_readonly as routes

    seed(db)
    key = _user_key(db, ["research:read"])

    async def unavailable(*_args, **_kwargs):
        raise routes.McpTransportError(503, f"unavailable test fixture {key}")

    monkeypatch.setattr(routes, "_check_budget", unavailable)
    with _loopback(client(db, monkeypatch).app) as url:
        result = _bridge(url, key, "--check")

    assert result.returncode == 1
    assert not result.stdout
    assert "servicio MCP no disponible (HTTP 503)" in result.stderr
    assert "sin clave" not in result.stderr
    assert key not in result.stderr


@pytest.mark.parametrize(("response_id", "row"), [
    (True, {"name": "fixture", "inputSchema": {"type": "object"}}),
    (1.0, {"name": "fixture", "inputSchema": {"type": "object"}}),
    (1, {"name": "   ", "inputSchema": {"type": "object"}}),
    (1, {"name": "fixture"}),
    (1, {"name": "fixture", "inputSchema": {"type": "array"}}),
])
def test_stdio_check_validates_response_id_and_tool_schema(response_id, row, capsys):
    requests = []

    def opener(request, timeout):
        message = json.loads(request.data)
        requests.append(message["method"])
        if message["method"] == "ping":
            return FakeResponse({"jsonrpc": "2.0", "id": response_id, "result": {}})
        return FakeResponse({"jsonrpc": "2.0", "id": 2, "result": {"tools": [row]}})

    assert stdio.check("https://fixture.invalid/mcp", "synthetic", opener=opener) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "no válida" in output.err
    assert requests == (["ping", "tools/list"] if type(response_id) is int else ["ping"])


@pytest.mark.parametrize("error_type", [http.client.InvalidURL, http.client.IncompleteRead])
def test_stdio_check_hides_transport_exception_details(error_type, capsys):
    def opener(request, timeout):
        raise error_type(b"secret-synthetic")

    assert stdio.check("https://fixture.invalid/mcp", "synthetic", opener=opener) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "falló ping" in output.err
    assert "secret-synthetic" not in output.err


def test_stdio_check_does_not_intercept_keyboard_interrupt():
    def opener(request, timeout):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        stdio.check("https://fixture.invalid/mcp", "synthetic", opener=opener)
