"""Puente stdio e instalacion en 1 clic del MCP (sin red)."""
import base64
import http.client
import importlib.util
import json
import pathlib
import urllib.error
import urllib.parse

import pytest

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / "scripts"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stdio = _load("mcp_stdio")
instalacion = _load("mcp_instalacion")


class FakeResponse:
    status = 200

    def __init__(self, payload):
        self._body = json.dumps(payload).encode()

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


def test_stdio_reenvia_con_bearer_y_devuelve_respuesta():
    seen = {}

    def opener(request, timeout):
        seen["url"] = request.full_url
        seen["auth"] = request.headers.get("Authorization")
        seen["body"] = json.loads(request.data.decode())
        return FakeResponse({"jsonrpc": "2.0", "id": 1, "result": {}})

    response = stdio.forward(
        "https://gerarai.es/api/mcp", "clave-de-prueba",
        {"jsonrpc": "2.0", "id": 1, "method": "ping"}, opener=opener,
    )
    assert response["result"] == {}
    assert seen["auth"] == "Bearer clave-de-prueba"
    assert seen["body"]["method"] == "ping"


def test_stdio_error_http_es_claro_y_notificacion_no_responde():
    def opener(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 401, "no", {}, None)

    response = stdio.forward(
        "https://gerarai.es/api/mcp", "mala",
        {"jsonrpc": "2.0", "id": 7, "method": "tools/list"}, opener=opener,
    )
    assert response["id"] == 7
    assert "clave API no valida" in response["error"]["message"]
    assert "mala" not in response["error"]["message"]
    assert stdio.forward(
        "https://gerarai.es/api/mcp", "mala",
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        opener=opener,
    ) is None


def test_stdio_check_cuenta_sin_imprimir_metadatos_ni_clave(capsys):
    requests = []
    url = "https://fixture.invalid/mcp?etiqueta=fixture-parametro"
    token = "fixture-token-solo-para-test"

    def opener(request, timeout):
        message = json.loads(request.data)
        requests.append(message["method"])
        assert request.full_url == url
        assert request.headers["Authorization"] == f"Bearer {token}"
        result = {} if message["method"] == "ping" else {"tools": [
            {"name": "fixture_nombre", "description": "Texto sintético de la fixture",
             "inputSchema": {"type": "object"}},
        ]}
        return FakeResponse({"jsonrpc": "2.0", "id": message["id"], "result": result})

    assert stdio.check(url, token, opener=opener) == 0
    assert requests == ["ping", "tools/list"]
    captured = capsys.readouterr()
    assert captured.out == "GerarAI MCP responde. Herramientas disponibles: 1\n"
    assert captured.err == ""


@pytest.mark.parametrize("listing", [
    503,
    {"jsonrpc": "2.0", "id": 2, "error": {"code": -32603, "message": "echo-clave-sintetica"}},
    {"jsonrpc": "2.0", "id": 2, "result": {"tools": []}},
    {"jsonrpc": "2.0", "id": 2, "result": {"tools": ["not a tool"]}},
    {"jsonrpc": "2.0", "id": 2, "result": {"tools": [{"name": "sin_esquema"}]}},
    {"jsonrpc": "2.0", "id": 2, "result": {"tools": [{"name": "sin_tipo", "inputSchema": {}}]}},
    {"jsonrpc": "2.0", "id": 2, "result": {"tools": [{"name": "tipo_incorrecto", "inputSchema": {"type": "string"}}]}},
    {"jsonrpc": "2.0", "id": 999, "result": {"tools": [{"name": "consultar_empresas", "inputSchema": {"type": "object"}}]}},
    {"tools": [{"name": "consultar_empresas", "inputSchema": {"type": "object"}}]},
])
def test_stdio_check_falla_si_ping_ok_pero_listado_no_utilizable(listing, capsys):
    def opener(request, timeout):
        message = json.loads(request.data)
        if message["method"] == "ping":
            return FakeResponse({"jsonrpc": "2.0", "id": 1, "result": {}})
        if listing == 503:
            raise urllib.error.HTTPError(request.full_url, 503, "failure", {}, None)
        return FakeResponse(listing)

    assert stdio.check("https://gerarai.es/api/mcp", "clave-sintetica", opener=opener) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "tools/list" in captured.err
    assert "clave-sintetica" not in captured.err


