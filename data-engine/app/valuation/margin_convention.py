"""Explicit provenance of a stored margin, never inferred from date or value.

Two readings of the same fair-value gap, each with its own name and
formula, never mixed (audit 2026-12-15: NVDA +66.3% in the screener vs
+196.8% in recommendations was one V/P ratio under two formulas):

- Margin of safety = (V - P) / V, the discount to fair value
  (``discount_to_value_v1``): screener ``margen_seguridad``, thesis.
- Upside to fair value = (V - P) / P, the rise from price
  (``upside_from_price_v1``): recommendations ``upside_pct``, home.

Exact conversion: upside = margin / (1 - margin);
margin = upside / (1 + upside). A margin and an upside that do not
reconcile through it (AAPL -67.5% vs -74%) come from different fair
values or prices: declare the discrepancy and lower confidence in the
comparison instead of publishing one silent figure.
"""

MARGIN_OF_SAFETY_CONVENTION = "discount_to_value_v1"
MARGIN_OF_SAFETY_FORMULA = "(V - P) / V"
UPSIDE_CONVENTION = "upside_from_price_v1"
UPSIDE_FORMULA = "(V - P) / P"


def upside_from_margin_of_safety(margin: float | None) -> float | None:
    """Upside (V - P) / P equivalent to a margin (V - P) / V, or None."""
    if margin is None or margin != margin or margin in (float("inf"), float("-inf")):
        return None
    if margin >= 1:
        return None
    return margin / (1 - margin)


def margin_of_safety_from_upside(upside: float | None) -> float | None:
    """Margin (V - P) / V equivalent to an upside (V - P) / P, or None."""
    if upside is None or upside != upside or upside in (float("inf"), float("-inf")):
        return None
    if upside <= -1:
        return None
    return upside / (1 + upside)


def fair_value_gap_consistent(
    margin: float | None, upside: float | None, tolerance: float = 0.05
) -> bool:
    """True when a published margin and upside describe the same V/P.

    The 5% relative tolerance on the implied ratio absorbs one-decimal
    rounding and the price move between the screener close and the
    live/session price of the other surfaces. Beyond it the inputs
    differ (e.g. indicative vs publishable fair value): discrepancy.
    """
    margin_upside = upside_from_margin_of_safety(margin)
    if margin_upside is None or upside is None:
        return False
    margin_ratio = 1 + margin_upside
    upside_ratio = 1 + upside
    if upside_ratio <= 0:
        return False
    return abs(margin_ratio - upside_ratio) / max(margin_ratio, upside_ratio) <= tolerance


def margin_convention_known(basis: dict | None) -> bool:
    return (basis or {}).get("margin_of_safety_convention") == MARGIN_OF_SAFETY_CONVENTION


def historical_margin_note(basis: dict | None) -> str:
    if margin_convention_known(basis):
        return "Convención verificada: (V - P) / V."
    return (
        "Cifra archivada con fórmula no verificada; no es un margen comparable "
        "con el actual (V - P) / V. Se conserva el texto original."
    )


def known_margin_status(thesis_status: str | None) -> str:
    """A known formula is indicative until its thesis claims final publication.

    This does not certify the economic assumptions. Publication gates still
    withhold archived or unpublishable final models independently.
    """
    return "verified" if thesis_status in {"final", "published"} else "indicative"


# --- Guarda general de sanidad de porcentajes derivados del valor justo ---
#
# Causa raíz del «-1.546 %» (ASTS): el margen (V-P)/V con un valor justo
# positivo pero diminuto frente al precio (V/P ~ 0,06) da -15,46, y varias
# superficies lo formateaban tal cual. El cociente es aritméticamente
# correcto y económicamente ilegible: el denominador (el valor estimado)
# es casi cero frente al precio. La misma familia: potencial (V-P)/P con
# V negativo da menos de -100 % (imposible para una acción: no puede caer
# más del 100 %), y un margen >= +100 % exigiría precio <= 0.
#
# Regla única, general para toda empresa (plataforma, pre-revenue, madura,
# europea): un porcentaje derivado del valor justo solo se publica si el
# cociente V/P está en la banda de plausibilidad 0,2x-5x que ya usan el
# motor, el screener, recomendaciones y la ficha. Fuera de la banda, o con
# denominador no positivo/no finito, el porcentaje es «no calculable» y
# viaja el motivo en llano; nunca la cifra absurda ni un recorte al borde
# disfrazado de dato. La cifra de valor justo en sí se sigue enseñando
# etiquetada con su método y fecha: lo que se retiene es el porcentaje.

