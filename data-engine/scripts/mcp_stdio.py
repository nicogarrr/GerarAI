#!/usr/bin/env python3
"""Puente MCP stdio -> HTTP de GerarAI, solo biblioteca estandar.

Para clientes que hablan MCP por stdio (Claude Desktop, Cursor, VS Code,
Windsurf...): lee mensajes JSON-RPC por lineas de stdin, los reenvia a
POST {GERARAI_MCP_URL} con la clave de GERARAI_MCP_TOKEN y escribe la
respuesta en stdout. Sin dependencias: funciona con cualquier Python 3.10+.

Uso:
    GERARAI_MCP_TOKEN=<clave> python3 mcp_stdio.py
    GERARAI_MCP_URL=https://gerarai.es/api/mcp (por defecto)
    python3 mcp_stdio.py --check   # ping + tools/list, cuenta herramientas

La clave nunca se imprime. Los errores de transporte se devuelven como
error JSON-RPC claro, sin tumbar el puente.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

DEFAULT_URL = "https://gerarai.es/api/mcp"
TIMEOUT_SECONDS = 30


class _SinRedirecciones(urllib.request.HTTPRedirectHandler):
    """El puente nunca sigue un HTTP 3xx.

    La peticion lleva la clave en ``Authorization`` y seguir una
    redireccion podria entregarla a otro origen. Una redireccion en este
    endpoint es configuracion incorrecta, no algo que seguir: devolver
    None hace que el 3xx llegue como respuesta normal y el puente lo
    explique, en vez de reenviar credenciales.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER_SEGURO = urllib.request.build_opener(_SinRedirecciones)


def _post(url: str, token: str, message: dict, opener=None) -> dict | None:
    request = urllib.request.Request(
        url,
        data=json.dumps(message).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {token}",
        },
        method="POST",
    )
    open_url = opener or _OPENER_SEGURO.open
    with open_url(request, timeout=TIMEOUT_SECONDS) as response:
        if 300 <= response.status < 400:
            raise urllib.error.HTTPError(
                request.full_url, response.status, "redireccion no seguida",
                getattr(response, "headers", None), None,
            )
        body = response.read()
        if response.status == 202 or not body:
            return None
        return json.loads(body.decode("utf-8"))


def _error(message_id, text: str) -> dict:
    return {"jsonrpc": "2.0", "id": message_id,
            "error": {"code": -32000, "message": text}}


def forward(url: str, token: str, message: object, opener=None) -> dict | None:
    """Un mensaje de entrada -> respuesta (o None si es notificacion)."""
    if not isinstance(message, dict):
        return _error(None, "Mensaje MCP no valido: se espera un objeto JSON-RPC")
    message_id = message.get("id")
    try:
        return _post(url, token, message, opener=opener)
    except urllib.error.HTTPError as error:
        hints = {
            401: "clave API no valida (revisa GERARAI_MCP_TOKEN)",
            403: "origen no autorizado en el servidor",
            404: "MCP desactivado en el servidor (flag apagado) o URL incorrecta",
            429: "limite de peticiones alcanzado; espera un minuto",
            503: "MCP encendido sin clave configurada en el servidor",
        }
        if 300 <= error.code < 400:
            hint = (
                f"redireccion HTTP {error.code} no seguida para no exponer "
                "la clave a otro origen (revisa GERARAI_MCP_URL)"
            )
        else:
            hint = hints.get(error.code, f"el servidor respondio HTTP {error.code}")
        return None if message_id is None else _error(message_id, f"GerarAI MCP: {hint}")
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        if message_id is None:
            return None
        return _error(message_id, f"GerarAI MCP: sin conexion con {url} ({error})")
    except (ValueError, UnicodeDecodeError):
        if message_id is None:
            return None
        return _error(message_id, "GerarAI MCP: respuesta del servidor no es JSON valido")


def _check_result(message: object, expected_id: int) -> dict | None:
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or "error" in message:
        return None
    response_id = message.get("id")
    if type(response_id) is not int or response_id != expected_id:
        return None
    result = message.get("result")
    return result if isinstance(result, dict) else None


def _diagnostic_probe(url: str, token: str, method: str, request_id: int, opener=None) -> dict | None:
    # La frontera de --check no copia ni rastros de excepciones del transporte
    # (p. ej. InvalidURL), ni datos de una respuesta inesperada. No cambia
    # forward para stdio normal ni intercepta interrupciones del proceso.
    try:
        response = forward(url, token, {"jsonrpc": "2.0", "id": request_id, "method": method}, opener=opener)
        return _check_result(response, request_id)
    except Exception:
        return None


def check(url: str, token: str, opener=None) -> int:
    if _diagnostic_probe(url, token, "ping", 1, opener) is None:
        print("No se pudo verificar el ping MCP. Revisa la URL, la clave y el estado del servicio.", file=sys.stderr)
        return 1
    result = _diagnostic_probe(url, token, "tools/list", 2, opener)
    tools = result.get("tools") if result is not None else None
    if not isinstance(tools, list) or not tools or any(
        not isinstance(tool, dict) or not isinstance(tool.get("name"), str) or not tool["name"].strip()
        or not isinstance(tool.get("inputSchema"), dict) or tool["inputSchema"].get("type") != "object"
        for tool in tools
    ):
        # Un 202, error RPC o lista vacía no acreditan que este cliente
        # pueda usar herramientas de GerarAI con sus permisos actuales.
        print("El ping MCP respondió, pero tools/list no devolvió herramientas utilizables. "
              "Revisa la clave y el estado del servicio; reintenta cuando esté disponible.", file=sys.stderr)
        return 1
    # No volcar la URL local ni texto del remoto: el diagnóstico solo da el conteo.
    print(f"GerarAI MCP responde. Herramientas disponibles: {len(tools)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    url = os.environ.get("GERARAI_MCP_URL", DEFAULT_URL).strip() or DEFAULT_URL
    token = os.environ.get("GERARAI_MCP_TOKEN", "").strip()
    if not token:
        print(
            "Falta GERARAI_MCP_TOKEN: la clave API del MCP de GerarAI "
            "(la misma que MCP_SOLO_LECTURA_TOKEN en el servidor).",
            file=sys.stderr,
        )
        return 2
    if argv and argv[0] == "--check":
        return check(url, token)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            print(json.dumps(_error(None, "Linea no valida: se espera JSON por linea")),
                  flush=True)
            continue
        response = forward(url, token, message)
        if response is not None:
            print(json.dumps(response, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
