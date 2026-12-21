"""Endpoints GET /verdicts y POST /runs del Strategy Lab (llamados como funciones, sin servidor)."""
from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import strategy_lab as route
from app.models.entities import Base
from app.services.strategy_lab_verdicts import record_lab_verdict


@pytest.fixture
def db(monkeypatch):
    # Esta suite también ejercita el POST; cada prueba de flag puede cambiarlo.
    monkeypatch.setenv("CAVAAI_ENABLE_STRATEGY_LAB", "1")
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def _res(dsr=0.9):
    return {"n_trials": 3, "n_obs": 400, "sr_periodo": 0.05, "dsr": dsr, "veredicto": "dudoso", "estado": "ok",
            "avisos": ["aviso"], "lote": {"metodo": "lote_v1", "coste_equilibrio_bp_lado": 25.0}}


@pytest.mark.parametrize("flag", [None, "0", "1"])
@pytest.mark.parametrize("has_verdict", [False, True])
def test_verdicts_siempre_ejecutable_y_con_panel_de_frescura(db, monkeypatch, flag, has_verdict):
    # Ni manual ni semanal dependen del flag (solo prerregistros), y el
    # panel va tambien con veredictos: sin el, un veredicto sobre series
    # de hace 13 dias se enseñaba como vigente.
    if flag is None:
        monkeypatch.delenv("CAVAAI_ENABLE_STRATEGY_LAB", raising=False)
    else:
        monkeypatch.setenv("CAVAAI_ENABLE_STRATEGY_LAB", flag)
    if has_verdict:
        record_lab_verdict(db, 1, run_key="saved", strategy_key="a", result=_res())
        db.commit()
    out = asyncio.run(route.verdicts(20, db))
    assert out["puede_ejecutar"] is True
    assert out["count"] == int(has_verdict)
    assert out["panel"]["actualizacion_etf"] == "programada"
    assert out["panel"]["fuente_etf"] == "yahoo"
    assert out["panel"]["rezagadas"] == []


def test_verdicts_vacio(db):
    out = asyncio.run(route.verdicts(20, db))
    assert out["count"] == 0 and out["verdicts"] == []
    # El vacío discrimina: sin series, el panel nombra las 9 que faltan.
    assert out["panel"]["estado"] == "datos_pendientes"
    assert out["panel"]["faltan"] == ["SPY", "EFA", "EEM", "VNQ", "TLT", "IEF", "GLD", "DBC", "DTB3"]
    assert out["panel"]["sesiones_comunes"] == 0
    assert out["panel"]["cobertura_calendario"]["estado"] == "no_disponible"


def test_verdicts_vacio_con_datos_listos(db):
    from tests.test_strategy_lab_runner import _sembrar

    dias = _sembrar(db, 300)
    out = asyncio.run(route.verdicts(20, db))
    assert out["count"] == 0
    panel = out["panel"]
    assert panel["estado"] == "listo" and panel["faltan"] == []
    assert panel["sesiones_comunes"] == 300
    assert panel["desde"] == dias[0].isoformat() and panel["hasta"] == dias[-1].isoformat()
    assert panel["series"]["SPY"]["sesiones"] == 300
    # DTB3 sembrado como en producción (close, adj_close NULL): cuenta.
    assert panel["series"]["DTB3"]["sesiones"] == 270
    assert panel["series"]["DTB3"]["desde"] == dias[0].isoformat()


def test_verdicts_vacio_falta_una_serie(db):
    from tests.test_strategy_lab_runner import _sembrar

    _sembrar(db, 300, omitir=("GLD",))
    panel = asyncio.run(route.verdicts(20, db))["panel"]
    assert panel["estado"] == "datos_pendientes" and panel["faltan"] == ["GLD"]
    assert panel["series"]["SPY"]["sesiones"] == 300


