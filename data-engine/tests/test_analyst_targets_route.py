"""Fallback del listado revisado en /api/companies/{ticker}/analyst-targets."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main
from app.core.database import get_db
from app.models.entities import Base, Company, Tenant
from app.services.analyst_targets_service import (
    AnalystConsensus,
    AnalystTargets,
)

client = TestClient(main.app)

_COMPANIES = [
    ("RKLB", "NASDAQ", "USD"),
    ("KRKNF", "OTC", "USD"),
    ("IBG", "BME", "EUR"),
    ("ZZZ", "MERCADO DESCONOCIDO", "EUR"),
]


@pytest.fixture(autouse=True)
def _db_con_empresas():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with sessionmaker(engine)() as db:
        db.add(Tenant(id=1, external_id="t"))
        for ticker, exchange, currency in _COMPANIES:
            db.add(Company(
                ticker=ticker, name=ticker, exchange=exchange, currency=currency,
                company_type="holding", valuation_model="unassigned",
            ))
        db.commit()
        main.app.dependency_overrides[get_db] = lambda: db
        yield
    main.app.dependency_overrides.pop(get_db, None)


def _targets(symbol: str, status: str, currency: str | None, mean: float | None) -> AnalystTargets:
    return AnalystTargets(
        symbol=symbol,
        status=status,  # type: ignore[arg-type]
        currency=currency,
        fetched_at=int(time.time()),
        consensus=AnalystConsensus(mean=mean) if mean is not None else None,
        rows=[],
        note=None if status == "available" else "sin cobertura",
    )


def test_reviewed_listing_fallback_declares_symbol_and_currency(monkeypatch) -> None:
    async def fake_get(symbol: str, *, press: bool = False, deadline: float | None = None) -> AnalystTargets:
        if symbol == "KRKNF":
            return _targets("KRKNF", "empty", "USD", None)
        if symbol == "PNG.V":
            return _targets("PNG.V", "available", "CAD", 9.07)
        raise AssertionError(symbol)

    monkeypatch.setattr("app.api.routes.companies.analyst_targets_service.get", fake_get)
    response = client.get("/api/companies/KRKNF/analyst-targets")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["symbol"] == "KRKNF"
    assert body["status"] == "available"
    assert body["currency"] == "CAD"
    assert "PNG.V" in body["source"] and "CAD" in body["source"]


def test_fallback_never_adopts_a_currency_mismatch(monkeypatch) -> None:
    async def fake_get(symbol: str, *, press: bool = False, deadline: float | None = None) -> AnalystTargets:
        if symbol == "KRKNF":
            return _targets("KRKNF", "empty", "USD", None)
        if symbol == "PNG.V":
            return _targets("PNG.V", "available", "USD", 9.07)  # divisa discordante
        raise AssertionError(symbol)

    monkeypatch.setattr("app.api.routes.companies.analyst_targets_service.get", fake_get)
    response = client.get("/api/companies/KRKNF/analyst-targets")
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "empty"


def test_primary_available_skips_fallback(monkeypatch) -> None:
    calls: list[str] = []

    async def fake_get(symbol: str, *, press: bool = False, deadline: float | None = None) -> AnalystTargets:
        calls.append(symbol)
        return _targets(symbol, "available", "USD", 102.15)

    monkeypatch.setattr("app.api.routes.companies.analyst_targets_service.get", fake_get)
    response = client.get("/api/companies/RKLB/analyst-targets")
    assert response.status_code == 200, response.text
    assert calls == ["RKLB"]
    assert response.json()["symbol"] == "RKLB"


def test_press_param_llega_al_servicio(monkeypatch) -> None:
    calls: list[bool] = []

    async def fake_get(symbol: str, *, press: bool = False, deadline: float | None = None) -> AnalystTargets:
        calls.append(press)
        return _targets(symbol, "available", "USD", 102.15)

    monkeypatch.setattr("app.api.routes.companies.analyst_targets_service.get", fake_get)
    assert client.get("/api/companies/RKLB/analyst-targets").status_code == 200
    assert client.get("/api/companies/RKLB/analyst-targets?press=true").status_code == 200
    assert calls == [False, True]


def test_fallback_comparte_el_presupuesto_total(monkeypatch):
    """(C) El fallback de listado hereda el mismo deadline: la suma de las dos
    llamadas nunca supera el corte de 14 s del front."""

    deadlines = []

    async def fake_get(symbol: str, *, press: bool = False, deadline: float | None = None):
        deadlines.append(deadline)
        status = "empty" if symbol == "KRKNF" else "available"
        return _targets(symbol, status, "USD", 102.15)

    monkeypatch.setattr("app.api.routes.companies.analyst_targets_service.get", fake_get)
    assert client.get("/api/companies/KRKNF/analyst-targets?press=1").status_code == 200
    assert len(deadlines) == 2 and deadlines[0] is not None
    assert deadlines[0] == deadlines[1]
    assert deadlines[0] <= time.monotonic() + 13.0


def test_emisor_no_us_consulta_el_simbolo_del_listado_no_el_ticker_pelado(monkeypatch) -> None:
    calls: list[str] = []

    async def fake_get(symbol: str, *, press: bool = False, deadline: float | None = None) -> AnalystTargets:
        calls.append(symbol)
        return _targets(symbol, "available", "EUR", 4.0)

    monkeypatch.setattr("app.api.routes.companies.analyst_targets_service.get", fake_get)
    response = client.get("/api/companies/IBG/analyst-targets")
    assert response.status_code == 200, response.text
    assert calls == ["IBG.MC"]


def test_emisor_sin_simbolo_seguro_no_consulta_y_devuelve_empty(monkeypatch) -> None:
    calls: list[str] = []

    async def fake_get(symbol: str, *, press: bool = False, deadline: float | None = None) -> AnalystTargets:
        calls.append(symbol)
        return _targets(symbol, "available", "USD", 1.0)

    monkeypatch.setattr("app.api.routes.companies.analyst_targets_service.get", fake_get)
    response = client.get("/api/companies/ZZZ/analyst-targets")
    assert response.status_code == 200, response.text
    assert calls == []
    body = response.json()
    assert body["status"] == "empty"
    assert body["symbol"] == "ZZZ"
    assert body["consensus"] is None


def test_ticker_desconocido_para_la_base_conserva_el_comportamiento_previo(monkeypatch) -> None:
    calls: list[str] = []

    async def fake_get(symbol: str, *, press: bool = False, deadline: float | None = None) -> AnalystTargets:
        calls.append(symbol)
        return _targets(symbol, "available", "USD", 1.0)

    monkeypatch.setattr("app.api.routes.companies.analyst_targets_service.get", fake_get)
    assert client.get("/api/companies/NOEXISTE/analyst-targets").status_code == 200
    assert calls == ["NOEXISTE"]


def test_budget_ms_de_lista_acota_el_deadline(monkeypatch):
    """La fila de watchlist se abandona a los 6 s en el front: el motor
    no espera los 13 s de la ficha por esa respuesta."""
    deadlines = []

    async def fake_get(symbol: str, *, press: bool = False, deadline: float | None = None):
        deadlines.append(deadline)
        return _targets(symbol, "available", "USD", 102.15)

    monkeypatch.setattr("app.api.routes.companies.analyst_targets_service.get", fake_get)
    before = time.monotonic()
    assert client.get("/api/companies/RKLB/analyst-targets?budget_ms=5500").status_code == 200
    assert deadlines[0] is not None
    assert before + 5.4 <= deadlines[0] <= before + 5.6
