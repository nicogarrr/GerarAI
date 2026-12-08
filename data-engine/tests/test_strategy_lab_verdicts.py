"""Persistencia de veredictos del Strategy Lab (PR-A): idempotencia y verdad.

Un DSR no finito o ausente se guarda como NULL, nunca como 0; regrabar el
mismo run no duplica; un tenant nunca ve las filas de otro.
"""

import math
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.models.entities import Base
from app.models.strategy_lab_verdict import StrategyLabVerdict
from app.services.strategy_lab_verdicts import record_lab_verdict


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


_RESULT = {
    "metodo": "dsr_bailey_lopez_de_prado_v1",
    "n_trials": 12,
    "n_obs": 500,
    "sr_periodo": 0.08,
    "sr0_periodo": 0.05,
    "dsr": 0.97,
    "psr": 0.97,
    "veredicto": "sin_senal_de_overfitting_detectada",
    "estado": "ok",
    "avisos": ["Umbrales del veredicto sin calibrar con datos."],
}


def test_graba_veredicto(db):
    row, created = record_lab_verdict(
        db,
        1,
        run_key="run-1",
        strategy_key="mom-12-1",
        result=dict(_RESULT),
        as_of=datetime(2026, 12, 8, tzinfo=UTC),
    )
    db.commit()
    assert created is True
    assert row.dsr == 0.97
    assert row.n_trials == 12
    assert row.veredicto == "sin_senal_de_overfitting_detectada"
    assert row.avisos == ["Umbrales del veredicto sin calibrar con datos."]
    assert row.raw["metodo"] == "dsr_bailey_lopez_de_prado_v1"


def test_idempotente_mismo_run(db):
    record_lab_verdict(db, 1, run_key="run-1", strategy_key="mom-12-1", result=dict(_RESULT))
    db.commit()
    row2, created2 = record_lab_verdict(db, 1, run_key="run-1", strategy_key="mom-12-1", result=dict(_RESULT))
    db.commit()
    assert created2 is False
    total = db.scalar(select(func.count(StrategyLabVerdict.id)).where(StrategyLabVerdict.tenant_id == 1))
    assert total == 1


def test_nan_e_inf_a_null_en_bloque(db):
    bad = dict(_RESULT, dsr=math.nan, sr_periodo=math.inf, psr=None)
    row, _ = record_lab_verdict(db, 1, run_key="run-2", strategy_key="x", result=bad)
    db.commit()
    assert row.dsr is None and row.sr_periodo is None


def test_campos_ausentes_null_declarado(db):
    row, _ = record_lab_verdict(
        db,
        1,
        run_key="run-3",
        strategy_key="x",
        result={"veredicto": "no_calculable", "estado": "muestra_insuficiente", "avisos": []},
    )
    db.commit()
    assert row.dsr is None and row.n_trials is None and row.sr0_periodo is None
    assert row.veredicto == "no_calculable" and row.estado == "muestra_insuficiente"


def test_veredicto_desconocido_no_se_inventa(db):
    row, _ = record_lab_verdict(
        db, 1, run_key="run-4", strategy_key="x", result=dict(_RESULT, veredicto="inventado")
    )
    db.commit()
    assert row.veredicto is None
    assert row.raw["veredicto"] == "inventado"


def test_run_key_obligatorio(db):
    with pytest.raises(ValueError):
        record_lab_verdict(db, 1, run_key="", strategy_key="x", result=dict(_RESULT))


def test_tenant_aislado(db):
    record_lab_verdict(db, 1, run_key="run-1", strategy_key="x", result=dict(_RESULT))
    db.commit()
    db.info["tenant_id"] = 2
    _, created2 = record_lab_verdict(db, 2, run_key="run-1", strategy_key="x", result=dict(_RESULT))
    db.commit()
    assert created2 is True  # mismo run_key en otro tenant es otra fila
    t2 = db.scalar(select(func.count(StrategyLabVerdict.id)).where(StrategyLabVerdict.tenant_id == 2))
    db.info["tenant_id"] = 1
    t1 = db.scalar(select(func.count(StrategyLabVerdict.id)).where(StrategyLabVerdict.tenant_id == 1))
    assert t1 == 1 and t2 == 1


def test_bool_no_es_numero(db):
    row, _ = record_lab_verdict(db, 1, run_key="run-5", strategy_key="x", result=dict(_RESULT, dsr=True))
    db.commit()
    assert row.dsr is None


def test_avisos_no_lista_a_lista_vacia(db):
    row, _ = record_lab_verdict(
        db, 1, run_key="run-6", strategy_key="x", result=dict(_RESULT, avisos="texto suelto")
    )
    db.commit()
    assert row.avisos == []


def test_estado_ausente_o_vacio_declarado(db):
    row, _ = record_lab_verdict(db, 1, run_key="run-7", strategy_key="x", result={"avisos": []})
    db.commit()
    assert row.estado == "no_declarado"
    row2, _ = record_lab_verdict(db, 1, run_key="run-8", strategy_key="x", result=dict(_RESULT, estado="  "))
    db.commit()
    assert row2.estado == "no_declarado"
