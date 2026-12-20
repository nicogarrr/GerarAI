"""Fronteras del MCP de solo lectura: registro, flag y despacho."""

from __future__ import annotations

import pytest

from app.services.mcp_solo_lectura import Herramienta, RegistroMCP, despachar


def _registro():
    registro = RegistroMCP()
    registro.registrar(Herramienta("consultar_cartera", "Cartera actual", lambda args: {"ok": True}))
    return registro


def _mensaje(metodo, params=None, id_=1):
    return {"jsonrpc": "2.0", "id": id_, "method": metodo, "params": params or {}}


def test_registro_rechaza_escritura():
    registro = RegistroMCP()
    with pytest.raises(ValueError):
        registro.registrar(Herramienta("comprar_accion", "x", lambda a: None))
    with pytest.raises(ValueError):
        registro.registrar(Herramienta("consultar_algo", "x", lambda a: None, solo_lectura=False))
    with pytest.raises(ValueError):
        registro.registrar(Herramienta("Nombre Mal", "x", lambda a: None))
    registro.registrar(Herramienta("consultar_precio", "x", lambda a: 1))
    with pytest.raises(ValueError):
        registro.registrar(Herramienta("consultar_precio", "x", lambda a: 2))


def test_flag_encendido_por_defecto_y_apagable(monkeypatch):
    # Sin variable nace encendido (la ruta exige clave API + scopes);
    # apagarlo a mano deja solo ping.
    monkeypatch.delenv("MCP_SOLO_LECTURA_ENABLED", raising=False)
    assert "tools" in despachar(_registro(), _mensaje("tools/list"))["result"]
    monkeypatch.setenv("MCP_SOLO_LECTURA_ENABLED", "false")
    assert despachar(_registro(), _mensaje("ping"))["result"] == {}
    respuesta = despachar(_registro(), _mensaje("tools/list"))
    assert respuesta["error"]["code"] == -32000


def test_despacho_completo_encendido(monkeypatch):
    monkeypatch.setenv("MCP_SOLO_LECTURA_ENABLED", "1")
    registro = _registro()
    inicio = despachar(registro, _mensaje("initialize"))
    assert inicio["result"]["serverInfo"]["name"] == "gerarai-solo-lectura"
    lista = despachar(registro, _mensaje("tools/list"))
    assert lista["result"]["tools"][0]["annotations"]["readOnlyHint"] is True
    llamada = despachar(registro, _mensaje("tools/call", {"name": "consultar_cartera", "arguments": {}}))
    assert llamada["result"]["isError"] is False
    desconocida = despachar(registro, _mensaje("tools/call", {"name": "borrar_todo"}))
    assert desconocida["error"]["code"] == -32602
    assert despachar(registro, _mensaje("resources/list"))["error"]["code"] == -32601


def test_avisos_y_mensajes_invalidos(monkeypatch):
    monkeypatch.setenv("MCP_SOLO_LECTURA_ENABLED", "1")
    assert despachar(_registro(), {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert despachar(_registro(), {"method": "ping"})["error"]["code"] == -32600
    assert despachar(_registro(), "no-es-dict")["error"]["code"] == -32600


def test_fallo_de_herramienta_no_filtra_detalle(monkeypatch):
    monkeypatch.setenv("MCP_SOLO_LECTURA_ENABLED", "1")
    registro = RegistroMCP()

    def explota(args):
        raise RuntimeError("secreto interno")

    registro.registrar(Herramienta("consultar_roto", "x", explota))
    respuesta = despachar(registro, _mensaje("tools/call", {"name": "consultar_roto"}))
    assert respuesta["error"]["code"] == -32603
    assert "secreto" not in respuesta["error"]["message"]


def test_params_no_dict_es_menos_32602_no_500(monkeypatch):
    monkeypatch.setenv("MCP_SOLO_LECTURA_ENABLED", "1")
    for params in ([1, 2], "texto", 42):
        respuesta = despachar(
            _registro(),
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params},
        )
        assert respuesta["error"]["code"] == -32602


def test_resultado_no_serializable_es_menos_32603(monkeypatch):
    monkeypatch.setenv("MCP_SOLO_LECTURA_ENABLED", "1")
    registro = RegistroMCP()
    registro.registrar(
        Herramienta("consultar_roto", "x", lambda args: {"valor": object()})
    )
    respuesta = despachar(registro, _mensaje("tools/call", {"name": "consultar_roto"}))
    assert respuesta["error"]["code"] == -32603


def _registro_con_esquema():
    registro = RegistroMCP()
    registro.registrar(Herramienta(
        "consultar_empresa", "Ficha de una empresa. Solo lectura.",
        lambda args: {"ticker": args["ticker"]},
        esquema={
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Ticker exacto.",
                           "pattern": r"^\s*[A-Z]{1,20}\s*$",
                           "examples": ["SAN"]},
                "limit": {"type": "integer", "minimum": 1, "maximum": 30,
                          "default": 10, "description": "Filas."},
            },
            "required": ["ticker"], "additionalProperties": False,
        },
        esquema_salida={"type": "object", "additionalProperties": True},
    ))
    return registro


