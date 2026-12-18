"""Valuation engine contracts and shared helpers."""

from __future__ import annotations

import logging
import math
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import CalculatedMetric, Company
from app.services.inferred_input_service import InferredInputService, pick_rate_pair
from app.valuation.adr_ratios import table_adr_ratio
from app.valuation.financial_snapshot import FinancialSnapshot, FinancialSnapshotBuilder
from app.valuation.guardrails import apply_valuation_guardrails
from app.valuation.margin_convention import guarded_margin_of_safety
from app.valuation.moat_framework import empty_moat_framework
from app.valuation.scenario_definitions import ScenarioDefinition

logger = logging.getLogger(__name__)

# v2: net_debt is a required DCF input (no longer coerced to zero debt), the
# FCF-margin clamp no longer flips the sign of a known-negative margin, the
# traceable WACC is preferred over the tag default, and the reverse DCF
# withholds its value when the price is out of bounds. Snapshots persisted
# under v1 were computed with a fabricated net_debt and are not comparable.
MODEL_VERSION = "valuation-engines-v2"

#: Fuentes de WACC con dato real detrás que sostienen una valoración
#: publicable (misma lista que el ancla de guardrails): métrica calculada
#: fechada, inferido documentado (base + URLs, revalidado al leerse) o
#: declarado por analista con fuente. ``tag_default`` es un supuesto por
#: etiquetas sin fuente: bloquea (``traceable_wacc``), porque la tasa que
#: decide el valor terminal no se puede trazar a ningún dato. Antes solo
#: ``calculated_metric`` publicaba: una empresa con WACC inferido desde
#: datos reales quedaba orientativa igual que una sin ningún dato, y casi
#: ninguna valoración salía publicable aunque la cifra fuese plausible.
PUBLISHABLE_WACC_SOURCES = frozenset(
    {"calculated_metric", "inferred_input", "declared_input"}
)


def wacc_source_is_publishable(wacc_source: str | None) -> bool:
    """¿La fuente del WACC sostiene publicación o es un supuesto sin dato?"""
    return wacc_source in PUBLISHABLE_WACC_SOURCES


def _cutoff_end_of_day(as_of: date) -> datetime:
    return datetime.combine(as_of, time.max, tzinfo=UTC)


def _traceable_wacc_metric(
    db: Session, company: Company, *, as_of: date | None = None
) -> CalculatedMetric | None:
    """Return the persisted, traceable WACC for this company, if any.

    ``metric_calculation_service`` / ``WaccInputService`` already compute a
    dated, sourced WACC (risk-free + ERP + beta + capital-structure weights).
    The valuation engines must prefer it over the tag-based policy default so
    the same company is not discounted at 10% and 6.2% depending on which
    module answers.

    ``calculated_metrics`` es TenantOwned pero la empresa es global: sin el
    predicado explícito, una sesión sin tenant (o un criteria perdido) leía
    el WACC más reciente de CUALQUIER tenant (sonda medida: 0,12 del tenant
    2 en vez del 0,07 propio). Segunda capa obligatoria según
    app/core/tenancy.py: con tenant en sesión el resultado es idéntico; sin
    tenant y auth obligatoria falla cerrado en vez de leer cruzado.
    """
    conditions = [
        CalculatedMetric.company_id == company.id,
        CalculatedMetric.metric == "wacc",
        CalculatedMetric.status == "ok",
        CalculatedMetric.value.is_not(None),
        *tenant_filters(db, CalculatedMetric),
    ]
    if as_of is not None:
        # Con cutoff, un WACC calculado DESPUES de esa fecha es lookahead.
        conditions.append(CalculatedMetric.created_at <= _cutoff_end_of_day(as_of))
    metric = db.scalar(
        select(CalculatedMetric)
        .where(*conditions)
        .order_by(
            CalculatedMetric.fiscal_year.desc().nullslast(),
            desc(CalculatedMetric.created_at),
        )
        .limit(1)
    )
    if metric is None or metric.value is None:
        return None
    # Persisted metrics can predate the calculator's stale-interest guard.
    # Revalidate their recorded operands at read time without writing a new
    # metric or borrowing current facts for an older calculation.
    trace = metric.calculation_trace or {}
    if trace.get("cost_of_debt_source") == "interest_expense_over_debt":
        from app.services.metric_calculation_service import MAX_INTEREST_DEBT_YEAR_GAP

        inputs = trace.get("inputs") or {}
        years = []
        for key in ("interest_expense", "total_debt"):
            operand = inputs.get(key) or {}
            period = str(operand.get("period") or "")
            if len(period) < 4 or not period[:4].isdigit():
                return None
            years.append(int(period[:4]))
        if abs(years[0] - years[1]) > MAX_INTEREST_DEBT_YEAR_GAP:
            return None
    value = float(metric.value)
    if not math.isfinite(value) or not 0.0 < value < 1.0:
        return None
    return metric


