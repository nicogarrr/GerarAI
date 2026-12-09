"""``ejecutar_lote`` con panel y lote simulados: salida exacta y llamadas exactas (rapido)."""
from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models.entities import Base
from app.models.strategy_lab_verdict import StrategyLabVerdict
from app.services import strategy_lab_runner as rn

FECHAS = [date(2020, 1, 1), date(2020, 1, 2), date(2020, 1, 3)]
PANEL = {"estado": "ok", "fechas": FECHAS, "precios": {"SPY": [1, 2, 3]}, "tipos": {"TBILL": [0.01] * 3},
         "huella": "abcdefghijklmnopqrstuvwxyz0123456789", "avisos": ["a-panel"]}


@pytest.fixture(autouse=True)
def _sin_rag(monkeypatch):
    import app.services.strategy_lab_rag_export as rag
    monkeypatch.setattr(rag, "export_hook", lambda db, row: None)


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def _lote(**over):
    base = {"estado": "ok", "metodo": "lote_v1", "n_sesiones": 3, "contador_total": 3, "fin_exploracion": 2,
            "avisos": ["a-lote"], "pbo": None,
            "candidatas": [{"nombre": n, "estado": "ok", "avisos": [], "metricas": {}, "dsr": None}
                           for n in ("hmp04_erc_filtro12m", "hmp09_erc_filtro12m_vol10", "benchmark_spy_vol10")]}
    return {**base, **over}


@pytest.fixture
def llamadas(monkeypatch):
    registro = []
    def panel(sesion):
        assert isinstance(sesion, Session)
        return PANEL

    monkeypatch.setattr(rn, "cargar_panel", panel)

    def falso(candidatas, fechas, precios, tipos, **k):
        registro.append((candidatas, fechas, precios, tipos, k))
        return _lote()

    monkeypatch.setattr(rn, "run_lote", falso)
    return registro


def test_pasa_candidatas_panel_y_parametros_a_run_lote(db, llamadas):
    rn.ejecutar_lote(db, 1, seed=5, holdout=77)
    candidatas, fechas, precios, tipos, k = llamadas[0]
    assert [c.nombre for c in candidatas] == ["hmp04_erc_filtro12m", "hmp09_erc_filtro12m_vol10",
                                              "benchmark_spy_vol10"]
    assert fechas == FECHAS and precios == PANEL["precios"] and tipos == PANEL["tipos"]
    assert k == {"holdout": 77, "seed": 5}


def test_salida_exacta(db, llamadas):
    out = rn.ejecutar_lote(db, 1, seed=5, holdout=77)
    base = "lote_runner_v1|abcdefghijklmnopqrstuvwx|seed=5|h=77"
    assert out["run_key"] == base and out["estado"] == "ok"
    assert out["n_sesiones"] == 3 and out["contador_total"] == 3
    assert out["avisos"] == ["a-panel", "a-lote"]
    assert [v["estrategia"] for v in out["veredictos"]] == [
        "hmp04_erc_filtro12m", "hmp09_erc_filtro12m_vol10", "benchmark_spy_vol10"]
    assert all(v["creada"] is True and v["veredicto"] == "no_calculable" and v["dsr"] is None
               and v["estado"] == "ok" for v in out["veredictos"])
    filas = db.scalars(select(StrategyLabVerdict).order_by(StrategyLabVerdict.id)).all()
    assert [f.run_key for f in filas] == [f"{base}|{n}" for n in (
        "hmp04_erc_filtro12m", "hmp09_erc_filtro12m_vol10", "benchmark_spy_vol10")]
    from app.services.strategy_lab_verdicts import _dedupe_key

    assert [f.dedupe_key for f in filas] == [_dedupe_key(1, f.run_key) for f in filas]
    assert [f.strategy_key for f in filas] == [v["estrategia"] for v in out["veredictos"]]
    assert all(f.tenant_id == 1 and f.as_of == datetime(2020, 1, 3) for f in filas)
    assert [f.raw["lote"]["coste_lado_bp"] for f in filas] == pytest.approx([10.0, 10.0, 10.0])


def test_as_of_explicito_gana(db, llamadas):
    quiero = datetime(2021, 6, 1, 12)
    rn.ejecutar_lote(db, 1, as_of=quiero)
    assert {f.as_of for f in db.scalars(select(StrategyLabVerdict)).all()} == {quiero}


def test_datos_pendientes_devuelve_faltan_y_avisos(db, monkeypatch):
    monkeypatch.setattr(rn, "cargar_panel", lambda d: {"estado": "datos_pendientes", "faltan": ["GLD"],
                                                       "avisos": ["a-panel"]})
    assert rn.ejecutar_lote(db, 1) == {"estado": "datos_pendientes", "faltan": ["GLD"], "veredictos": [],
                                       "avisos": ["a-panel"]}


def test_candidata_desconocida_para_costes_usa_none(db, monkeypatch, llamadas):
    monkeypatch.setattr(rn, "run_lote", lambda *a, **k: _lote(candidatas=[
        {"nombre": "otra", "estado": "ok", "avisos": [], "metricas": {}, "dsr": None}]))
    rn.ejecutar_lote(db, 1)
    fila = db.scalars(select(StrategyLabVerdict)).one()
    assert fila.strategy_key == "otra" and fila.raw["lote"]["coste_lado_bp"] is None
