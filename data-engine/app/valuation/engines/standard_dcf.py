"""Standard FCFF DCF engine — only runs on coherent financial_facts snapshots.

Supuestos: DCF a 5 años sobre ``revenue`` y ``fcf_margin`` del snapshot
coherente (margen = FCF/ingresos si falta, acotado a [1%, 50%]); crecimiento
de ingresos de facts o ``default_growth`` acotado a [-15%, +45%]; WACC de
``resolve_rates`` (CAPM trazable, o respaldo identificado no publicable) y
terminal de ``default_terminal_growth`` o inferido; ``net_debt`` del snapshot (negativo = caja neta, suma a
equity). Escenarios bear/base/bull mecánicos anclados a facts
(±8pp crecimiento, ±6pp margen, WACC +2pp/−1pp) con probabilidades
ponderadas por confianza de evidencia; sensibilidad: grid 3×3
crecimiento × WACC; reverse DCF: crecimiento requerido al precio actual.
"""

from __future__ import annotations

import logging
import math
from datetime import date

from app.valuation.currency import monetary_amount_scale
from app.valuation.cyclical_midcycle import cyclical_midcycle
from app.valuation.dcf_fcff import DCFInputs, TerminalFCFNotPositiveError, run_dcf
from app.valuation.engines.base import (
    MODEL_VERSION,
    NET_DEBT_REQUIRED_REASON,
    QUEMA_DE_CAJA,
    ValuationContext,
    ValuationEngine,
    adr_ratio,
    apply_publication_blockers,
    clamp_fcf_margin,
    default_growth,
    insufficient_from_context,
    is_adr_without_ratio,
    margin_of_safety,
    resolve_rates,
    scenario_definition_trace,
    snapshot_trace,
    wacc_not_above_terminal_result,
    wacc_source_is_publishable,
)
from app.valuation.fact_reference import mean_fact_confidence, missing_confidence_metrics
from app.valuation.moat_framework import empty_moat_framework
from app.valuation.normalized_fcf import (
    ProjectionPlan,
    build_projection,
    fy_history,
    planned_reverse_dcf,
    planned_sensitivity,
    plausibility_warning,
    run_planned,
)
from app.valuation.revenue_base import resolve_revenue_base
from app.valuation.reverse_dcf import ReverseDCFInputs, solve_required_growth
from app.valuation.scenario_definitions import mechanical_dcf_scenarios, own_history_ranges
from app.valuation.scenario_model import Scenario, probability_weighted_value
from app.valuation.sensitivity import sensitivity_grid
from app.valuation.wacc_band import (
    BandWacc,
    resolve_band_wacc,
)

logger = logging.getLogger(__name__)

# The facts the standard FCFF DCF actually reads. Used to scope
# ``evidence_confidence`` so unrelated ingested facts cannot move the
# scenario probabilities.
MODEL_INPUT_METRICS = frozenset(
    {"revenue", "fcf_margin", "free_cash_flow", "revenue_growth", "net_debt", "shares_diluted"}
)


#: Política de descuento del DCF estándar (#4729: CAPM trazable; la banda por
#: tamaño solo queda como diagnóstico). Lo que se midió con un método vale para
#: ese método: ``app/data/value_rank_evidence.json`` declara con cuál se midió.
WACC_POLICY = "capm_traceable"

_SCENARIO_LABEL_ES = {"bear": "bajista", "base": "base", "bull": "alcista"}


def _num_es(value: float, digits: int = 2) -> str:
    """Cifra en formato español (coma decimal), sin notación científica."""
    return f"{value:.{digits}f}".replace(".", ",")


def _pct_es(ratio: float) -> str:
    return f"{_num_es(ratio * 100)} %"


def _scenario_nd_note(name: str, raw_value: float | None, scenario_margin: float) -> str:
    """Por qué un escenario sale N/D (convención d2656966: una cifra <= 0 no
    es una valoración publicable, igual que un P/E negativo no es un múltiplo).

    El valor bruto se conserva en la traza (``value_per_share_raw``) y sigue
    contando en el valor esperado ponderado: excluirlo inflaría el esperado y
    rompería el orden bear <= base."""
    label = _SCENARIO_LABEL_ES.get(name, name)
    if raw_value is None:
        return f"Escenario {label}: el modelo no produjo un valor por acción calculable: N/D."
    if scenario_margin <= 0:
        return (
            f"Escenario {label}: con el margen FCF de este escenario ({_pct_es(scenario_margin)}) "
            "la empresa quema más caja de la que genera y el valor por acción sale "
            f"{_num_es(raw_value)}. Una cifra negativa no es una valoración publicable: N/D. "
            "El valor esperado sí la tiene en cuenta."
        )
    return (
        f"Escenario {label}: la deuda y las obligaciones superan el valor del negocio "
        f"en este escenario y el valor por acción sale {_num_es(raw_value)}. "
        "Una cifra negativa no es una valoración publicable: N/D. "
        "El valor esperado sí la tiene en cuenta."
    )