def traceable_wacc(db: Session, company: Company, *, as_of: date | None = None) -> float | None:
    """Return the persisted, traceable WACC for this company, if any."""
    metric = _traceable_wacc_metric(db, company, as_of=as_of)
    return None if metric is None else float(metric.value)


_KE_TRACE_KEYS = ("risk_free_rate", "beta", "equity_risk_premium", "country_risk_premium")


def traceable_cost_of_equity(
    db: Session, company: Company, *, as_of: date | None = None
) -> tuple[float, dict[str, Any]] | None:
    """CAPM cost of equity of the traceable WACC, with its inputs, or ``None``.

    Reads the ``cost_of_equity`` the standard WACC already computed from dated,
    sourced inputs (rf + beta * ERP + country premium). It only exists when
    that WACC passed every honesty gate (``_traceable_wacc_metric``), so a Ke
    never comes from a WACC the engines would refuse. An unparseable,
    non-finite or out-of-range value is treated as absent: nothing is clamped
    or substituted.
    """
    metric = _traceable_wacc_metric(db, company, as_of=as_of)
    if metric is None:
        return None
    trace = metric.calculation_trace or {}
    try:
        ke = float(trace.get("cost_of_equity"))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(ke) or not 0.0 < ke < 1.0:
        return None
    inputs = {key: trace.get(key) for key in _KE_TRACE_KEYS}
    inputs.update(metric_id=metric.id, fiscal_year=metric.fiscal_year, wacc=float(metric.value))
    return ke, inputs


def clamp_fcf_margin(margin: float, *, ceiling: float) -> tuple[float, bool]:
    """Clamp a known FCF margin without ever flipping its sign.

    A negative FCF margin is a *known fact* (the company burns cash), not a
    degenerate input, so it is preserved. Only the ceiling is applied.
    """
    clamped = min(margin, ceiling)
    return clamped, clamped != margin


# A fact's `shares_diluted` comes from the filing in ORDINARY shares while the
# quote is an ADR price. Dividing one by the other is an N-times error, so the
# ratio has to be explicit. It is encoded in factor_tags as "adr:N" (N ordinary
# shares per ADR) to avoid a schema change; a company tagged "adr" without a
# ratio is refused instead of being valued at the wrong multiple.
ADR_TAG_PREFIX = "adr:"


def adr_ratio(company: Company) -> float | None:
    """Ordinary shares represented by one ADR, or ``None`` if not applicable.

    Precedencia: la etiqueta ``adr:N`` de ``factor_tags`` y, si no la hay, la
    tabla citada de :mod:`app.valuation.adr_ratios` (BABA 8, TM 10, TSM 5...).
    Una etiqueta mal formada (``adr:0``, ``adr:x``) o dos ratios distintos
    devuelven None aunque la tabla tenga fila: un dato contradictorio no se
    tapa con la tabla.
    """
    ratios: set[float] = set()
    for tag in company.factor_tags or []:
        text = str(tag).strip().lower()
        if text.startswith(ADR_TAG_PREFIX):
            try:
                ratio = float(text[len(ADR_TAG_PREFIX):])
            except ValueError:
                return None
            if not math.isfinite(ratio) or ratio <= 0:
                return None
            ratios.add(ratio)
    if ratios:
        return next(iter(ratios)) if len(ratios) == 1 else None
    row = table_adr_ratio(company.ticker)
    return float(row.ordinary_per_adr) if row is not None else None


def is_adr_without_ratio(company: Company) -> bool:
    """True for any ADR marker (bare ``adr`` or ``adr:N``) with no usable ratio.

    A malformed ratio must refuse too: falling back to "no ratio" would let an
    ``adr:0`` slip through as if the company were not an ADR.
    """
    tags = {str(tag).strip().lower() for tag in (company.factor_tags or [])}
    is_adr = "adr" in tags or any(tag.startswith(ADR_TAG_PREFIX) for tag in tags)
    return is_adr and adr_ratio(company) is None


