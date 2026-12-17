"""Contrato desarrollador verificable de la API pública v1.

Auditoría dev 2026-12-16: 11 de 12 endpoints anunciaban un 200 sin
esquema (solo watchlist estaba tipada), así que un cliente generado
desde el OpenAPI recibía ``{data, meta}`` sin campos. Este test ata el
documento entero: cada operación con esquema 200 tipado y ejemplo,
errores con ejemplo y cabeceras, security Bearer/X-API-Key como
alternativas y las extensiones de CORS/auth/MCP/sandbox declaradas.
"""
from app.schemas.public_v1 import PUBLIC_V1_RESPONSES
from app.services.public_api import openapi_document

ERROR_STATUSES = ("401", "403", "404", "405", "422", "429", "500", "502", "503")


def _operations(doc):
    return {
        path: item["get"]
        for path, item in doc["paths"].items()
    }


def test_toda_operacion_tiene_200_tipado_con_ejemplo():
    doc = openapi_document()
    schemas = doc["components"]["schemas"]
    # Los 13 sobres tipados están publicados como componentes.
    for model in PUBLIC_V1_RESPONSES:
        assert model.__name__ in schemas, model.__name__
    assert len(doc["paths"]) == len(PUBLIC_V1_RESPONSES)
    for path, op in _operations(doc).items():
        ok = op["responses"]["200"]
        schema = ok["content"]["application/json"]["schema"]
        alternatives = schema.get("oneOf", [schema])
        for alternative in alternatives:
            ref = alternative["$ref"]
            name = ref.rsplit("/", 1)[-1]
            assert name in schemas, f"{path}: $ref roto {ref}"
            assert schemas[name].get("example"), f"{path}: {name} sin ejemplo"
        assert op.get("operationId"), f"{path}: sin operationId"
        assert "X-Request-Id" in ok["headers"], path


def test_errores_con_ejemplo_codigo_y_cabeceras():
    doc = openapi_document()
    for path, op in _operations(doc).items():
        for status in ERROR_STATUSES:
            resp = op["responses"][status]
            media = resp["content"]["application/json"]
            assert media["schema"] == {"$ref": "#/components/schemas/Error"}
            example = media["example"]["error"]
            assert example["code"] and example["message"]
            assert example["request_id"]
            if status == "405":
                # Lo genera el relay sin contador: Allow sí, límite no.
                assert "Allow" in resp["headers"], path
                assert "X-RateLimit-Limit" not in resp["headers"], path
            elif status == "503" and path == "/api/v1/openapi.json":
                assert set(resp["headers"]) == {"X-Request-Id"}, path
            else:
                assert "X-RateLimit-Limit" in resp["headers"], (path, status)
                if status == "503":
                    assert resp["headers"]["X-RateLimit-Limit"].get("required") is False
                    assert resp["headers"]["Retry-After"].get("required") is False
        assert "Retry-After" in op["responses"]["429"]["headers"], path
        assert "WWW-Authenticate" in op["responses"]["401"]["headers"], path


def test_auth_bearer_o_x_api_key_sin_cors_ni_sandbox():
    doc = openapi_document()
    schemes = doc["components"]["securitySchemes"]
    assert schemes["bearerAuth"]["scheme"] == "bearer"
    assert schemes["apiKeyHeader"]["name"] == "X-API-Key"
    for path, op in _operations(doc).items():
        if path == "/api/v1/openapi.json":
            assert "security" not in op  # el contrato se lee sin clave
        else:
            # Alternativas (OR), nunca las dos a la vez.
            assert op["security"] == [{"bearerAuth": []}, {"apiKeyHeader": []}], path
            if path != "/api/v1/me":
                assert op["x-required-scope"].endswith(":read"), path
    assert doc["x-cors"]["enabled"] is False
    assert doc["x-auth"]["session_cookies_accepted"] is False
    assert doc["x-sandbox"] is None
    assert doc["x-mcp"]["discovery"] == "https://gerarai.es/.well-known/mcp.json"
    assert doc["x-mcp"]["same_api_key"] is True


def test_ejemplos_cumplen_su_propio_esquema():
    # Cada ejemplo publicado valida contra su modelo: un ejemplo que no
    # cumple el contrato es peor que no tener ejemplo.
    for model in PUBLIC_V1_RESPONSES:
        example = model.model_json_schema().get("example")
        if example is None:
            continue  # el documento OpenAPI no se ejemplifica a sí mismo
        model.model_validate(example)


def test_ids_de_ruta_son_enteros_y_ticker_texto():
    doc = openapi_document()
    matches = doc["paths"]["/api/v1/screener/screens/{screen_id}/matches"]["get"]
    screen_id = next(p for p in matches["parameters"] if p["name"] == "screen_id")
    assert screen_id["schema"]["type"] == "integer"
    company = doc["paths"]["/api/v1/companies/{ticker}"]["get"]
    ticker = next(p for p in company["parameters"] if p["name"] == "ticker")
    assert ticker["schema"] == {"type": "string", "example": "MSFT"}
