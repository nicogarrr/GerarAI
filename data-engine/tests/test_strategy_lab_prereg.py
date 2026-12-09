"""Pre-registro: congelado antes del run, inmutable, idempotente, por tenant y visible en el veredicto."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import strategy_lab as route
from app.models.entities import Base
from app.models.strategy_lab_preregistration import StrategyLabPreregistration as Prereg
from app.models.strategy_lab_verdict import StrategyLabVerdict as Verdict
from app.services import strategy_lab_prereg as pr
from app.services import strategy_lab_runner as rn
from tests.test_strategy_lab_runner import _sembrar

HIP = "El filtro de 12 meses reduce el drawdown sin perder Sharpe tras costes."
REGLAS = {"filtro": "12m", "pesos": "ERC"}


@pytest.fixture(autouse=True)
def _sin_rag(monkeypatch):
    import app.services.strategy_lab_rag_export as rag

    monkeypatch.setattr(rag, "export_hook", lambda db, row: None)


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def _panel(ultima=date(2024, 1, 5), huella="h" * 64):
    return {"estado": "ok", "fechas": [date(2024, 1, 2), ultima], "huella": huella}


def _reg(db, tenant=1, **kw):
    args = {"nombre": "hmp04_erc_filtro12m", "hipotesis": HIP, "reglas": REGLAS, "version": "v1"}
    args.update(kw)
    return pr.registrar(db, tenant, kw.pop("panel", None) or _panel(), **args)


def test_registrar_crea_y_es_idempotente(db):
    f1, c1 = _reg(db)
    f2, c2 = _reg(db)
    assert (c1, c2) == (True, False) and f1.id == f2.id and len(f1.sha) == 64
    assert f1.datos_hasta == date(2024, 1, 5) and f1.version == "v1"
    assert db.scalar(select(func.count()).select_from(Prereg)) == 1


def test_cambiar_cualquier_campo_es_otra_fila(db):
    base, _ = _reg(db)
    otros = [
        _reg(db, hipotesis=HIP + " Otra."),
        _reg(db, reglas={"filtro": "6m"}),
        _reg(db, grid=[{"a": 1}]),
        _reg(db, version="v2"),
        _reg(db, nombre="otra"),
    ]
    assert len({base.sha, *(f.sha for f, _ in otros)}) == 6 and all(c for _, c in otros)
    f, c = pr.registrar(
        db,
        1,
        _panel(huella="z" * 64),
        nombre="hmp04_erc_filtro12m",
        hipotesis=HIP,
        reglas=REGLAS,
        version="v1",
    )
    assert c and f.sha != base.sha


def test_mismo_contenido_otro_tenant_es_otra_fila(db):
    a, _ = _reg(db, tenant=1)
    db.info["tenant_id"] = 2
    b, c = _reg(db, tenant=2)
    assert c and a.sha == b.sha and a.id != b.id


@pytest.mark.parametrize(
    "kw,msg",
    [
        ({"nombre": "  "}, "nombre"),
        ({"nombre": "x" * 161}, "nombre"),
        ({"hipotesis": "corta"}, "hipotesis"),
        ({"hipotesis": " " * 40}, "hipotesis"),
        ({"reglas": {}}, "reglas"),
        ({"reglas": ["a"]}, "reglas"),
    ],
)
def test_validaciones(db, kw, msg):
    with pytest.raises(ValueError, match=msg):
        _reg(db, **kw)
    assert db.scalar(select(func.count()).select_from(Prereg)) == 0


def test_hipotesis_de_20_caracteres_vale_y_19_no(db):
    assert _reg(db, hipotesis="a" * 20)[1]
    with pytest.raises(ValueError, match="hipotesis"):
        _reg(db, hipotesis="a" * 19)


def test_sin_datos_no_congela(db):
    with pytest.raises(ValueError, match="datos_pendientes"):
        pr.registrar(
            db,
            1,
            {"estado": "datos_pendientes", "faltan": ["SPY"]},
            nombre="n",
            hipotesis=HIP,
            reglas=REGLAS,
            version="v1",
        )


def test_inmutable_update_y_delete(db):
    f, _ = _reg(db)
    f.hipotesis = "cambiada despues de ver resultados"
    with pytest.raises(pr.PreregInmutable):
        db.commit()
    db.rollback()
    db.delete(db.get(Prereg, f.id))
    with pytest.raises(pr.PreregInmutable):
        db.commit()
    db.rollback()
    assert db.get(Prereg, f.id).hipotesis == HIP


def test_carrera_de_unicidad_devuelve_la_existente(db, monkeypatch):
    f, _ = _reg(db)
    real = db.scalar
    llamadas = {"n": 0}

    def scalar(q, *a, **k):  # la primera lectura "no ve" la fila: simula otro worker que se adelanta
        llamadas["n"] += 1
        return None if llamadas["n"] == 1 else real(q, *a, **k)

    monkeypatch.setattr(db, "scalar", scalar)
    g, creada = _reg(db)
    assert not creada and g.id == f.id


def test_estado_sin_prereg_es_exploratoria(db):
    e = pr.estado_prereg(db, 1, "hmp04_erc_filtro12m", _panel())
    assert (
        e["estado"] == "exploratoria" and "exploratorio" in e["aviso"] and e["n_registros_posteriores"] == 0
    )


def test_estado_con_prereg_previo(db):
    f, _ = _reg(db)
    e = pr.estado_prereg(
        db, 1, f.nombre, _panel(ultima=date(2024, 1, 5)), run_at=datetime.now(UTC) + timedelta(hours=1)
    )
    assert e["estado"] == "preregistrada" and e["sha"] == f.sha and e["datos_hasta"] == "2024-01-05"
    assert e["datos_nuevos"] is False and e["reglas_modificadas"] is False and e["n_registros_previos"] == 1
    nuevos = pr.estado_prereg(
        db, 1, f.nombre, _panel(ultima=date(2024, 1, 6)), run_at=datetime.now(UTC) + timedelta(hours=1)
    )
    assert nuevos["datos_nuevos"] is True


def test_prereg_posterior_al_run_no_cuenta(db):
    f, _ = _reg(db)
    e = pr.estado_prereg(db, 1, f.nombre, _panel(), run_at=datetime.now(UTC) - timedelta(hours=1))
    assert e["estado"] == "exploratoria" and e["n_registros_posteriores"] == 1


def test_run_naive_se_trata_como_utc(db):
    f, _ = _reg(db)
    naive = (datetime.now(UTC) + timedelta(hours=1)).replace(tzinfo=None)
    assert pr.estado_prereg(db, 1, f.nombre, _panel(), run_at=naive)["estado"] == "preregistrada"


def test_otro_tenant_u_otra_candidata_no_cuentan(db):
    db.info["tenant_id"] = 2
    _reg(db, tenant=2)
    _reg(db, tenant=2, nombre="otra")
    db.info["tenant_id"] = 1
    _reg(db, nombre="otra")
    assert pr.estado_prereg(db, 1, "hmp04_erc_filtro12m", _panel())["estado"] == "exploratoria"


def test_varios_registros_usa_el_mas_antiguo_y_avisa_de_reglas_modificadas(db):
    a, _ = _reg(db)
    b, _ = _reg(db, reglas={"filtro": "6m"})
    db.execute(
        text("UPDATE strategy_lab_preregistrations SET created_at = :t WHERE id = :i"),
        {"t": (datetime.now(UTC) - timedelta(days=1)).replace(tzinfo=None), "i": a.id},
    )
    db.commit()
    db.expire_all()
    e = pr.estado_prereg(db, 1, a.nombre, _panel(), run_at=datetime.now(UTC) + timedelta(hours=1))
    assert e["sha"] == a.sha and e["reglas_modificadas"] is True and e["n_registros_previos"] == 2 and b.id


def test_run_del_lote_etiqueta_exploratoria_y_luego_preregistrada(db):
    _sembrar(db, 1500)
    out = rn.ejecutar_lote(db, 1, seed=1)
    assert out["estado"] and all(
        (
            db.scalar(select(Verdict).where(Verdict.strategy_key == v["estrategia"])).raw["lote"]["prereg"][
                "estado"
            ]
            == "exploratoria"
        )
        for v in out["veredictos"]
    )
    panel = rn.cargar_panel(db)
    pr.registrar(db, 1, panel, nombre="hmp04_erc_filtro12m", hipotesis=HIP, reglas=REGLAS, version=rn.VERSION)
    rn.ejecutar_lote(db, 1, seed=2)
    por = {
        r.strategy_key: r.raw["lote"]["prereg"]["estado"]
        for r in db.scalars(select(Verdict).where(Verdict.run_key.like("%seed=2%")))
    }
    assert (
        por["hmp04_erc_filtro12m"] == "preregistrada" and por["hmp09_erc_filtro12m_vol10"] == "exploratoria"
    )


def test_ruta_crear_listar_y_tenant(db):
    _sembrar(db, 300)
    body = route.PreregIn(nombre="hmp04_erc_filtro12m", hipotesis=HIP, reglas=REGLAS, grid=[{"a": 1}])
    out = asyncio.run(route.crear_prereg(body, db))
    assert out["estado"] == "ok" and out["creada"] is True and out["version"] == rn.VERSION
    again = asyncio.run(route.crear_prereg(body, db))
    assert again["creada"] is False and again["sha"] == out["sha"]
    db.info["tenant_id"] = 2
    assert asyncio.run(route.listar_prereg(20, db)) == {"count": 0, "preregistros": []}
    db.info["tenant_id"] = 1
    lst = asyncio.run(route.listar_prereg(20, db))
    assert (
        lst["count"] == 1
        and lst["preregistros"][0]["sha"] == out["sha"]
        and lst["preregistros"][0]["grid"] == [{"a": 1}]
    )


def test_ruta_sin_datos_y_validacion(db):
    body = route.PreregIn(nombre="n", hipotesis=HIP, reglas=REGLAS)
    out = asyncio.run(route.crear_prereg(body, db))
    assert out["estado"] == "datos_pendientes" and out["creada"] is False and out["faltan"]
    _sembrar(db, 300)
    corto = route.PreregIn(nombre="n", hipotesis="x", reglas=REGLAS)
    with pytest.raises(HTTPException) as e:
        asyncio.run(route.crear_prereg(corto, db))
    assert e.value.status_code == 422


def test_choque_de_unicidad_sin_fila_visible_propaga_el_error(db, monkeypatch):
    _reg(db)
    monkeypatch.setattr(db, "scalar", lambda *a, **k: None)
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        _reg(db)


def test_run_en_el_mismo_instante_del_registro_cuenta_como_previo(db):
    f, _ = _reg(db)
    assert pr.estado_prereg(db, 1, f.nombre, _panel(), run_at=f.created_at)["estado"] == "preregistrada"


def test_filtro_de_tenant_explicito_sin_filtro_de_sesion(db):
    db.info["tenant_id"] = 2
    _reg(db, tenant=2)
    db.info["tenant_id"] = None
    assert pr.estado_prereg(db, 1, "hmp04_erc_filtro12m", _panel())["estado"] == "exploratoria"
    assert pr.estado_prereg(db, 2, "hmp04_erc_filtro12m", _panel())["estado"] == "preregistrada"
    _, creada = _reg(db, tenant=1)
    assert creada


def test_sha_canonico_no_depende_del_orden_de_claves(db):
    a, _ = _reg(db, reglas={"b": 1, "a": {"y": 2, "x": 3}})
    b, creada = _reg(db, reglas={"a": {"x": 3, "y": 2}, "b": 1})
    assert not creada and a.id == b.id and a.sha == b.sha
    assert pr._sha("n", HIP, {"b": 1, "a": 2}, [], "v", "h") == pr._sha(
        "n", HIP, {"a": 2, "b": 1}, [], "v", "h"
    )
