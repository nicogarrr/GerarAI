"""Servidor MCP de solo lectura: registro y despacho JSON-RPC puros.

Expone herramientas de consulta (cartera, precios, tesis) a clientes MCP sin
ninguna vía de escritura: el registro rechaza herramientas cuyo nombre
contenga verbos de escritura y las marcadas como no-lectura, y el despacho
solo conoce ``initialize``, ``ping``, ``tools/list`` y ``tools/call``.

Encendido por defecto (2026-12-16), igual que en config.py: la
autenticación por clave API + scopes vive en la ruta. Apagar con
``MCP_SOLO_LECTURA_ENABLED=0``/``false``/``off``; con el flag apagado todo
método salvo ``ping`` responde error de desactivado.
El transporte HTTP y la autenticación viven en
app/api/routes/mcp_readonly.py (flag, token Bearer, limite de ritmo); este
módulo no abre sockets ni toca la base de datos.

Contrato IA-friendly: lo que ``tools/list`` anuncia (descripciones,
``inputSchema`` con descripciones/defaults/ejemplos por argumento,
``outputSchema``, título y anotaciones) es lo que el despacho exige. Un
argumento desconocido, ausente o fuera de rango es un error -32602 que
dice qué corregir (con ``error.data`` estructurado), nunca se ignora en
silencio: un typo no puede parecer un filtro aplicado.
"""

from __future__ import annotations

import difflib
import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass

FLAG = "MCP_SOLO_LECTURA_ENABLED"
_VERSION_PROTOCOLO = "2025-03-26"
# Versiones que este servidor sabe hablar; se negocia la del cliente si
# esta entre ellas y, si no, se responde la nuestra (el cliente decide).
_VERSIONES_SOPORTADAS = ("2024-11-05", "2025-03-26", "2025-06-18")
_METODOS = ("initialize", "ping", "tools/list", "tools/call")
_INSTRUCCIONES = (
    "GerarAI de solo lectura. Flujo recomendado: si solo conoces el nombre "
    "de una empresa, busca primero su ticker exacto con consultar_empresas "
    "y reutilízalo en el resto de herramientas; usa consultar_sectores / "
    "consultar_bolsas para descubrir valores de filtro y "
    "consultar_metricas_empresa para descubrir claves de métrica. Solo se "
    "anuncian las herramientas que permiten los scopes de tu clave: si una "
    "no aparece en tools/list, no la llames. Los argumentos se validan "
    "contra el inputSchema anunciado (un argumento desconocido o fuera de "
    "rango es un error -32602 que dice qué corregir, nunca se ignora en "
    "silencio). Una lista vacía significa «sin datos registrados», no un "
    "error: dilo así y no inventes el dato. Cuando una respuesta traiga "
    "has_more=true, continúa con offset=next_offset. Cita la fecha y la "
    "fuente de cada precio o dato que uses. Sin herramientas de escritura. "
    "Investigación, no asesoramiento financiero."
)
_VERBOS_ESCRITURA = frozenset(
    {
        "crear", "create", "borrar", "delete", "eliminar", "actualizar",
        "update", "editar", "edit", "ejecutar", "execute", "comprar", "buy",
        "vender", "sell", "enviar", "send", "guardar", "save", "publicar",
        "publish", "orden", "order", "trade", "transferir", "transfer",
    }
)


def enabled() -> bool:
    return os.environ.get(FLAG, "").strip().lower() not in ("0", "false", "off")


@dataclass(frozen=True)
class Herramienta:
    nombre: str
    descripcion: str
    manejador: Callable[[dict], object]
    solo_lectura: bool = True
    # Esquema JSON de argumentos que se anuncia en tools/list; sin el, el
    # cliente no sabe que puede pedir. None = sin argumentos. El despacho
    # valida los argumentos contra este esquema antes de llamar al
    # manejador: lo anunciado y lo aceptado son el mismo contrato.
    esquema: dict | None = None
    # Esquema JSON del resultado (structuredContent), si se anuncia.
    esquema_salida: dict | None = None
    # Titulo legible para clientes que lo muestran; None = derivado del
    # nombre (consultar_ultimo_cierre -> "Consultar ultimo cierre").
    titulo: str | None = None


