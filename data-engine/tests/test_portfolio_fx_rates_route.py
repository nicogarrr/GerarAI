"""POST /api/portfolio/fx-rates con response_model.

Forma medida contra la ruta (dict literal de 6 claves, todas siempre
presentes): misma forma que FXRateOut del GET paginado, se reutiliza el
schema. Input medido contra FXRateInput y PortfolioFXService.upsert_rate
(divisas ISO de 3 letras, rate > 0, rate_date no futura). Servicio real,
sin mock.
"""

from __future__ import annotations

from datetime import date
from uuid import uuid4

from fastapi.testclient import TestClient

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Tenant
from app.schemas.api import FXRateOut
from tests.auth_helpers import auth_settings, signed_request

SECRET = "portfolio-fx-rates-test-secret"


def _client(monkeypatch) -> tuple[TestClient, str, str]:
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET),
    )
    init_db()
    tenant_ext = f"portfolio-fx-rates-{uuid4().hex[:8]}"
    db = SessionLocal()
    db.add(Tenant(external_id=tenant_ext, name="Portfolio fx rates test"))
    db.commit()
    db.close()
    return TestClient(main.app), tenant_ext, "portfolio-fx-rates-user"


def test_upsert_fx_rate_wire(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    today = date.today().isoformat()

    res = signed_request(
        client,
        SECRET,
        tenant,
        user,
        "POST",
        "/api/portfolio/fx-rates",
        json_body={
            "base_currency": "USD",
            "quote_currency": "EUR",
            "rate": 0.9,
            "rate_date": today,
            "source": "manual",
        },
    )

    assert res.status_code == 201, res.text
    payload = res.json()
    FXRateOut.model_validate(payload)
    # Las 6 claves del dict literal de la ruta, ni una mas ni una menos.
    assert set(payload) == {
        "id",
        "base_currency",
        "quote_currency",
        "rate",
        "rate_date",
        "source",
    }
    assert payload["base_currency"] == "USD"
    assert payload["quote_currency"] == "EUR"
    assert payload["rate"] == 0.9
    assert payload["rate_date"] == today
    assert payload["source"] == "manual"


def test_cash_only_summary_follows_fx_inserts_and_updates(monkeypatch) -> None:
    """Sin posiciones que revalorizar, solo FXRate puede invalidar el resumen."""
    from fakeredis import FakeRedis

    from app.core import cache

    redis = FakeRedis()
    monkeypatch.setattr(cache, "_redis_client", lambda: redis)
    client, tenant, user = _client(monkeypatch)
    today = date.today().isoformat()
    cash = signed_request(
        client, SECRET, tenant, user, "PUT", "/api/portfolio/cash",
        json_body={"currency": "USD", "balance": 100, "as_of": today},
    )
    assert cash.status_code == 200, cash.text

    def summary():
        res = signed_request(client, SECRET, tenant, user, "GET", "/api/portfolio/summary")
        assert res.status_code == 200, res.text
        return res.json()

    assert summary()["missing_fx"]
    assert redis.keys("portfolio_valuation:risk_dashboard:*")  # caché realmente caliente
    for rate, expected in [(0.9, 90), (0.95, 95)]:
        res = signed_request(
            client, SECRET, tenant, user, "POST", "/api/portfolio/fx-rates",
            json_body={
                "base_currency": "EUR", "quote_currency": "USD", "rate": rate, "rate_date": today,
            },
        )
        assert res.status_code == 201, res.text
        current = summary()
        assert current["missing_fx"] == []
        assert current["cash"] == {"EUR": expected}
        assert current["total_value"] == expected
        assert current["fx_rates"][0]["rate"] == rate
