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

import http.client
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


def _http_hint(code: int) -> str:
    hints = {
        401: "clave API no valida (revisa GERARAI_MCP_TOKEN)",
        403: "origen no autorizado en el servidor",
        404: "MCP desactivado en el servidor (flag apagado) o URL incorrecta",
        429: "limite de peticiones alcanzado; vuelve a intentarlo más tarde",
        503: "servicio MCP no disponible (HTTP 503)",
    }
    if 300 <= code < 400:
        hint = (
            f"redireccion HTTP {code} no seguida para no exponer "
            "la clave a otro origen (revisa GERARAI_MCP_URL)"
        )
    else:
        hint = hints.get(code, f"el servidor respondio HTTP {code}")
    return hint


def forward(url: str, token: str, message: object, opener=None) -> dict | None:
    """Un mensaje de entrada -> respuesta (o None si es notificacion)."""
    if not isinstance(message, dict):
        return _error(None, "Mensaje MCP no valido: se espera un objeto JSON-RPC")
    message_id = message.get("id")
    try:
        return _post(url, token, message, opener=opener)
    except urllib.error.HTTPError as error:
        hint = _http_hint(error.code)
        return None if message_id is None else _error(message_id, f"GerarAI MCP: {hint}")
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        if message_id is None:
            return None
        return _error(message_id, f"GerarAI MCP: sin conexion con {url} ({error})")
    except (ValueError, UnicodeDecodeError):
        if message_id is None:
            return None
        return _error(message_id, "GerarAI MCP: respuesta del servidor no es JSON valido")


def _check_request(url: str, token: str, message_id: int, method: str, opener=None) -> dict | None:
    try:
        reply = _post(url, token, {"jsonrpc": "2.0", "id": message_id, "method": method}, opener=opener)
    except urllib.error.HTTPError as error:
        reason = _http_hint(error.code)
    except (OSError, http.client.HTTPException):
        reason = "sin conexión con el servidor o respuesta HTTP incompleta"
    except ValueError:
        reason = "respuesta del servidor no es JSON válido"
    except Exception:
        # La sonda no vuelca excepciones inesperadas del cliente HTTP ni corta Ctrl+C.
        reason = "error inesperado al consultar el servidor"
    else:
        response_id = reply.get("id") if isinstance(reply, dict) else None
        if not isinstance(reply, dict) or reply.get("jsonrpc") != "2.0" \
                or type(response_id) is not int or response_id != message_id:
            reason = "respuesta JSON-RPC no válida"
        elif "error" in reply:
            # No volcamos el cuerpo, el mensaje remoto ni la URL: pueden contener credenciales.
            reason = "el servidor devolvió un error JSON-RPC"
        elif isinstance(reply.get("result"), dict):
            return reply["result"]
        else:
            reason = "resultado JSON-RPC no válido"
    print(f"GerarAI MCP: falló {method}: {reason}", file=sys.stderr)
    return None


def check(url: str, token: str, opener=None) -> int:
    if _check_request(url, token, 1, "ping", opener=opener) is None:
        return 1
    listing = _check_request(url, token, 2, "tools/list", opener=opener)
    if listing is None:
        return 1
    tools = listing.get("tools")
    if not isinstance(tools, list) or not all(
        isinstance(tool, dict) and isinstance(tool.get("name"), str) and tool["name"].strip()
        and isinstance(tool.get("inputSchema"), dict) and tool["inputSchema"].get("type") == "object"
        for tool in tools
    ):
        print("GerarAI MCP: falló tools/list: lista de herramientas no válida", file=sys.stderr)
        return 1
    # El conteo es útil incluso si la clave no tiene herramientas. No mostramos texto remoto ni URLs.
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