def _titulo(nombre: str) -> str:
    palabras = [
        palabra.upper() if palabra in ("dca", "mcp") else palabra
        for palabra in nombre.split("_")
    ]
    titulo = " ".join(palabras)
    return titulo[:1].upper() + titulo[1:]


class ErrorHerramienta(Exception):
    """Error seguro de una herramienta: codigo y mensaje aptos para el cable.

    Para argumentos no validos o datos ausentes. Cualquier otra excepcion se
    sigue tapando como -32603 sin detalle interno. ``datos`` viaja como
    ``error.data`` de JSON-RPC: que argumento fallo, que se esperaba y que
    valores valen, para que un cliente IA corrija sin adivinar.
    """

    def __init__(self, codigo: int, mensaje: str,
                 datos: dict | None = None) -> None:
        super().__init__(mensaje)
        self.codigo = codigo
        self.mensaje = mensaje
        self.datos = datos


def _sugerencias(nombre: str, candidatos: list[str]) -> list[str]:
    return difflib.get_close_matches(nombre, candidatos, n=3, cutoff=0.5)


def _fallo_argumento(herramienta: Herramienta, mensaje: str,
                     datos: dict) -> ErrorHerramienta:
    propiedades = (herramienta.esquema or {}).get("properties") or {}
    return ErrorHerramienta(
        -32602, mensaje,
        datos={"tool": herramienta.nombre,
               "allowedArguments": sorted(propiedades), **datos})


def _tipo_valido(valor: object, tipo: str) -> bool:
    if tipo == "string":
        return isinstance(valor, str)
    if tipo == "integer":
        return isinstance(valor, int) and not isinstance(valor, bool)
    if tipo == "number":
        return isinstance(valor, (int, float)) and not isinstance(valor, bool)
    if tipo == "boolean":
        return isinstance(valor, bool)
    if tipo == "array":
        return isinstance(valor, list)
    if tipo == "object":
        return isinstance(valor, dict)
    return True


def _validar_valor(herramienta: Herramienta, clave: str, valor: object,
                   esquema: dict) -> None:
    """Un argumento contra su fragmento de inputSchema (subconjunto usado).

    Solo se comprueba lo que el registro anuncia (type, enum, pattern,
    min/max, longitudes, items): si el esquema promete algo, el servidor
    lo exige con un error que dice como corregirlo.
    """

    def fallo(esperado: str) -> None:
        raise _fallo_argumento(
            herramienta,
            f"Argumento '{clave}' no válido en {herramienta.nombre}: "
            f"se espera {esperado}",
            {"argument": clave, "expected": esperado})

    tipo = esquema.get("type")
    if tipo and not _tipo_valido(valor, tipo):
        fallo(f"un valor de tipo {tipo}")
    if "enum" in esquema and valor not in esquema["enum"]:
        fallo(f"uno de {esquema['enum']}")
    if isinstance(valor, str):
        if len(valor) < esquema.get("minLength", 0):
            fallo(f"texto de al menos {esquema['minLength']} caracteres")
        if "maxLength" in esquema and len(valor) > esquema["maxLength"]:
            fallo(f"texto de como máximo {esquema['maxLength']} caracteres")
        if "pattern" in esquema and not re.search(esquema["pattern"], valor):
            ejemplos = esquema.get("examples")
            fallo("texto con el formato anunciado"
                  + (f", p. ej. {ejemplos[0]!r}" if ejemplos else ""))
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        if "minimum" in esquema and valor < esquema["minimum"]:
            fallo(f"un número >= {esquema['minimum']}")
        if "maximum" in esquema and valor > esquema["maximum"]:
            fallo(f"un número <= {esquema['maximum']} "
                  f"(pide como máximo {esquema['maximum']} por llamada)")
    if isinstance(valor, list):
        if len(valor) < esquema.get("minItems", 0):
            fallo(f"una lista de al menos {esquema['minItems']} elementos")
        if "maxItems" in esquema and len(valor) > esquema["maxItems"]:
            fallo(f"una lista de como máximo {esquema['maxItems']} elementos")
        if esquema.get("uniqueItems") and len(set(map(str, valor))) != len(valor):
            fallo("una lista sin elementos repetidos")
        items = esquema.get("items")
        if items:
            for elemento in valor:
                _validar_valor(herramienta, clave, elemento, items)


