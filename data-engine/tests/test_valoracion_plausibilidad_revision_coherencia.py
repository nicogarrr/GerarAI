"""Banda de revisión explícita y coherencia esperado/base (2026-12-18).

Re-auditoría nota 4,4/4,6: una valoración tipo plataforma a ~3,1x el
precio salía publicable solo con evidencia fuerte, el base extremo
quedaba diluido por las probabilidades como aviso, y esperado/base/
rango podían no cuadrar entre diario, analistas, rango, memo y
cartera. Regla general, sin lógica por ticker ni por motor:

- Esperado o base fuera de ⅓x–3x frente al precio (y, en particular,
  fuera de la banda de plausibilidad 0,2x–5x) queda no publicable sin
  revisión explícita registrada para esa cifra (quién, cuándo y el
  ratio revisado, fail closed). La evidencia fuerte sostiene 2x–3x.
- La lectura canónica degrada igual una corrida persistida
  «publicable» con reglas anteriores, con el mismo bloqueo y motivo;
  fuera de 0,2x–5x entra la cuarentena sin cifra. Una tesis publicada
  es la revisión explícita.
- Valor, esperado, base y rango de la misma corrida cuadran en la
  lectura o sale no publicable con el motivo, sin rango borrado en
  silencio junto a una cifra firme.
"""
from __future__ import annotations

import copy
from datetime import date, timedelta

import pytest

from app.services.fair_value_service import Candidate, choose
from app.valuation.guardrails import (
    PLAUSIBILITY_REVIEW_BLOCKER,
    apply_valuation_guardrails,
)

TODAY = date(2026, 12, 18)


def _result(*, bear, base, bull, probabilities, price=100.0, trace=None, **extra):
    expected = sum(
        probabilities[key] * value
        for key, value in (("bear", bear), ("base", base), ("bull", bull))
    )
    result = {
        "bear_value": bear,
        "base_value": base,
        "bull_value": bull,
        "expected_value": expected,
        "current_price": price,
        "publishable": True,
        "status": "ok",
        "publication_blockers": [],
        "scenario_probabilities": probabilities,
        "trace": trace
        or {
            "engine": "standard_dcf",
            "wacc": 0.09,
            "wacc_source": "calculated_metric",
            "evidence_confidence": 0.9,
        },
    }
    result.update(extra)
    return result


# (nombre, kwargs) — misma regla para plataforma, banco, pre-revenue,
# madura castigada y base extremo diluido por las probabilidades.
OUT_OF_BAND = [
    (
        "plataforma_3_1x",
        dict(bear=160.0, base=310.0, bull=460.0,
             probabilities={"bear": 0.2, "base": 0.6, "bull": 0.2}),
    ),
    (
        "banco_3_05x",
        dict(
            bear=200.0, base=320.0, bull=380.0,
            probabilities={"bear": 0.25, "base": 0.5, "bull": 0.25},
            trace={
                "engine": "bank",
                "evidence_confidence": 0.9,
                "fact_ids": {"cost_of_equity": 123},
                "assumptions": {"cost_of_equity": 0.1},
            },
        ),
    ),
    (
        "pre_revenue_6_2x",
        dict(bear=200.0, base=600.0, bull=1100.0,
             probabilities={"bear": 0.2, "base": 0.6, "bull": 0.2}),
    ),
    (
        "madura_0_32x",
        dict(bear=10.0, base=30.0, bull=60.0,
             probabilities={"bear": 0.2, "base": 0.6, "bull": 0.2}),
    ),
    (
        "base_4x_esperado_diluido_2_75x",
        dict(bear=100.0, base=400.0, bull=500.0,
             probabilities={"bear": 0.5, "base": 0.25, "bull": 0.25}),
    ),
]


