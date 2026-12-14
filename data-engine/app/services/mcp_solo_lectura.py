"""Servidor MCP de solo lectura: registro y despacho JSON-RPC puros.

Expone herramientas de consulta (cartera, precios, tesis) a clientes MCP sin
ninguna vía de escritura: el registro rechaza herramientas cuyo nombre
contenga verbos de escritura y las marcadas como no-lectura, y el despacho
solo conoce ``initialize``, ``ping``, ``tools/list`` y ``tools/call``.

Tras flag apagado: ``MCP_SOLO_LECTURA_ENABLED`` (solo ``1``/``true``). Con
el flag apagado todo método salvo ``ping`` responde error de desactivado.
El transporte (stdio/HTTP) y la autenticación del tenant se cablean aparte;
este módulo no abre sockets ni toca la base de datos.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import dataclass

FLAG = "MCP_SOLO_LECTURA_ENABLED"
_VERSION_PROTOCOLO = "2024-11-05"
_VERBOS_ESCRITURA = frozenset(
    {
        "crear", "create", "borrar", "delete", "eliminar", "actualizar",
        "update", "editar", "edit", "ejecutar", "execute", "comprar", "buy",
        "vender", "sell", "enviar", "send", "guardar", "save", "publicar",
        "publish", "orden", "order", "trade", "transferir", "transfer",
    }
)


def enabled() -> bool:
    return os.environ.get(FLAG, "").strip().lower() in ("1", "true")


@dataclass(frozen=True)
class Herramienta:
    nombre: str
    descripcion: str
    manejador: Callable[[dict], object]
    solo_lectura: bool = True


class RegistroMCP:
    def __init__(self) -> None:
        self._herramientas: dict[str, Herramienta] = {}

    def registrar(self, herramienta: Herramienta) -> None:
        nombre = herramienta.nombre.strip()
        if not re.fullmatch(r"[a-z][a-z0-9_]*", nombre):
            raise ValueError(f"nombre de herramienta no válido: {nombre!r}")
        if not herramienta.solo_lectura:
            raise ValueError(f"{nombre}: este registro es solo de lectura")
        verbos = set(nombre.split("_")) & _VERBOS_ESCRITURA
        if verbos:
            raise ValueError(f"{nombre}: verbo de escritura no admitido: {sorted(verbos)}")
        if nombre in self._herramientas:
            raise ValueError(f"{nombre}: ya registrada")
        self._herramientas[nombre] = herramienta

    def listar(self) -> list[dict]:
        return [
            {
                "name": h.nombre,
                "description": h.descripcion,
                "inputSchema": {"type": "object", "properties": {}},
                "annotations": {"readOnlyHint": True},
            }
            for h in sorted(self._herramientas.values(), key=lambda h: h.nombre)
        ]

    def llamar(self, nombre: str, argumentos: dict) -> object:
        herramienta = self._herramientas.get(nombre)
        if herramienta is None:
            raise KeyError(nombre)
        return herramienta.manejador(argumentos)


def _error(id_: object, codigo: int, mensaje: str) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": codigo, "message": mensaje}}


def despachar(registro: RegistroMCP, mensaje: dict) -> dict | None:
    """Un mensaje JSON-RPC de entrada, una respuesta (o ``None`` si es aviso)."""
    if not isinstance(mensaje, dict) or mensaje.get("jsonrpc") != "2.0":
        return _error(None, -32600, "mensaje JSON-RPC no válido")
    metodo = mensaje.get("method")
    id_ = mensaje.get("id")
    if id_ is None:  # notificación: no lleva respuesta
        return None
    if metodo == "ping":
        return {"jsonrpc": "2.0", "id": id_, "result": {}}
    if not enabled():
        return _error(id_, -32000, "MCP de solo lectura desactivado")
    if metodo == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": id_,
            "result": {
                "protocolVersion": _VERSION_PROTOCOLO,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "gerarai-solo-lectura", "version": "1"},
            },
        }
    if metodo == "tools/list":
        return {"jsonrpc": "2.0", "id": id_, "result": {"tools": registro.listar()}}
    if metodo == "tools/call":
        params = mensaje.get("params") or {}
        nombre = params.get("name")
        argumentos = params.get("arguments") or {}
        if not isinstance(nombre, str) or not isinstance(argumentos, dict):
            return _error(id_, -32602, "params de tools/call no válidos")
        try:
            resultado = registro.llamar(nombre, argumentos)
        except KeyError:
            return _error(id_, -32602, f"herramienta desconocida: {nombre}")
        except Exception:  # el detalle interno no sale por el cable
            return _error(id_, -32603, "la herramienta falló al consultar")
        return {
            "jsonrpc": "2.0",
            "id": id_,
            "result": {"content": [{"type": "text", "text": str(resultado)}], "isError": False},
        }
    return _error(id_, -32601, f"método no admitido: {metodo!r}")
