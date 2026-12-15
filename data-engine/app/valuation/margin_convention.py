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
