"""Frenos generales de valoración (auditoría 15-dic-2026).

Sin lógica por ticker: los casos cubren pre-revenue (ASTS), madura
(MSFT), plataforma cotizada (UBER), europea ESEF en EUR y un ADR,
porque el freno es el mismo para todas.

- Esperado ponderado retenido por no positivo: el base no lo sustituye
  como valor justo ni en el canónico ni en guardarraíles.
- Crecimiento explícito por encima del WACC: declarado.
- Estimación de ingresos futura bajo lo ya reportado: ancla fósil.
"""
from __future__ import annotations

import pytest

from app.services.fair_value_service import listed_value
from app.valuation.guardrails import apply_valuation_guardrails
from app.valuation.pre_revenue_irr import RevenueAnchor, choose_anchor

# (etiqueta, bruto retenido, base que no debe sustituirlo)
RETAINED_CASES = [
    ("pre-revenue tipo ASTS", -3.81, 42.0),
    ("madura tipo MSFT", -12.0, 380.0),
    ("plataforma tipo UBER", -0.4, 55.0),
    ("europea ESEF en EUR", -1.25, 18.0),
]


@pytest.mark.parametrize(("label", "raw", "base"), RETAINED_CASES)
def test_esperado_retenido_no_cae_al_base(label, raw, base):
    payload = {
        "expected_value": None,
        "base_value": base,
        "scenario_notes": {"expected": f"Valor esperado N/D: {raw}"},
    }
    assert listed_value(payload, fallback=payload) is None, label


@pytest.mark.parametrize(("label", "raw", "base"), RETAINED_CASES)
def test_esperado_retenido_en_traza_no_cae_al_base_listed(label, raw, base):
    payload = {
        "listed_share_values": {"expected": None, "base": base},
        "adr_ratio": 8,
        "trace": {"expected_value_raw": raw},
    }
    assert listed_value(payload, fallback=payload) is None, label


@pytest.mark.parametrize("base", [42.0, 380.0, 55.0, 18.0])
def test_sin_retencion_el_base_sigue_siendo_respaldo(base):
    payload = {"expected_value": None, "base_value": base}
    assert listed_value(payload, fallback=payload) == base


@pytest.mark.parametrize(("label", "raw", "base"), RETAINED_CASES)
def test_guardrail_bloquea_esperado_no_positivo_aunque_expected_sea_nd(label, raw, base):
    result = {
        "expected_value": None,
        "base_value": base,
        "current_price": base * 1.2,
        "trace": {"expected_value_raw": raw},
    }
    out = apply_valuation_guardrails(result)
    assert "expected_value_non_positive" in out["publication_blockers"], label
    codes = [w["code"] for w in out["warnings"]]
    assert "expected_value_non_positive" in codes, label


@pytest.mark.parametrize(
    ("growth", "wacc"),
    [(0.339, 0.13), (0.60, 0.11), (0.25, 0.09)],  # pre-revenue, rampa, ESEF
)
def test_guardrail_declara_crecimiento_explicito_sobre_wacc(growth, wacc):
    result = {
        "expected_value": 40.0,
        "base_value": 42.0,
        "current_price": 50.0,
        "trace": {"revenue_growth": growth, "wacc": wacc},
    }
    out = apply_valuation_guardrails(result)
    codes = [w["code"] for w in out["warnings"]]
    assert "explicit_growth_above_wacc" in codes
    assert out["guardrails"]["explicit_growth_above_wacc"] == {
        "growth": growth,
        "wacc": wacc,
    }


def test_crecimiento_bajo_wacc_no_avisa():
    result = {
        "expected_value": 380.0,
        "base_value": 390.0,
        "current_price": 400.0,
        "trace": {"revenue_growth": 0.08, "wacc": 0.09},
    }
    out = apply_valuation_guardrails(result)
    codes = [w.get("code") for w in out.get("warnings") or []]
    assert "explicit_growth_above_wacc" not in codes


@pytest.mark.parametrize(
    ("anchor_base", "last_revenue"),
    [(80.0, 120.0), (900.0, 1_500.0), (40.0, 65.0)],  # pre-revenue, UBER, ESEF EUR
)
def test_ancla_ingresos_bajo_lo_reportado_es_fosil(anchor_base, last_revenue):
    stale = RevenueAnchor(2028, anchor_base, None, None, "analistas", "mediana firmas")
    anchor, missing = choose_anchor([stale], 2025, last_revenue=last_revenue)
    assert anchor is None
    assert missing is not None and "por debajo" in missing


@pytest.mark.parametrize(
    ("anchor_base", "last_revenue"),
    [(300.0, 120.0), (60_000.0, 40_000.0), (90.0, 65.0)],
)
def test_ancla_ingresos_sobre_lo_reportado_se_usa(anchor_base, last_revenue):
    fresh = RevenueAnchor(2028, anchor_base, None, None, "analistas", "mediana firmas")
    anchor, missing = choose_anchor([fresh], 2025, last_revenue=last_revenue)
    assert anchor is fresh
    assert missing is None
