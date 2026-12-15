"""Coherencia de modelos y umbral de «estudiar» (rec-v3, auditoría 15-dic).

Dos huecos medidos en producción (nota 6,35):

* La lectura canónica trae ``scenario_range``/``warnings``/
  ``estimated_inputs`` y el motor los descartaba: una cifra fuera de su
  propio rango de escenarios (modelos incoherentes, caso NVDA) no bajaba
  confianza ni capaba el veredicto, mientras la ficha sí lo declaraba.
* «Estudiar» pedía 65 suponiendo los 10 bloques cableados; analistas
  (10) e institucional (5) no lo están en el adaptador y cartera (5)
  solo suma si se tiene, así que salían 0 para estudiar pese a
  potenciales altos. Umbral 50 con corroboración >= 15 fuera de
  valoración (la valoración sola, máx. 35, nunca basta).

Función pura: sin red ni base de datos.
"""

from app.services.recommendation_engine import (
    RecommendationInputs,
    build_recommendation,
)


def _fv(value, **kw):
    base = {
        "value": value,
        "currency": "EUR",
        "source": "tesis",
        "rule": "tesis_vigente",
        "stale": False,
        "publishable": True,
    }
    base.update(kw)
    return base


def _corroborated(**kw):
    """Caso típico corroborado: +50 % de potencial, tesis publicada,
    catalizadores y noticias. Puntuación 30+10+7+5 = 52 (< 65)."""
    inputs = dict(
        fair_value=_fv(150.0),
        price=100.0,
        price_currency="EUR",
        thesis_version=3,
        thesis_status="published",
        catalysts=[{"title": "resultados", "date": "2027-01-15"},
                   {"title": "dividendo", "date": "2027-02-01"}],
        news=[{"title": "x", "source": "prensa", "impact_direction": "positive"}],
        screener_matches=["valor"],
        held=False,
    )
    inputs.update(kw)
    return build_recommendation(RecommendationInputs(ticker="ACME", **inputs))


def test_corroborated_high_upside_reaches_study_below_old_threshold():
    rec = _corroborated()
    assert rec.score == 56  # 30 valoración + 10 tesis + 7 catalizadores + 5 noticias + 4 screener
    assert rec.score < 65
    assert rec.confidence >= 0.5
    assert rec.verdict == "estudiar"


def test_valuation_alone_never_reaches_study():
    # +100 % (35/35) sin ningún otro bloque: completitud no basta.
    rec = build_recommendation(
        RecommendationInputs(
            ticker="ACME",
            fair_value=_fv(200.0),
            price=100.0,
            price_currency="EUR",
        )
    )
    assert rec.score == 35
    assert rec.verdict != "estudiar"


def test_canonical_outside_scenario_range_caps_verdict_and_confidence():
    rec = _corroborated(
        fair_value=_fv(150.0, scenario_range={"low": 180.0, "high": 240.0})
    )
    assert rec.verdict == "vigilar"
    assert rec.confidence_cap == 0.5
    assert rec.confidence_cap_reason == "model_discrepancy"
    assert rec.fair_value["model_discrepancy"] is True
    assert rec.fair_value["scenario_range"] == {"low": 180.0, "high": 240.0}
    assert any("Discrepancia entre modelos" in risk for risk in rec.risks)
    assert "discrepa de su propio rango" in rec.what


def test_canonical_inside_scenario_range_does_not_cap():
    rec = _corroborated(
        fair_value=_fv(150.0, scenario_range={"low": 120.0, "high": 190.0})
    )
    assert rec.verdict == "estudiar"
    assert rec.confidence_cap is None
    assert rec.fair_value["model_discrepancy"] is False


def test_wide_range_warnings_and_estimated_inputs_cap_confidence_softly():
    wide = _corroborated(
        fair_value=_fv(150.0, scenario_range={"low": 60.0, "high": 260.0})
    )
    assert wide.confidence_cap == 0.6
    assert wide.confidence_cap_reason == "wide_scenario_range"
    # Tope suave: baja confianza, no capa el veredicto por sí solo.
    assert wide.verdict == "estudiar"

    warned = _corroborated(fair_value=_fv(150.0, warnings=["wacc_sin_trazar"]))
    assert warned.confidence_cap == 0.6
    assert warned.confidence_cap_reason == "model_warnings"

    estimated = _corroborated(
        fair_value=_fv(150.0, estimated_inputs=["crecimiento_terminal"])
    )
    assert estimated.confidence_cap == 0.6
    assert estimated.confidence_cap_reason == "estimated_inputs"


def test_strictest_cap_reason_wins():
    rec = _corroborated(
        fair_value=_fv(
            150.0,
            publishable=False,
            scenario_range={"low": 180.0, "high": 240.0},
            warnings=["x"],
        )
    )
    assert rec.confidence_cap == 0.5
    assert rec.confidence_cap_reason == "not_publishable"


def test_invalid_scenario_range_is_ignored_not_invented():
    for rng in (
        {"low": 240.0, "high": 180.0},  # desordenado
        {"low": -5.0, "high": 180.0},  # extremo no positivo
        {"low": "x", "high": 180.0},  # no numérico
        {"low": 120.0},  # incompleto
        "no-es-un-rango",
    ):
        rec = _corroborated(fair_value=_fv(150.0, scenario_range=rng))
        assert rec.fair_value["scenario_range"] is None
        assert rec.fair_value["model_discrepancy"] is False
        assert rec.confidence_cap is None


def test_discrepancy_text_in_english():
    rec = _corroborated(
        language="en",
        fair_value=_fv(150.0, scenario_range={"low": 180.0, "high": 240.0}),
    )
    assert rec.verdict == "vigilar"
    assert any("Model discrepancy" in risk for risk in rec.risks)
    assert "disagrees with its own scenario range" in rec.what
