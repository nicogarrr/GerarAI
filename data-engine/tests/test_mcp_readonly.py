"""MCP de solo lectura: flag, auth fail-closed y escritura rechazada."""
from collections import deque
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import mcp_readonly as routes
from app.models import (
    CalculatedMetric,
    CashBalance,
    Company,
    DcaSignalState,
    MarketPrice,
    MoatAssessment,
    NewsEvent,
    Position,
    ThesisVersion,
    ValuationLevelState,
    WatchItem,
)
from tests.test_outbound_alerts import db  # noqa: F401

TOKEN = "token-mcp-de-prueba-con-32-caracteres-minimo"


def client(db, monkeypatch, **overrides):
    settings = SimpleNamespace(
        is_production=False,
        mcp_solo_lectura_enabled=True,
        mcp_solo_lectura_token=TOKEN,
        mcp_solo_lectura_cartera_enabled=False,
        mcp_solo_lectura_cartera_tenant_id=None,
        mcp_solo_lectura_cuenta_enabled=False,
        mcp_solo_lectura_cuenta_tenant_id=None,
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


def test_flag_apagado_404_y_sin_clave_401(db, monkeypatch):
    seed(db)
    assert call(client(db, monkeypatch, mcp_solo_lectura_enabled=False), "ping").status_code == 404
    assert call(client(db, monkeypatch, mcp_solo_lectura_token=""), "ping", token=None).status_code == 401
    assert call(client(db, monkeypatch, mcp_solo_lectura_token=""), "ping", token=None).status_code == 401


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
    # Solo maestro: 11 herramientas, ninguna de cuenta ni de cartera.
    assert names == [
        "comparar_empresas", "consultar_bolsas", "consultar_empresa",
        "consultar_empresas", "consultar_historico_precios",
        "consultar_resultados_proximos", "consultar_sectores",
        "consultar_ultimo_cierre", "consultar_variacion_precio",
        "screener_empresas", "screener_lenguaje_natural",
    ]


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


def test_ultimo_cierre_publica_esquema_para_fecha_de_mercado_y_registro(db, monkeypatch):
    company = seed(db)
    row = db.query(MarketPrice).filter_by(company_id=company.id, date=date(2026, 12, 12)).one()
    row.quote_currency = "GBp"
    row.updated_at = datetime(2026, 12, 15, 13, 37, tzinfo=UTC)
    db.add(Company(ticker="NOQUOTE", name="Fixture sin cotización", exchange="BME",
                   currency="EUR", company_type="operating", valuation_model="dcf"))
    db.commit()
    c = client(db, monkeypatch)
    listing = call(c, "tools/list").json()["result"]["tools"]
    schema = next(entry["outputSchema"] for entry in listing if entry["name"] == "consultar_ultimo_cierre")
    assert schema["required"] == ["ticker", "price", "date", "source"]
    assert schema["additionalProperties"] is False
    assert schema["properties"]["date"]["format"] == "date"
    assert "Fecha de mercado" in schema["properties"]["date"]["description"]
    assert "actualización de la fila" in schema["properties"]["registered_at"]["description"]
    actual = tool(c, "consultar_ultimo_cierre", {"ticker": "SAN"}).json()["result"]["structuredContent"]
    assert actual["ticker"] == "SAN"
    assert actual["price"] == 8.25
    assert actual["currency"] == "GBp"
    assert actual["date"] == "2026-12-12"
    assert actual["registered_at"].startswith("2026-12-15T13:37:00")
    assert actual["source"] == "Yahoo Finance"
    missing = tool(c, "consultar_ultimo_cierre", {"ticker": "NOQUOTE"}).json()["result"]["structuredContent"]
    assert missing == {"ticker": "NOQUOTE", "price": None, "date": None, "source": None}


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



def _user_key(db, scopes, *, tenant_id=1, rate_limit_per_minute=None):
    from app.services import public_api

    db.info.pop("tenant_id", None)
    _key, plain = public_api.create_key(
        db, tenant_id=tenant_id, user_id="owner", name="MCP test",
        scopes=scopes, rate_limit_per_minute=rate_limit_per_minute)
    db.info["tenant_id"] = 1
    return plain


@pytest.mark.parametrize("user_key", [False, True])
def test_mcp_production_shared_window_and_retry(db, monkeypatch, user_key):
    """Otra instancia comparte el minuto y el 429 no aplaza la recuperación."""
    from contextlib import asynccontextmanager

    import fakeredis

    from app.core import rate_limit, redis_client

    server = fakeredis.FakeServer()

    @asynccontextmanager
    async def shared_store(_url):
        async with fakeredis.FakeAsyncRedis(server=server) as store:
            yield store

    monkeypatch.setattr(redis_client, "short_async_redis", shared_store)
    now = 1000.0
    monkeypatch.setattr(rate_limit, "_now", lambda: now)
    seed(db)
    token = _user_key(db, ["research:read"], rate_limit_per_minute=1) if user_key else TOKEN
    config = dict(
        is_production=True,
        redis_url="redis://mcp.invalid",
        mcp_solo_lectura_rate_limit_per_minute=60 if user_key else 1,
    )
    with client(db, monkeypatch, **config) as first:
        assert call(first, "ping", token=token).status_code == 200
    now += 20
    with client(db, monkeypatch, **config) as second:
        limited = call(second, "ping", token=token)
        assert limited.status_code == 429
        assert limited.headers["Retry-After"] == "40"
        now += 40
        assert call(second, "ping", token=token).status_code == 200

    # Solo se ven dos claves opacas: IP e IP + identificador de la credencial.
    with fakeredis.FakeRedis(server=server) as store:
        keys = store.keys()
        assert len(keys) == 2
        assert all(len(key.removeprefix(b"cavaai:rate:")) == 64 for key in keys)
        assert sorted(store.zcard(key) for key in keys) == [1, 2]


def test_mcp_production_counter_unavailable(db, monkeypatch):
    from app.core import redis_client

    def unavailable(_url):
        raise ConnectionError("contador de prueba no disponible")

    monkeypatch.setattr(redis_client, "short_async_redis", unavailable)
    with client(db, monkeypatch, is_production=True, redis_url="redis://mcp.invalid") as c:
        response = call(c, "ping")
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "60"
    assert "contador de prueba" not in response.text


def test_cartera_solo_con_scope_portfolio_y_sin_fuga_entre_tenants(db, monkeypatch):
    seed(db)
    # Token de operador: solo maestro, ni con tenant fijo declarado.
    c = client(
        db, monkeypatch,
        mcp_solo_lectura_cartera_enabled=True, mcp_solo_lectura_cartera_tenant_id=1,
    )
    assert tool(c, "consultar_cartera").json()["error"]["code"] == -32602
    # Clave de usuario sin portfolio:read: ni se anuncia ni responde.
    plain = _user_key(db, ["research:read"])
    names = [x["name"] for x in call(c, "tools/list", token=plain).json()["result"]["tools"]]
    assert "consultar_cartera" not in names
    assert call(c, "tools/call", {"name": "consultar_cartera", "arguments": {}},
                token=plain).json()["error"]["code"] == -32602
    # Con portfolio:read: solo el tenant dueño de la clave, sin costes.
    plain = _user_key(db, ["research:read", "portfolio:read"])
    names = [x["name"] for x in call(c, "tools/list", token=plain).json()["result"]["tools"]]
    assert "consultar_cartera" in names
    summary = call(c, "tools/call", {"name": "consultar_cartera", "arguments": {}},
                   token=plain).json()["result"]["structuredContent"]
    assert summary["count"] == 1
    assert summary["positions"][0]["quantity"] == 100
    assert "average_cost" not in summary["positions"][0]
    assert call(c, "tools/call",
                {"name": "consultar_cartera", "arguments": {"tenant_id": 99}},
                token=plain).json()["error"]["code"] == -32602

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


def seed_cuenta(db, company):
    db.add_all([
        ThesisVersion(tenant_id=1, company_id=company.id, version=2,
                      status="published", thesis_markdown="# SAN",
                      executive_summary="Tesis SAN", rating="buy",
                      bear_value=6, base_value=10, bull_value=13),
        MoatAssessment(tenant_id=1, company_id=company.id,
                       moat_type="cost_advantage", strength=3, trend="stable",
                       persistence="high", confidence=0.7, status="ok"),
        NewsEvent(tenant_id=1, company_id=company.id, title="SAN sube dividendo",
                  materiality_score=80),
        WatchItem(tenant_id=1, symbol="SAN", company="Banco Santander"),
        ValuationLevelState(tenant_id=1, symbol="SAN", company_id=company.id,
                            level=2, status="confirmed", period="2026-12",
                            signal_date=date(2026, 12, 12), close=8.25,
                            fair_value=10, margin=0.175,
                            fair_value_source="tesis", params_version="v1",
                            data_source="test"),
        DcaSignalState(tenant_id=1, symbol="SAN", company_id=company.id,
                       level=3, status="ok", period="2026-12",
                       signal_date=date(2026, 12, 12), close=8.25,
                       currency="EUR", params_version="v1", data_source="test"),
        CalculatedMetric(tenant_id=1, company_id=company.id, metric="roic",
                         value=0.16, unit="decimal", period="2025",
                         fiscal_year=2025, formula="roic"),
        CashBalance(tenant_id=1, currency="EUR", balance=1000,
                    settled_cash=900, as_of=date(2026, 12, 12)),
    ])
    db.commit()
    # Filas de otro tenant: se siembran sin contexto, como en seed().
    db.info.pop("tenant_id", None)
    db.add_all([
        ThesisVersion(tenant_id=99, company_id=company.id, version=9,
                      status="published", thesis_markdown="# ajena",
                      executive_summary="Tesis ajena", rating="sell"),
        WatchItem(tenant_id=99, symbol="AAPL", company="Apple"),
    ])
    db.commit()
    db.info["tenant_id"] = 1



def test_cuenta_con_clave_usuario_scopes_y_39_herramientas(db, monkeypatch):
    company = seed(db)
    seed_cuenta(db, company)
    # Operador: cuenta cerrada aunque declare tenant fijo (ya no se usa).
    c = client(
        db, monkeypatch,
        mcp_solo_lectura_cuenta_enabled=True, mcp_solo_lectura_cuenta_tenant_id=1,
        mcp_solo_lectura_cartera_enabled=True, mcp_solo_lectura_cartera_tenant_id=1,
    )
    for name in ("consultar_tesis", "consultar_valoracion", "consultar_watchlist"):
        assert tool(c, name, {"ticker": "SAN"}).json()["error"]["code"] == -32602
    # Clave con todos los scopes: 39 herramientas, datos de su tenant.
    plain = _user_key(db, ["research:read", "valuation:read", "thesis:read",
                           "watchlist:read", "screener:read", "portfolio:read",
                           "community:read"])
    names = [x["name"] for x in call(c, "tools/list", token=plain).json()["result"]["tools"]]
    assert len(names) == 39, names
    assert {"consultar_comunidad", "consultar_tesis_comunidad"} <= set(names)
    assert "consultar_propicks" in names
    tesis = call(c, "tools/call", {"name": "consultar_tesis",
                                   "arguments": {"ticker": "SAN"}},
                 token=plain).json()["result"]["structuredContent"]
    assert tesis["executive_summary"] == "Tesis SAN"
    assert tesis["base_value"] == 10
    watchlist = call(c, "tools/call", {"name": "consultar_watchlist", "arguments": {}},
                     token=plain).json()["result"]["structuredContent"]
    assert [w["ticker"] for w in watchlist["watchlist"]] == ["SAN"]
    propicks = call(c, "tools/call", {"name": "consultar_propicks",
                                   "arguments": {"limit": 5}},
                    token=plain).json()
    assert propicks["result"]["structuredContent"]["run"] is None
    efectivo = call(c, "tools/call", {"name": "consultar_efectivo", "arguments": {}},
                    token=plain).json()["result"]["structuredContent"]
    assert efectivo["cash"][0]["balance"] == 1000
    # Scope parcial: sin thesis:read la tesis ni se anuncia.
    plain = _user_key(db, ["research:read", "watchlist:read"])
    names = [x["name"] for x in call(c, "tools/list", token=plain).json()["result"]["tools"]]
    assert "consultar_tesis" not in names
    assert "consultar_propicks" in names  # research:read basta
    assert "consultar_watchlist" in names
    assert "screener_empresas" not in names


def test_clave_usuario_revocada_o_invalida_401(db, monkeypatch):
    from datetime import UTC, datetime

    from app.models.api_key import ApiKey

    seed(db)
    c = client(db, monkeypatch, mcp_solo_lectura_token="")
    plain = _user_key(db, ["research:read"])
    assert call(c, "ping", token=plain).status_code == 200
    assert call(c, "ping", token="gerar_live_deadbeef.secreto-falso").status_code == 401
    db.info.pop("tenant_id", None)
    key = db.query(ApiKey).first()
    key.revoked_at = datetime.now(UTC)
    db.commit()
    db.info["tenant_id"] = 1
    assert call(c, "ping", token=plain).status_code == 401

def test_clave_por_x_api_key_y_errores_claros(db, monkeypatch):
    seed(db)
    c = client(db, monkeypatch)
    ok = c.post(
        "/api/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
        headers={"X-API-Key": TOKEN},
    )
    assert ok.status_code == 200
    mal = c.post(
        "/api/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
        headers={"X-API-Key": "clave-mala"},
    )
    assert mal.status_code == 401
    assert "X-API-Key" in mal.json()["error"]["message"]
    assert mal.json()["error"]["code"] == -32001
    assert mal.headers["www-authenticate"] == "Bearer"
    desconocida = tool(c, "consultar_empresa", {"ticker": "ZZZZ"}).json()
    assert "no encontrada" in desconocida["error"]["message"]
    assert "consultar_empresas" in desconocida["error"]["message"]


def _raw_request(client_host, xff, body=b'{"jsonrpc":"2.0","id":1,"method":"ping"}'):
    from starlette.requests import Request

    headers = [(b"authorization", f"Bearer {TOKEN}".encode())]
    if xff is not None:
        headers.append((b"x-forwarded-for", xff.encode()))
    sent = False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    scope = {
        "type": "http", "method": "POST", "path": "/api/mcp",
        "headers": headers, "client": (client_host, 1234), "query_string": b"",
    }
    return Request(scope, receive)


def _settings_namespace(db, monkeypatch, **overrides):
    settings = SimpleNamespace(
        is_production=False,
        mcp_solo_lectura_enabled=True,
        mcp_solo_lectura_token=TOKEN,
        mcp_solo_lectura_cartera_enabled=False,
        mcp_solo_lectura_cartera_tenant_id=None,
        mcp_solo_lectura_cuenta_enabled=False,
        mcp_solo_lectura_cuenta_tenant_id=None,
        mcp_solo_lectura_rate_limit_per_minute=1,
        mcp_solo_lectura_allowed_origin=None,
        forwarded_allow_ips="172.16.0.0/12",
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


def test_limite_separa_por_ip_real_tras_proxy_de_confianza(db, monkeypatch):
    """Detrás del relay (proxy allowlist) cada IP de XFF tiene su propio cubo."""
    import asyncio

    seed(db)
    _settings_namespace(db, monkeypatch)
    first = asyncio.run(routes.mcp_endpoint(_raw_request("172.18.0.2", "203.0.113.9")))
    assert first.status_code == 200
    # Otra IP real detrás del mismo relay: cubo aparte, no comparte el del primero.
    second = asyncio.run(routes.mcp_endpoint(_raw_request("172.18.0.2", "203.0.113.10")))
    assert second.status_code == 200
    # La primera IP ya gastó su cubo de 1 petición por minuto.
    blocked = asyncio.run(routes.mcp_endpoint(_raw_request("172.18.0.2", "203.0.113.9")))
    assert blocked.status_code == 429
    import json as _json
    assert _json.loads(blocked.body)["error"]["code"] == -32029


def test_limite_ignora_xff_falsificada_de_peer_fuera_de_allowlist(db, monkeypatch):
    """Un peer directo no puede rotar su cubo cambiando X-Forwarded-For."""
    import asyncio

    seed(db)
    _settings_namespace(db, monkeypatch)
    first = asyncio.run(routes.mcp_endpoint(_raw_request("10.0.0.9", "203.0.113.9")))
    assert first.status_code == 200
    # Misma IP de peer, XFF distinta: NO abre un cubo nuevo.
    blocked = asyncio.run(routes.mcp_endpoint(_raw_request("10.0.0.9", "203.0.113.77")))
    assert blocked.status_code == 429


def test_rate_limit_rejects_new_key_when_all_slots_are_live(monkeypatch):
    now = 120.0
    capacity = 8192
    hits = {f"bucket-{i}": deque([now]) for i in range(capacity)}
    monkeypatch.setattr(routes, "_rate_hits", hits)
    monkeypatch.setattr(routes.time, "monotonic", lambda: now)
    with pytest.raises(routes.McpTransportError) as rejected:
        routes._enforce_rate_limit("new-key", 3)
    assert rejected.value.status_code == 429
    assert rejected.value.headers == {"Retry-After": "60"}
    assert len(hits) == capacity and "new-key" not in hits
    routes._enforce_rate_limit("bucket-0", 3)
    assert list(hits["bucket-0"]) == [now, now]


def test_rate_limit_reuses_an_expired_slot_without_growing_the_map(monkeypatch):
    now = 120.0
    capacity = 8192
    hits = {f"bucket-{i}": deque([now]) for i in range(capacity)}
    hits["bucket-0"] = deque([now - 60])
    monkeypatch.setattr(routes, "_rate_hits", hits)
    monkeypatch.setattr(routes.time, "monotonic", lambda: now)
    routes._enforce_rate_limit("replacement", 3)
    assert len(hits) == capacity and "bucket-0" not in hits
    assert list(hits["replacement"]) == [now]


def test_oversized_body_is_413_before_auth(db, monkeypatch):  # noqa: F811
    c = client(db, monkeypatch)
    response = c.post(
        "/api/mcp",
        content=b"x" * (routes.MAX_BODY_BYTES + 1),
        headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"},
    )
    assert response.status_code == 413


def test_oversized_presented_key_is_401(db, monkeypatch):  # noqa: F811
    c = client(db, monkeypatch)
    response = call(c, "ping", token="k" * (routes._MAX_TOKEN_LENGTH + 1))
    assert response.status_code == 401


def test_errores_de_transporte_son_jsonrpc_no_detail(db, monkeypatch):
    """401/403/404/413 del transporte: mismo {jsonrpc,error} que el despacho."""
    c = client(db, monkeypatch)
    sin_clave = c.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert sin_clave.status_code == 401
    body = sin_clave.json()
    assert body["jsonrpc"] == "2.0" and "detail" not in body
    assert body["error"]["code"] == -32001
    origen = call(c, "ping", headers={"Origin": "https://evil.example"})
    assert origen.status_code == 403
    assert origen.json()["error"]["code"] == -32003
    grande = c.post(
        "/api/mcp", content=b"x" * (routes.MAX_BODY_BYTES + 1),
        headers={"Authorization": f"Bearer {TOKEN}",
                 "Content-Type": "application/json"})
    assert grande.status_code == 413
    assert grande.json()["error"]["code"] == -32600
    apagado = call(client(db, monkeypatch, mcp_solo_lectura_enabled=False), "ping")
    assert apagado.status_code == 404
    assert apagado.json()["error"]["code"] == -32004


def test_error_tras_parseo_lleva_id_y_cabeceras_de_limite(db, monkeypatch):
    """Clave inválida: el error JSON-RPC ecoa el id y declara el cubo IP.

    Antes id era siempre null aunque el cuerpo se hubiera parseado, y el
    cliente MCP no veía X-RateLimit-* hasta chocar con el 429.
    """
    seed(db)
    c = client(db, monkeypatch)
    mala = c.post(
        "/api/mcp",
        json={"jsonrpc": "2.0", "id": 42, "method": "ping"},
        headers={"Authorization": "Bearer gerar_live_fake.fake"},
    )
    assert mala.status_code == 401
    assert mala.json()["id"] == 42
    assert mala.headers["x-ratelimit-limit"] == "300"
    assert int(mala.headers["x-ratelimit-remaining"]) == 299
    assert int(mala.headers["x-ratelimit-reset"]) > 0
    # Éxito con token de operador: cubo de la credencial (60/min).
    ok = call(c, "ping")
    assert ok.status_code == 200
    assert ok.headers["x-ratelimit-limit"] == "60"
    assert int(ok.headers["x-ratelimit-remaining"]) == 59
    assert ok.headers["cache-control"] == "no-store"


def test_tools_list_ia_friendly_schemas_completos_y_coherentes():
    # Sin BD: build_registry solo registra manejadores, no los llama.
    from app.services.mcp_readonly import build_registry

    registro = build_registry(None, portfolio_tenant_id=1, account_tenant_id=1)
    herramientas = registro.listar()
    assert len(herramientas) == 39
    for herramienta in herramientas:
        assert herramienta["title"], herramienta["name"]
        # Descripcion util para elegir herramienta sin leer la doc: que
        # devuelve / cuando usarla, no solo el nombre repetido.
        assert len(herramienta["description"]) >= 80, herramienta["name"]
        assert herramienta["outputSchema"]["type"] == "object"
        assert herramienta["annotations"]["idempotentHint"] is True
        esquema = herramienta["inputSchema"]
        assert esquema["additionalProperties"] is False
        for clave, propiedad in esquema["properties"].items():
            assert propiedad.get("description"), (herramienta["name"], clave)
            if clave == "limit":
                # Default y maximum reales del manejador, anunciados.
                assert "default" in propiedad, herramienta["name"]
                assert propiedad["default"] <= propiedad["maximum"]
    por_nombre = {h["name"]: h for h in herramientas}
    # Antes anunciaban limit<=60 y el servidor recortaba en silencio.
    for nombre, maximo in (("consultar_tesis_historial", 30),
                           ("consultar_noticias_empresa", 30),
                           ("consultar_pares", 30),
                           ("consultar_catalizadores", 50),
                           ("consultar_insiders", 50)):
        limite = por_nombre[nombre]["inputSchema"]["properties"]["limit"]
        assert limite["maximum"] == maximo, nombre
    ticker = por_nombre["consultar_empresa"]["inputSchema"]["properties"]["ticker"]
    assert ticker["examples"] and ticker["pattern"]
    assert "consultar_empresas" in ticker["description"]