def _validar_argumentos(herramienta: Herramienta, argumentos: dict) -> None:
    esquema = herramienta.esquema or {"type": "object", "properties": {}}
    propiedades = esquema.get("properties") or {}
    desconocidos = sorted(set(argumentos) - set(propiedades))
    if desconocidos:
        # additionalProperties:false anunciado pero no exigido era una
        # trampa para clientes IA: un typo (tickr, limt) se ignoraba y la
        # respuesta parecia filtrada cuando no lo estaba.
        sugerencias = {
            clave: _sugerencias(clave, sorted(propiedades))
            for clave in desconocidos
        }
        detalle = "; ".join(
            f"'{clave}'" + (f" (¿querías decir '{sugerencias[clave][0]}'?)"
                            if sugerencias[clave] else "")
            for clave in desconocidos)
        admitidos = ", ".join(sorted(propiedades)) or "ninguno"
        raise _fallo_argumento(
            herramienta,
            f"Argumento no admitido en {herramienta.nombre}: {detalle}. "
            f"Argumentos admitidos: {admitidos}",
            {"unknownArguments": desconocidos, "suggestions": sugerencias})
    for clave in esquema.get("required") or []:
        if argumentos.get(clave) is None:
            descripcion = (propiedades.get(clave) or {}).get("description")
            raise _fallo_argumento(
                herramienta,
                f"Falta el argumento obligatorio '{clave}' en "
                f"{herramienta.nombre}"
                + (f": {descripcion}" if descripcion else ""),
                {"argument": clave, "expected": "argumento obligatorio"})
    for clave, valor in argumentos.items():
        # null en un opcional = omitido (varios manejadores ya lo tratan
        # asi); en un obligatorio ya ha fallado arriba.
        if valor is not None:
            _validar_valor(herramienta, clave, valor, propiedades[clave])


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
        herramientas = []
        for h in sorted(self._herramientas.values(), key=lambda h: h.nombre):
            titulo = h.titulo or _titulo(h.nombre)
            herramienta = {
                "name": h.nombre,
                "title": titulo,
                "description": h.descripcion,
                "inputSchema": h.esquema or {
                    "type": "object", "properties": {},
                    "additionalProperties": False,
                },
                "annotations": {
                    "title": titulo,
                    "readOnlyHint": True,
                    "idempotentHint": True,
                    "openWorldHint": False,
                    "destructiveHint": False,
                },
            }
            if h.esquema_salida:
                herramienta["outputSchema"] = h.esquema_salida
            herramientas.append(herramienta)
        return herramientas

    def nombres(self) -> list[str]:
        return sorted(self._herramientas)

    def llamar(self, nombre: str, argumentos: dict) -> object:
        herramienta = self._herramientas.get(nombre)
        if herramienta is None:
            raise KeyError(nombre)
        _validar_argumentos(herramienta, argumentos)
        # null en un opcional = omitido tambien para el manejador (sin
        # esto, limit=null pasaba la validacion y explotaba dentro).
        limpios = {k: v for k, v in argumentos.items() if v is not None}
        return herramienta.manejador(limpios)


def _error(id_: object, codigo: int, mensaje: str,
           datos: dict | None = None) -> dict:
    error = {"code": codigo, "message": mensaje}
    if datos:
        error["data"] = datos
    return {"jsonrpc": "2.0", "id": id_, "error": error}