def test_tools_list_anuncia_titulo_anotaciones_y_output_schema(monkeypatch):
    monkeypatch.setenv("MCP_SOLO_LECTURA_ENABLED", "1")
    herramienta = despachar(
        _registro_con_esquema(), _mensaje("tools/list"))["result"]["tools"][0]
    assert herramienta["title"] == "Consultar empresa"
    assert herramienta["annotations"]["idempotentHint"] is True
    assert herramienta["annotations"]["readOnlyHint"] is True
    assert herramienta["outputSchema"]["type"] == "object"
    inicio = despachar(_registro_con_esquema(), _mensaje("initialize"))
    assert inicio["result"]["serverInfo"]["title"]
    assert inicio["result"]["capabilities"]["tools"]["listChanged"] is False
    assert "consultar_empresas" in inicio["result"]["instructions"]


def test_argumento_desconocido_no_se_ignora_y_sugiere(monkeypatch):
    # additionalProperties:false anunciado pero no exigido: un typo se
    # ignoraba y la respuesta parecia filtrada cuando no lo estaba.
    monkeypatch.setenv("MCP_SOLO_LECTURA_ENABLED", "1")
    respuesta = despachar(_registro_con_esquema(), _mensaje(
        "tools/call",
        {"name": "consultar_empresa", "arguments": {"tickr": "SAN"}}))
    assert respuesta["error"]["code"] == -32602
    assert "ticker" in respuesta["error"]["message"]
    assert respuesta["error"]["data"]["suggestions"]["tickr"] == ["ticker"]
    assert respuesta["error"]["data"]["allowedArguments"] == ["limit", "ticker"]


def test_argumentos_validados_contra_el_esquema_anunciado(monkeypatch):
    monkeypatch.setenv("MCP_SOLO_LECTURA_ENABLED", "1")
    registro = _registro_con_esquema()

    def llama(argumentos):
        return despachar(registro, _mensaje(
            "tools/call",
            {"name": "consultar_empresa", "arguments": argumentos}))

    falta = llama({})
    assert falta["error"]["code"] == -32602
    assert "obligatorio 'ticker'" in falta["error"]["message"]
    assert llama({"ticker": "san"})["error"]["code"] == -32602  # pattern
    assert llama({"ticker": 42})["error"]["code"] == -32602  # type
    exceso = llama({"ticker": "SAN", "limit": 60})
    assert exceso["error"]["code"] == -32602  # maximum, sin recorte mudo
    assert "<= 30" in exceso["error"]["message"]
    # null en un opcional = omitido, tambien para el manejador.
    ok = llama({"ticker": "SAN", "limit": None})
    assert ok["result"]["structuredContent"] == {"ticker": "SAN"}


def test_herramienta_desconocida_sugiere_entre_las_visibles(monkeypatch):
    monkeypatch.setenv("MCP_SOLO_LECTURA_ENABLED", "1")
    respuesta = despachar(_registro_con_esquema(), _mensaje(
        "tools/call", {"name": "consultar_empresas", "arguments": {}}))
    assert respuesta["error"]["code"] == -32602
    assert respuesta["error"]["data"]["suggestions"] == ["consultar_empresa"]


def test_id_null_es_peticion_y_sin_id_es_aviso(monkeypatch):
    monkeypatch.setenv("MCP_SOLO_LECTURA_ENABLED", "1")
    respuesta = despachar(
        _registro(), {"jsonrpc": "2.0", "id": None, "method": "ping"})
    assert respuesta == {"jsonrpc": "2.0", "id": None, "result": {}}
    assert despachar(
        _registro(),
        {"jsonrpc": "2.0", "id": None,
         "method": "notifications/initialized"}) is None
    metodo_malo = despachar(
        _registro(), {"jsonrpc": "2.0", "id": 1, "method": "resources/list"})
    assert metodo_malo["error"]["code"] == -32601
    assert "tools/list" in metodo_malo["error"]["message"]