def test_verdicts_orden_limite_y_campos(db):
    record_lab_verdict(db, 1, run_key="r1", strategy_key="a", result=_res(0.1))
    record_lab_verdict(db, 1, run_key="r2", strategy_key="b", result=_res(0.2))
    db.commit()
    db.info["tenant_id"] = 2
    record_lab_verdict(db, 2, run_key="r3", strategy_key="c", result=_res(0.3))
    db.commit()
    db.info["tenant_id"] = 1
    out = asyncio.run(route.verdicts(20, db))
    assert out["count"] == 2 and [v["estrategia"] for v in out["verdicts"]] == ["b", "a"]
    v = out["verdicts"][0]
    assert v["dsr"] == 0.2 and v["veredicto"] == "dudoso" and v["lote"]["coste_equilibrio_bp_lado"] == 25.0
    assert v["avisos"] == ["aviso"] and v["as_of"] is None and v["run_key"] == "r2"
    assert asyncio.run(route.verdicts(1, db))["count"] == 1


def test_verdicts_panel_roto_no_tumba_los_veredictos(db, monkeypatch):
    # El panel de frescura es auxiliar: si su consulta falla, los veredictos
    # guardados salen con panel=None en vez de un error de lectura entero
    # («motor no responde» sin veredicto en /propicks/estrategias).
    record_lab_verdict(db, 1, run_key="saved", strategy_key="a", result=_res())
    db.commit()

    def panel_roto(_db):
        raise RuntimeError("panel caido")

    monkeypatch.setattr(route, "panel_resumen", panel_roto)
    out = asyncio.run(route.verdicts(20, db))
    assert out["count"] == 1 and out["verdicts"][0]["estrategia"] == "a"
    assert out["panel"] is None and out["puede_ejecutar"] is True


def test_post_runs_sin_datos_no_escribe(db):
    out = asyncio.run(route.run_lote_endpoint(0, db))
    assert out["estado"] == "datos_pendientes" and out["veredictos"] == []
    assert asyncio.run(route.verdicts(20, db))["count"] == 0


def test_post_runs_escribe_solo_en_el_tenant_de_la_sesion(db):
    from sqlalchemy import select

    from app.models.strategy_lab_verdict import StrategyLabVerdict
    from tests.test_strategy_lab_runner import _sembrar

    _sembrar(db, 1500)
    out = asyncio.run(route.run_lote_endpoint(0, db))
    assert out["estado"] == "ok" and len(out["veredictos"]) == 3
    assert {r.tenant_id for r in db.scalars(select(StrategyLabVerdict)).all()} == {1}
    assert asyncio.run(route.verdicts(20, db))["count"] == 3
    db.info["tenant_id"] = 2
    vacio = asyncio.run(route.verdicts(20, db))
    assert vacio["count"] == 0 and vacio["verdicts"] == []
    db.info["tenant_id"] = 1


def test_post_runs_usa_el_tenant_del_contexto_y_es_idempotente(db):
    from sqlalchemy import select

    from app.models.strategy_lab_verdict import StrategyLabVerdict
    from app.services.strategy_lab_verdicts import _dedupe_key
    from tests.test_strategy_lab_runner import _sembrar

    # La sesion rellena tenant_id sola al insertar, asi que un tenant perdido en la ruta no se ve en
    # tenant_id: se ve en la clave de deduplicacion (incluye el tenant) y en la idempotencia.
    _sembrar(db, 1500)
    db.info["tenant_id"] = 2
    primera = asyncio.run(route.run_lote_endpoint(0, db))
    filas = db.scalars(select(StrategyLabVerdict)).all()
    assert len(filas) == 3 and {f.tenant_id for f in filas} == {2}
    for f in filas:
        assert f.dedupe_key == _dedupe_key(2, f.run_key)
    segunda = asyncio.run(route.run_lote_endpoint(0, db))
    assert all(v["creada"] for v in primera["veredictos"])
    assert not any(v["creada"] for v in segunda["veredictos"])
    assert len(db.scalars(select(StrategyLabVerdict)).all()) == 3
    db.info["tenant_id"] = 1


@pytest.mark.parametrize('n', [300, 504])
def test_post_runs_panel_comun_sin_margen_para_holdout_no_escribe(db, n):
    from sqlalchemy import select

    from app.models.strategy_lab_verdict import StrategyLabVerdict
    from tests.test_strategy_lab_runner import _sembrar

    _sembrar(db, n)
    out = asyncio.run(route.run_lote_endpoint(0, db))
    assert out['estado'] == 'historia_insuficiente'
    assert out['n_sesiones'] == n
    assert out['holdout_sesiones'] == 504
    assert out['veredictos'] == []
    assert db.scalars(select(StrategyLabVerdict)).all() == []