@pytest.mark.parametrize("name,kwargs", OUT_OF_BAND, ids=[n for n, _ in OUT_OF_BAND])
def test_fuera_de_banda_bloquea_aunque_la_evidencia_sea_fuerte(name, kwargs):
    out = apply_valuation_guardrails(_result(**kwargs))
    assert PLAUSIBILITY_REVIEW_BLOCKER in out["publication_blockers"], name
    codes = [w["code"] for w in out["warnings"]]
    assert codes.count(PLAUSIBILITY_REVIEW_BLOCKER) == 1
    assert "extreme_upside_review" not in codes
    review = out["guardrails"]["plausibility_review"]
    assert review["band"] == [1 / 3, 3.0]
    assert review["plausibility_band"] == [0.2, 5.0]
    assert review["explicit_review_required"] is True
    warning = out["plausibility_warning"]
    assert warning["code"] == PLAUSIBILITY_REVIEW_BLOCKER
    assert warning["band"] == [1 / 3, 3.0]
    assert warning["figures"] == review["figures"]
    # Idempotente: la segunda pasada no duplica bloqueo ni aviso.
    again = apply_valuation_guardrails(copy.deepcopy(out))
    assert again["publication_blockers"].count(PLAUSIBILITY_REVIEW_BLOCKER) == 1
    assert [w["code"] for w in again["warnings"]].count(
        PLAUSIBILITY_REVIEW_BLOCKER
    ) == 1


def test_dentro_de_banda_con_evidencia_fuerte_sigue_publicable():
    # 2,5x: tramo extremo sostenido por evidencia fuerte, aviso de
    # revisión sin bloqueo (la banda nueva no castiga lo plausible).
    out = apply_valuation_guardrails(
        _result(bear=120.0, base=240.0, bull=400.0,
                probabilities={"bear": 0.25, "base": 0.5, "bull": 0.25})
    )
    assert out["publication_blockers"] == []
    assert "plausibility_review" not in out["guardrails"]
    assert "extreme_upside_review" in [w["code"] for w in out["warnings"]]


def _approved(ratio):
    return {
        "status": "approved",
        "reviewer": "Revisora de valoración",
        "reviewed_at": "2026-12-18",
        "ratio_to_price": ratio,
    }


def test_revision_explicita_registrada_desbloquea_con_aviso():
    kwargs = dict(OUT_OF_BAND[0][1])
    out = apply_valuation_guardrails(
        _result(**kwargs, explicit_review=_approved(3.1))
    )
    assert PLAUSIBILITY_REVIEW_BLOCKER not in out["publication_blockers"]
    assert "plausibility_explicit_review_approved" in [
        w["code"] for w in out["warnings"]
    ]
    assert out["plausibility_warning"]["code"] == (
        "plausibility_explicit_review_approved"
    )
    assert out["guardrails"]["plausibility_review"]["explicit_review"][
        "reviewer"
    ] == "Revisora de valoración"


@pytest.mark.parametrize(
    "review",
    [
        {"status": "approved"},
        {**_approved(3.1), "reviewer": "  "},
        {**_approved(3.1), "reviewed_at": "2999-01-01"},
        {**_approved(3.1), "reviewed_at": "ayer"},
        _approved(6.0),  # revisión de otra cifra/corrida
        {**_approved(3.1), "status": "pending"},
    ],
)
def test_revision_sin_piezas_no_desbloquea(review):
    out = apply_valuation_guardrails(
        _result(**dict(OUT_OF_BAND[0][1]), explicit_review=review)
    )
    assert PLAUSIBILITY_REVIEW_BLOCKER in out["publication_blockers"]


def _candidate(**kwargs):
    defaults = dict(
        value=310.0, as_of=TODAY, publishable=True, comparable_price=100.0,
        base_value=310.0, expected_value=310.0,
        range_low=160.0, range_high=460.0,
    )
    defaults.update(kwargs)
    return Candidate(**defaults)