def adr_comparable_price(
    company: Company, current_price: float | None
) -> tuple[float | None, float | None]:
    """Return ``(comparable_price, ratio)`` for ADR-aware price comparison.

    ``comparable_price`` is the price per ordinary share (``current_price / ratio``)
    when the company is an ADR with a usable ratio, otherwise ``current_price``.
    """
    ratio = adr_ratio(company)
    if ratio and current_price:
        return current_price / ratio, ratio
    return current_price, ratio


@dataclass
class ValuationContext:
    db: Session
    company: Company
    snapshot: FinancialSnapshot
    current_price: float | None
    engine_key: str
    # Cutoff point-in-time (None = vigente). Los inputs con marca de tiempo
    # (WACC trazable) solo cuentan si existian a esa fecha.
    as_of: date | None = None
    # Fecha del precio del modelo: los splits posteriores no cuentan al poner
    # acciones y magnitudes por accion en la base del precio.
    price_as_of: date | None = None

    @property
    def split_cutoff(self) -> date | None:
        return self.price_as_of or self.as_of


# Veredicto propio para margen FCF reportado negativo (decision 7-dic-2026):
# la quema de caja es un hecho con dato y fuente, no un hueco de cobertura.
QUEMA_DE_CAJA = "quema_de_caja"


def insufficient_result(
    *,
    ticker: str,
    model_type: str,
    engine_key: str,
    current_price: float | None,
    missing_inputs: list[str],
    reason: str,
    snapshot: FinancialSnapshot | None = None,
    extra_trace: dict | None = None,
    status: str = "insufficient_data",
    input_source: str = "insufficient_data",
) -> dict:
    # input_source declara el origen real de las entradas: un veredicto con
    # dato reportado (quema_de_caja) dice "financial_facts", no "insufficient_data".
    trace: dict[str, Any] = {
        "method": model_type,
        "engine": engine_key,
        "input_source": input_source,
        "publishable": False,
        "status": status,
        "missing_inputs": missing_inputs,
        "reason": reason,
        "model_version": MODEL_VERSION,
        "fact_ids": snapshot.fact_ids() if snapshot else {},
        "periods": snapshot.periods() if snapshot else {},
        "snapshot": {
            **(snapshot_trace(snapshot) if snapshot else {
                "as_of": None,
                "income_statement": None,
                "balance_sheet": None,
                "shares": None,
                "warnings": [],
            }),
            "excluded_inputs": list(snapshot.excluded_present) if snapshot else [],
        },
    }
    if extra_trace:
        trace.update(extra_trace)

    return {
        "ticker": ticker,
        "model_type": model_type,
        "status": status,
        "publishable": False,
        "current_price": current_price,
        "bear_value": None,
        "base_value": None,
        "bull_value": None,
        "expected_value": None,
        "margin_of_safety": None,
        "missing_inputs": missing_inputs,
        "excluded_inputs": list(snapshot.excluded_present) if snapshot else [],
        "reverse_dcf": {},
        "sensitivity": {"rows": []},
        "trace": trace,
        "moat": empty_moat_framework(
            # company fields filled by caller via extra if needed
            "",
            [],
            [],
        ),
    }


NET_DEBT_REQUIRED_REASON = (
    "net_debt is required for the equity bridge (EV - net debt) and "
    "must not be assumed to be zero."
)


def insufficient_with_moat(
    company: Company,
    *,
    engine_key: str,
    current_price: float | None,
    missing: list[str],
    reason: str,
    snapshot: FinancialSnapshot | None = None,
    extra_trace: dict | None = None,
    status: str = "insufficient_data",
    input_source: str = "insufficient_data",
) -> dict:
    """``insufficient_result`` con el marco de moat vacio adjunto.

    Patron compartido por todos los motores: una insuficiencia honesta sigue
    publicando la ficha de moat (vacia) para que la UI no tenga un caso
    especial. Antes cada motor repetia el bloque; ahora vive aqui.
    """
    result = insufficient_result(
        ticker=company.ticker,
        model_type=company.valuation_model,
        engine_key=engine_key,
        current_price=current_price,
        missing_inputs=missing,
        reason=reason,
        snapshot=snapshot,
        extra_trace=extra_trace,
        status=status,
        input_source=input_source,
    )
    result["moat"] = empty_moat_framework(
        company.company_type,
        company.factor_tags or [],
        company.special_risks or [],
    )
    return result


