"""Condiciones compuestas de alerta: cruce de medias y combinaciones.

Implementación propia a partir de la idea general de las alertas combinadas
de los paneles open source (PanWatch/OpenStock): no se copia código de
ninguno; la evaluación reutiliza los cierres diarios ya guardados en
``market_prices`` y el motor puro ``alertas_combinadas`` ya fusionado.

Una condición es un dict JSON serializable:

- ``{"kind": "price_above"|"price_below", "value": 100}``
- ``{"kind": "price_change", "operator": "<", "value": -3}`` (variación de
  la última sesión, en %)
- ``{"kind": "ma_cross", "fast": 20, "slow": 50, "direction": "up"|"down"}``
  (cruce ocurrido en la última sesión: ayer la media corta estaba al otro
  lado de la larga y hoy está en el lado pedido)
- ``{"kind": "combined", "logic": "all"|"any", "conditions": [...]}`` con
  2-4 subcondiciones de los tipos anteriores, sin anidar combinadas.

La evaluación es tri-estado: ``matched`` True/False, o ``None`` cuando no
hay sesiones suficientes para juzgar (nunca se inventa un cruce con poca
historia). Todo el módulo es puro: sin IO ni reloj.
"""

from __future__ import annotations

import math
from decimal import Decimal, InvalidOperation
from typing import Any

from app.services.alertas_combinadas import cruce_medias, media_movil

MAX_FAST = 120
MAX_SLOW = 250
MIN_SUBCONDITIONS = 2
MAX_SUBCONDITIONS = 4

_LEAF_KINDS = frozenset({"price_above", "price_below", "price_change", "ma_cross"})
_CHANGE_OPERATORS = frozenset({">", "<", ">=", "<="})


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    if not number.is_finite():
        return None
    result = float(number)
    return result if math.isfinite(result) else None


def _clean_number(value: float) -> int | float:
    return int(value) if float(value).is_integer() else value


def _period(value: Any, label: str) -> int:
    number = _finite_number(value)
    if number is None or not float(number).is_integer():
        raise ValueError(f"El periodo de la {label} debe ser un número entero de sesiones")
    return int(number)


def normalize_condition(raw: Any, *, allow_combined: bool = True) -> dict[str, Any]:
    """Valida y normaliza una condición; ``ValueError`` con motivo legible."""
    if not isinstance(raw, dict):
        raise ValueError("La condición de la alerta debe ser un objeto")
    kind = str(raw.get("kind") or "")
    if kind == "combined":
        if not allow_combined:
            raise ValueError("Una alerta combinada no puede contener otra combinada")
        logic = str(raw.get("logic") or "all")
        if logic not in {"all", "any"}:
            raise ValueError("La combinación debe ser «todas» (all) o «alguna» (any)")
        raw_conditions = raw.get("conditions")
        if not isinstance(raw_conditions, list):
            raise ValueError("La alerta combinada necesita una lista de condiciones")
        conditions: list[dict[str, Any]] = []
        for item in raw_conditions:
            normalized = normalize_condition(item, allow_combined=False)
            if normalized not in conditions:
                conditions.append(normalized)
        if not MIN_SUBCONDITIONS <= len(conditions) <= MAX_SUBCONDITIONS:
            raise ValueError(
                f"La alerta combinada necesita entre {MIN_SUBCONDITIONS} y "
                f"{MAX_SUBCONDITIONS} condiciones distintas"
            )
        return {"kind": "combined", "logic": logic, "conditions": conditions}
    if kind not in _LEAF_KINDS:
        raise ValueError(f"Tipo de condición no admitido: {kind!r}")
    if kind in {"price_above", "price_below"}:
        value = _finite_number(raw.get("value"))
        if value is None or value <= 0:
            raise ValueError("El precio de la condición debe ser mayor que 0")
        return {"kind": kind, "value": _clean_number(value)}
    if kind == "price_change":
        operator = str(raw.get("operator") or "")
        if operator not in _CHANGE_OPERATORS:
            raise ValueError("El operador del cambio de precio debe ser >, <, >= o <=")
        value = _finite_number(raw.get("value"))
        if value is None or abs(value) > 1000:
            raise ValueError("El cambio de precio debe ser un porcentaje entre -1000 y 1000")
        return {"kind": kind, "operator": operator, "value": _clean_number(value)}
    # ma_cross
    fast = _period(raw.get("fast"), "media corta")
    slow = _period(raw.get("slow"), "media larga")
    direction = str(raw.get("direction") or "")
    if direction not in {"up", "down"}:
        raise ValueError("La dirección del cruce debe ser alcista (up) o bajista (down)")
    if not 2 <= fast <= MAX_FAST:
        raise ValueError(f"La media corta debe tener entre 2 y {MAX_FAST} sesiones")
    if not fast < slow <= MAX_SLOW:
        raise ValueError(
            f"La media larga debe tener más sesiones que la corta y como mucho {MAX_SLOW}"
        )
    return {"kind": "ma_cross", "fast": fast, "slow": slow, "direction": direction}


