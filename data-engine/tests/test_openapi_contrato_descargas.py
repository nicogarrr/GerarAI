"""Contrato OpenAPI sin esquemas vacíos (auditoría de contrato 2026-12-16).

27 operaciones declaraban su 2xx con esquema ``{}`` y
``application/json``: descargas PDF/ZIP/EPUB/MP3/ICS que un cliente
generado intentaba parsear como JSON, y JSON reales (raíz, health,
lectura de Asistenta, auditoría, carteras, patrimonio, relay de
Telegram) sin un solo campo declarado. Este guard ata la clase entera:
ninguna respuesta 2xx con esquema vacío, las descargas con su media
type real y los JSON con modelo tipado. Los modelos usan
extra="allow" + exclude_unset: declarar el contrato no filtra ni
inventa campos al servir.
"""

import json
from pathlib import Path

SPEC = json.loads((Path(__file__).parent.parent / "openapi.json").read_text())

DOWNLOADS = {
    "/api/calendar/feed/{filename}": {"text/calendar"},
    "/api/export/{year}": {
        "application/json",
        "text/csv",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/zip",
    },
    "/api/knowledge/documents/{document_id}/download": {"application/octet-stream"},
    "/api/obsidian/vault.zip": {"application/zip"},
    "/api/portfolio/{portfolio_id}/pdf": {"application/pdf"},
    "/api/thesis/{ticker}/audio": {"audio/mpeg"},
    "/api/thesis/{ticker}/epub": {"application/epub+zip"},
    "/api/thesis/{ticker}/lean": {"text/plain"},
    "/api/thesis/{ticker}/obsidian.zip": {"application/zip"},
    "/api/thesis/{ticker}/pdf": {"application/pdf"},
    "/api/thesis/{ticker}/versions/{thesis_version_id}/package.zip": {"application/zip"},
}

TYPED_JSON = {
    ("get", "/"): "RootOut",
    ("get", "/health"): "HealthLiveOut",
    ("get", "/health/live"): "HealthLiveOut",
    ("get", "/health/ready"): "HealthReadyOut",
    ("get", "/api/asistenta/tesis"): "AsistentaTesisOut",
    ("get", "/api/asistenta/cartera"): "AsistentaCarteraOut",
    ("get", "/api/asistenta/alertas"): "AsistentaAlertasOut",
    ("get", "/api/asistenta/resumen"): "AsistentaResumenOut",
    ("get", "/api/portfolio"): "PortfolioOut",
    ("post", "/api/portfolio"): "PortfolioOut",
    ("get", "/api/portfolio/wealth"): "PortfolioWealthOut",
    ("post", "/api/telegram/link-proof"): "RelayStatusOut",
    ("post", "/api/telegram/webhook"): "RelayStatusOut",
}


def _success_content(path: str, method: str = "get") -> dict:
    responses = SPEC["paths"][path][method]["responses"]
    code = next(c for c in responses if c.startswith("2"))
    return responses[code].get("content", {})


def test_ninguna_respuesta_2xx_con_esquema_vacio():
    offenders = []
    for path, item in SPEC["paths"].items():
        for method, op in item.items():
            if not isinstance(op, dict):
                continue
            for code, resp in op.get("responses", {}).items():
                if not code.startswith("2"):
                    continue
                for media, body in resp.get("content", {}).items():
                    if body.get("schema") == {}:
                        offenders.append(f"{method.upper()} {path} {code} {media}")
    assert offenders == []


def test_descargas_declaran_su_media_type_real_no_json():
    for path, expected in DOWNLOADS.items():
        content = _success_content(path)
        assert set(content) == expected, path
        for media, body in content.items():
            if media == "application/json":
                continue  # la exportación anual también sale en JSON
            assert body["schema"]["type"] == "string", (path, media)
            if not media.startswith("text/"):
                assert body["schema"].get("format") == "binary", (path, media)


def test_json_antes_vacios_ahora_tipados():
    schemas = SPEC["components"]["schemas"]
    for (method, path), model in TYPED_JSON.items():
        content = _success_content(path, method)
        schema = content["application/json"]["schema"]
        # Lista de carteras: array de PortfolioOut; resto: $ref directo.
        ref = schema.get("$ref") or schema["items"]["$ref"]
        assert ref == f"#/components/schemas/{model}", (method, path)
        assert schemas[model]["properties"], model
    audit = _success_content("/api/audit/logs")["application/json"]["schema"]
    assert audit["items"]["$ref"] == "#/components/schemas/AuditLogOut"


def test_modelos_no_filtran_ni_inventan_campos():
    from app.api.routes.asistenta_lectura import AsistentaCarteraOut
    from app.api.routes.portfolio import PortfolioWealthOut

    cartera = AsistentaCarteraOut.model_validate(
        {"version": 1, "posiciones": [{"ticker": "MSFT", "cantidad": 2.0}], "nuevo": 1}
    ).model_dump(exclude_unset=True)
    # Sin valor_total_eur en origen no aparece un null inventado; el
    # campo futuro (extra) viaja intacto.
    assert cartera == {
        "version": 1,
        "posiciones": [{"ticker": "MSFT", "cantidad": 2.0}],
        "nuevo": 1,
    }

    wealth = PortfolioWealthOut.model_validate(
        {
            "as_of": "2026-12-16",
            "base_currency": "EUR",
            "label": "OFICIAL",
            "disclaimer": "x",
            "wealth": {"net_worth_base": 2000.0},
            "consolidated_positions": [],
            "excluded_positions": [],
            "rebalance": {},
            "income_forecast": {},
            "decisions": {},
            "bloque_futuro": {"a": 1},
        }
    ).model_dump(exclude_unset=True)
    assert wealth["wealth"] == {"net_worth_base": 2000.0}
    assert wealth["bloque_futuro"] == {"a": 1}