FAIR_VALUE_RATIO_BAND = (0.2, 5.0)
# En términos de margen (V-P)/V: V/P=5 -> +0,8; V/P=0,2 -> -4.
MARGIN_OF_SAFETY_BAND = (-4.0, 0.8)
# En términos de potencial (V-P)/P: V/P=5 -> +4; V/P=0,2 -> -0,8.
UPSIDE_BAND = (-0.8, 4.0)

REASON_NON_POSITIVE_VALUE = "non_positive_value"
REASON_NON_POSITIVE_PRICE = "non_positive_price"
REASON_RATIO_OUT_OF_BAND = "ratio_out_of_band"
REASON_NOT_FINITE = "not_finite"

_REASON_ES = {
    REASON_NON_POSITIVE_VALUE: (
        "el valor estimado no es positivo, así que el porcentaje no tiene lectura"
    ),
    REASON_NON_POSITIVE_PRICE: (
        "no hay un precio positivo comparable, así que el porcentaje no se puede calcular"
    ),
    REASON_RATIO_OUT_OF_BAND: (
        "el valor estimado queda muy lejos del precio (fuera de la banda 0,2x-5x), "
        "así que el porcentaje saldría desproporcionado y no se publica como señal"
    ),
    REASON_NOT_FINITE: "faltan cifras comparables para calcular el porcentaje",
}

_REASON_EN = {
    REASON_NON_POSITIVE_VALUE: (
        "the estimated value is not positive, so the percentage has no reading"
    ),
    REASON_NON_POSITIVE_PRICE: (
        "there is no comparable positive price, so the percentage cannot be calculated"
    ),
    REASON_RATIO_OUT_OF_BAND: (
        "the estimated value is far from the price (outside the 0.2x-5x band), "
        "so the percentage would be disproportionate and is not published as a signal"
    ),
    REASON_NOT_FINITE: "comparable figures are missing, so the percentage cannot be calculated",
}


def percent_sanity_reason_es(code: str | None) -> str | None:
    """Motivo en llano (es) de un porcentaje no calculable, o None."""
    return _REASON_ES.get(code) if code else None


def percent_sanity_reason_en(code: str | None) -> str | None:
    """Plain-language reason (en) for a non-calculable percentage, or None."""
    return _REASON_EN.get(code) if code else None


def _finite_number(raw: object) -> float | None:
    if isinstance(raw, bool):
        return None
    try:
        value = float(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None
    return value if value == value and value not in (float("inf"), float("-inf")) else None


def _ratio_guard(value: object, price: object) -> tuple[float | None, str | None]:
    """(V/P, motivo) con la banda de plausibilidad; motivo None si es publicable."""
    v = _finite_number(value)
    p = _finite_number(price)
    if v is None or p is None:
        return None, REASON_NOT_FINITE
    if v <= 0:
        return None, REASON_NON_POSITIVE_VALUE
    if p <= 0:
        return None, REASON_NON_POSITIVE_PRICE
    ratio = v / p
    low, high = FAIR_VALUE_RATIO_BAND
    if ratio < low * (1 - 1e-9) or ratio > high * (1 + 1e-9):
        return None, REASON_RATIO_OUT_OF_BAND
    return ratio, None


def guarded_margin_of_safety(
    value: object, price: object
) -> tuple[float | None, str | None]:
    """Margen (V-P)/V publicable o (None, motivo): nunca un -1.546 %."""
    ratio, reason = _ratio_guard(value, price)
    if ratio is None:
        return None, reason
    return 1.0 - 1.0 / ratio, None


def guarded_upside(value: object, price: object) -> tuple[float | None, str | None]:
    """Potencial (V-P)/P publicable o (None, motivo): nunca menos de -100 %."""
    ratio, reason = _ratio_guard(value, price)
    if ratio is None:
        return None, reason
    return ratio - 1.0, None


def guarded_stored_margin(margin: object) -> tuple[float | None, str | None]:
    """Margen ya calculado/archivado: publicable solo dentro de [-400 %, +80 %]."""
    m = _finite_number(margin)
    if m is None:
        return None, REASON_NOT_FINITE
    low, high = MARGIN_OF_SAFETY_BAND
    if m < low * (1 + 1e-9) or m > high * (1 + 1e-9):
        return None, REASON_RATIO_OUT_OF_BAND
    return m, None


def guarded_stored_upside(upside: object) -> tuple[float | None, str | None]:
    """Potencial ya calculado/archivado: publicable solo dentro de [-80 %, +400 %]."""
    u = _finite_number(upside)
    if u is None:
        return None, REASON_NOT_FINITE
    low, high = UPSIDE_BAND
    if u < low * (1 + 1e-9) or u > high * (1 + 1e-9):
        return None, REASON_RATIO_OUT_OF_BAND
    return u, None