def insufficient_from_context(
    context: ValuationContext,
    *,
    missing: list[str],
    reason: str,
    extra_trace: dict | None = None,
    status: str = "insufficient_data",
    input_source: str = "insufficient_data",
) -> dict:
    """Atajo de :func:`insufficient_with_moat` para motores con ``ValuationContext``."""
    return insufficient_with_moat(
        context.company,
        engine_key=context.engine_key,
        current_price=context.current_price,
        missing=missing,
        reason=reason,
        snapshot=context.snapshot,
        extra_trace=extra_trace,
        status=status,
        input_source=input_source,
    )


WACC_ABOVE_TERMINAL_GROWTH = "wacc_above_terminal_growth"


def wacc_terminal_growth_reason(wacc: float | None, terminal: float | None) -> str:
    """Motivo en castellano (con las cifras cuando se conocen)."""
    if wacc is None or terminal is None:
        detail = "El WACC no supera el crecimiento terminal"
    else:
        detail = (
            f"El WACC ({wacc * 100:.2f} %) no supera el crecimiento terminal "
            f"({terminal * 100:.2f} %)"
        )
    return (
        f"{detail}: el valor terminal (Gordon) no está definido y el DCF no es "
        "válido con estos datos. No se recortan el WACC ni la g; la valoración "
        "sigue por los demás caminos."
    )


def wacc_not_above_terminal_result(
    context: ValuationContext,
    *,
    wacc: float | None,
    terminal: float | None,
    wacc_source: str | None = None,
    terminal_source: str | None = None,
) -> dict | None:
    """``insufficient_data`` explicado si WACC <= g; ``None`` si el par es válido.

    WACC <= g es una condición de los datos (una empresa muy apalancada con
    WACC calculado bajo), no un error de programa: el camino DCF se declara
    no válido en vez de dejar escapar el ``ValueError`` de la función pura,
    que tumbaba la valoración y la tesis enteras (CHTR, 3 y 4-nov-2026).
    """
    if wacc is not None and terminal is not None and wacc > terminal:
        return None
    return insufficient_from_context(
        context,
        missing=[WACC_ABOVE_TERMINAL_GROWTH],
        reason=wacc_terminal_growth_reason(wacc, terminal),
        extra_trace={
            "wacc": wacc,
            "wacc_source": wacc_source,
            "terminal_growth": terminal,
            "terminal_growth_source": terminal_source,
        },
    )


def snapshot_trace(snapshot: FinancialSnapshot) -> dict:
    """Corte del snapshot usado en la valoracion, para la traza del resultado.

    Los cinco motores incluian este sub-dict a mano en su traza; una sola
    fuente para que el formato del corte no derive entre motores.
    """
    return {
        "as_of": snapshot.as_of_period,
        "income_statement": snapshot.income_statement,
        "balance_sheet": snapshot.balance_sheet,
        "shares": snapshot.shares_period,
        "warnings": snapshot.warnings,
        # Piezas del puente resueltas cruzando fuentes, con su etiqueta
        # (confirmado / una sola fuente no oficial / discrepancia). Solo si
        # las hay: la traza de siempre no cambia.
        **(
            {"bridge_provenance": dict(snapshot.bridge_provenance)}
            if getattr(snapshot, "bridge_provenance", None)
            else {}
        ),
        # Cruce de fuentes de los inputs presentes (confirmado / discrepancia).
        **(
            {"source_checks": dict(snapshot.source_checks)}
            if getattr(snapshot, "source_checks", None)
            else {}
        ),
        # Media diluida del ejercicio cuando las acciones son de un informe
        # posterior (10-Q): las dos cifras quedan en la traza.
        **(
            {"shares_fiscal_year": dict(snapshot.shares_fiscal_year or {})}
            if getattr(snapshot, "shares_fiscal_year", None)
            else {}
        ),
        # Recuento de acciones declarado en miles/millones y corregido, con
        # la referencia del contraste. Solo si lo hay.
        **(
            {"share_scale": dict(snapshot.share_scale)}
            if getattr(snapshot, "share_scale", None)
            else {}
        ),
    }