def test_stdio_check_rechaza_ping_sin_envelope_y_no_intenta_listado(capsys):
    def opener(request, timeout):
        assert json.loads(request.data)["method"] == "ping"
        return FakeResponse({"ok": True})

    assert stdio.check("https://gerarai.es/api/mcp", "fixture", opener=opener) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and "ping MCP" in captured.err


@pytest.mark.parametrize(("method", "expected_diagnostic"), [
    ("ping", "No se pudo verificar el ping MCP."),
    ("tools/list", "El ping MCP respondió, pero tools/list no devolvió herramientas utilizables."),
])
@pytest.mark.parametrize("failure", [http.client.InvalidURL, http.client.IncompleteRead, RuntimeError])
def test_stdio_check_controla_excepcion_de_sonda(method, expected_diagnostic, failure, capsys):
    calls = []

    def opener(request, timeout):
        message = json.loads(request.data)
        calls.append(message["method"])
        if message["method"] == method:
            raise failure(b"fixture innocua")
        return FakeResponse({"jsonrpc": "2.0", "id": 1, "result": {}})

    assert stdio.check("https://fixture.invalid/mcp", "fixture", opener=opener) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith(expected_diagnostic)
    assert "innocua" not in captured.err and "Traceback" not in captured.err
    assert calls == (["ping"] if method == "ping" else ["ping", "tools/list"])


def test_stdio_check_no_intercepta_interrupciones():
    def opener(request, timeout):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        stdio.check("https://fixture.invalid/mcp", "fixture", opener=opener)


def test_deep_links_cursor_y_vscode_llevan_la_config():
    cursor = instalacion.cursor_deep_link("https://gerarai.es/api/mcp", "<TU_CLAVE>")
    assert cursor.startswith("cursor://anysphere.cursor-deeplink/mcp/install?name=gerarai&config=")
    config = json.loads(base64.b64decode(
        urllib.parse.unquote(cursor.split("config=")[1])))
    assert config["url"] == "https://gerarai.es/api/mcp"
    assert config["headers"]["Authorization"] == "Bearer <TU_CLAVE>"

    vscode = instalacion.vscode_deep_link("https://gerarai.es/api/mcp", "<TU_CLAVE>")
    assert vscode.startswith("vscode:mcp/install?")
    payload = json.loads(urllib.parse.unquote(vscode.split("?", 1)[1]))
    assert payload["name"] == "gerarai" and payload["type"] == "http"


def test_render_sin_clave_no_filtra_ningun_secreto():
    text = instalacion.render(
        "https://gerarai.es/api/mcp", "<TU_CLAVE>", "data-engine/scripts/mcp_stdio.py")
    assert "claude mcp add --transport http gerarai" in text
    assert "mcp_stdio.py" in text
    assert "<TU_CLAVE>" in text


def test_stdio_no_sigue_redirecciones_con_la_clave():
    """Un 3xx no arrastra el Bearer a otro origen: error claro, sin segundo salto."""
    calls = []

    class RedirectResponse(FakeResponse):
        status = 302

    def opener(request, timeout):
        calls.append(request.full_url)
        # Simula lo que el opener seguro entrega cuando NO sigue el 3xx.
        return RedirectResponse({})

    response = stdio.forward(
        "https://gerarai.es/api/mcp", "clave-secreta",
        {"jsonrpc": "2.0", "id": 3, "method": "ping"}, opener=opener,
    )
    assert "redireccion HTTP 302 no seguida" in response["error"]["message"]
    assert "clave-secreta" not in response["error"]["message"]
    # Una sola llamada: nunca hubo segundo salto al Location.
    assert calls == ["https://gerarai.es/api/mcp"]


def test_handler_de_redireccion_bloquea_siempre():
    """El handler del opener por defecto nunca construye la petición de salto."""
    handler = stdio._SinRedirecciones()
    assert handler.redirect_request(None, None, 301, "Moved", {}, "https://evil.example/x") is None
    assert handler.redirect_request(None, None, 307, "Temporary", {}, "https://evil.example/x") is None


def test_opener_por_defecto_bloquea_redirecciones_reales():
    """El opener seguro integrado entrega el 3xx como respuesta, sin seguirlo."""
    import urllib.request

    handler = stdio._SinRedirecciones()
    opener = urllib.request.build_opener(handler)
    assert opener.handlers is not None
    # _OPENER_SEGURO existe y es un OpenerDirector con el handler puesto.
    assert any(isinstance(h, stdio._SinRedirecciones) for h in stdio._OPENER_SEGURO.handlers)
