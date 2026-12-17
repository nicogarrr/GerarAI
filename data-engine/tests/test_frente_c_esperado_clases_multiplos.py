"""Frente C (continuación): esperado fuera de rango, clase con guion, múltiplo no finito.

Lo ya arreglado en main y no repetido aquí: deuda neta canónica con
inversiones a corto (EV calculable), orden de escenarios juzgado con un
N/D, PER calculable sin acciones y notas N/D con etiqueta visible
(test_frente_c_deuda_escenarios_nd / test_cerobugs_escenarios_multiplos_escala).

Huecos que quedaban, generales (ningún parche por ticker):

1. Escenarios: el orden bajista<=base<=alcista y el cuadre Σ p·valor se
   juzgaban, pero un esperado fuera del rango presente pasaba como firme
   cuando no había probabilidades utilizables o un escenario era N/D
   (el cuadre exige las tres cifras). Un ponderado de la misma tabla cae
   entre bajista y alcista; fuera de ahí es otra corrida/escala/modelo
   (p. ej. esperado en escala de la otra clase junto a escenarios de la
   cotizada). Contra el base no se juzga: con el bajista retenido en
   negativo, el esperado legítimo queda bajo el base.
2. Clases: los mapas de clase (preferida y ratio de conversión) usan la
   clave con punto del master (BRK.B); una fila guardada con la notación
   Yahoo/SEC/prensa (BRK-B, BRK/B) no casaba y la suma de clases salía en
   bruto sin ponderar por el ratio.
3. Múltiplos: un denominador infinito daba múltiplo 0,0 con estado ok
   (precio/inf) en vez de N/D explicado.
"""
from __future__ import annotations

import math
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Company, Document, FinancialFact, Tenant
from app.services.class_filer_eps_service import backfill_class_shares_outstanding
from app.valuation.guardrails import apply_valuation_guardrails
from app.valuation.relative_multiples import derive_multiple
from tests.test_class_shares_outstanding import BRK_ECSO_XML, _company, _fake_fetchers


def _result(bear, base, bull, expected, **extra):
    return {
        "bear_value": bear, "base_value": base, "bull_value": bull,
        "expected_value": expected, "current_price": 90.0, "trace": {},
        **extra,
    }


@pytest.mark.parametrize(
    ("bear", "base", "bull", "expected"),
    [
        (60.0, 100.0, 140.0, 200.0),   # sin probabilidades: sobre el alcista
        (60.0, 100.0, 140.0, 40.0),    # sin probabilidades: bajo el bajista
        (60.0, 100.0, None, 40.0),     # alcista N/D: bajo el bajista presente
        (None, 100.0, 140.0, 200.0),   # bajista N/D: sobre el alcista presente
    ],
)
def test_esperado_fuera_del_rango_presente_bloquea(bear, base, bull, expected):
    out = apply_valuation_guardrails(_result(bear, base, bull, expected))
    assert "scenario_order_inverted" in out["publication_blockers"]
    warning = next(w for w in out["warnings"] if w["code"] == "scenario_order_inverted")
    assert "valor esperado" in warning["detail"].lower()
    assert "scenario_order_inverted" not in warning["detail"]


def test_esperado_en_escala_cotizada_distinta_bloquea():
    # Base ordinaria cuadra; la cotizada trae el esperado en otra escala
    # (otra clase/ADR): la ficha pinta la cotizada, no puede ir firme.
    out = apply_valuation_guardrails(_result(
        60.0, 100.0, 140.0, 105.0,
        listed_share_values={"bear": 60.0, "base": 100.0, "bull": 140.0,
                             "expected": 105_000.0},
    ))
    assert "scenario_order_inverted" in out["publication_blockers"]
    warning = next(w for w in out["warnings"] if w["code"] == "scenario_order_inverted")
    assert "cotizada" in warning["detail"]


@pytest.mark.parametrize(
    ("bear", "base", "bull", "expected"),
    [
        (60.0, 100.0, 140.0, 105.0),   # dentro del rango
        (None, 100.0, 140.0, 80.0),    # bajo el base: bajista retenido, legítimo
        (60.0, 100.0, None, 130.0),    # sobre el base sin alcista presente
        (60.0, 100.0, 140.0, 140.0),   # en el extremo
    ],
)
def test_esperado_dentro_del_rango_no_bloquea(bear, base, bull, expected):
    out = apply_valuation_guardrails(_result(bear, base, bull, expected))
    assert "scenario_order_inverted" not in (out.get("publication_blockers") or [])


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(
        engine,
        tables=[Tenant.__table__, Company.__table__, Document.__table__,
                FinancialFact.__table__],
    )
    with Session(engine) as session:
        yield session


@pytest.mark.parametrize("ticker", ["BRK-B", "BRK/B", "brk-b"])
def test_clase_con_otro_separador_usa_el_ratio_de_conversion(db, ticker):
    # Misma fila, notación Yahoo/SEC/prensa: 600.000 A x1.500 + 1.300 M B
    # = 2.200 M equivalentes B, no la suma en bruto 1.300,6 M.
    company = _company(db, ticker)
    fetch_json, fetch_bytes = _fake_fetchers(BRK_ECSO_XML)
    result = backfill_class_shares_outstanding(
        db, company, cik="1067983", fetch_json=fetch_json, fetch_bytes=fetch_bytes)
    assert result.written is True
    assert result.shares_total == Decimal("2200000000")
    assert db.scalar(select(FinancialFact)).value == Decimal("2200000000")


@pytest.mark.parametrize("denominator", [math.inf, math.nan])
def test_multiplo_denominador_no_finito_es_nd_explicado(denominator):
    reading = derive_multiple(
        "pe", price=50.0, shares=None, fundamentals={"eps": denominator})
    assert reading.value is None
    assert reading.status == "not_meaningful"
    assert "not finite" in (reading.reason or "")
    ev = derive_multiple(
        "ev_to_sales", price=50.0, shares=100.0,
        fundamentals={"revenue": denominator}, net_debt=0.0)
    assert ev.value is None and ev.status == "not_meaningful"