def scenario_definition_trace(scenario: ScenarioDefinition) -> dict:
    """La definicion de un escenario tal como viaja en la traza (comun a los DCF)."""
    return {
        "name": scenario.name,
        "probability": scenario.probability,
        "drivers": scenario.drivers,
        "description": scenario.description,
        "assumptions": scenario.assumptions,
    }


class ValuationEngine(ABC):
    key: str = "base"

    @abstractmethod
    def value(self, context: ValuationContext) -> dict:
        raise NotImplementedError

    def currency_input_units(self, context: ValuationContext) -> list[str | None]:
        """Unidades de los hechos monetarios que el motor lee FUERA del snapshot.

        El filtro de divisa del servicio solo ve el snapshot. Un motor que valora
        con otros hechos (NAV publicado, segmentos) los declara aqui para que el
        precio se convierta a su divisa, o la valoracion se bloquee si no hay
        tipo de cambio.
        """
        return []

    def build_context(
        self,
        db: Session,
        company: Company,
        current_price: float | None,
        as_of: date | None = None,
        *,
        price_as_of: date | None = None,
    ) -> ValuationContext:
        # El corte viaja al snapshot: solo hechos publicados (filed) hasta
        # as_of entran en la valoracion (V1). Sin as_of, comportamiento actual.
        # price_as_of: fecha del precio, para poner las acciones en su base.
        snapshot = FinancialSnapshotBuilder().build(
            db, company, as_of=as_of, price_as_of=price_as_of
        )
        return ValuationContext(
            db=db,
            company=company,
            snapshot=snapshot,
            current_price=current_price,
            engine_key=self.key,
            as_of=as_of,
            price_as_of=price_as_of,
        )


def context_split_cutoff(context: Any) -> date | None:
    """Fecha del precio (o del as_of) de un contexto; None = hoy.

    Tolera contextos duck-typed (tests, llamadas directas a un motor)."""
    return getattr(context, "price_as_of", None) or getattr(context, "as_of", None)


def default_growth(company: Company) -> float:
    """Crecimiento de ingresos por defecto cuando el snapshot no trae ``revenue_growth``.

    Supuesto por tags: pre-FCF/speculative 20%, software/IA 10%,
    commodities 4%, resto 7%. El motor lo acota a [-15%, +45%]
    (+60% en pre-revenue).
    """
    tags = company.factor_tags or []
    if "pre_fcf" in tags or "speculative" in tags:
        return 0.20
    if "software" in tags or "ai" in tags:
        return 0.10
    if "commodities" in tags:
        return 0.04
    return 0.07


def default_wacc(company: Company) -> float:
    """WACC por defecto (fuente ``tag_default`` en el trace).

    Supuesto por tags: pre-FCF/speculative 13%, commodities/china 11%,
    quality 8.5%, resto 10%. El DCF exige ``WACC > crecimiento terminal``;
    los escenarios lo mueven +2pp (bear) / −1pp (bull, con suelo).
    """
    tags = company.factor_tags or []
    if "pre_fcf" in tags or "speculative" in tags:
        return 0.13
    if "commodities" in tags or "china" in tags:
        return 0.11
    if "quality" in tags:
        return 0.085
    return 0.10


def default_terminal_growth(company: Company) -> float:
    """Crecimiento terminal por defecto (Gordon en el valor terminal).

    Supuesto por tags: commodities 1.5%, pre-FCF/speculative 2.5%,
    resto 3%. Fijo en los tres escenarios; el DCF lo valida con
    ``WACC > terminal``.
    """
    tags = company.factor_tags or []
    if "commodities" in tags:
        return 0.015
    if "pre_fcf" in tags or "speculative" in tags:
        return 0.025
    return 0.03


def margin_of_safety(expected_value: float | None, current_price: float | None) -> float | None:
    """Margen de seguridad estándar: (V − P) / V.

    Es el descuento del precio sobre el valor estimado (Graham, *The
    Intelligent Investor*, cap. 20; Klarman, *Margin of Safety*). No es el
    potencial de revalorización V/P − 1, que la versión anterior calculaba
    con el mismo nombre: con V = 130 y P = 100, el margen es 23,1 % y el
    potencial 30 %. El signo coincide en los dos (V > P ⇔ margen > 0), así
    que el veredicto atractivo/caro no cambia de lado. Sin cifras comparables
    o fuera de 0,2x–5x el porcentaje es None (N/D); el valor no se recorta.
    """
    return guarded_margin_of_safety(expected_value, current_price)[0]


