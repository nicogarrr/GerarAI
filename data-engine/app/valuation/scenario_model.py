from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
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
    no finitas también, y valores por acción no finitos: un escenario
    NaN/inf (p. ej. un múltiplo implícito desbordado) producía un
    esperado NaN/inf con apariencia de resultado, en vez de N/D
    declarado por quien llama.
    """
    if not scenarios:
        raise ValueError("at least one scenario is required")

    from app.valuation.guardrails import (
        PROBABILITY_SUM_TOLERANCE,
        probability_sum_issue,
    )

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
        value = scenario.value_per_share
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not isfinite(value)
        ):
            raise ValueError(
                f"scenario {scenario.name!r} value_per_share {value!r} "
                "is not a finite number"
            )
    probability_sum = sum(s.probability for s in scenarios)
    if probability_sum_issue(s.probability for s in scenarios) is not None:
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


def probabilities_foot_to_expected(
    probabilities: Mapping[str, Any] | None,
    values: Mapping[str, Any] | None,
    expected: Any,
    *,
    tolerance: float = 0.01,
) -> bool:
    """True si Σ p·valor reproduce el esperado (misma corrida, misma tabla).

    Auditoría 2026-12-15 (UBER): la tesis persistía los valores del DCF
    estándar (40,08/132,25/330,73) con las probabilidades del modelo a
    largo plazo (28/53/19 %), cuyo ponderado es 144,16, junto al esperado
    del DCF (160,54, ponderado con SUS probabilidades): +11,4 % sin
    explicar y tres versiones conviviendo. Unas probabilidades solo se
    publican junto a unos valores si cuadran con el esperado que los
    acompaña (tolerancia relativa ``tolerance``, la misma del estándar
    profesional); si no, son de otro modelo y se omiten, no se mezclan.
    """
    if not isinstance(probabilities, Mapping) or not isinstance(values, Mapping):
        return False
    expected_value = _finite(expected)
    if expected_value is None:
        return False
    from app.valuation.guardrails import probability_sum_issue

    probs = [_finite(probabilities.get(name)) for name in _SCENARIO_ORDER]
    # Misma validación suma-1 que el resto del motor: un reparto que suma
    # 0,3 no «cuadra» renormalizándolo en silencio.
    if probability_sum_issue(probs) is not None:
        return False
    weighted = 0.0
    for probability, name in zip(probs, _SCENARIO_ORDER, strict=True):
        value = _finite(values.get(name))
        if probability is None or value is None:
            return False
        weighted += probability * value
    # Solo se renormaliza el redondeo ya validado (suma en 1 ± tolerancia),
    # igual que probability_weighted_value.
    weighted /= sum(p for p in probs if p is not None)
    return abs(weighted - expected_value) <= max(abs(expected_value) * tolerance, 0.05)


_SCENARIO_ORDER = ("bear", "base", "bull")
_SCENARIO_LABEL_ES = {"bear": "bajista", "base": "base", "bull": "alcista"}


def _finite(value: Any) -> float | None:
    # Decimal incluido: los valores persistidos de la tesis lo son.
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if isfinite(number) else None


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
        # Cada escenario nombra lo que tiene: un valor presente no es
        # «N/D» solo porque la traza no traiga probabilidades utilizables
        # (valuation_service devuelve las tres a None cuando el motor no
        # las dejó en ningún sitio conocido, con valores y esperado
        # presentes: el texto decía «bajista N/D, base N/D, alcista N/D»
        # justo después de citar el base). N/D solo si falta el valor.
        def _part(name: str) -> str:
            label = _SCENARIO_LABEL_ES[name]
            value = clean[name]
            percent = display_percent[name] if display_percent is not None else None
            if value is not None and percent is not None:
                return f"{label} {percent} % ({value:.2f})"
            if value is not None:
                return f"{label} ({value:.2f})"
            if percent is not None:
                return f"{label} {percent} % (N/D)"
            return f"{label} N/D"

        parts = ", ".join(_part(name) for name in _SCENARIO_ORDER)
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