def required_sessions(condition: dict[str, Any]) -> int:
    """Sesiones mínimas para poder juzgar la condición."""
    kind = condition["kind"]
    if kind == "combined":
        return max(required_sessions(item) for item in condition["conditions"])
    if kind == "ma_cross":
        # El cruce compara hoy con ayer: la media larga de ayer exige
        # slow sesiones anteriores a la última.
        return int(condition["slow"]) + 1
    if kind == "price_change":
        return 2
    return 1


def _evaluate_leaf(condition: dict[str, Any], closes: list[float]) -> dict[str, Any]:
    kind = condition["kind"]
    if len(closes) < required_sessions(condition):
        return {
            "kind": kind,
            "matched": None,
            "status": "insufficient_history",
            "sessions": len(closes),
            "required_sessions": required_sessions(condition),
        }
    last = closes[-1]
    if kind == "price_above":
        return {"kind": kind, "matched": last > condition["value"], "close": last,
                "value": condition["value"]}
    if kind == "price_below":
        return {"kind": kind, "matched": last < condition["value"], "close": last,
                "value": condition["value"]}
    if kind == "price_change":
        previous = closes[-2]
        if previous == 0:
            return {"kind": kind, "matched": None, "status": "insufficient_history",
                    "sessions": len(closes), "required_sessions": 2}
        change = (last / previous - 1) * 100
        operator = condition["operator"]
        matched = {
            ">": change > condition["value"],
            "<": change < condition["value"],
            ">=": change >= condition["value"],
            "<=": change <= condition["value"],
        }[operator]
        return {"kind": kind, "matched": matched, "change_pct": change,
                "operator": operator, "value": condition["value"], "close": last}
    # ma_cross: cruce EN la última sesión, no «estar por encima» (eso
    # avisaría cada día mientras dure la tendencia).
    # El cruce lo decide el motor puro ya fusionado (alertas_combinadas);
    # aquí solo se aporta la evidencia con las medias de hoy y ayer.
    fast_now = media_movil(closes, condition["fast"])
    slow_now = media_movil(closes, condition["slow"])
    fast_prev = media_movil(closes[:-1], condition["fast"])
    slow_prev = media_movil(closes[:-1], condition["slow"])
    if None in (fast_now, slow_now, fast_prev, slow_prev):
        return {"kind": kind, "matched": None, "status": "insufficient_history",
                "sessions": len(closes), "required_sessions": required_sessions(condition)}
    assert fast_now is not None and slow_now is not None
    assert fast_prev is not None and slow_prev is not None
    cruce = cruce_medias(closes, condition["fast"], condition["slow"])
    matched = cruce == ("alcista" if condition["direction"] == "up" else "bajista")
    return {
        "kind": kind,
        "matched": matched,
        "fast": condition["fast"],
        "slow": condition["slow"],
        "direction": condition["direction"],
        "fast_value": fast_now,
        "slow_value": slow_now,
        "fast_value_prev": fast_prev,
        "slow_value_prev": slow_prev,
        "close": last,
    }


