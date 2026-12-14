from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite
from typing import Any


@dataclass(frozen=True)
class Scenario:
    name: str
    probability: float
    value_per_share: float


def probability_weighted_value(scenarios: list[Scenario]) -> dict:
    """Valor ponderado por escenarios, sin renormalizar en silencio.

    Solo se renormaliza el redondeo (suma en 1 ±
    ``PROBABILITY_SUM_TOLERANCE``). Una suma como 0,3 no es un reparto:
    renormalizarla a tercios cambiaba el valor justo sin aviso
    (re-auditoría 2026-12-14, P0-3), así que es ``ValueError`` y quien
    llama decide el respaldo declarado. Probabilidades negativas, > 1 o
    no finitas también.
    """
    if not scenarios:
        raise ValueError("at least one scenario is required")

    from app.valuation.guardrails import PROBABILITY_SUM_TOLERANCE

    for scenario in scenarios:
        probability = scenario.probability
        if (
            isinstance(probability, bool)
            or not isinstance(probability, (int, float))
            or not isfinite(probability)
            or not 0.0 <= probability <= 1.0
        ):
            raise ValueError(
                f"scenario {scenario.name!r} probability {probability!r} "
                "is outside [0, 1]"
            )
    probability_sum = sum(s.probability for s in scenarios)
    if abs(probability_sum - 1.0) > PROBABILITY_SUM_TOLERANCE:
        raise ValueError(
            f"scenario probabilities sum to {probability_sum:.4g}, not 1 "
            f"(±{PROBABILITY_SUM_TOLERANCE:g} rounding tolerance); "
            "refusing to renormalize silently"
        )

    normalized = [
        Scenario(s.name, s.probability / probability_sum, s.value_per_share) for s in scenarios
    ]
    expected_value = sum(s.probability * s.value_per_share for s in normalized)
    return {
        "expected_value": expected_value,
        "scenarios": [s.__dict__ for s in normalized],
        "trace": {"method": "probability_weighted_scenario", "probability_sum": probability_sum},
    }


_SCENARIO_ORDER = ("bear", "base", "bull")
_SCENARIO_LABEL_ES = {"bear": "bajista", "base": "base", "bull": "alcista"}


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if isfinite(value) else None


def build_reconciliation(
    *,
    engine: str,
    official_key: str,
    values: Mapping[str, Any],
    probabilities: Mapping[str, Any] | None,
    expected: Any,
    reverse: Mapping[str, Any] | None = None,
    expected_note: str | None = None,
) -> dict:
    """Una sola lectura de base / bajista / alcista / ponderado (0.7 punto 2).

    La auditoría 9/10/11 (H5) encontró el DCF base (332,07 USD) frente al
    valor justo (366,88 USD) sin que la UI dijera cuál manda ni por qué
    difieren, y un rango declarado (101,95–366,88) que no casa con el
    escenario bajista (165,44): ese rango no es de escenarios, es el
    contraste DCF + múltiplos de comparables de ``_fair_value_range``.
    Este bloque fija la regla: el valor justo oficial es el ponderado por
    escenarios; el base es solo el escenario base. ``scenario_range`` es
    [min, max] de los escenarios con valor, para que la UI nunca vuelva a
    mezclar el rango de escenarios con el de contraste entre métodos.
    N/D con motivo: un escenario sin valor no entra en el rango ni se
    sustituye por cero.
    """
    clean = {name: _finite(values.get(name)) for name in _SCENARIO_ORDER}
    # Probabilidades normalizadas (suman 1 exacto) y reparto entero para
    # mostrar que suma 100 exacto: redondear cada una por su cuenta daba
    # 13+64+24=101 en NVDA (auditoría 2026-12-14).
    from app.valuation.guardrails import (
        display_probabilities_percent,
        normalize_probabilities,
        scenario_probabilities_issue,
    )

    probabilities_issue = scenario_probabilities_issue(probabilities)
    normalized = normalize_probabilities(probabilities)
    probs = normalized or {
        name: _finite((probabilities or {}).get(name))
        for name in _SCENARIO_ORDER
    }
    display_percent = display_probabilities_percent(normalized)
    official = _finite(expected)
    present = [v for v in clean.values() if v is not None]
    scenario_range = (
        [min(present), max(present)] if len(present) >= 2 else None
    )
    base = clean["base"]
    if official is None:
        why = None
    elif base is None:
        why = (
            "El valor justo oficial es el ponderado por escenarios; el "
            "escenario base es N/D, así que el ponderado no se puede "
            "comparar con él."
        )
    elif abs(official - base) < 0.005:
        why = (
            f"El ponderado ({official:.2f}) coincide con el escenario base "
            f"({base:.2f}) con estas probabilidades."
        )
    else:
        parts = ", ".join(
            f"{_SCENARIO_LABEL_ES[name]} {display_percent[name]} % ({clean[name]:.2f})"
            if display_percent is not None and clean[name] is not None
            else f"{_SCENARIO_LABEL_ES[name]} N/D"
            for name in _SCENARIO_ORDER
        )
        why = (
            f"El ponderado ({official:.2f}) difiere del escenario base "
            f"({base:.2f}) en {official - base:+.2f} porque pondera los "
            f"tres escenarios: {parts}."
        )
    reverse_block = None
    if reverse:
        growth = _finite(reverse.get("required_revenue_growth"))
        method = reverse.get("method")
        reverse_block = {
            "required_revenue_growth": growth,
            "method": str(method) if method else None,
            "fcf_margin": _finite(reverse.get("fcf_margin")),
            "wacc": _finite(reverse.get("wacc")),
        }
    return {
        "engine": engine,
        "official_fair_value": official,
        "official_key": official_key,
        "official_rule": (
            "El valor justo oficial es el ponderado por escenarios "
            f"({official_key}); el escenario base es solo uno de los tres."
        ),
        "bear_value": clean["bear"],
        "base_value": base,
        "bull_value": clean["bull"],
        "expected_value": official,
        "scenario_probabilities": probs,
        "scenario_probabilities_display_percent": display_percent,
        # Reparto no utilizable: declarado aquí y bloqueado en
        # guardrails (``scenario_probabilities_invalid``); el ponderado
        # no se presenta como firme con unas probabilidades que no
        # suman 1.
        "scenario_probabilities_issue": probabilities_issue,
        "scenario_range": scenario_range,
        "scenario_range_note": (
            "Rango entre el escenario con menor valor y el de mayor valor. "
            "No es el rango de contraste entre métodos (ver fair_value_range)."
            if scenario_range is not None
            else None
        ),
        "why_base_differs": why,
        "expected_note": expected_note,
        "reverse_dcf": reverse_block,
    }