def upside_from_margin_of_safety(margin: float) -> float:
    """Potencial V/P − 1 equivalente a un margen (V − P)/V: 1/(1 − m) − 1."""
    return 1 / (1 - margin) - 1


def margin_of_safety_from_upside(upside: float) -> float:
    """Margen (V − P)/V equivalente a un potencial V/P − 1: 1 − 1/(1 + u)."""
    return 1 - 1 / (1 + upside)


def margin_of_safety_reference(valuation: dict[str, Any]) -> tuple[str, float] | None:
    """Valor contra el que se calculo ``margin_of_safety`` y su etiqueta.

    Todos los motores calculan MoS = (valor esperado − precio) / valor
    esperado. Un texto que lo presente «respecto al escenario base» con un MoS
    de valor esperado muestra una cifra que no sale de los numeros citados
    (MSFT con base 309,10 y precio 529,05: el margen respecto a la base es
    (309,10 − 529,05)/309,10 = −71,2 %, no el del valor esperado). Sin valor
    esperado (valoraciones parciales) se cae al escenario base, como antes.
    """
    expected = valuation.get("expected_value")
    if isinstance(expected, (int, float)):
        return "valor esperado", float(expected)
    base = valuation.get("base_value")
    if isinstance(base, (int, float)):
        return "escenario base", float(base)
    return None


_SCENARIO_LABEL_ES = {"bear": "bajista", "base": "base", "bull": "alcista"}


def num_es(value: float, digits: int = 2) -> str:
    """Cifra en formato español (coma decimal), sin notación científica."""
    return f"{value:.{digits}f}".replace(".", ",")


def scenario_value_or_nd(
    name: str, value: float | None, *, cause: str | None = None
) -> tuple[float | None, str | None]:
    """(valor a publicar, nota) con la convención d2656966: un valor por acción
    <= 0 no es una valoración publicable (igual que un P/E negativo no es un
    múltiplo): el escenario sale N/D con explicación, nunca cifra negativa.

    El bruto debe seguir ponderando el esperado: excluirlo lo inflaría y
    rompería el orden bear <= base."""
    if value is not None and value > 0:
        return value, None
    label = _SCENARIO_LABEL_ES.get(name, name)
    if value is None:
        return None, f"Escenario {label}: el modelo no produjo un valor por acción calculable: N/D."
    detail = f" {cause}" if cause else " Con los supuestos de este escenario"
    return None, (
        f"Escenario {label}:{detail} el valor por acción sale {num_es(value)}. "
        "Una cifra negativa no es una valoración publicable: N/D. "
        "El valor esperado sí la tiene en cuenta."
    )


def expected_value_or_nd(expected_raw: float) -> tuple[float | None, str | None]:
    """Mismo criterio para el esperado ponderado: <= 0 es N/D explicado."""
    if expected_raw > 0:
        return expected_raw, None
    return None, (
        "El valor esperado (ponderado por probabilidad) sale "
        f"{num_es(expected_raw)} con estos supuestos: N/D, no se publica una cifra negativa."
    )


def normalize_scenario_display(
    scenario_values: dict[str, float | None],
    *,
    causes: dict[str, str] | None = None,
    scenario_traces: dict | None = None,
) -> tuple[dict[str, float | None], dict[str, str]]:
    """(valores a publicar, notas N/D) para bear/base/bull.

    ``scenario_values`` conserva los brutos (el esperado se pondera con ellos).
    Si se pasan ``scenario_traces`` (dicts por escenario con ``value_per_share``),
    el bruto se mueve a ``value_per_share_raw`` y la nota a ``value_note``."""
    display: dict[str, float | None] = {}
    notes: dict[str, str] = {}
    for name, raw in scenario_values.items():
        display[name], note = scenario_value_or_nd(
            name, raw, cause=(causes or {}).get(name)
        )
        if note is None:
            continue
        notes[name] = note
        if scenario_traces is not None and name in scenario_traces:
            scenario_traces[name]["value_per_share_raw"] = raw
            scenario_traces[name]["value_per_share"] = None
            scenario_traces[name]["value_note"] = note
    return display, notes


