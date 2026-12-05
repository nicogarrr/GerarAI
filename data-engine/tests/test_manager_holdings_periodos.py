"""Historico 13F: ``periods`` controla cuantos periodos guarda el sync (sin red)."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.routes import ownership as ownership_route
from app.core.database import get_db
from app.models.entities import ManagerHolding
from app.services.connectors import form13f
from app.services.manager_holding_ingestion_service import MAX_PERIODS, ManagerHoldingIngestionService
from tests.test_manager_holdings import CIK, INDEX, INFO_TABLE, RESTATEMENT_DOC, db  # noqa: F401

REPORTS = ["2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30", "2025-06-30"]


def _client() -> httpx.Client:
    submissions = {
        "filings": {
            "recent": {
                "accessionNumber": [f"0000950123-26-{i:06d}" for i in range(len(REPORTS))],
                "form": ["13F-HR"] * len(REPORTS),
                "reportDate": REPORTS,
                "filingDate": [r.replace("06-30", "08-14") for r in REPORTS],
                "primaryDocument": ["primary_doc.xml"] * len(REPORTS),
            }
        }
    }

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://data.sec.gov/submissions/"):
            return httpx.Response(200, json=submissions)
        if url.endswith("index.json"):
            return httpx.Response(200, json=INDEX)
        if url.endswith("form13fInfoTable.xml"):
            return httpx.Response(200, text=INFO_TABLE)
        if url.endswith("primary_doc.xml"):
            return httpx.Response(200, text=RESTATEMENT_DOC)
        return httpx.Response(404, text="not found")

    return httpx.Client(transport=httpx.MockTransport(handler))


def _stored_periods(db) -> list[str]:
    rows = db.scalars(select(ManagerHolding.report_date).distinct()).all()
    return sorted(r.isoformat() for r in rows)


def test_por_defecto_guarda_dos_periodos(db):
    result = ManagerHoldingIngestionService(client=_client()).sync_manager(db, cik=CIK)
    assert result["report_window"] == REPORTS[:2]
    assert _stored_periods(db) == sorted(REPORTS[:2])


@pytest.mark.parametrize("periods", [1, 4, 5])
def test_periods_guarda_exactamente_ese_numero(db, periods):
    result = ManagerHoldingIngestionService(client=_client()).sync_manager(
        db, cik=CIK, periods=periods
    )
    assert result["report_window"] == REPORTS[:periods]
    assert _stored_periods(db) == sorted(REPORTS[:periods])


def test_periods_mayor_que_lo_disponible_no_inventa(db):
    result = ManagerHoldingIngestionService(client=_client()).sync_manager(db, cik=CIK, periods=40)
    assert result["report_window"] == REPORTS
    assert _stored_periods(db) == sorted(REPORTS)


def test_backfill_es_idempotente_y_amplia_sin_duplicar(db):
    service = ManagerHoldingIngestionService(client=_client())
    service.sync_manager(db, cik=CIK)
    antes = db.scalars(select(ManagerHolding)).all()
    assert len(antes) == 4  # 2 periodos x 2 posiciones
    ampliado = service.sync_manager(db, cik=CIK, periods=4)
    assert ampliado["ingested_rows"] == 4  # solo los 2 periodos nuevos
    repetido = service.sync_manager(db, cik=CIK, periods=4)
    assert repetido["ingested_rows"] == 0
    assert len(db.scalars(select(ManagerHolding)).all()) == 8


@pytest.mark.parametrize("periods", [0, -1, MAX_PERIODS + 1, True, "3", 2.0])
def test_periods_invalido_se_rechaza(db, periods):
    with pytest.raises(ValueError, match="periods"):
        ManagerHoldingIngestionService(client=_client()).sync_manager(db, cik=CIK, periods=periods)


@pytest.mark.parametrize(("periods", "limit"), [(1, 8), (2, 8), (3, 12), (10, 40)])
def test_el_limite_de_filings_escala_con_periods(db, monkeypatch, periods, limit):
    seen = {}
    original = form13f.recent_13f_filings

    def spy(cik, *, limit=8, client=None):
        seen["limit"] = limit
        return original(cik, limit=limit, client=client)

    monkeypatch.setattr(form13f, "recent_13f_filings", spy)
    ManagerHoldingIngestionService(client=_client()).sync_manager(db, cik=CIK, periods=periods)
    assert seen["limit"] == limit


def test_con_el_defecto_no_se_pasa_limit_al_conector(db, monkeypatch):
    """Contrato previo: un doble `lambda cik, client=None` sigue valiendo con periods=2."""
    monkeypatch.setattr(form13f, "recent_13f_filings", lambda cik, client=None: [])
    result = ManagerHoldingIngestionService().sync_manager(db, cik=CIK)
    assert result["status"] == "unavailable"
    assert result["reason"] == "no 13F-HR filings found"


def test_sync_all_propaga_periods(db, monkeypatch):
    calls = []
    service = ManagerHoldingIngestionService(client=_client())
    monkeypatch.setattr(service, "sync_manager", lambda db, *, cik, periods: calls.append((cik, periods)) or {})
    service.sync_all(db, periods=3)
    assert calls and {p for _, p in calls} == {3}
    calls.clear()
    service.sync_all(db)
    assert {p for _, p in calls} == {2}


def _api(db, monkeypatch):
    app = FastAPI()
    app.include_router(ownership_route.router, prefix="/own")
    app.dependency_overrides[get_db] = lambda: db
    seen = {}

    class _Svc:
        def sync_manager(self, db, **kw):
            seen["one"] = kw
            return {}

        def sync_all(self, db, **kw):
            seen["all"] = kw
            return {}

    monkeypatch.setattr(ownership_route, "ManagerHoldingIngestionService", _Svc)
    return TestClient(app), seen


def test_ruta_pasa_periods_solo_si_no_es_el_defecto(db, monkeypatch):
    client, seen = _api(db, monkeypatch)
    assert client.post("/own/managers/sync").status_code == 200
    assert seen["all"] == {}
    assert client.post("/own/managers/sync?periods=6").status_code == 200
    assert seen["all"] == {"periods": 6}
    assert client.post(f"/own/managers/sync?cik={CIK}&periods=3").status_code == 200
    assert seen["one"] == {"cik": CIK, "periods": 3}


@pytest.mark.parametrize("periods", [1, 41])
def test_ruta_rechaza_periods_fuera_de_rango(db, monkeypatch, periods):
    client, _ = _api(db, monkeypatch)
    assert client.post(f"/own/managers/sync?periods={periods}").status_code == 422


def test_rutas_de_lectura_de_ownership_sin_datos():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    from app.models.entities import Base

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        app = FastAPI()
        app.include_router(ownership_route.router, prefix="/own")
        app.dependency_overrides[get_db] = lambda: session
        client = TestClient(app)
        listado = client.get("/own/managers").json()
        assert {m["cik"] for m in listado["managers"]} == set(ownership_route.REVIEWED_MANAGERS)
        assert listado["limitations"]
        assert client.get("/own/funds/NOEXISTE").status_code == 404
        assert client.get("/own/institutions/NOEXISTE/activity").status_code == 404