def _ratio_fact(fact) -> float | None:
    """Ratios/decimales son fracciones; %, pct y percent son puntos porcentuales.

    Nunca se interpreta la escala por magnitud ni se convierte una unidad
    vacía, monetaria o desconocida en un ratio.
    """
    unit = (getattr(fact, "unit", None) or "").strip().lower()
    if unit not in {"decimal", "ratio", "%", "pct", "percent"}:
        return None
    try:
        value = float(fact.value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return value / 100 if unit in {"%", "pct", "percent"} else value


def _normalized_fcf_margin(
    context: ValuationContext, snapshot
) -> tuple[float | None, dict | None]:
    """Margen FCF del DCF como mediana de los ultimos 3 ejercicios fiscales.

    Motivacion: KO tenia un margen del ultimo FY de 10,1 % frente a 21,3 % y
    22,2 % de los dos anteriores (caida puntual del flujo operativo con
    beneficio estable, hechos SEC reales) y usar el ultimo ano en crudo
    deprimia la base de forma severa. La magnitud exacta observada en prod
    durante el analisis no es reproducible de forma aislada (depende de los
    demas supuestos del motor: WACC, crecimiento, terminal); la auditoria
    externa con supuestos propios obtuvo otra magnitud en la misma direccion.

    Reglas: con >= 2 FY la mediana resiste un ano puntual; con 1 FY se
    mantiene el comportamiento anterior. Guarda de tendencia: con caidas en
    todos los pares consecutivos del historial (tendencia monotona a la
    baja) la mediana sobrevalora, asi que se usa el ultimo FY
    (equivale a min(mediana, ultimo) en ese caso). La traza publica la
    normalizacion con los valores por periodo y la tendencia detectada.
    Nunca se inventa un margen que no salga de hechos.

    Limite conocido (preexistente): un margen negativo no tiene floor; esta
    normalizacion no cambia ese comportamiento.
    """
    latest = _ratio_fact(snapshot.facts.get("fcf_margin"))
    try:
        from app.valuation.financial_snapshot import _available_at, _facts_for_metric

        # Misma politica que el snapshot: elegibilidad/cuarentena, orden
        # fiscal_year desc + created_at desc y corte point-in-time por
        # ``filed`` cuando hay as_of (sin as_of no cambia el comportamiento).
        # Un replay historico no puede consumir FY publicados despues del
        # corte, y dos proveedores del mismo FY no ocupan dos plazas:
        # setdefault deja UN hecho por ejercicio (el primero del orden, el
        # mas reciente conocido en el corte).
        facts = _facts_for_metric(context.db, context.company.id, "fcf_margin")
        facts, _, _ = _available_at(facts, context.as_of)
    except Exception:  # noqa: BLE001 - sin historial, comportamiento anterior
        return latest, None
    by_year: dict[int, dict] = {}
    for fact in facts:
        if fact.fiscal_quarter != "FY" or fact.fiscal_year is None:
            continue
        value = _ratio_fact(fact)
        if value is not None:
            by_year.setdefault(fact.fiscal_year, {"period": fact.period, "fiscal_year": fact.fiscal_year, "value": value})
    values = [by_year[year] for year in sorted(by_year, reverse=True)[:3]]
    if len(values) < 2:
        return latest, None
    ordered = sorted(item["value"] for item in values)
    n = len(ordered)
    median = ordered[n // 2] if n % 2 == 1 else (ordered[n // 2 - 1] + ordered[n // 2]) / 2
    # Tendencia sobre el historial reciente (values viene del mas nuevo al
    # mas viejo): caida monotona = todos los pares consecutivos caen.
    pairs_declining = all(
        values[i]["value"] < values[i + 1]["value"] for i in range(len(values) - 1)
    )
    pairs_rising = all(
        values[i]["value"] > values[i + 1]["value"] for i in range(len(values) - 1)
    )
    trend = "declining" if pairs_declining else "rising" if pairs_rising else "mixed"
    # Simétrico en subida: una rampa monótona de rentabilidad (UBER:
    # margen FCF 9 % → 15,7 % → 18,8 %) es cambio de régimen y la mediana
    # de 3 queda obsoleta igual que en bajada; manda el último ejercicio.
    normalized = values[0]["value"] if trend in ("declining", "rising") else median
    normalization = {
        "method": "median_last_n_fiscal_years",
        "n": n,
        "periods": values,
        "latest_value": values[0]["value"],
        "median_value": median,
        "trend": trend,
        "trend_guard_applied": trend in ("declining", "rising"),
        "normalized_value": normalized,
    }
    return normalized, normalization



def _run_scenario(
    plan: ProjectionPlan,
    *,
    revenue: float,
    assumptions: dict,
    base_margin: float,
    net_debt: float,
    shares: float,
    minority_interest: float,
    preferred_stock: float,
):
    """Un escenario mecánico: DCF plano de 5 años o la trayectoria del plan.

    Con plan activo el escenario desplaza TODA la trayectoria (crecimiento de
    la etapa 1 y margen de entrada/llegada) con el mismo delta que el modelo
    mecánico aplica al base, así bear <= base <= bull se conserva.
    """
    if not plan.active:
        return run_dcf(
            DCFInputs(
                revenue=revenue,
                revenue_growth=float(assumptions["revenue_growth"]),
                fcf_margin=float(assumptions["fcf_margin"]),
                wacc=float(assumptions["wacc"]),
                terminal_growth=float(assumptions["terminal_growth"]),
                net_debt=net_debt,
                shares_outstanding=shares,
                minority_interest=minority_interest,
                preferred_stock=preferred_stock,
            )
        )
    return run_planned(
        plan,
        revenue=revenue,
        growth=float(assumptions["revenue_growth"]),
        margin=float(assumptions["fcf_margin"]),
        base_margin=base_margin,
        wacc=float(assumptions["wacc"]),
        terminal_growth=float(assumptions["terminal_growth"]),
        net_debt=net_debt,
        shares_outstanding=shares,
        minority_interest=minority_interest,
        preferred_stock=preferred_stock,
    )



def _with_projection_labels(result: dict, *, projection: dict | None, warning: dict | None) -> dict:
    """Etiqueta del método y aviso de plausibilidad, solo cuando existen.

    Con la proyección plana de 5 años y el valor dentro de 0,2x–5x el precio
    el resultado no cambia ni un campo (los goldens lo comprueban). Con
    capex normalizado o DCF multietapa el valor es una estimación con método:
    ``valuation_label`` lo dice y ``valuation_notes`` lo explica. La guarda
    0,2x–5x es un AVISO: el valor se publica igual y el servicio añade el
    contraste por múltiplos.
    """
    if projection is not None:
        result["valuation_label"] = projection.get("label")
        result["valuation_notes"] = list(projection.get("notes_es") or [])
        result["trace"]["projection"] = projection
    if warning is not None:
        result["plausibility_warning"] = warning
        result["trace"]["plausibility_warning"] = warning
    return result

def _money_input_block(context: ValuationContext, metrics: tuple[str, ...]) -> dict | None:
    """Unit check at the point of use: bridge amounts are subtracted as stored."""
    snapshot = context.snapshot
    facts = snapshot.facts
    expected = monetary_amount_scale(getattr(facts.get("revenue"), "unit", None))
    bad = {}
    for metric in metrics:
        if snapshot.value(metric) is None:
            continue
        unit = getattr(facts.get(metric), "unit", None)
        scale = monetary_amount_scale(unit)
        if scale is None or (expected is not None and scale != expected):
            bad[metric] = unit
    if not bad:
        return None
    return insufficient_from_context(
        context,
        missing=[f"verified_monetary_unit:{metric}" for metric in bad],
        reason="Importes DCF sin unidad monetaria válida y compatible: " + ", ".join(bad) + ".",
        extra_trace={"unverified_dcf_monetary_inputs": bad},
    )


def _resolve_band(context: ValuationContext, company, snapshot, shares: float) -> BandWacc:
    """Banda de WACC con la capitalización del DCF (precio × acciones ordinarias).

    El precio ya viene en la divisa de reporte (lo traduce el servicio); con
    ADR se pasa a la base de acciones ordinarias igual que el margen de
    seguridad. La fecha del tipo de cambio es la del precio.
    """
    price = context.current_price
    ratio = adr_ratio(company)
    if ratio and price:
        price = price / ratio
    facts = getattr(snapshot, "facts", None) or {}
    scale = monetary_amount_scale(getattr(facts.get("revenue"), "unit", None))
    if scale is not None and price is not None:
        price /= scale[1]
    on = (
        getattr(context, "price_as_of", None)
        or getattr(context, "as_of", None)
        or date.today()
    )
    return resolve_band_wacc(
        getattr(context, "db", None),
        price=price,
        shares=shares,
        fact_units=[scale[0]] if scale is not None else [],
        on=on,
    )


def _own_history(context: ValuationContext, company_id: int) -> dict | None:
    """Rangos del historial FY propio para la amplitud de los escenarios
    mecánicos (mismo corte point-in-time que el snapshot). Sin historial o con
    error de lectura: ``None`` y los escenarios usan la amplitud de siempre."""
    try:
        history = fy_history(
            context.db,
            company_id,
            context.as_of,
            metrics=("revenue", "operating_cash_flow", "capital_expenditure"),
        )
    except Exception as exc:  # noqa: BLE001 - sin historial, amplitud mecánica
        logger.warning(
            "historial FY ilegible para company_id=%s (%s); amplitud mecanica", company_id, type(exc).__name__
        )
        return None
    rows: dict[int, dict[str, float | None]] = {}
    anchor = monetary_amount_scale(getattr(context.snapshot.facts.get("revenue"), "unit", None))
    for year, row in history.items():
        units = {monetary_amount_scale(fact.unit) for fact in row.values()}
        if "revenue" not in row or anchor is None or units != {anchor}:
            continue
        rows[year] = {metric: float(fact.value) for metric, fact in row.items() if fact.value is not None}
    return own_history_ranges(rows) if rows else None


class StandardDCFEngine(ValuationEngine):
    """DCF FCFF estándar sobre snapshot coherente.

    Supuestos: margen FCF acotado a [1%, 50%], crecimiento a [-15%, +45%],
    WACC de resolve_rates (CAPM trazable); caja neta
    (``net_debt`` negativo) aumenta el equity. Expone bear/base/bull,
    grid de sensibilidad crecimiento × WACC y reverse DCF.
    """

    key = "standard_dcf"
    # Lo rellena ``value`` cuando llega a valorar escenarios (ver allí).
    resolved_inputs: dict | None = None

    def value(self, context: ValuationContext) -> dict:
        company = context.company
        snapshot = context.snapshot
        current_price = context.current_price

        if not snapshot.coherent:
            return insufficient_from_context(
                context,
                missing=snapshot.missing_inputs,
                reason="Coherent financial snapshot required. Bootstrap assumptions are disabled.",
            )

        revenue = snapshot.value("revenue")
        shares = snapshot.value("shares_diluted")
        assert revenue is not None and shares is not None

        monetary = ("revenue", "net_debt", "preferred_stock")
        if not getattr(snapshot, "nci_in_shares", None):
            monetary += ("minority_interest",)
        if (blocked := _money_input_block(context, monetary)) is not None:
            return blocked

        if is_adr_without_ratio(company):
            # The filing reports ordinary shares and the quote is an ADR price.
            # Without the ratio, value per share is off by a factor of N, so
            # the engine refuses rather than publishing an 8x error.
            return insufficient_from_context(
                context,
                missing=["adr_ratio"],
                reason=(
                    f"{company.ticker} is quoted as an ADR but the ordinary-shares-per-ADR "
                    "ratio is unknown, so shares_diluted and the quoted price are not "
                    "on the same basis."
                ),
            )

        margin, margin_normalization = _normalized_fcf_margin(context, snapshot)
        if margin is None:
            fcf = snapshot.value("free_cash_flow")
            if fcf is None:
                return insufficient_from_context(
                    context,
                    missing=["normalized_fcf_or_fcf_margin"],
                    reason="FCF margin cannot be derived from the coherent snapshot.",
                )
            if (blocked := _money_input_block(context, ("free_cash_flow",))) is not None:
                return blocked
            margin = fcf / revenue

        # Cíclicas por industria (petróleo y gas, minería y metales, acero,
        # coches): margen FCF de ciclo medio (media de 5 ejercicios),
        # crecimiento plano = terminal y sin normalización de capex. Ver
        # app/valuation/cyclical_midcycle.py (backtest 2, decisión de Nico
        # 4-nov-2026). Con menos de 3 ejercicios sigue el método habitual y la
        # traza dice por qué.
        cyclical = cyclical_midcycle(context)
        cyclical_applied = bool(cyclical and cyclical.get("applied"))
        if cyclical and cyclical_applied:
            margin = float(cyclical["margin"])
            margin_normalization = {
                "method": "cyclical_midcycle_mean_last_n_fiscal_years",
                "n": cyclical["years_used"],
                "periods": cyclical["periods"],
                "normalized_value": margin,
            }
            if margin <= 0:
                return insufficient_from_context(
                    context,
                    missing=["positive_midcycle_fcf_margin"],
                    reason=(
                        f"Empresa cíclica ({', '.join(cyclical['industries_matched'])}): el margen "
                        f"FCF de ciclo medio (media de {cyclical['years_used']} ejercicios) es "
                        f"{margin:.4f}. Con un margen de ciclo medio <= 0 un DCF de caja libre "
                        "no es una valoración publicable."
                    ),
                    extra_trace={"cyclical_midcycle": cyclical},
                )

        # Ventas de partida: TTM cuando hay >= 2 trimestres presentados tras el
        # FY ancla; si no, el FY (ver app/valuation/revenue_base.py). Va DESPUÉS
        # del margen: el margen es un ratio (ciclo medio o FCF/ventas del mismo
        # ejercicio) y se aplica tal cual sobre la base elegida.
        # getattr: contextos/snapshots duck-typed (tests, llamadas directas)
        # sin ancla fechada se quedan en la base anual sin tocar la BD.
        revenue_base = resolve_revenue_base(
            getattr(context, "db", None),
            company.id,
            (getattr(snapshot, "facts", None) or {}).get("revenue"),
            revenue,
            period_type=getattr(snapshot, "period_type", None),
            as_of=getattr(context, "as_of", None),
        )
        revenue = revenue_base.value

        # Forma de la proyección (capex normalizado / DCF multietapa): ver
        # app/valuation/normalized_fcf.py. Con capex de crecimiento material
        # el margen de entrada converge al de ciclo medio con capex de
        # mantenimiento; con crecimiento >= 10 % se añade la etapa 6–10 años.
        growth_fact = _ratio_fact(snapshot.facts.get("revenue_growth"))
        if cyclical_applied:
            # El margen ya es de ciclo medio: ni capex normalizado ni etapa
            # de crecimiento alto (el rebote de un año no es tendencia).
            projection = {"plan": ProjectionPlan(), "margin": margin, "growth": None, "info": None}
        else:
            projection = build_projection(
                context.db,
                company.id,
                context.as_of,
                margin=margin,
                growth=max(
                    min(growth_fact if growth_fact is not None else default_growth(company), 0.45),
                    -0.15,
                ),
                growth_sourced=growth_fact is not None,
            )
        plan = projection["plan"]

        if margin <= 0 and plan.margin_start is None:
            # A known-negative FCF margin means the company consumes cash. The
            # FCFF DCF cannot represent that: clamping the floor to +1% would
            # turn a reported burn into a positive enterprise value.
            # Owner 3-nov-2026 («cambiar a un método adecuado en vez de
            # negarse»): con un margen FCF OBJETIVO inferido y validado (base +
            # URLs) se publica la misma orientacion por convergencia de margen
            # que el motor pre-ingresos (senda a rentabilidad en 5 anos),
            # siempre orientativa. Sin objetivo con fuente, se niega.
            from app.valuation.engines.pre_revenue import PreRevenueScenarioEngine

            convergence = PreRevenueScenarioEngine()._margin_convergence_orientation(
                context, snapshot, context.current_price, reported_margin=margin
            )
            if convergence is not None:
                return convergence
            return insufficient_from_context(
                context,
                missing=["non_negative_fcf_margin"],
                reason=(
                    "Quema de caja: margen FCF reportado "
                    f"{margin * 100:.2f} %; un DCF FCFF sobre caja negativa daría "
                    "un valor por acción menor que cero, y el capital propio "
                    "no vale menos de cero: no publicamos rango de "
                    "valoración. Hace falta un margen FCF normalizado con "
                    "fuente o un modelo de funding-gap/dilución."
                ),
                status=QUEMA_DE_CAJA,
                input_source="financial_facts",
                extra_trace={
                    "reported_fcf_margin": float(margin),
                    "reported_fcf_margin_unit": "decimal",
                },
            )

        growth = growth_fact
        if growth is None:
            raw_growth = default_growth(company)
            growth_source = "tag_default"
        else:
            raw_growth = growth
            growth_source = "financial_facts"

        raw_margin = margin
        growth = max(min(raw_growth, 0.45), -0.15)
        margin, margin_clamped = clamp_fcf_margin(margin, ceiling=0.50)
        growth_after_clamp = growth
        if plan.margin_start is not None:
            # Margen de llegada = ciclo medio (ya acotado en normalized_fcf);
            # el de entrada (reportado) queda en plan.margin_start.
            raw_margin = margin = projection["margin"]
            margin_clamped = False
        if plan.growth_fade:
            growth = projection["growth"]

        wacc, wacc_source, terminal, terminal_source, dropped_inferred = resolve_rates(
            context.db, company, as_of=context.as_of
        )
        # Use the traceable CAPM policy again. The experimental size band
        # stays in the trace for comparison, never as the discount rate.
        wacc_capm_rate, wacc_capm_source = wacc, wacc_source
        band = _resolve_band(context, company, snapshot, shares)
        invalid_rates = wacc_not_above_terminal_result(
            context,
            wacc=wacc,
            terminal=terminal,
            wacc_source=wacc_source,
            terminal_source=terminal_source,
        )
        if invalid_rates is not None:
            return invalid_rates
        if cyclical and cyclical_applied:
            # Crecimiento plano igual al terminal en toda la proyección.
            cyclical = {**cyclical, "reported_revenue_growth": raw_growth}
            raw_growth = growth = growth_after_clamp = terminal
            growth_source = "cyclical_flat_terminal"

        net_debt = snapshot.value("net_debt")
        if net_debt is None:
            # Missing net debt is never treated as "debt-free": the equity
            # bridge is EV - net_debt, so 0.0 would invent equity out of thin
            # air and inflate value per share by exactly net_debt / shares.
            return insufficient_from_context(
                context,
                missing=["net_debt"],
                reason=NET_DEBT_REQUIRED_REASON,
            )

        # Puente completo EV -> equity: también restan los intereses
        # minoritarios y las acciones preferentes cuando el emisor los declara
        # (sin hecho = no existen; se deja constancia en la traza).
        minority_interest = snapshot.value("minority_interest") or 0.0
        if getattr(snapshot, "nci_in_shares", None):
            minority_interest = 0.0  # Up-C: ya contados en las acciones (todas las clases)
        preferred_stock = snapshot.value("preferred_stock") or 0.0
        base_inputs = DCFInputs(
            revenue=revenue,
            revenue_growth=growth,
            fcf_margin=margin,
            wacc=wacc,
            terminal_growth=terminal,
            net_debt=net_debt,
            shares_outstanding=shares,
            minority_interest=minority_interest,
            preferred_stock=preferred_stock,
        )
        # Entradas ya resueltas (plan de proyección, puente y tasas): el motor
        # de escenarios (scenario_engine.py) valora sus propios escenarios con
        # esta misma mecánica en vez de recalcularla.
        self.resolved_inputs = {
            "plan": plan,
            "revenue": revenue,
            "revenue_growth": growth,
            "fcf_margin": margin,
            "wacc": wacc,
            "terminal_growth": terminal,
            "net_debt": net_debt,
            "shares": shares,
            "minority_interest": minority_interest,
            "preferred_stock": preferred_stock,
        }

        # Only the facts the DCF actually consumes may move the evidence
        # confidence: averaging in balance-sheet rows the model never reads
        # would shift the base-case probability just because a balance sheet
        # happened to be ingested.
        confidence_metrics = MODEL_INPUT_METRICS & set(snapshot.facts)
        confidence_metrics -= {
            metric for metric in ("fcf_margin", "revenue_growth")
            if _ratio_fact(snapshot.facts.get(metric)) is None
        }
        confidence_facts = [fact for metric, fact in snapshot.facts.items() if metric in confidence_metrics]
        # Un hecho transitorio sin confianza registrada cuenta 0 (no se inventa)
        # y queda dicho en la traza (``evidence_confidence_missing``).
        evidence_confidence = mean_fact_confidence(confidence_facts)
        confidence_missing = missing_confidence_metrics(confidence_facts)
        own_history = _own_history(context, company.id)
        scenarios = mechanical_dcf_scenarios(
            growth,
            margin,
            wacc,
            terminal,
            evidence_confidence,
            history=own_history,
        )
        scenario_results = {}
        for scenario in scenarios:
            definition = scenario_definition_trace(scenario)
            try:
                result = _run_scenario(
                    plan,
                    revenue=revenue,
                    assumptions=scenario.assumptions,
                    base_margin=margin,
                    net_debt=net_debt,
                    shares=shares,
                    minority_interest=minority_interest,
                    preferred_stock=preferred_stock,
                )
            except TerminalFCFNotPositiveError:
                scenario_results[scenario.name] = {
                    "definition": definition,
                    "value_per_share": None,
                    "trace": {"missing_inputs": ["positive_terminal_fcf"]},
                }
            else:
                scenario_results[scenario.name] = {
                    "definition": definition,
                    "value_per_share": result.value_per_share,
                    "trace": result.trace,
                }

        # No se inventa un cero ni se reponderan los caminos restantes cuando
        # Gordon no es valido. Los valores negativos por deuda del bear o del
        # bull conservan su peso (su FCF terminal es positivo y el puente
        # equity es valido); si el que es <= 0 es el BASE, el esperado pasa a
        # N/D mas abajo: no lo sostiene solo el alcista.
        incomplete = any(data["value_per_share"] is None for data in scenario_results.values())
        weighted = (
            {"expected_value": None, "trace": {"reason": "positive_terminal_fcf", "complete": False}}
            if incomplete else probability_weighted_value(
                [
                    Scenario(name, data["definition"]["probability"], data["value_per_share"])
                    for name, data in scenario_results.items()
                ]
            )
        )

        # Convención d2656966: un valor por acción <= 0 no es publicable; el
        # escenario sale N/D con explicación, nunca como cifra negativa.
        scenario_notes: dict[str, str] = {}
        for scenario in scenarios:
            data = scenario_results[scenario.name]
            raw_value = data["value_per_share"]
            if raw_value is not None and raw_value > 0:
                continue
            note = (
                f"Escenario {_SCENARIO_LABEL_ES.get(scenario.name, scenario.name)}: "
                "FCF terminal no positivo; la perpetuidad de Gordon no es valida: N/D."
                if raw_value is None else _scenario_nd_note(
                    scenario.name, raw_value, float(scenario.assumptions["fcf_margin"])
                )
            )
            scenario_notes[scenario.name] = note
            data["value_per_share_raw"] = raw_value
            data["value_per_share"] = None
            data["value_note"] = note

        # The DCF runs in the filing's share basis (ordinary shares), so the
        # quote has to be converted into that basis before margin of safety is
        # compared against it.
        ratio = adr_ratio(company)
        comparable_price = current_price / ratio if (ratio and current_price) else current_price

        reverse = {}
        if comparable_price is not None and comparable_price > 0:
            # Same ordinary-share basis as the DCF value per share.
            reverse = solve_required_growth(
                ReverseDCFInputs(
                    market_price=comparable_price,
                    revenue=revenue,
                    fcf_margin=margin,
                    wacc=wacc,
                    terminal_growth=terminal,
                    net_debt=net_debt,
                    shares_outstanding=shares,
                    minority_interest=minority_interest,
                    preferred_stock=preferred_stock,
                )
            )
            # Base explicita: la cifra solo se entiende con el margen FCF y el
            # WACC con los que se resolvio (la vista del modelo usa el margen
            # normalizado y puede dar otra cifra con otra base).
            reverse = {**reverse, "fcf_margin": margin, "wacc": wacc}
            if plan.active:
                # Mismo camino que el modelo (multietapa / margen convergente):
                # el inverso de un DCF plano contradiría la valoración mostrada.
                planned = planned_reverse_dcf(
                    plan,
                    market_price=comparable_price,
                    revenue=revenue,
                    growth=growth,
                    margin=margin,
                    wacc=wacc,
                    terminal_growth=terminal,
                    net_debt=net_debt,
                    shares_outstanding=shares,
                    minority_interest=minority_interest,
                    preferred_stock=preferred_stock,
                    historical_cagr=(projection["info"] or {}).get("revenue_cagr_3y"),
                )
                reverse = {**planned, "fcf_margin": margin, "wacc": wacc}

        if plan.active:
            sensitivity = planned_sensitivity(
                plan,
                revenue=revenue,
                margin=margin,
                terminal_growth=terminal,
                net_debt=net_debt,
                shares_outstanding=shares,
                growth_values=[growth - 0.04, growth, growth + 0.04],
                wacc_values=[wacc - 0.01, wacc, wacc + 0.01],
                minority_interest=minority_interest,
                preferred_stock=preferred_stock,
            )
        else:
            sensitivity = sensitivity_grid(
                base_inputs,
                growth_values=[growth - 0.04, growth, growth + 0.04],
                wacc_values=[wacc - 0.01, wacc, wacc + 0.01],
            )

        expected_raw = weighted["expected_value"]
        bear = scenario_results["bear"]["value_per_share"]
        base = scenario_results["base"]["value_per_share"]
        bull = scenario_results["bull"]["value_per_share"]
        if expected_raw is None:
            expected = None
            scenario_notes["expected"] = (
                "Valor esperado N/D: falta un escenario con FCF terminal positivo. "
                "No se sustituyen los caminos invalidos por cero ni se reponderan los restantes."
            )
        elif expected_raw > 0:
            expected: float | None = expected_raw
        else:
            # Mismo criterio que en los escenarios: un esperado <= 0 es N/D
            # explicado, no una cifra negativa (el bruto queda en la traza).
            expected = None
            scenario_notes["expected"] = (
                "El valor esperado (ponderado por probabilidad) sale "
                f"{_num_es(expected_raw)} con estos supuestos: N/D, no se publica "
                "una cifra negativa."
            )

        # Equity negativo en el escenario base: un esperado sostenido solo por el
        # alcista no es un valor, es el sesgo de superviviente del escenario que
        # queda. N/D con motivo visible; el bruto y las notas quedan en la traza.
        base_raw = scenario_results["base"].get("value_per_share_raw", base)
        if expected is not None and base_raw is not None and base_raw <= 0:
            expected = None
            scenario_notes["expected"] = (
                "Valor esperado N/D: equity negativo en escenario base "
                f"(valor por acción {_num_es(base_raw)}); el esperado solo lo sostendría el "
                "escenario alcista, no se publica ni se calcula margen de seguridad."
            )

        # An explained N/D is not a publishable valuation. Keep the raw
        # scenarios and notes, but make the state match the displayed result.
        publishable = expected is not None
        result_status = "ok" if publishable else "partial"

        # Terminal value share guard: a DCF where >80% of the EV is the terminal
        # value is not a 5-year forecast, it is a perpetuity assumption.

        # The market-distance band is an attached warning, never a value veto.
        # Nico's normalized multistage model keeps its independently calculated value.
        base_trace = scenario_results["base"]["trace"]
        pv_explicit = base_trace.get("pv_explicit_fcf")
        pv_terminal = base_trace.get("pv_terminal_value")
        terminal_share = None
        if isinstance(pv_explicit, (int, float)) and isinstance(pv_terminal, (int, float)):
            total = pv_explicit + pv_terminal
            if total > 0:
                terminal_share = pv_terminal / total

        clamp_notes: list[str] = []
        if margin_clamped:
            clamp_notes.append(f"fcf_margin {raw_margin:.4f} clamped to the {margin:.4f} ceiling")
        if growth_after_clamp != raw_growth:
            clamp_notes.append(
                f"revenue_growth {raw_growth:.4f} clamped to {growth_after_clamp:.4f}"
            )
        if terminal_share is not None and terminal_share > 0.80:
            clamp_notes.append(
                f"terminal value is {terminal_share:.1%} of enterprise value; "
                "the 5-year forecast is not the driver of this valuation"
            )

        publication_blockers: list[str] = []
        if not wacc_source_is_publishable(wacc_source):
            publication_blockers.append("traceable_wacc")
        if terminal_share is not None and terminal_share > 0.95:
            publication_blockers.append("forecast_is_not_the_driver")


        warning = plausibility_warning(expected, comparable_price)
        if plan.active and projection["info"] is not None:
            latest = (projection["info"].get("capex_normalization") or {}).get("latest")
            if plan.margin_start is not None and latest:
                # FCF con capex de mantenimiento por acción (base de las
                # acciones del DCF): alimenta el contraste P/FCF normalizado.
                projection["info"]["normalized_fcf_per_share"] = (
                    latest["operating_cash_flow"] - latest["maintenance_capex"]
                ) / shares
        return apply_publication_blockers(
            _with_projection_labels(
            {
            "ticker": company.ticker,
            "model_type": company.valuation_model,
            "status": result_status,
            "publishable": publishable,
            "current_price": current_price,
            "bear_value": bear,
            "base_value": base,
            "bull_value": bull,
            "expected_value": expected,
            "margin_of_safety": margin_of_safety(expected, comparable_price),
            # A22: el peso del terminal >80 % solo vivia en clamp_notes de
            # la traza (ingles, invisible): la ficha no avisaba de que el
            # valor es casi todo perpetuidad (CHTR/PRM en prod: 87-93 %
            # con WACC 4,7-4,9 %, publicable). Viaja en warnings[], que es
            # lo que fair_value_service surface como «con avisos del
            # modelo» + detalle. >95 % ya bloquea publicacion.
            **(
                {
                    "warnings": [
                        *(
                            [
                                {
                                    "code": "wacc_estimated_input",
                                    "detail": (
                                        "El WACC es un input "
                                        + (
                                            "inferido documentado (base y fuentes declaradas)"
                                            if wacc_source == "inferred_input"
                                            else "declarado por analista con fuente"
                                        )
                                        + f" ({_pct_es(wacc)}), no una métrica calculada: "
                                        "la valoración se publica con ese supuesto a la vista."
                                    ),
                                }
                            ]
                            if wacc_source in {"inferred_input", "declared_input"}
                            else []
                        ),
                        *(
                            [
                                {
                                    "code": "terminal_value_dominates",
                                    "detail": (
                                        f"El valor terminal es el {_pct_es(terminal_share)} del valor "
                                        "de empresa: la proyeccion de 5 anos no manda en esta "
                                        "valoracion, manda la perpetuidad (WACC "
                                        f"{_pct_es(wacc)} frente a crecimiento terminal "
                                        f"{_pct_es(terminal)})."
                                    ),
                                }
                            ]
                            if terminal_share is not None and terminal_share > 0.80
                            else []
                        ),
                    ]
                }
                if (terminal_share is not None and terminal_share > 0.80)
                or wacc_source in {"inferred_input", "declared_input"}
                else {}
            ),
            "missing_inputs": [],
            "publication_blockers": publication_blockers,
            "adr_ratio": ratio,
            "value_per_share_basis": "ordinary_share",
            "listed_share_values": (
                {
                    "bear": bear * ratio if bear is not None else None,
                    "base": base * ratio if base is not None else None,
                    "bull": bull * ratio if bull is not None else None,
                    "expected": expected * ratio if expected is not None else None,
                }
                if ratio
                else None
            ),
            "scenario_notes": scenario_notes,
            "comparable_price_basis": "ordinary_share" if ratio else "listed_share",
            "reverse_dcf": reverse,
            "sensitivity": sensitivity,

            "moat": empty_moat_framework(
                company.company_type, company.factor_tags or [], company.special_risks or []
            ),
            "trace": {
                "method": company.valuation_model,
                "engine": self.key,
                "input_source": "financial_facts",
                "publishable": publishable,
                "status": result_status,
                "model_version": MODEL_VERSION,
                "revenue_base": revenue_base.trace(),
                "growth_source": growth_source,
                "growth_semantics": {
                    "observed_latest_revenue_growth": growth_fact,
                    "historical_revenue_cagr": (projection["info"] or {}).get("revenue_cagr_3y"),
                    "applied_stage1_revenue_growth": growth,
                    "applied_growth_basis": (
                        "cyclical_flat_terminal" if cyclical_applied else
                        (projection["info"] or {}).get("stage1_growth_basis", growth_source)
                    ),
                    "applied_growth_path": scenario_results["base"]["trace"]["inputs"].get("growth_path"),
                    "market_implied_revenue_growth": reverse.get("required_revenue_growth"),
                    "market_implied_method": (reverse.get("trace") or {}).get("method"),
                    "market_implied_is_forecast": False,
                    "same_projection_as_base": True,
                },
                **({"cyclical_midcycle": cyclical} if cyclical else {}),
                "growth_clamped_from": raw_growth if growth_after_clamp != raw_growth else None,
                "fcf_margin_source": "financial_facts",
                "fcf_margin_normalization": margin_normalization,
                "fcf_margin_clamped_from": raw_margin if margin_clamped else None,
                "wacc_source": wacc_source,
                "terminal_source": terminal_source,
                "inferred_inputs_ignored": dropped_inferred,
                "wacc": wacc,
                "wacc_policy": WACC_POLICY,
                "wacc_band": band.trace(),
                # Only a calculated CAPM is labelled traceable; a fallback
                # keeps its source and publication blocker.
                "wacc_capm": wacc_capm_rate if wacc_capm_source == "calculated_metric" else None,
                "wacc_capm_source": wacc_capm_source,
                "wacc_previous_policy_rate": wacc_capm_rate,
                "net_debt": net_debt,
                "minority_interest": minority_interest,
                "preferred_stock": preferred_stock,
                "equity_bridge": "EV - net_debt - minority_interest - preferred_stock",
                "adr_ratio": ratio,
                "comparable_price": comparable_price,
                "terminal_value_share": terminal_share,
                "clamp_notes": clamp_notes,
                "expected_value_raw": expected_raw,
                "scenario_notes": scenario_notes,
                "publication_blockers": publication_blockers,
                "scenario_style": "fact_anchored_sensitivity",
                **(
                    {"scenario_amplitude_history": own_history}
                    if own_history and any(own_history.values())
                    else {}
                ),
                "probability_method": "source_confidence_symmetric_tails",
                "evidence_confidence": evidence_confidence,
                "evidence_confidence_inputs": sorted(confidence_metrics),
                **(
                    {"evidence_confidence_missing": confidence_missing}
                    if confidence_missing
                    else {}
                ),
                "fact_ids": snapshot.fact_ids(),
                # Periodo VERDADERO de cada input: la base de ventas efectiva
                # puede ser TTM al ultimo trimestre (revenue_base); etiquetarla
                # con el FY ancla haria parecer anual un dato que es TTM.
                "periods": {
                    **snapshot.periods(),
                    **(
                        {"revenue": f"TTM-{revenue_base.period_end.isoformat()}"}
                        if revenue_base.basis == "ttm" and revenue_base.period_end is not None
                        else {}
                    ),
                },
                "snapshot": snapshot_trace(snapshot),
                "scenarios": scenario_results,
                "weighted": weighted["trace"],
                "reverse_dcf": reverse.get("trace") if reverse else None,
            },
            },
            projection=projection["info"] if plan.active else None,
            warning=warning,
            )
        )