def evaluate_condition(condition: dict[str, Any], closes: list[float]) -> dict[str, Any]:
    """Evalúa sobre cierres ascendentes. ``matched=None`` = sin datos bastantes."""
    if condition["kind"] != "combined":
        return _evaluate_leaf(condition, closes)
    details = [_evaluate_leaf(item, closes) for item in condition["conditions"]]
    states = [detail["matched"] for detail in details]
    if condition["logic"] == "all":
        matched: bool | None = (
            False if any(state is False for state in states)
            else None if any(state is None for state in states)
            else True
        )
    else:
        matched = (
            True if any(state is True for state in states)
            else None if any(state is None for state in states)
            else False
        )
    return {
        "kind": "combined",
        "logic": condition["logic"],
        "matched": matched,
        "details": details,
        **({"status": "insufficient_history"} if matched is None else {}),
    }


def _fmt(value: Any) -> str:
    number = float(value)
    text = f"{number:,.2f}" if abs(number) >= 1 else f"{number:,.4f}"
    # Formato es-ES: miles con punto, decimales con coma.
    return text.replace(",", "§").replace(".", ",").replace("§", ".")


def describe_condition(condition: dict[str, Any], language: str = "es") -> str:
    """Descripción profesional y corta de la condición (titular de la alerta)."""
    kind = condition["kind"]
    if kind == "combined":
        joiner = " y " if condition["logic"] == "all" else " o "
        if language == "en":
            joiner = " and " if condition["logic"] == "all" else " or "
        return joiner.join(
            f"({describe_condition(item, language)})" for item in condition["conditions"]
        )
    if kind == "price_above":
        return (f"price above {_fmt(condition['value'])}" if language == "en"
                else f"precio por encima de {_fmt(condition['value'])}")
    if kind == "price_below":
        return (f"price below {_fmt(condition['value'])}" if language == "en"
                else f"precio por debajo de {_fmt(condition['value'])}")
    if kind == "price_change":
        return (f"daily change {condition['operator']} {_fmt(condition['value'])}%"
                if language == "en"
                else f"cambio diario {condition['operator']} {_fmt(condition['value'])} %")
    direction = condition["direction"]
    if language == "en":
        word = "Bullish" if direction == "up" else "Bearish"
        side = "above" if direction == "up" else "below"
        return (f"{word} crossover: {condition['fast']}-session average "
                f"crosses {side} the {condition['slow']}-session average")
    word = "alcista" if direction == "up" else "bajista"
    side = "sobre" if direction == "up" else "bajo"
    return (f"Cruce {word}: la media de {condition['fast']} sesiones pasa "
            f"{side} la de {condition['slow']}")


def evidence_lines(result: dict[str, Any], language: str = "es") -> list[str]:
    """Líneas de evidencia con las cifras que dispararon la condición."""
    if result["kind"] == "combined":
        lines: list[str] = []
        for detail in result.get("details", []):
            lines.extend(evidence_lines(detail, language))
        return lines
    kind = result["kind"]
    if kind in {"price_above", "price_below"}:
        return [f"Último cierre {_fmt(result['close'])} frente a {_fmt(result['value'])}."
                if language != "en" else
                f"Last close {_fmt(result['close'])} versus {_fmt(result['value'])}."]
    if kind == "price_change":
        return [f"Cambio de la última sesión: {_fmt(result['change_pct'])} % "
                f"(condición {result['operator']} {_fmt(result['value'])} %)."
                if language != "en" else
                f"Last session change: {_fmt(result['change_pct'])}% "
                f"(condition {result['operator']} {_fmt(result['value'])}%)."]
    if kind == "ma_cross":
        return [
            f"Media de {result['fast']} sesiones: {_fmt(result['fast_value'])}; "
            f"media de {result['slow']}: {_fmt(result['slow_value'])} "
            f"(sesión anterior: {_fmt(result['fast_value_prev'])} frente a "
            f"{_fmt(result['slow_value_prev'])})."
            if language != "en" else
            f"{result['fast']}-session average: {_fmt(result['fast_value'])}; "
            f"{result['slow']}-session average: {_fmt(result['slow_value'])} "
            f"(previous session: {_fmt(result['fast_value_prev'])} versus "
            f"{_fmt(result['slow_value_prev'])})."
        ]
    return []
