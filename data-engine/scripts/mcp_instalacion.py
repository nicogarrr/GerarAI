#!/usr/bin/env python3
"""Instalacion en 1 clic del MCP de GerarAI: deep links y snippets.

Genera, sin tocar la red:
- Cursor: deep link cursor://anysphere.cursor-deeplink/mcp/install
- VS Code: deep link vscode:mcp/install
- Claude Code: comando `claude mcp add`
- Claude Desktop / Cursor / Windsurf / VS Code: snippet JSON para pegar
  (transporte HTTP directo o puente stdio con mcp_stdio.py)

La clave se lee de GERARAI_MCP_TOKEN solo si pasas --con-clave; por defecto
sale el marcador <TU_CLAVE> para no filtrarla en capturas ni en el historial.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import urllib.parse

DEFAULT_URL = "https://gerarai.es/api/mcp"
PLACEHOLDER = "<TU_CLAVE>"


def http_config(url: str, token: str) -> dict:
    return {
        "url": url,
        "headers": {"Authorization": f"Bearer {token}"},
    }


def cursor_deep_link(url: str, token: str) -> str:
    config = base64.b64encode(
        json.dumps(http_config(url, token)).encode("utf-8")
    ).decode("ascii")
    return (
        "cursor://anysphere.cursor-deeplink/mcp/install"
        f"?name=gerarai&config={urllib.parse.quote(config)}"
    )


def vscode_deep_link(url: str, token: str) -> str:
    payload = {"name": "gerarai", "type": "http", **http_config(url, token)}
    return "vscode:mcp/install?" + urllib.parse.quote(json.dumps(payload))


def claude_code_command(url: str, token: str) -> str:
    return (
        f'claude mcp add --transport http gerarai {url} '
        f'--header "Authorization: Bearer {token}"'
    )


def stdio_snippet(url: str, token: str, script_path: str) -> dict:
    return {
        "mcpServers": {
            "gerarai": {
                "command": "python3",
                "args": [script_path],
                "env": {"GERARAI_MCP_URL": url, "GERARAI_MCP_TOKEN": token},
            }
        }
    }


def http_snippet(url: str, token: str) -> dict:
    return {"mcpServers": {"gerarai": {"type": "http", **http_config(url, token)}}}


def render(url: str, token: str, script_path: str) -> str:
    lines = [
        "# GerarAI MCP: instalacion en 1 clic",
        "",
        "## Cursor (1 clic)",
        cursor_deep_link(url, token),
        "",
        "## VS Code (1 clic)",
        vscode_deep_link(url, token),
        "",
        "## Claude Code (1 comando)",
        claude_code_command(url, token),
        "",
        "## Claude Desktop / Windsurf / Cursor (pegar en la config MCP, puente stdio)",
        json.dumps(stdio_snippet(url, token, script_path), indent=2, ensure_ascii=False),
        "",
        "## Cliente con transporte HTTP (pegar en la config MCP)",
        json.dumps(http_snippet(url, token), indent=2, ensure_ascii=False),
        "",
        "Comprueba la conexion: GERARAI_MCP_TOKEN=<clave> python3 "
        f"{script_path} --check",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=os.environ.get("GERARAI_MCP_URL", DEFAULT_URL))
    parser.add_argument(
        "--con-clave", action="store_true",
        help="Incrusta GERARAI_MCP_TOKEN en los enlaces (no lo compartas)",
    )
    parser.add_argument(
        "--script", default="data-engine/scripts/mcp_stdio.py",
        help="Ruta a mcp_stdio.py para el snippet stdio",
    )
    args = parser.parse_args(argv)
    token = PLACEHOLDER
    if args.con_clave:
        token = os.environ.get("GERARAI_MCP_TOKEN", "").strip()
        if not token:
            parser.error("--con-clave exige GERARAI_MCP_TOKEN en el entorno")
    print(render(args.url, token, args.script))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