def negative_scenario_nd_enabled() -> bool:
    from app.core.config import get_settings

    return bool(getattr(get_settings(), "valuation_negative_scenario_nd_enabled", False))


def normalize_negative_scenarios(
    result: dict[str, Any], *, enabled: bool | None = None
) -> dict[str, Any]:
    """Convencion d2656966 en el punto comun de salida de los motores.

    standard_dcf y la convergencia pre-revenue ya salen N/D, pero las rutas
    ordinaria/especulativa de pre_revenue (ASTS), SOTP y multiplos relativos
    publicaban bear/base/bull/esperado negativos como cifra y margen de
    seguridad calculado sobre ellos. Tras flag apagado no se toca nada.
    Encendido: escenario <= 0 -> N/D con nota (el bruto queda en la nota y
    en ``trace.raw_scenario_values``), esperado <= 0 -> N/D, y un esperado
    positivo sostenido solo por el alcista (base <= 0) -> N/D, mismo
    criterio que standard_dcf. Sin esperado publicable no hay margen.
    """
    if enabled is None:
        enabled = negative_scenario_nd_enabled()
    if not enabled:
        return result
    raw = {
        name: result.get(f"{name}_value")
        for name in ("bear", "base", "bull", "expected")
    }
    if not any(isinstance(v, (int, float)) and v <= 0 for v in raw.values()):
        return result
    notes = dict(result.get("scenario_notes") or {})
    for name in ("bear", "base", "bull"):
        value = raw[name]
        if isinstance(value, (int, float)) and value <= 0:
            result[f"{name}_value"] = None
            notes.setdefault(name, scenario_value_or_nd(name, float(value))[1])
    expected = raw["expected"]
    if isinstance(expected, (int, float)) and expected <= 0:
        result["expected_value"] = None
        notes.setdefault("expected", expected_value_or_nd(float(expected))[1])
    elif (
        isinstance(expected, (int, float))
        and isinstance(raw["base"], (int, float))
        and raw["base"] <= 0
    ):
        result["expected_value"] = None
        notes.setdefault(
            "expected",
            "Valor esperado N/D: equity negativo en escenario base "
            f"(valor por acción {num_es(float(raw['base']))}); el esperado solo "
            "lo sostendría el escenario alcista, no se publica ni se calcula "
            "margen de seguridad.",
        )
    if result.get("expected_value") is None:
        result["margin_of_safety"] = None
        result["publishable"] = False
        if result.get("status") == "ok":
            result["status"] = "partial"
    listed = result.get("listed_share_values")
    if isinstance(listed, dict):
        result["listed_share_values"] = {
            key: (value if isinstance(value, (int, float)) and value > 0 else None)
            if key != "expected" or result.get("expected_value") is not None
            else None
            for key, value in listed.items()
        }
    result["scenario_notes"] = notes
    trace = result.get("trace")
    if isinstance(trace, dict):
        trace["raw_scenario_values"] = raw
        trace["scenario_notes"] = notes
        trace["publishable"] = result.get("publishable")
        trace["status"] = result.get("status")
    return result


def apply_publication_blockers(result: dict[str, Any]) -> dict[str, Any]:
    """A valuation with publication blockers is not a publishable valuation.

    The engines already compute their blockers, but until now they only
    *reported* them: a DCF discounted at a tag-default WACC carried
    ``traceable_wacc`` in its trace and was still published as a final
    valuation, so the one input that decides the discount rate was an
    assumption nobody could trace back to a dated source. The numbers stay in
    the result, because an orientation with its assumptions named is worth more
    than a refusal; what changes is the label, which is the part every consumer
    (thesis, red team, snapshot, persistence) treats as "this is final".
    """
    result = normalize_negative_scenarios(result)
    # Guardarraíles de valoración (auditoría 2026-12-14): probabilidades
    # que suman 100 al mostrarse, bajista por encima del precio declarado
    # y potencial > +100 % sin evidencia fuerte bloqueado. Va aquí, el
    # punto común de salida, para que ningún motor se lo salte.
    result = apply_valuation_guardrails(result)
    blockers = [
        str(item).strip()
        for item in (result.get("publication_blockers") or [])
        if str(item).strip()
    ]
    if not blockers:
        return result
    result["publication_blockers"] = blockers
    if result.get("publishable"):
        result["publishable"] = False
        if result.get("status") == "ok":
            result["status"] = "partial"
    trace = result.get("trace")
    if isinstance(trace, dict):
        trace["publishable"] = result.get("publishable")
        trace["status"] = result.get("status")
        trace["publication_blockers"] = blockers
        trace.setdefault(
            "notice",
            "Valuation computed on inputs that are not traceable to a dated "
            "source; the numbers are an orientation, not a final valuation.",
        )
    return result


