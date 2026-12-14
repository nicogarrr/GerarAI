"""Servidor MCP de solo lectura: registro y despacho JSON-RPC puros.

Expone herramientas de consulta (cartera, precios, tesis) a clientes MCP sin
ninguna vía de escritura: el registro rechaza herramientas cuyo nombre
contenga verbos de escritura y las marcadas como no-lectura, y el despacho
solo conoce ``initialize``, ``ping``, ``tools/list`` y ``tools/call``.

Tras flag apagado: ``MCP_SOLO_LECTURA_ENABLED`` (solo ``1``/``true``). Con
el flag apagado todo método salvo ``ping`` responde error de desactivado.
El transporte HTTP y la autenticación viven en
app/api/routes/mcp_readonly.py (flag, token Bearer, limite de ritmo); este
módulo no abre sockets ni toca la base de datos.
"""

from __future__ import annotations

import json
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
    # Esquema JSON de argumentos que se anuncia en tools/list; sin el, el
    # cliente no sabe que puede pedir. None = sin argumentos.
    esquema: dict | None = None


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
                "inputSchema": h.esquema or {"type": "object", "properties": {}},
                "annotations": {"readOnlyHint": True},
            }
            for h in sorted(self._herramientas.values(), key=lambda h: h.nombre)
        ]

    def llamar(self, nombre: str, argumentos: dict) -> object:
        herramienta = self._herramientas.get(nombre)
        if herramienta is None:
            raise KeyError(nombre)
        return herramienta.manejador(argumentos)


class ErrorHerramienta(Exception):
    """Error seguro de una herramienta: codigo y mensaje aptos para el cable.

    Para argumentos no validos o datos ausentes. Cualquier otra excepcion se
    sigue tapando como -32603 sin detalle interno.
    """

    def __init__(self, codigo: int, mensaje: str) -> None:
        super().__init__(mensaje)
        self.codigo = codigo
        self.mensaje = mensaje


def _error(id_: object, codigo: int, mensaje: str) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": codigo, "message": mensaje}}


def despachar(
    registro: RegistroMCP, mensaje: dict, *, activado: bool | None = None
) -> dict | None:
    """Un mensaje JSON-RPC de entrada, una respuesta (o ``None`` si es aviso).

    ``activado`` permite al transporte HTTP, que ya comprobo flag y token,
    despachar sin releer el entorno; por defecto manda el flag del entorno.
    """
    if not isinstance(mensaje, dict) or mensaje.get("jsonrpc") != "2.0":
        return _error(None, -32600, "mensaje JSON-RPC no válido")
    metodo = mensaje.get("method")
    id_ = mensaje.get("id")
    if id_ is None:  # notificación: no lleva respuesta
        return None
    if metodo == "ping":
        return {"jsonrpc": "2.0", "id": id_, "result": {}}
    if not (enabled() if activado is None else activado):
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
            return _error(
                id_, -32602,
                "herramienta no disponible: este servidor es de solo lectura",
            )
        except ErrorHerramienta as error:
            return _error(id_, error.codigo, error.mensaje)
        except Exception:  # el detalle interno no sale por el cable
            return _error(id_, -32603, "la herramienta falló al consultar")
        texto = (
            json.dumps(resultado, ensure_ascii=False)
            if isinstance(resultado, (dict, list))
            else str(resultado)
        )
        respuesta = {
            "content": [{"type": "text", "text": texto}],
            "isError": False,
        }
        if isinstance(resultado, dict):
            respuesta["structuredContent"] = resultado
        return {"jsonrpc": "2.0", "id": id_, "result": respuesta}
    return _error(id_, -32601, f"método no admitido: {metodo!r}")
