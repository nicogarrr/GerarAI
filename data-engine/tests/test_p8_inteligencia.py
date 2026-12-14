"""P8 inteligencia: expectativas (reverse DCF), tesis viva y Cerebro contextual.

Todo determinista y sin modelo: la cuota del Cerebro está agotada y estas
rutas no deben fingir una respuesta viva ni publicar cifras artefacto.
"""

import math

import pytest

from app.services.brain_view_context import asks_about_view
from app.services.thesis_watch import _relation
from app.valuation.reverse_dcf import (
    ReverseDCFInputs,
    growth_sensitivity,
    implied_perpetual_growth,
    solve_required_growth,
    value_split,
)

BASE = dict(
    market_price=50.0,
    revenue=1000.0,
    fcf_margin=0.2,
    wacc=0.09,
    terminal_growth=0.025,
    net_debt=0.0,
    shares_outstanding=100.0,
)


@pytest.mark.parametrize(
    "field",
    ["market_price", "revenue", "fcf_margin", "wacc", "terminal_growth",
     "net_debt", "shares_outstanding", "low_growth", "high_growth"],
)
@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_reverse_dcf_rejects_non_finite_inputs(field, bad):
    # NaN supera toda comparación (nan <= 0 es False): sin el corte finito
    # la bisección devolvía un crecimiento artefacto con status ok.
    with pytest.raises(ValueError, match="finite"):
        solve_required_growth(ReverseDCFInputs(**{**BASE, field: bad}))


def test_reverse_dcf_rejects_impossible_horizon_and_growth_floor():
    with pytest.raises(ValueError, match="years"):
        solve_required_growth(ReverseDCFInputs(**BASE, years=0))
    with pytest.raises(ValueError, match="-100%"):
        solve_required_growth(ReverseDCFInputs(**BASE, low_growth=-1.0))


def test_reverse_dcf_still_solves_a_sane_price():
    solved = solve_required_growth(ReverseDCFInputs(**BASE))
    assert solved["status"] == "ok"
    assert solved["solved_value_per_share"] == pytest.approx(BASE["market_price"], rel=1e-6)


def test_expectations_helpers_withhold_non_finite():
    assert value_split(revenue=math.nan, growth=0.05, fcf_margin=0.2,
                       wacc=0.09, terminal_growth=0.02, years=5) is None
    assert value_split(revenue=1000.0, growth=-1.5, fcf_margin=0.2,
                       wacc=0.09, terminal_growth=0.02, years=5) is None
    assert implied_perpetual_growth(fcf=math.inf, enterprise_value=1000.0, wacc=0.09) is None
    with pytest.raises(ValueError, match="steps"):
        growth_sensitivity(ReverseDCFInputs(**BASE), wacc_step=0.0)


@pytest.mark.parametrize("sentence", [
    "La empresa confirma que el lanzamiento no se retrasa y sigue en plazo.",
    "No hay ningún retraso en la producción de satélites este trimestre.",
    "The company said the launch is not delayed and remains on track.",
    "El permiso no ha sido cancelado; sigue en tramitación ordinaria.",
    "La dirección descarta un retraso del despliegue previsto.",
])
def test_thesis_watch_negated_evidence_is_not_a_delay_or_contradiction(sentence):
    assert _relation(sentence) not in ("retrasa", "contradice")


@pytest.mark.parametrize("sentence,expected", [
    ("El lanzamiento se retrasa hasta el próximo trimestre por el cohete.", "retrasa"),
    ("Sin embargo, el lanzamiento se retrasa hasta junio.", "retrasa"),
    ("El regulador deniega el permiso y la empresa cancela el despliegue.", "contradice"),
    ("La empresa no seguirá con el programa tras la revisión.", "contradice"),
    ("El satélite fue lanzado y ya está en órbita operativa.", "confirma"),
])
def test_thesis_watch_plain_evidence_keeps_its_relation(sentence, expected):
    assert _relation(sentence) == expected


@pytest.mark.parametrize("text", [
    "¿Qué veo aquí?",
    "¿Qué estoy viendo?",
    "Explícame esta pantalla, por favor",
    "Resúmeme lo que hay en pantalla",
    "Resumen de esta vista",
    "What am I looking at?",
    "Explain this page please",
])
def test_cerebro_contextual_natural_view_asks_are_deterministic(text):
    assert asks_about_view(text)


@pytest.mark.parametrize("text", [
    "¿Cuántas acciones tengo en esta página?",
    "Explícame esta pantalla y dime si compro más",
    "¿Qué hay en esta página sobre el dividendo de 2027?",
    "Resume esta vista de la competencia",
])
def test_cerebro_contextual_detail_asks_do_not_consume_the_view(text):
    assert not asks_about_view(text)