def _declared_rate(db, company_id: int, input_key: str, *, as_of: date | None = None) -> float | None:
    """Tasa de un input declarado por analista (estimado con fuente).

    Es un fallback DESPUÉS de CalculatedMetric e InferredInput y ANTES del
    supuesto por tags. Solo acepta ``method='analyst'`` validado; el valor va
    en decimal y las filas posteriores a ``as_of`` no entran (sin lookahead).
    """
    info = getattr(db, "info", {}) or {}
    tenant_id = info.get("tenant_id") if isinstance(info, dict) else None
    if type(tenant_id) is not int or tenant_id <= 0:
        return None
    try:
        from app.services.declared_input_service import DeclaredInputService

        service = DeclaredInputService()
        row = service.current(
            db, company_id=company_id, tenant_id=tenant_id, keys=[input_key]
        ).get((input_key, ""))
        if row is None or row.method != "analyst" or not service.row_is_valid(row):
            return None
        if as_of is not None and row.as_of is not None and row.as_of > as_of:
            return None
        value = float(row.base)
    except Exception as exc:  # noqa: BLE001 - un input opcional nunca rompe las tasas
        logger.warning(
            "input declarado %s ilegible para company_id=%s (%s); se usa el supuesto por defecto",
            input_key, company_id, type(exc).__name__,
        )
        return None
    unit = str(getattr(row, "unit", "") or "").lower()
    if unit in {"percent", "%", "pct"} or "percent" in unit or abs(value) > 1.5:
        value = value / 100.0
    return value if math.isfinite(value) else None


def resolve_rates(db, company, *, as_of: date | None = None) -> tuple[float, str, float, str, list[str]]:
    """(wacc, wacc_source, terminal, terminal_source, inferidos_descartados).

    Prioridad: CalculatedMetric trazable > InferredInput (base + URLs) >
    input declarado por analista (estimado con fuente) > tags. Un par que no
    deje spread minimo wacc - g descarta el estimado (nunca llega a run_dcf,
    que lanzaria ValueError). ``db=None`` solo en unit tests.
    """
    wacc_default = default_wacc(company)
    terminal_default = default_terminal_growth(company)
    if db is None:
        return wacc_default, "tag_default", terminal_default, "tag_default", []
    service = InferredInputService()
    traceable = traceable_wacc(db, company, as_of=as_of)
    inferred_w = service.latest_valid(db, company.id, "wacc", as_of=as_of) if traceable is None else None
    inferred_g = service.latest_valid(db, company.id, "terminal_growth", as_of=as_of)
    declared_w = (
        _declared_rate(db, company.id, "wacc", as_of=as_of)
        if traceable is None and inferred_w is None
        else None
    )
    declared_g = (
        _declared_rate(db, company.id, "terminal_growth", as_of=as_of)
        if inferred_g is None
        else None
    )
    if traceable is not None:
        wacc, wacc_source = traceable, "calculated_metric"
    elif inferred_w is not None:
        wacc, wacc_source = float(inferred_w.value), "inferred_input"
    elif declared_w is not None:
        wacc, wacc_source = declared_w, "declared_input"
    else:
        wacc, wacc_source = wacc_default, "tag_default"
    if inferred_g is not None:
        terminal, terminal_source = float(inferred_g.value), "inferred_input"
    elif declared_g is not None:
        terminal, terminal_source = declared_g, "declared_input"
    else:
        terminal, terminal_source = terminal_default, "tag_default"
    wacc, terminal, dropped = pick_rate_pair(
        wacc=wacc,
        wacc_inferred=wacc_source in {"inferred_input", "declared_input"},
        terminal=terminal,
        terminal_inferred=terminal_source in {"inferred_input", "declared_input"},
        default_wacc_value=wacc_default,
        default_terminal_value=terminal_default,
    )
    if "wacc" in dropped:
        wacc_source = "tag_default"
    if "terminal_growth" in dropped:
        terminal_source = "tag_default"
    return wacc, wacc_source, terminal, terminal_source, dropped
