"""Plausibilidad y publicabilidad coherentes (retest 2026-12-18, 4,2/10).

Solo 1/7 valoraciones salía publicable y una plataforma tipo UBER a ~3,1x
el precio —dentro de la banda de plausibilidad 0,2x-5x— quedaba como
orientación sin que se pudiera distinguir de una cifra rota. Causa: el
WACC solo publicaba si era métrica calculada; un WACC inferido desde
datos reales (base + fuentes, revalidado al leerse) o declarado por
analista bloqueaba igual que el supuesto por tags sin ningún dato, y la
tesis retenía sus cifras ante CUALQUIER input inferido, también ese WACC
documentado que el motor sí publicaba.

Regla general que fija esta regresión, sin lógica por ticker:

- WACC calculado / inferido documentado / declarado sostiene publicación
  y ancla el potencial extremo (>2x) como revisión, no como bloqueo,
  cuando la evidencia es fuerte y no hay otros bloqueos. Actualizado
  2026-12-18 (nota 4,4/4,6): a ~3,1x ni la evidencia fuerte basta;
  fuera de la banda de revisión explícita ⅓x–3x bloquea
  ``plausibility_explicit_review_required`` sin revisión registrada
  para esa cifra (ver test_valoracion_plausibilidad_revision_coherencia).
- WACC por tags (sin dato) sigue bloqueando: plausible no es publicable.
- Lo no publicable dentro de banda se sirve etiquetado orientativo en la
  lectura canónica única (Inicio/ficha/cartera leen la misma) con
  ``publishable=False``, así que ninguna superficie deriva margen ni
  potencial de decisión de él; fuera de banda se retiene sin cifra.
- Inferido documentado de tasa no retiene la tesis; inferido de ingresos,
  de margen objetivo pre-revenue o sectorial, y cualquier inferido sin
  documentar, retiene igual que antes: no se inventa una pre-revenue.
"""
from __future__ import annotations

from datetime import date

import pytest

from app.schemas.api import valuation_uses_inferred_inputs
from app.services.fair_value_service import Candidate, choose
from app.valuation.engines.base import wacc_source_is_publishable
from app.valuation.guardrails import apply_valuation_guardrails

TODAY = date(2026, 12, 18)


def _result(*, ratio: float, wacc_source: str | None, confidence: float = 0.8,
            blockers: list[str] | None = None) -> dict:
    return {
        "expected_value": 100.0 * ratio,
        "current_price": 100.0,
        "publishable": True,
        "status": "ok",
        "publication_blockers": list(blockers or []),
        "trace": {
            "engine": "standard_dcf",
            "wacc": 0.09,
            "wacc_source": wacc_source,
            "evidence_confidence": confidence,
        },
    }


@pytest.mark.parametrize(
    "source", ["calculated_metric", "inferred_input", "declared_input"]
)
def test_wacc_con_dato_real_publica_y_ancla_el_potencial_extremo(source):
    """3,1x + evidencia fuerte + WACC con dato: bloquea sin revisión explícita."""
    out = apply_valuation_guardrails(_result(ratio=3.1, wacc_source=source))
    assert "extreme_upside_without_strong_evidence" not in out.get(
        "publication_blockers", []
    )
    assert "plausibility_explicit_review_required" in out["publication_blockers"]
    assert out["guardrails"]["strong_evidence"] is True
    assert out["guardrails"]["evidence"]["traceable_anchor"] == f"wacc_{source}"
    codes = [w["code"] for w in out.get("warnings") or []]
    assert "plausibility_explicit_review_required" in codes
    assert wacc_source_is_publishable(source) is True


@pytest.mark.parametrize("source", ["tag_default", None, ""])
def test_wacc_sin_dato_sigue_bloqueando_aunque_sea_plausible(source):
    out = apply_valuation_guardrails(_result(ratio=3.1, wacc_source=source))
    # Un solo motivo de banda, el mismo con y sin evidencia fuerte.
    assert "plausibility_explicit_review_required" in out["publication_blockers"]
    assert out["guardrails"]["strong_evidence"] is False
    assert wacc_source_is_publishable(source) is False