@pytest.mark.parametrize(
    "value,base",
    [(310.0, 310.0), (620.0, 600.0), (32.0, 30.0), (275.0, 400.0)],
)
def test_lectura_canonica_degrada_publicable_fuera_de_banda(value, base):
    reading = choose(
        None,
        _candidate(value=value, base_value=base, expected_value=value,
                   range_low=min(value, base) * 0.5,
                   range_high=max(value, base) * 1.5),
        today=TODAY,
    )
    if value > 500.0:
        # Fuera de 0,2x–5x además cuarentena: sin cifra ni rango.
        assert reading["value"] is None and reading["quarantined"] is True
    else:
        assert reading["value"] == value
        assert reading["source"] == "motor_orientativo"
    assert reading["publishable"] is False
    assert PLAUSIBILITY_REVIEW_BLOCKER in reading["publication_blockers"]


def test_lectura_canonica_3_1x_motivo_y_banda_viajan():
    reading = choose(None, _candidate(), today=TODAY)
    assert reading["publishable"] is False
    warning = reading["plausibility_warning"]
    assert warning["code"] == PLAUSIBILITY_REVIEW_BLOCKER
    assert warning["band"] == [1 / 3, 3.0]
    assert warning["plausibility_band"] == [0.2, 5.0]
    assert {f["figure"] for f in warning["figures"]} == {"esperado", "base"}
    assert any(
        "revisión explícita" in text for text in reading["warnings"]
    )
    assert reading["label"].endswith("revisión explícita pendiente")
    # El rango coherente se conserva junto a la cifra orientativa.
    assert reading["scenario_range"] == {"low": 160.0, "high": 460.0}


def test_corrida_final_antigua_degradada_no_caduca_como_borrador():
    old = _candidate(as_of=TODAY - timedelta(days=400))
    reading = choose(None, old, today=TODAY)
    assert reading["value"] == 310.0
    assert reading["publishable"] is False
    assert reading["source"] == "motor_orientativo"


def test_revision_explicita_o_tesis_publicada_conservan_la_cifra():
    reviewed = choose(None, _candidate(explicit_review=True), today=TODAY)
    assert reviewed["publishable"] is True and reviewed["source"] == "motor"
    thesis = _candidate(thesis_version=3, explicit_review=True)
    reading = choose(thesis, None, today=TODAY)
    assert reading["publishable"] is True and reading["source"] == "tesis"


def test_publicable_con_bloqueos_no_es_firme_en_ninguna_superficie():
    reading = choose(
        None,
        _candidate(value=90.0, base_value=90.0, expected_value=90.0,
                   range_low=60.0, range_high=120.0,
                   publication_blockers=("traceable_wacc",)),
        today=TODAY,
    )
    assert reading["publishable"] is False
    assert reading["source"] == "motor_orientativo"
    assert reading["publication_blockers"] == ["traceable_wacc"]


def test_valor_que_no_es_el_esperado_no_sale_firme():
    reading = choose(
        None,
        _candidate(value=160.0, base_value=132.0, expected_value=144.0,
                   range_low=40.0, range_high=330.0),
        today=TODAY,
    )
    assert reading["publishable"] is False
    assert "scenario_expected_mismatch" in reading["publication_blockers"]
    assert "no es el valor esperado" in reading["reason"]


def test_base_o_esperado_fuera_del_rango_no_sale_firme_ni_borra_el_rango_en_silencio():
    reading = choose(
        None,
        _candidate(value=144.0, base_value=132.0, expected_value=144.0,
                   range_low=150.0, range_high=330.0),
        today=TODAY,
    )
    assert reading["publishable"] is False
    assert reading["scenario_range"] is None
    assert "scenario_order_inverted" in reading["publication_blockers"]
    assert "fuera del rango de escenarios" in reading["reason"]


def test_tabla_coherente_dentro_de_banda_sigue_firme():
    reading = choose(
        None,
        _candidate(value=144.0, base_value=132.0, expected_value=144.0,
                   range_low=40.0, range_high=330.0),
        today=TODAY,
    )
    assert reading["publishable"] is True
    assert reading["scenario_range"] == {"low": 40.0, "high": 330.0}
    assert reading["publication_blockers"] == []
    assert reading["reason"] is None
