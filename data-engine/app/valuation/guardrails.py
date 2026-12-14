"""Guardarraíles de valoración (auditoría 2026-12-14, valoración 5/10).

Tres fallos reales que este módulo cierra en el punto común de salida de
los motores (``apply_publication_blockers``):

1. Probabilidades que al redondear sumaban 101 % (NVDA: 13+64+24). Las
   probabilidades internas suman 1, pero cada una se redondeaba por su
   cuenta al pintarlas. Aquí se normalizan de forma exacta y el reparto
   entero para mostrar usa mayor resto: suma 100 exacto, siempre.
2. Escenario bajista por encima del precio (NVDA bajista +32 %): un
   «bajista» que no cae no es un bajista. No se inventa una caída: se
   declara en ``warnings`` con la cifra, para que quien lee sepa que ni
   el escenario adverso descuenta pérdida frente al precio actual.
3. Valor justo con potencial > +100 % (NVDA 366 $ frente a 125 $,
   +193 %) publicado como cifra firme sin evidencia fuerte que lo
   sostenga. Con evidencia fuerte (confianza alta, WACC trazable, sin
   bloqueos previos) queda como aviso de revisión; sin ella bloquea la
   publicación (``publishable=False``, las cifras siguen visibles como
   orientación, igual que el resto de bloqueos).

Nada de esto cambia el valor calculado: cambia la etiqueta y la
declaración, que es lo que los consumidores (tesis, ficha, snapshot)
tratan como «esto es firme».
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

#: Potencial (valor/precio - 1) por encima del cual la valoración exige
#: revisión: el mercado tendría que estar equivocándose en más de 2x.
EXTREME_UPSIDE_THRESHOLD = 1.0
#: Confianza de evidencia mínima para sostener un potencial extremo sin
#: bloquear. La confianza la calcula cada motor desde sus fuentes
#: (``trace.evidence_confidence``); sin ese dato no hay evidencia fuerte.
STRONG_EVIDENCE_CONFIDENCE = 0.75

SCENARIO_KEYS = ("bear", "base", "bull")


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def normalize_probabilities(
    probabilities: Mapping[str, Any] | None,
) -> dict[str, float] | None:
    """Probabilidades bear/base/bull que suman exactamente 1.

    Devuelve ``None`` si falta alguna o alguna es negativa/no finita: un
    reparto incompleto no se «arregla» inventando el hueco. El ajuste de
    redondeo va a la probabilidad mayor, así la suma en coma flotante es
    1.0 y no 0.9999999999.
    """
    if not isinstance(probabilities, Mapping):
        return None
    raw = {key: _finite(probabilities.get(key)) for key in SCENARIO_KEYS}
    if any(value is None or value < 0 for value in raw.values()):
        return None
    total = sum(value for value in raw.values() if value is not None)
    if total <= 0:
        return None
    normalized = {key: (raw[key] or 0.0) / total for key in SCENARIO_KEYS}
    largest = max(SCENARIO_KEYS, key=lambda key: normalized[key])
    normalized[largest] = 1.0 - sum(
        normalized[key] for key in SCENARIO_KEYS if key != largest
    )
    return normalized


def display_probabilities_percent(
    probabilities: Mapping[str, Any] | None,
) -> dict[str, int] | None:
    """Enteros de porcentaje para mostrar que suman 100 exacto.

    Mayor resto: suelo de cada porcentaje y los puntos que faltan van a
    los restos más grandes (empate: la probabilidad mayor primero, y en
    último término el orden bear/base/bull). 12,5/63,5/24 se muestra
    12/64/24, nunca 13/64/24.
    """
    normalized = normalize_probabilities(probabilities)
    if normalized is None:
        return None
    exact = {key: normalized[key] * 100.0 for key in SCENARIO_KEYS}
    shown = {key: math.floor(exact[key]) for key in SCENARIO_KEYS}
    missing = 100 - sum(shown.values())
    order = sorted(
        SCENARIO_KEYS,
        key=lambda key: (
            -(exact[key] - shown[key]),
            -normalized[key],
            SCENARIO_KEYS.index(key),
        ),
    )
    for key in order[:missing]:
        shown[key] += 1
    return shown


def _pct_es(value: float) -> str:
    return f"{value * 100:+.0f} %".replace("-", "−")


def _scenario_probabilities(result: Mapping[str, Any]) -> dict[str, Any] | None:
    direct = result.get("scenario_probabilities")
    if isinstance(direct, Mapping) and any(
        _finite(direct.get(key)) is not None for key in SCENARIO_KEYS
    ):
        return dict(direct)
    trace = result.get("trace")
    if isinstance(trace, Mapping):
        reconciliation = trace.get("reconciliation")
        if isinstance(reconciliation, Mapping):
            probs = reconciliation.get("scenario_probabilities")
            if isinstance(probs, Mapping):
                return dict(probs)
        scenarios = trace.get("scenarios")
        if isinstance(scenarios, Mapping):
            probs: dict[str, Any] = {}
            for key in SCENARIO_KEYS:
                entry = scenarios.get(key)
                if isinstance(entry, Mapping):
                    definition = entry.get("definition")
                    if isinstance(definition, Mapping):
                        probs[key] = definition.get("probability")
                    elif _finite(entry.get("probability")) is not None:
                        probs[key] = entry.get("probability")
            if any(_finite(probs.get(key)) is not None for key in SCENARIO_KEYS):
                return probs
    return None


def _price_and_values(
    result: Mapping[str, Any],
) -> tuple[float | None, dict[str, float | None]]:
    """Precio y valores en la MISMA base por acción.

    El precio comparable de la traza (base ordinaria) manda sobre los
    valores ordinarios; sin él, los valores listados contra el precio de
    mercado. Mezclar bases (valor ordinario contra precio ADR) fabricaba
    potenciales falsos, así que nunca se cruzan.
    """
    trace = result.get("trace") if isinstance(result.get("trace"), Mapping) else {}
    comparable = _finite((trace or {}).get("comparable_price"))
    if comparable is not None and comparable > 0:
        return comparable, {
            key: _finite(result.get(f"{key}_value"))
            for key in (*SCENARIO_KEYS, "expected")
        }
    listed = result.get("listed_share_values")
    current = _finite(result.get("current_price"))
    if isinstance(listed, Mapping) and current is not None and current > 0:
        return current, {key: _finite(listed.get(key)) for key in (*SCENARIO_KEYS, "expected")}
    if current is not None and current > 0 and not result.get("adr_ratio"):
        return current, {
            key: _finite(result.get(f"{key}_value"))
            for key in (*SCENARIO_KEYS, "expected")
        }
    return None, dict.fromkeys((*SCENARIO_KEYS, "expected"))


def _strong_evidence(result: Mapping[str, Any]) -> tuple[bool, dict[str, Any]]:
    trace = result.get("trace") if isinstance(result.get("trace"), Mapping) else {}
    confidence = _finite((trace or {}).get("evidence_confidence"))
    wacc_source = (trace or {}).get("wacc_source")
    blockers = [
        str(item)
        for item in (result.get("publication_blockers") or [])
        if str(item).strip() and str(item) != "extreme_upside_without_strong_evidence"
    ]
    strong = (
        confidence is not None
        and confidence >= STRONG_EVIDENCE_CONFIDENCE
        and not blockers
        and wacc_source in (None, "calculated_metric")
    )
    return strong, {
        "evidence_confidence": confidence,
        "wacc_source": wacc_source,
        "prior_blockers": blockers,
    }


def valuation_guardrails(result: Mapping[str, Any]) -> dict[str, Any]:
    """Diagnóstico de guardarraíles de un resultado de motor. No muta."""
    price, values = _price_and_values(result)
    expected = values.get("expected")
    bear = values.get("bear")
    upside = (
        expected / price - 1.0
        if price is not None and expected is not None and expected > 0
        else None
    )
    bear_vs_price = (
        bear / price - 1.0 if price is not None and bear is not None and bear > 0 else None
    )
    probabilities = normalize_probabilities(_scenario_probabilities(result))
    strong, evidence = _strong_evidence(result)
    extreme = upside is not None and upside > EXTREME_UPSIDE_THRESHOLD
    return {
        "price_basis_value": price,
        "upside": upside,
        "bear_vs_price": bear_vs_price,
        "bear_above_price": bear_vs_price is not None and bear_vs_price > 0,
        "extreme_upside": extreme,
        "extreme_upside_threshold": EXTREME_UPSIDE_THRESHOLD,
        "strong_evidence": strong,
        "evidence": evidence,
        "scenario_probabilities": probabilities,
        "scenario_probabilities_display_percent": display_probabilities_percent(
            probabilities
        ),
    }


def apply_valuation_guardrails(result: dict[str, Any]) -> dict[str, Any]:
    """Aplica los guardarraíles sobre el resultado (idempotente).

    Deja el diagnóstico en ``result["guardrails"]`` y en la traza, añade
    los avisos declarados a ``warnings`` sin duplicar por código y, si el
    potencial extremo no tiene evidencia fuerte, el bloqueo
    ``extreme_upside_without_strong_evidence`` a ``publication_blockers``
    (quien lo convierte en ``publishable=False`` es
    ``apply_publication_blockers``, el llamador).
    """
    if not isinstance(result, dict):
        return result
    # Sin valor esperado no hay valoración que guardar: el diagnóstico
    # solo ensuciaría resultados insufficient_data.
    if _finite(result.get("expected_value")) is None:
        return result
    guard = valuation_guardrails(result)
    result["guardrails"] = guard
    trace = result.get("trace")
    if isinstance(trace, dict):
        trace["guardrails"] = guard
        # Probabilidades normalizadas también donde las lee la
        # reconciliación: la suma que se muestra es la que se pondera.
        reconciliation = trace.get("reconciliation")
        if isinstance(reconciliation, dict) and guard["scenario_probabilities"]:
            reconciliation["scenario_probabilities"] = guard["scenario_probabilities"]
            reconciliation["scenario_probabilities_display_percent"] = guard[
                "scenario_probabilities_display_percent"
            ]
    if guard["scenario_probabilities"]:
        result["scenario_probabilities"] = guard["scenario_probabilities"]
        result["scenario_probabilities_display_percent"] = guard[
            "scenario_probabilities_display_percent"
        ]

    warnings = result.get("warnings")
    if not isinstance(warnings, list):
        warnings = []
        result["warnings"] = warnings
    codes = {
        str(item.get("code"))
        for item in warnings
        if isinstance(item, Mapping) and item.get("code")
    }

    def warn(code: str, detail: str) -> None:
        if code not in codes:
            warnings.append({"code": code, "detail": detail})
            codes.add(code)

    if guard["bear_above_price"]:
        warn(
            "bear_scenario_above_price",
            "El escenario bajista también queda por encima del precio "
            f"({_pct_es(guard['bear_vs_price'])}): ni el escenario adverso "
            "descuenta una caída frente al precio actual, así que el rango "
            "de escenarios no acota la pérdida posible.",
        )
    if guard["extreme_upside"]:
        if guard["strong_evidence"]:
            warn(
                "extreme_upside_review",
                "El valor justo implica un potencial de "
                f"{_pct_es(guard['upside'])} frente al precio: más del doble. "
                "La evidencia que lo sostiene es fuerte, pero un potencial "
                "así exige revisar los supuestos antes de decidir.",
            )
        else:
            warn(
                "extreme_upside_without_strong_evidence",
                "El valor justo implica un potencial de "
                f"{_pct_es(guard['upside'])} frente al precio sin evidencia "
                "fuerte que lo sostenga (confianza de evidencia, WACC "
                "trazable y ausencia de bloqueos): se muestra como "
                "orientación en revisión, no como valoración firme.",
            )
            blockers = result.get("publication_blockers")
            if not isinstance(blockers, list):
                blockers = []
                result["publication_blockers"] = blockers
            if "extreme_upside_without_strong_evidence" not in blockers:
                blockers.append("extreme_upside_without_strong_evidence")
    if not warnings:
        result.pop("warnings", None)
    return result