def test_otro_bloqueo_impide_publicar_aunque_el_wacc_sea_inferido():
    """Pre-revenue: margen objetivo inferido bloquea; el WACC no lo rescata."""
    out = apply_valuation_guardrails(
        _result(
            ratio=3.1,
            wacc_source="inferred_input",
            confidence=0.95,
            blockers=["inferred_fcf_margin_target"],
        )
    )
    assert "inferred_fcf_margin_target" in out["publication_blockers"]
    assert "plausibility_explicit_review_required" in out["publication_blockers"]
    assert out["guardrails"]["strong_evidence"] is False


def _documented(key: str) -> dict:
    return {
        "inferred_inputs_used": [
            {
                "input_key": key,
                "value": 0.09,
                "base_inferencia": "Beta y estructura de capital de los últimos filings",
                "urls_inferencia": ["https://example.com/filing"],
            }
        ]
    }


@pytest.mark.parametrize("key", ["wacc", "terminal_growth"])
def test_tasa_inferida_documentada_no_retiene_la_tesis(key):
    assert valuation_uses_inferred_inputs(_documented(key)) is False


@pytest.mark.parametrize(
    "key", ["revenue", "fcf_margin", "cap_rate", "combined_ratio", "net_debt"]
)
def test_inferido_de_base_o_sectorial_retiene_aunque_vaya_documentado(key):
    assert valuation_uses_inferred_inputs(_documented(key)) is True


@pytest.mark.parametrize(
    "basis",
    [
        {"inferred_inputs_used": ["wacc"]},
        {"inferred_inputs_used": [{"input_key": "wacc", "value": 0.09}]},
        {
            "inferred_inputs_used": [
                {
                    "input_key": "wacc",
                    "value": 0.09,
                    "base_inferencia": "corta",
                    "urls_inferencia": ["https://example.com/filing"],
                }
            ]
        },
        {
            "inferred_inputs_used": [
                {
                    "input_key": "wacc",
                    "value": 0.09,
                    "base_inferencia": "Beta y estructura de capital de los filings",
                    "urls_inferencia": ["http://example.com/filing"],
                }
            ]
        },
    ],
)
def test_tasa_inferida_sin_documentar_retiene_fail_closed(basis):
    assert valuation_uses_inferred_inputs(basis) is True


def _engine_candidate(*, ratio: float, publishable: bool) -> Candidate:
    return Candidate(
        value=100.0 * ratio,
        as_of=TODAY,
        publishable=publishable,
        comparable_price=100.0,
        publication_blockers=() if publishable else ("traceable_wacc",),
    )


def test_lectura_canonica_orientativa_dentro_de_banda_no_es_decision():
    reading = choose(
        None, _engine_candidate(ratio=3.1, publishable=False), today=TODAY
    )
    assert reading["value"] == 310.0
    assert reading["publishable"] is False
    assert reading["source"] == "motor_orientativo"
    assert reading["publication_blockers"] == [
        "traceable_wacc", "plausibility_explicit_review_required",
    ]


def test_lectura_canonica_publicable_3_1x_se_degrada_sin_revision_explicita():
    # Corrida persistida «publicable» con reglas anteriores: la lectura
    # canónica la degrada a orientativa con el mismo bloqueo del motor.
    reading = choose(
        None, _engine_candidate(ratio=3.1, publishable=True), today=TODAY
    )
    assert reading["value"] == 310.0
    assert reading["publishable"] is False
    assert reading["source"] == "motor_orientativo"
    assert reading["publication_blockers"] == [
        "plausibility_explicit_review_required"
    ]


def test_lectura_canonica_no_publicable_fuera_de_banda_se_retiene():
    reading = choose(
        None, _engine_candidate(ratio=6.0, publishable=False), today=TODAY
    )
    assert reading["value"] is None
    assert reading["publishable"] is False
    assert reading["quarantined"] is True
