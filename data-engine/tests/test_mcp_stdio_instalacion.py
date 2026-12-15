"""Puente stdio e instalacion en 1 clic del MCP (sin red)."""
import base64
import importlib.util
import json
import pathlib
import urllib.parse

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
    import urllib.error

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
