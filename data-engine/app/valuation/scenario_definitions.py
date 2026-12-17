"""Causal scenario definitions for valuation engines.

Mechanical ±growth/±margin shifts remain available as a fallback, but engines
should prefer named causal scenarios when company-specific drivers exist.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

# Amplitud mecánica de los escenarios del DCF estándar: es el TECHO. Si el
# historial propio de la empresa (sus FY reportados) se ha movido menos, manda
# el historial (owner 4-nov-2026: «escenarios reales, no hardcodeo»). Un ±6 pp
# de margen sobre una aseguradora con margen FCF del 3,6 % era casi triplicar
# el margen en el optimista (UNH: 2.708 $ frente a un base de 469 $).
MECHANICAL_GROWTH_SHIFT = 0.08
MECHANICAL_MARGIN_SHIFT = 0.06
OWN_HISTORY_YEARS = 7
OWN_HISTORY_MIN_POINTS = 4


def own_history_ranges(rows: Mapping[int, Mapping[str, float | None]]) -> dict:
    """Rango recorrido por la propia empresa en sus últimos ejercicios.

    ``rows``: ``{año: {"revenue", "operating_cash_flow", "capital_expenditure"}}``
    con valores de hechos FY (misma unidad). Devuelve, para ``fcf_margin``
    (OCF − capex sobre ingresos) y ``revenue_growth`` (interanual), los años,
    los valores y la mitad del rango (máx − mín) / 2; ``None`` con menos de
    ``OWN_HISTORY_MIN_POINTS`` observaciones.
    """
    years = sorted((y for y in rows if (rows[y].get("revenue") or 0) > 0), reverse=True)
    years = years[: OWN_HISTORY_YEARS + 1]
    margins: list[tuple[int, float]] = []
    for year in years[:OWN_HISTORY_YEARS]:
        row = rows[year]
        ocf, capex = row.get("operating_cash_flow"), row.get("capital_expenditure")
        if ocf is None or capex is None:
            continue
        margins.append((year, (float(ocf) - abs(float(capex))) / float(row["revenue"] or 0)))
    growths: list[tuple[int, float]] = []
    for year in years[:OWN_HISTORY_YEARS]:
        previous = rows.get(year - 1)
        if not previous or (previous.get("revenue") or 0) <= 0:
            continue
        growths.append((year, float(rows[year]["revenue"] or 0) / float(previous["revenue"] or 0) - 1))

    def summary(points: list[tuple[int, float]]) -> dict | None:
        if len(points) < OWN_HISTORY_MIN_POINTS:
            return None
        values = [v for _, v in points]
        return {
            "years": [y for y, _ in points],
            "values": values,
            "min": min(values),
            "max": max(values),
            "half_range": (max(values) - min(values)) / 2,
        }

    return {"fcf_margin": summary(margins), "revenue_growth": summary(growths)}


def _pp(value: float) -> str:
    text = f"{value * 100:.1f}".rstrip("0").rstrip(".")
    return text


@dataclass(frozen=True)
class ScenarioDefinition:
    name: str
    probability: float
    assumptions: dict = field(default_factory=dict)
    drivers: list[str] = field(default_factory=list)
    description: str = ""


def evidence_weighted_probabilities(
    *,
    evidence_confidence: float,
    downside_risk: float = 0.0,
) -> dict[str, float]:
    """Pesos por confianza de la evidencia, sin inclinación por nivel.

    El nivel de crecimiento, margen, spread o múltiplo ya está dentro del
    valor de cada escenario; inclinar además el reparto bear/bull según ese
    nivel lo contaba dos veces (una empresa que crece mucho recibía más
    peso alcista solo por crecer). Sin riesgo bajista declarado, las colas
    se reparten a partes iguales; ``downside_risk`` (financiación, quema de
    caja) sí es asimétrico y carga peso al bajista.
    """
    confidence = max(0.0, min(1.0, evidence_confidence))
    risk = max(0.0, min(1.0, downside_risk))
    base = max(0.40, min(0.68, 0.40 + confidence * 0.24 - risk * 0.08))
    tail = 1.0 - base
    upside_share = max(0.25, min(0.75, 0.50 - risk * 0.20))
    bull = tail * upside_share
    return {"bear": tail - bull, "base": base, "bull": bull}


def mechanical_dcf_scenarios(
    growth: float,
    margin: float,
    wacc: float,
    terminal: float,
    evidence_confidence: float,
    history: Mapping[str, Mapping | None] | None = None,
) -> list[ScenarioDefinition]:
    """Fact-anchored mechanical sensitivities with evidence-weighted probabilities.

    ``history`` (salida de ``own_history_ranges``): la amplitud de crecimiento
    y de margen es la mitad del rango que ha recorrido la propia empresa,
    con ``MECHANICAL_*_SHIFT`` como techo. Sin historial suficiente, el techo.

    El margen bear NO tiene suelo positivo: con un margen base negativo
    (quema de caja), subir el bear a positivo lo colocaba POR ENCIMA del
    base en valoración (bear mejor que base). bear = margen base - 6pp,
    siempre por debajo del base, en signo honesto.
    """
    probabilities = evidence_weighted_probabilities(
        evidence_confidence=evidence_confidence,
    )
    # Quema de caja (margen base negativo): variar crecimiento o WACC
    # INVIERTE la economía del escenario — crecer más quema más caja (el
    # bull saldría peor) y descontar pérdidas a más WACC las encoge (el
    # bear saldría mejor que el base). Con margen negativo la dispersión
    # honesta viene solo del margen.
    burn = margin < 0
    growth_shift, margin_shift = MECHANICAL_GROWTH_SHIFT, MECHANICAL_MARGIN_SHIFT
    own_drivers: list[str] = []
    growth_range = (history or {}).get("revenue_growth")
    margin_range = (history or {}).get("fcf_margin")
    if growth_range and growth_range["half_range"] < growth_shift:
        growth_shift = max(0.0, float(growth_range["half_range"]))
        own_drivers.append("own_history_growth_range")
    if margin_range and margin_range["half_range"] < margin_shift:
        margin_shift = max(0.0, float(margin_range["half_range"]))
        own_drivers.append("own_history_margin_range")
    suffix = (
        " Amplitud acotada por el historial propio (mitad del rango de los últimos ejercicios)."
        if own_drivers
        else ""
    )
    return [
        ScenarioDefinition(
            name="bear",
            probability=probabilities["bear"],
            assumptions={
                # Suelo -5% solo para no exagerar el bear de una empresa que
                # crece; si el base ya cae más del 5%, el suelo quedaba POR
                # ENCIMA del base (bear con más crecimiento que el base y,
                # con márgenes altos, valor bear > base). Nunca sobre el base.
                "revenue_growth": growth if burn else min(growth, max(growth - growth_shift, -0.05)),
                # Sin suelo positivo: con margen base negativo, clampar el
                # bear a +0.5% invertía el orden bear <= base.
                "fcf_margin": margin - margin_shift,
                "wacc": wacc if burn else wacc + 0.02,
                "terminal_growth": terminal,
            },
            drivers=["mechanical_growth_down", "mechanical_margin_down", "mechanical_wacc_up", *own_drivers],
            description=(
                f"Mechanical bear: growth -{_pp(growth_shift)}pp, margin -{_pp(margin_shift)}pp, WACC +2pp."
                + suffix
            ),
        ),
        ScenarioDefinition(
            name="base",
            probability=probabilities["base"],
            assumptions={
                "revenue_growth": growth,
                "fcf_margin": margin,
                "wacc": wacc,
                "terminal_growth": terminal,
            },
            drivers=["base_case_inputs"],
            description="Base case using snapshot inputs.",
        ),
        ScenarioDefinition(
            name="bull",
            probability=probabilities["bull"],
            assumptions={
                "revenue_growth": growth if burn else growth + growth_shift,
                "fcf_margin": min(margin + margin_shift, max(0.45, margin)),
                # El suelo terminal + 1pp evita WACC <= g, pero con un spread
                # base < 1pp sube el WACC por encima del base: el bull descontaba
                # MAS y valia MENOS (evdcf16, spread 5pb). Nunca se sube sobre el
                # base; el base ya es > terminal, asi que la perpetuidad sigue
                # definida y el orden bear <= base <= bull se conserva.
                "wacc": wacc if burn else min(wacc, max(wacc - 0.01, terminal + 0.01)),
                "terminal_growth": terminal,
            },
            drivers=["mechanical_growth_up", "mechanical_margin_up", "mechanical_wacc_down", *own_drivers],
            description=(
                f"Mechanical bull: growth +{_pp(growth_shift)}pp, margin +{_pp(margin_shift)}pp, WACC -1pp."
                + suffix
            ),
        ),
    ]


def speculative_causal_scenarios(
    growth: float,
    margin: float,
    wacc: float,
    terminal: float,
    dilution_pct: float = 0.0,
    evidence_confidence: float = 0.0,
) -> list[ScenarioDefinition]:
    """Causal-leaning scenarios for pre-FCF / speculative names (ASTS-like)."""
    funding_risk = max(0.0, min(1.0, dilution_pct * 2.0))
    probabilities = evidence_weighted_probabilities(
        evidence_confidence=evidence_confidence,
        downside_risk=funding_risk,
    )
    # Quema de caja: igual que en mechanical_dcf_scenarios, con margen
    # negativo la dispersión por crecimiento/WACC/terminal invertiría el
    # orden bear <= base <= bull; solo el margen dispersa.
    burn = margin < 0
    return [
        ScenarioDefinition(
            name="execution_delay_funding_stress",
            probability=probabilities["bear"],
            assumptions={
                "revenue_growth": growth if burn else min(growth, max(growth - 0.12, -0.05)),
                # Sin suelo positivo: con margen base negativo (quema de
                # caja), clampar el bear a +1% lo ponía por encima del
                # base en valoración: bear MEJOR que base entrando en
                # probability_weighted_value.
                "fcf_margin": margin - 0.08,
                "wacc": wacc if burn else wacc + 0.03,
                # Mismo criterio: el suelo del 1% no puede subir el terminal
                # del bear por encima del base.
                "terminal_growth": terminal if burn else min(terminal, max(terminal - 0.005, 0.01)),
                "extra_dilution_pct": max(dilution_pct, 0.15),
            },
            drivers=["launch_or_deployment_delay", "higher_capex", "equity_raise", "higher_cost_of_capital"],
            description="Delays, higher funding need, and dilution compress equity value.",
        ),
        ScenarioDefinition(
            name="base_commercialization",
            probability=probabilities["base"],
            assumptions={
                "revenue_growth": growth,
                "fcf_margin": margin,
                "wacc": wacc,
                "terminal_growth": terminal,
                "extra_dilution_pct": dilution_pct,
            },
            drivers=["planned_ramp", "known_funding_gap"],
            description="Commercialization proceeds roughly as currently evidenced.",
        ),
        ScenarioDefinition(
            name="accelerated_monetization",
            probability=probabilities["bull"],
            assumptions={
                "revenue_growth": growth if burn else growth + 0.10,
                # Tope 0.35 para margenes normales, pero nunca por debajo del
                # base: con un base alto el bull no puede ser peor que el base.
                "fcf_margin": max(min(margin + 0.05, 0.35), margin),
                "wacc": wacc if burn else min(wacc, max(wacc - 0.015, terminal + 0.015)),
                "terminal_growth": terminal,
                "extra_dilution_pct": max(dilution_pct * 0.5, 0.0),
            },
            drivers=["faster_deployment", "government_or_mno_upside", "lower_financing_risk"],
            description="Faster ramp with reduced financing stress.",
        ),
    ]


def holding_company_scenarios(
    nav_per_share: float,
    holding_discount: float,
    evidence_confidence: float,
) -> list[ScenarioDefinition]:
    probabilities = evidence_weighted_probabilities(
        evidence_confidence=evidence_confidence,
        downside_risk=holding_discount,
    )
    if nav_per_share <= 0:
        # NAV no positivo: valor = NAV x (1 - descuento) invierte cada
        # palanca habitual (ensanchar el descuento o subir el NAV x1,12
        # hace el bear/bull MENOS/mas negativo al reves: bear > base >
        # bull). La dispersion honesta es la magnitud del NAV negativo
        # con el descuento intacto: bear lo agrava, bull lo alivia.
        return [
            ScenarioDefinition(
                name="bear",
                probability=probabilities["bear"],
                assumptions={"nav_per_share": nav_per_share * 1.12, "holding_discount": holding_discount},
                drivers=["negative_nav_deepens"],
                description="Negative NAV deepens; discount unchanged (it inverts on a negative NAV).",
            ),
            ScenarioDefinition(
                name="base",
                probability=probabilities["base"],
                assumptions={"nav_per_share": nav_per_share, "holding_discount": holding_discount},
                drivers=["base_nav", "base_discount"],
                description="Base NAV with standard holding discount.",
            ),
            ScenarioDefinition(
                name="bull",
                probability=probabilities["bull"],
                assumptions={"nav_per_share": nav_per_share * 0.88, "holding_discount": holding_discount},
                drivers=["negative_nav_narrows"],
                description="Negative NAV narrows; discount unchanged (it inverts on a negative NAV).",
            ),
        ]
    return [
        ScenarioDefinition(
            name="bear",
            probability=probabilities["bear"],
            # Tope 45% para ensanchar, pero nunca por debajo del descuento
            # base: con un base del 50% el tope ESTRECHABA el descuento y el
            # bear valía más que el base.
            assumptions={"nav_per_share": nav_per_share, "holding_discount": max(holding_discount, min(holding_discount + 0.15, 0.45))},
            drivers=["wider_holding_discount", "asset_value_compression"],
            description="Wider conglomerate/holding discount.",
        ),
        ScenarioDefinition(
            name="base",
            probability=probabilities["base"],
            assumptions={"nav_per_share": nav_per_share, "holding_discount": holding_discount},
            drivers=["base_nav", "base_discount"],
            description="Base NAV with standard holding discount.",
        ),
        ScenarioDefinition(
            name="bull",
            probability=probabilities["bull"],
            assumptions={"nav_per_share": nav_per_share * 1.12, "holding_discount": max(holding_discount - 0.08, 0.0)},
            drivers=["nav_expansion", "discount_narrowing", "buybacks"],
            description="NAV expansion and discount narrowing.",
        ),
    ]