def despachar(
    registro: RegistroMCP, mensaje: dict, *, activado: bool | None = None
) -> dict | None:
    """Un mensaje JSON-RPC de entrada, una respuesta (o ``None`` si es aviso).

    ``activado`` permite al transporte HTTP, que ya comprobo flag y token,
    despachar sin releer el entorno; por defecto manda el flag del entorno.
    """
    if not isinstance(mensaje, dict) or mensaje.get("jsonrpc") != "2.0":
        return _error(None, -32600, "mensaje JSON-RPC no válido: se espera "
                                    '{"jsonrpc": "2.0", "id": ..., '
                                    '"method": ..., "params": {...}}')
    metodo = mensaje.get("method")
    id_ = mensaje.get("id")
    # Notificacion = sin id (o metodo notifications/*). Un id null explicito
    # es una peticion que espera respuesta con id null; tratarlo como aviso
    # dejaba al cliente esperando para siempre.
    if "id" not in mensaje or (
            isinstance(metodo, str) and metodo.startswith("notifications/")):
        return None
    if not isinstance(metodo, str) or not metodo:
        return _error(id_, -32600, "method debe ser texto; métodos "
                                   f"admitidos: {', '.join(_METODOS)}",
                      datos={"allowedMethods": list(_METODOS)})
    if metodo == "ping":
        return {"jsonrpc": "2.0", "id": id_, "result": {}}
    if not (enabled() if activado is None else activado):
        return _error(id_, -32000, "MCP de solo lectura desactivado")
    if metodo == "initialize":
        params = mensaje.get("params") or {}
        pedida = params.get("protocolVersion") if isinstance(params, dict) else None
        version = pedida if pedida in _VERSIONES_SOPORTADAS else _VERSION_PROTOCOLO
        return {
            "jsonrpc": "2.0",
            "id": id_,
            "result": {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {
                    "name": "gerarai-solo-lectura",
                    "title": "GerarAI (solo lectura)",
                    "version": "2",
                },
                "instructions": _INSTRUCCIONES,
            },
        }
    if metodo == "tools/list":
        return {"jsonrpc": "2.0", "id": id_, "result": {"tools": registro.listar()}}
    if metodo == "tools/call":
        params = mensaje.get("params") or {}
        if not isinstance(params, dict):
            return _error(id_, -32602, "params de tools/call debe ser un objeto "
                                       '{"name": ..., "arguments": {...}}')
        nombre = params.get("name")
        if not isinstance(nombre, str) or not nombre:
            return _error(id_, -32602, "params.name es obligatorio: el nombre "
                                       "exacto de una herramienta de tools/list",
                          datos={"argument": "name",
                                 "expected": "nombre exacto de tools/list"})
        argumentos = params.get("arguments")
        if argumentos is None:
            argumentos = {}
        if not isinstance(argumentos, dict):
            return _error(id_, -32602, "params.arguments debe ser un objeto con "
                                       "los argumentos del inputSchema de la "
                                       "herramienta (o omitirse si no lleva)")
        try:
            resultado = registro.llamar(nombre, argumentos)
        except KeyError:
            # Solo se sugiere entre las herramientas visibles para esta
            # clave: una herramienta fuera de scope ni se confirma ni se
            # sugiere.
            sugerencias = _sugerencias(nombre, registro.nombres())
            mensaje_error = (
                f"herramienta no disponible: '{nombre}'. Este servidor es de "
                "solo lectura y solo anuncia en tools/list las herramientas "
                "que permiten los scopes de tu clave"
                + (f"; ¿querías decir {', '.join(sugerencias)}?"
                   if sugerencias else
                   "; revisa tools/list y los scopes de tu clave"))
            return _error(id_, -32602, mensaje_error,
                          datos={"tool": nombre, "suggestions": sugerencias,
                                 "availableCount": len(registro.nombres())})
        except ErrorHerramienta as error:
            return _error(id_, error.codigo, error.mensaje, datos=error.datos)
        except Exception:  # el detalle interno no sale por el cable
            return _error(id_, -32603, "la herramienta falló al consultar; "
                                       "reinténtalo y, si persiste, revisa "
                                       "que los argumentos sean los del "
                                       "inputSchema anunciado")
        try:
            texto = (
                json.dumps(resultado, ensure_ascii=False)
                if isinstance(resultado, (dict, list))
                else str(resultado)
            )
        except (TypeError, ValueError):
            # Resultado no serializable (Decimal, datetime...): mismo
            # -32603 sin detalle que un fallo de la herramienta, no un 500.
            return _error(id_, -32603, "la herramienta falló al consultar")
        respuesta = {
            "content": [{"type": "text", "text": texto}],
            "isError": False,
        }
        if isinstance(resultado, dict):
            respuesta["structuredContent"] = resultado
        return {"jsonrpc": "2.0", "id": id_, "result": respuesta}
    return _error(id_, -32601, f"método no admitido: {metodo!r}; métodos "
                               f"admitidos: {', '.join(_METODOS)}",
                  datos={"allowedMethods": list(_METODOS)})
