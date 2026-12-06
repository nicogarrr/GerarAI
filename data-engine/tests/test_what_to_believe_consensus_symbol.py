"""«Qué hace falta creer»: el consenso se pide por el simbolo del listado real.

IBG (Iberpapel, BME/EUR) recibia el consenso del homonimo americano (0,92 USD)
al consultar Yahoo con el ticker pelado (3-dic-2026).
"""

import asyncio
from types import SimpleNamespace

import pytest

from app.api.routes import valuation as route
from app.services.analyst_targets_service import analyst_targets_service


def _run(monkeypatch, company):
    asked: list[str] = []

    async def fake_get(symbol, **_kw):
        asked.append(symbol)
        return SimpleNamespace(status="empty", consensus=None, currency=None, source=None)

    monkeypatch.setattr(route, "resolve_company", lambda db, ticker: company)
    monkeypatch.setattr(
        route.ValuationService, "value_company", lambda self, db, c: {"status": "ok"}
    )
    monkeypatch.setattr(route, "build_what_to_believe", lambda *a, **k: "built")
    monkeypatch.setattr(analyst_targets_service, "get", fake_get)
    out = asyncio.run(route.what_to_believe(company.ticker, db=None))
    return asked, out


def _co(exchange, currency):
    return SimpleNamespace(id=1, ticker="IBG", exchange=exchange, currency=currency, isin=None)


def test_bme_consulta_ibg_mc(monkeypatch):
    asked, out = _run(monkeypatch, _co("BME", "EUR"))
    assert asked == ["IBG.MC"] and out == "built"


def test_sin_simbolo_seguro_no_consulta(monkeypatch):
    asked, out = _run(monkeypatch, _co("MERCADO DESCONOCIDO", "EUR"))
    assert asked == [] and out == "built"


def test_us_usd_sigue_con_ticker(monkeypatch):
    asked, _ = _run(monkeypatch, _co("NASDAQ", "USD"))
    assert asked == ["IBG"]
