"""MCP de solo lectura: flag, auth fail-closed y escritura rechazada."""
from datetime import date
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import mcp_readonly as routes
from app.models import Company, MarketPrice, Position
from tests.test_outbound_alerts import db  # noqa: F401

TOKEN = "token-mcp-de-prueba-con-32-caracteres-minimo"


def client(db, monkeypatch, **overrides):
    settings = SimpleNamespace(
        mcp_solo_lectura_enabled=True,
        mcp_solo_lectura_token=TOKEN,
        mcp_solo_lectura_cartera_enabled=False,
        mcp_solo_lectura_cartera_tenant_id=None,
        mcp_solo_lectura_rate_limit_per_minute=60,
        mcp_solo_lectura_allowed_origin=None,
    )
    for key, value in overrides.items():
        setattr(settings, key, value)

    class Context:
        def __enter__(self):
            return db

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(routes, "SessionLocal", Context)
    monkeypatch.setattr(routes, "get_settings", lambda: settings)
    routes._rate_hits.clear()
    app = FastAPI()
    app.include_router(routes.router)
    return TestClient(app)


def seed(db):
    company = Company(
        ticker="SAN", name="Banco Santander", exchange="BME", currency="EUR",
        sector="Finanzas", industry="Banca", isin="ES0113900J37",
        company_type="bank", valuation_model="dcf",
    )
    db.add(company)
    db.commit()
    db.add_all([
        MarketPrice(company_id=company.id, date=date(2026, 12, 11), close=8.10,
                    quote_currency="EUR", source="yfinance"),
        MarketPrice(company_id=company.id, date=date(2026, 12, 12), close=8.25,
                    quote_currency="EUR", source="yfinance"),
        Position(tenant_id=1, company_id=company.id, quantity=100,
                 market_value_base=825, base_currency="EUR", as_of=date(2026, 12, 12)),
    ])
    db.commit()
    db.info.pop("tenant_id", None)
    db.add(Position(tenant_id=99, company_id=company.id, quantity=7,
                    market_value_base=57, base_currency="EUR", as_of=date(2026, 12, 12)))
    db.commit()
    db.info["tenant_id"] = 1
    return company


def call(c, method, params=None, token=TOKEN, **kwargs):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    headers.update(kwargs.pop("headers", {}))
    return c.post(
        "/api/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
        headers=headers,
        **kwargs,
    )


def tool(c, name, arguments=None):
    return call(c, "tools/call", {"name": name, "arguments": arguments or {}})


def test_flag_apagado_404_y_sin_token_503(db, monkeypatch):
    seed(db)
    assert call(client(db, monkeypatch, mcp_solo_lectura_enabled=False), "ping").status_code == 404
    assert call(client(db, monkeypatch, mcp_solo_lectura_token=None), "ping").status_code == 503
    assert call(client(db, monkeypatch, mcp_solo_lectura_token="corto"), "ping").status_code == 503


def test_token_invalido_401_y_origen_no_declarado_403(db, monkeypatch):
    seed(db)
    c = client(db, monkeypatch)
    assert call(c, "ping", token="otro-token-con-32-caracteres-minimo!!").status_code == 401
    assert call(c, "ping", token=None).status_code == 401
    assert call(c, "ping", headers={"Origin": "https://evil.example"}).status_code == 403


def test_initialize_y_lista_sin_cartera_por_defecto(db, monkeypatch):
    seed(db)
    c = client(db, monkeypatch)
    init = call(c, "initialize", {"protocolVersion": "2025-03-26"}).json()["result"]
    assert init["serverInfo"]["name"] == "gerarai-solo-lectura"
    assert "tools" in init["capabilities"]
    names = [t["name"] for t in call(c, "tools/list").json()["result"]["tools"]]
    assert names == ["consultar_empresa", "consultar_empresas", "consultar_historico_precios", "consultar_ultimo_cierre"]


def test_lectura_con_fecha_y_fuente_sin_campos_internos(db, monkeypatch):
    seed(db)
    c = client(db, monkeypatch)
    close = tool(c, "consultar_ultimo_cierre", {"ticker": "san"}).json()["result"]["structuredContent"]
    assert close["price"] == 8.25
    assert close["date"] == "2026-12-12"
    assert close["source"] == "Yahoo Finance"
    company = tool(c, "consultar_empresa", {"ticker": "SAN"}).json()["result"]["structuredContent"]
    assert "isin" not in company and "cik" not in company
    found = tool(c, "consultar_empresas", {"query": "santander"}).json()
    assert found["result"]["structuredContent"]["companies"][0]["ticker"] == "SAN"


def test_escritura_y_metodos_desconocidos_rechazados_sin_tocar_bd(db, monkeypatch):
    company = seed(db)
    c = client(db, monkeypatch)
    for name in ("create_position", "update_company", "delete_company", "run_sql", "admin"):
        body = tool(c, name, {"ticker": "SAN"}).json()
        assert body["error"]["code"] == -32602, name
        assert "solo lectura" in body["error"]["message"]
    assert call(c, "resources/read", {"uri": "file:///etc/passwd"}).json()["error"]["code"] == -32601
    assert db.get(Company, company.id).name == "Banco Santander"
    db.info.pop("tenant_id", None)
    assert db.query(Position).count() == 2  # ningun intento borro posiciones


def test_cartera_solo_con_doble_permiso_y_sin_fuga_entre_tenants(db, monkeypatch):
    seed(db)
    # Sin permiso: ni se anuncia ni responde.
    c = client(db, monkeypatch)
    assert tool(c, "consultar_cartera").json()["error"]["code"] == -32602
    # Flag sin tenant declarado: sigue cerrada (fail-closed).
    c = client(db, monkeypatch, mcp_solo_lectura_cartera_enabled=True)
    assert tool(c, "consultar_cartera").json()["error"]["code"] == -32602
    # Doble permiso: solo el tenant declarado, sin costes ni id de tenant.
    c = client(
        db, monkeypatch,
        mcp_solo_lectura_cartera_enabled=True, mcp_solo_lectura_cartera_tenant_id=1,
    )
    names = [t["name"] for t in call(c, "tools/list").json()["result"]["tools"]]
    assert "consultar_cartera" in names
    summary = tool(c, "consultar_cartera").json()["result"]["structuredContent"]
    assert summary["count"] == 1
    assert summary["positions"][0]["quantity"] == 100
    assert "average_cost" not in summary["positions"][0]
    # El cliente no puede elegir otro tenant por argumentos.
    assert tool(c, "consultar_cartera", {"tenant_id": 99}).json()["error"]["code"] == -32602


def test_limite_de_ritmo_lote_y_solo_post(db, monkeypatch):
    seed(db)
    c = client(db, monkeypatch, mcp_solo_lectura_rate_limit_per_minute=2)
    assert call(c, "ping").status_code == 200
    assert call(c, "ping").status_code == 200
    assert call(c, "ping").status_code == 429
    c = client(db, monkeypatch)
    batch = c.post(
        "/api/mcp",
        json=[{"jsonrpc": "2.0", "id": 1, "method": "ping"}],
        headers={"Authorization": f"Bearer {TOKEN}"},
    )
    assert batch.status_code == 400
    assert c.get("/api/mcp", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 405
    assert c.delete("/api/mcp", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 405
