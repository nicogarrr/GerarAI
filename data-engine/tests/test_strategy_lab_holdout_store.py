"""Libro del holdout guardado: una evaluacion por huella, contaminacion desde la segunda, sin datos no reserva."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models.entities import Base
from app.models.strategy_lab_holdout_entry import StrategyLabHoldoutEntry as Entry
from app.services import strategy_lab_holdout_store as st
from app.services.strategy_lab_holdout_ledger import AVISO_CONTAMINADO, HoldoutYaUsado
from tests.test_strategy_lab_runner import _sembrar


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def _n(db):
    return db.scalar(select(func.count()).select_from(Entry))


def test_sin_datos_no_reserva(db):
    out = st.evaluar_holdout_persistido(db, 1, "hmp04_erc_filtro12m")
    assert out["estado"] == "datos_pendientes" and out["faltan"] and _n(db) == 0


def test_candidata_desconocida(db):
    with pytest.raises(ValueError, match="desconocida"):
        st.evaluar_holdout_persistido(db, 1, "no_existe")


def test_primera_evaluacion_limpia_y_guardada(db):
    _sembrar(db, 1500)
    out = st.evaluar_holdout_persistido(db, 1, "hmp04_erc_filtro12m")
    assert out["estado"] == "ok" and out["orden_holdout"] == 1 and out["contaminado"] is False
    fila = db.scalars(select(Entry)).one()
    assert (fila.nombre, fila.orden, fila.estado, fila.tenant_id) == ("hmp04_erc_filtro12m", 1, "ok", 1)
    assert fila.huella == out["huella"] and fila.resultado["metodo"] == "holdout_final_v1"


def test_repetir_lanza_y_no_duplica(db):
    _sembrar(db, 1500)
    st.evaluar_holdout_persistido(db, 1, "hmp04_erc_filtro12m")
    with pytest.raises(HoldoutYaUsado):
        st.evaluar_holdout_persistido(db, 1, "hmp04_erc_filtro12m")
    assert _n(db) == 1


def test_segunda_candidata_contaminada(db):
    _sembrar(db, 1500)
    st.evaluar_holdout_persistido(db, 1, "hmp04_erc_filtro12m")
    out = st.evaluar_holdout_persistido(db, 1, "benchmark_spy_vol10")
    assert out["orden_holdout"] == 2 and out["contaminado"] is True and AVISO_CONTAMINADO in out["avisos"]
    assert st.estado_libro(db, 1) == {"evaluaciones": 2, "entradas": [
        {"nombre": "hmp04_erc_filtro12m", "orden": 1, "estado": "ok"},
        {"nombre": "benchmark_spy_vol10", "orden": 2, "estado": "ok"}]}


def test_libro_aislado_por_tenant(db):
    _sembrar(db, 1500)
    st.evaluar_holdout_persistido(db, 1, "hmp04_erc_filtro12m")
    assert st.estado_libro(db, 2) == {"evaluaciones": 0, "entradas": []}


def test_reserva_concurrente_choca_con_unica(db, monkeypatch):
    _sembrar(db, 1500)
    huella = st._huella(st.cargar_panel(db)["huella"], "hmp04_erc_filtro12m", st.HOLDOUT_SESSIONS)
    # Otro worker reservo la huella entre la lectura del libro y el commit.
    monkeypatch.setattr(st, "_filas", lambda d, t: [])
    db.add(Entry(tenant_id=1, huella=huella, nombre="x", orden=1, estado="ok", resultado={}))
    db.commit()
    with pytest.raises(HoldoutYaUsado, match="^otra evaluacion reservo el holdout al mismo tiempo$"):
        st.evaluar_holdout_persistido(db, 1, "hmp04_erc_filtro12m")
    assert _n(db) == 1


def test_fallo_al_evaluar_no_devuelve_el_intento(db, monkeypatch):
    _sembrar(db, 1500)
    import app.services.strategy_lab_holdout_ledger as lg
    monkeypatch.setattr(lg, "evaluar_holdout", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        st.evaluar_holdout_persistido(db, 1, "hmp04_erc_filtro12m")
    assert db.scalars(select(Entry)).one().estado == "en_curso"
    with pytest.raises(HoldoutYaUsado):
        st.evaluar_holdout_persistido(db, 1, "hmp04_erc_filtro12m")


def test_filas_ordenadas_por_orden_no_por_insercion(db):
    for orden in (3, 1, 2):
        db.add(Entry(tenant_id=1, huella=f"h{orden}", nombre=f"n{orden}", orden=orden, estado="ok", resultado={}))
    db.commit()
    assert [f.orden for f in st._filas(db, 1)] == [1, 2, 3]


def test_huella_depende_de_datos_candidata_y_holdout(db):
    a = st._huella("p1", "n", 504)
    assert a != st._huella("p2", "n", 504) and a != st._huella("p1", "m", 504) and a != st._huella("p1", "n", 300)
    assert len(a) == 64


def test_huella_guardada_viene_del_panel(db):
    _sembrar(db, 1500)
    out = st.evaluar_holdout_persistido(db, 1, "hmp04_erc_filtro12m", holdout=300)
    assert out["huella"] == st._huella(st.cargar_panel(db)["huella"], "hmp04_erc_filtro12m", 300)


def test_sin_datos_devuelve_los_avisos_del_panel(db):
    out = st.evaluar_holdout_persistido(db, 1, "hmp04_erc_filtro12m")
    assert out["avisos"] == st.cargar_panel(db)["avisos"] and out["avisos"]


def test_el_holdout_llega_al_libro(db, monkeypatch):
    _sembrar(db, 1500)
    import app.services.strategy_lab_holdout_ledger as lg
    vistos = {}
    real = lg.evaluar_holdout

    def espia(*a, **k):
        vistos.update(k)
        return real(*a, **k)

    monkeypatch.setattr(lg, "evaluar_holdout", espia)
    st.evaluar_holdout_persistido(db, 1, "hmp04_erc_filtro12m", holdout=300)
    assert vistos["holdout"] == 300


def test_respuesta_incluye_avisos_del_panel(db):
    _sembrar(db, 1500)
    out = st.evaluar_holdout_persistido(db, 1, "hmp04_erc_filtro12m")
    for aviso in st.cargar_panel(db)["avisos"]:
        assert aviso in out["avisos"]


def test_fila_en_curso_guarda_resultado_vacio(db, monkeypatch):
    from sqlalchemy import text

    _sembrar(db, 1500)
    import app.services.strategy_lab_holdout_ledger as lg
    monkeypatch.setattr(lg, "evaluar_holdout", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        st.evaluar_holdout_persistido(db, 1, "hmp04_erc_filtro12m")
    fila = db.execute(text("SELECT tenant_id, estado, resultado FROM strategy_lab_holdout_entries")).one()
    assert fila[0] == 1 and fila[1] == "en_curso" and fila[2] == "{}"


def test_el_tbill_llega_al_libro(db, monkeypatch):
    _sembrar(db, 1500)
    import app.services.strategy_lab_holdout_ledger as lg
    vistos = []
    real = lg.evaluar_holdout

    def espia(*a, **k):
        vistos.append(a)
        return real(*a, **k)

    monkeypatch.setattr(lg, "evaluar_holdout", espia)
    st.evaluar_holdout_persistido(db, 1, "hmp04_erc_filtro12m")
    panel = st.cargar_panel(db)
    c, fechas, precios, tipos = vistos[0]
    assert tipos == panel["tipos"] and tipos["TBILL"] and fechas == panel["fechas"] and precios == panel["precios"]
