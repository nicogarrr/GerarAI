"""Dedicated fact-driven valuation engines for financials and REITs.

Anclaje temporal: el balance (tangible book / book value / NOI del ejercicio) es
el *ancla* del motor, y el resto de magnitudes de estados financieros se resuelven
en ese mismo ejercicio. Una entrada que sólo existe en otro año se declara
ausente en vez de mezclarse: ``book_per_share`` con acciones de otro ejercicio no
es un dato, es un cociente entre dos fechas, y un P/B justificado construido
sobre un ROE de dos años con el libro de otro aplica un flujo de retorno a un
stock que ese retorno no midió. El ancla y los periodos excluidos por
desalineación viajan en el trace para que la negativa sea auditable.

``cost_of_equity`` y ``cap_rate`` son observaciones de mercado, no cifras de
estados financieros: no son stocks ni flujos de un ejercicio, así que se toman
en su último periodo y su periodo viaja en el trace en lugar de forzarlos al
año del balance.

Supuestos por motor (todos con inputs 100% de FinancialFact, sin bootstrap):

- BankValuationEngine: modelo de price-to-book justificado ``P/B = (ROE - g) /
  (CoE - g)`` con P/B acotado a [0.25, 3.0]. Supuestos: ``book_per_share`` =
  tangible book / acciones diluidas del mismo ejercicio; ``g`` = crecimiento del
  tangible book **declarado** o, si falta, derivado del tangible book del
  ejercicio anterior (igual que el ROTE: beneficio del ejercicio / tangible
  book medio), siempre etiquetado «calculado» y solo con ancla anual; sin
  ninguna de las dos vías el motor se niega, porque un ``g = 0`` inventado
  mueve el P/B hasta un 36%. Guardas de cordura: tangible book y acciones
  positivos y finitos, ROTE en [-100 %, 100 %], CoE en (0, 30 %] y ``g`` en
  [-25 %, CoE): fuera de ahí (p. ej. tasas guardadas en %: 14 en vez de 0,14)
  no se publica un P/B de aspecto plausible construido sobre otra escala.
  Escenarios bear/base/bull mueven ROE ±(2.5-3pp), CoE ∓(1-1.5pp) y
  g ∓1pp/+0.5pp. Sensibilidad: tabla de 3 filas variando CoE
  (-1pp / base / +1.5pp).
- InsurerValuationEngine: mismo P/B justificado multiplicado por un factor de
  calidad de suscripción ``clamp(1 + (1 - combined_ratio) * 2, 0.75, 1.25)``,
  con las mismas reglas de anclaje y de ``g`` declarado o derivado. Supuestos: ROE, CoE y
  combined ratio de facts; escenarios mueven ROE ±(2-2.5pp), CoE ∓(1-1.5pp) y
  combined ratio ±(2.5-3pp). Sensibilidad: tabla de 3 filas variando CoE.
- ReitValuationEngine: NAV directo ``(NOI / cap_rate - net_debt) / acciones``.
  Supuestos: cap rate de mercado de facts (debe ser > 0); NOI, net debt y
  acciones del mismo ejercicio; escenarios mueven NOI ×(0.94/1.0/1.06) y cap
  rate ∓(50-75bp). Sensibilidad: tabla de 3 filas variando cap rate
  (-50bp / base / +75bp).

Probabilidades: ``source_confidence_symmetric_tails`` — peso base de la
confianza media de los facts de origen y colas bear/bull simétricas; el
nivel de cada motor ya está en el valor de sus escenarios.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from sqlalchemy import desc, select

from app.models import FinancialFact
from app.valuation.call_cache import cached
from app.valuation.engines.base import (
    MODEL_VERSION,
    ValuationContext,
    ValuationEngine,
    adr_ratio,
    context_split_cutoff,
    insufficient_result,
    is_adr_without_ratio,
    margin_of_safety,
)
from app.valuation.fact_reference import fact_confidence, share_count_value, usable_fact
from app.valuation.moat_framework import empty_moat_framework

# Nombre de la regla de coherencia temporal, para que el trace diga qué se
# aplicó en vez de dejar que el lector lo infiera del resultado.
ANCHOR_POLICY = "statement_metrics_share_one_fiscal_period"
# Periodos alternativos de un input excluido que se exponen en el trace:
# los suficientes para diagnosticar una ingesta desalineada sin inflarlo.
MAX_EXPOSED_PERIODS = 3


@dataclass(frozen=True)
class SourcedValue:
    value: float
    fact_id: int | None
    period: str
    confidence: float
    source_type: str = "financial_facts"
    is_reported: bool = True
    # Entrada calculada por el motor (p. ej. CoE por CAPM): su ficha
    # etiquetada viaja a ``estimated_inputs``.
    estimate: dict | None = None


@dataclass(frozen=True)
class PeriodAnchor:
    """Ejercicio que da nombre a la valoración de un motor.

    Es el balance: un *stock* medido en una fecha. Sólo él puede arbitrar el
    snapshot, porque el resto de magnitudes (acciones, ROE, growth, combined
    ratio, net debt) no significan nada por separado del periodo que comparten
    con él. El libro es un instant y el ROE un ratio de flujo: multiplicarlos
    sólo es legítimo si el flujo termina en la fecha del instant.
    """

    metric: str
    fact_id: int
    period: str
    fiscal_year: int | None
    fiscal_quarter: str | None

    def as_trace(self) -> dict:
        return {
            "metric": self.metric,
            "fact_id": self.fact_id,
            "period": self.period,
            "fiscal_year": self.fiscal_year,
            "fiscal_quarter": self.fiscal_quarter,
        }


@dataclass(frozen=True)
class ResolvedInputs:
    values: dict[str, SourcedValue | None]
    anchor: PeriodAnchor | None
    dropped: dict[str, list[dict]]
    market_rates: dict[str, dict]

    def as_trace(self) -> dict:
        return {
            "period_anchor_policy": ANCHOR_POLICY,
            "period_anchor": self.anchor.as_trace() if self.anchor else None,
            "inputs_excluded_out_of_anchor_period": self.dropped,
            "market_rates_not_period_anchored": self.market_rates,
        }


def _period_kind(fact: FinancialFact) -> str:
    """``FY`` / ``Q`` / ``TTM``: un anual no es intercambiable con un trimestre."""
    text = (fact.period or "").upper()
    if "TTM" in text:
        return "TTM"
    quarter = (fact.fiscal_quarter or "").upper()
    if quarter and quarter not in {"FY", "ANNUAL"}:
        return "Q"
    if text.startswith("Q") or any(token in text for token in ("Q1", "Q2", "Q3", "Q4")):
        return "Q"
    return "FY"


def _normalized_quarter(fact: FinancialFact) -> str | None:
    quarter = (fact.fiscal_quarter or "").strip().upper()
    if quarter in {"Q1", "Q2", "Q3", "Q4"}:
        return quarter
    if quarter and quarter not in {"FY", "ANNUAL"}:
        return quarter
    text = (fact.period or "").upper()
    for token in ("Q1", "Q2", "Q3", "Q4"):
        if token in text:
            return token
    return None


def _same_anchor_period(anchor: FinancialFact, candidate: FinancialFact) -> bool:
    """True si ``candidate`` mide lo mismo que el ancla, en el mismo ejercicio y trimestre."""
    kind = _period_kind(anchor)
    if kind != _period_kind(candidate):
        return False
    if kind == "Q":
        aq = _normalized_quarter(anchor)
        cq = _normalized_quarter(candidate)
        if aq is not None and cq is not None and aq != cq:
            return False
        if (aq is None) != (cq is None):
            return False
    if anchor.fiscal_year is not None and candidate.fiscal_year is not None:
        return candidate.fiscal_year == anchor.fiscal_year
    return (anchor.period or "").upper() == (candidate.period or "").upper()


def _sourced(fact: FinancialFact | None) -> SourcedValue | None:
    if fact is None:
        return None
    return SourcedValue(
        float(fact.value), fact.id, fact.period, fact_confidence(fact),
        source_type=fact.source_type or "", is_reported=bool(fact.is_reported),
    )


def _fact_trace(fact: FinancialFact) -> dict:
    return {
        "fact_id": fact.id,
        "metric": fact.metric,
        "period": fact.period,
        "fiscal_year": fact.fiscal_year,
        "fiscal_quarter": fact.fiscal_quarter,
    }


def _resolve_inputs(
    context: ValuationContext,
    *,
    anchor_metrics: tuple[str, ...],
    inputs: dict[str, tuple[str, ...]],
    market_rates: tuple[str, ...] = (),
) -> ResolvedInputs:
    """Resuelve el snapshot completo del motor en una consulta y lo ancla a un periodo.

    Antes cada motor hacía cinco ``_latest`` independientes, y cada uno devolvía la
    fila más reciente *entre todos sus alias*: tangible book de FY2024 con
    acciones de FY2025 (tras una recompra) salía como ``book_per_share`` legítimo,
    y el alias de ROE podía traer el retorno de un año aplicado al libro de otro.
    El resultado era ``status="ok"``, ``publishable=True`` y
    ``missing_inputs=[]``: un número sin ninguna señal de estar mezclado.

    Aquí el conjunto se resuelve de una vez, el ancla es el último balance
    disponible y cada entrada se busca **en ese ejercicio**: si no existe ahí se
    devuelve ``None`` y el motor cae en el ``insufficient_result`` que ya
    existía, declarando el input como ausente en vez de sustituirlo por el dato
    de otro año. Los periodos encontrados y descartados se exponen en el trace.

    ``market_rates`` son observaciones de mercado (coste de equity, cap rate):
    no son stocks ni flujos de un ejercicio, así que se toman en su último
    periodo y su periodo se expone en el trace en vez de anclarlas al balance.
    """
    aliases = {alias for group in inputs.values() for alias in group} | set(anchor_metrics)
    conditions = [
        FinancialFact.company_id == context.company.id,
        FinancialFact.metric.in_(sorted(aliases)),
    ]
    if context.as_of is not None:
        # Misma regla punto-en-el-tiempo que el snapshot y _latest_usable: un
        # hecho presentado después de as_of no existía en esa foto.
        conditions.append(FinancialFact.filed <= context.as_of)
    as_of_key = context.as_of.isoformat() if context.as_of is not None else None
    # Misma consulta repetida dentro de una valoracion (medido 9x por llamada):
    # cache acotada a la llamada (app/valuation/call_cache.py).
    rows = cached(
        context.db,
        "sector_alias_rows",
        (context.company.id, tuple(sorted(aliases)), as_of_key),
        lambda: [
            row
            for row in context.db.scalars(
                select(FinancialFact)
                .where(*conditions)
                .order_by(
                    FinancialFact.fiscal_year.desc().nullslast(),
                    desc(FinancialFact.created_at),
                )
            ).all()
            # Misma frontera que el snapshot: un hecho en cuarentena (p. ej.
            # acciones derivadas de un BPA ESEF en conflicto de escala) no es un
            # input del ejercicio; es ausente y el motor cae en insufficient.
            if usable_fact(row)
        ],
    )
    anchor_row = next((row for row in rows if row.metric in anchor_metrics), None)
    anchor = (
        PeriodAnchor(
            metric=anchor_row.metric,
            fact_id=anchor_row.id,
            period=anchor_row.period,
            fiscal_year=anchor_row.fiscal_year,
            fiscal_quarter=anchor_row.fiscal_quarter,
        )
        if anchor_row
        else None
    )
    values: dict[str, SourcedValue | None] = {}
    dropped: dict[str, list[dict]] = {}
    rate_traces: dict[str, dict] = {}
    for key, group in inputs.items():
        # `rows` viene ordenado por ejercicio/creación, así que este listado
        # conserva el "último disponible" para cualquier clave.
        pool = [row for row in rows if row.metric in group]
        if key in market_rates or anchor_row is None:
            chosen = pool[0] if pool else None
            if chosen is not None:
                rate_traces[key] = _fact_trace(chosen)
        else:
            chosen = next((row for row in pool if _same_anchor_period(anchor_row, row)), None)
            if chosen is None and pool:
                dropped[key] = [_fact_trace(row) for row in pool[:MAX_EXPOSED_PERIODS]]
        sourced = _sourced(chosen)
        if sourced is not None and chosen is not None:
            # Acciones/por accion del ejercicio frente al precio de hoy: un split
            # posterior al cierre cambia la escala (misma regla que el DCF) y
            # un recuento declarado en miles/millones se corrige contra la
            # portada (share_count_value; antes este motor lo leia crudo).
            scaled = share_count_value(
                context.db, context.company.id, chosen,
                cutoff=context_split_cutoff(context), filed_not_after=context.as_of,
            )
            if scaled != sourced.value:
                sourced = replace(sourced, value=scaled)
        values[key] = sourced
    return ResolvedInputs(values=values, anchor=anchor, dropped=dropped, market_rates=rate_traces)



# --- Inputs estimados / extraidos, etiquetados -----------------------------
# CAPM: rangos de cordura de cada pieza (fraccion). Fuera de rango no hay CoE.
CAPM_BETA_RANGE = (0.2, 3.5)


def _rate(fact: FinancialFact) -> float:
    """Tasa como fraccion: un 4.3 (en %) o un 0.043 (fraccion) dan 0.043."""
    value = float(fact.value)
    unit = (fact.unit or "").lower()
    if "%" in unit or "percent" in unit or abs(value) > 1.0:
        return value / 100.0
    return value


def _latest_usable(context: ValuationContext, metric: str) -> FinancialFact | None:
    conditions = [FinancialFact.company_id == context.company.id, FinancialFact.metric == metric]
    if context.as_of is not None:
        # Igual que el snapshot: sin fecha de publicación no se demuestra
        # disponibilidad; filtrar ANTES del LIMIT evita ocultar hechos antiguos.
        conditions.append(FinancialFact.filed <= context.as_of)
    as_of_key = context.as_of.isoformat() if context.as_of is not None else None

    def _query() -> FinancialFact | None:
        # La elegibilidad combina procedencia y revisión, no un predicado
        # SQL simple. Iteramos por lotes hasta el primer hecho apto, sin
        # cortar el historial antes del filtro ni cargarlo entero en RAM.
        rows = context.db.scalars(
            select(FinancialFact)
            .where(*conditions)
            .order_by(FinancialFact.fiscal_year.desc().nullslast(), desc(FinancialFact.created_at),
                      FinancialFact.id.desc())
            .execution_options(yield_per=50)
        )
        try:
            return next((row for row in rows if usable_fact(row)), None)
        finally:
            rows.close()

    # Cache acotada a la llamada; la clave incluye el corte as_of.
    return cached(context.db, "latest_usable", (context.company.id, metric, as_of_key), _query)


def capm_cost_of_equity(context: ValuationContext) -> SourcedValue | None:
    """Coste del equity por CAPM con los hechos de mercado ya guardados.

    ``CoE = rf + beta x ERP + CRP``: tipo libre de riesgo (FRED), beta
    (proveedor de mercado), prima de riesgo de mercado y prima pais (politica
    WACC). Es un CALCULO, no un dato: viaja como «estimado (CAPM)» con sus
    entradas. Sin alguna pieza (salvo la prima pais) o con beta fuera de
    rango no hay coste del equity.
    """
    rf = _latest_usable(context, "risk_free_rate")
    beta = _latest_usable(context, "beta")
    erp = _latest_usable(context, "equity_risk_premium")
    if rf is None or beta is None or erp is None:
        return None
    crp = _latest_usable(context, "country_risk_premium")
    beta_value = float(beta.value)
    if not CAPM_BETA_RANGE[0] <= beta_value <= CAPM_BETA_RANGE[1]:
        return None
    rf_value, erp_value = _rate(rf), _rate(erp)
    crp_value = _rate(crp) if crp is not None else 0.0
    cost = rf_value + beta_value * erp_value + crp_value
    if not 0.03 <= cost <= 0.30:
        return None
    pieces = [rf, beta, erp] + ([crp] if crp is not None else [])
    method = (
        f"CAPM: rf {rf_value:.2%} + beta {beta_value:.2f} x ERP {erp_value:.2%}"
        + (f" + prima pais {crp_value:.2%}" if crp is not None else "")
        + f" = {cost:.2%}"
    )
    estimate = {
        "metric": "cost_of_equity",
        "value": cost,
        "period": rf.period,
        "status": "estimado",
        "method": method,
        "note": "calculado por el motor con datos de mercado; no lo publica la empresa",
        "sources": [
            {"source": f"{fact.metric} ({fact.source_type})", "value": float(fact.value),
             "period": fact.period, "fact_id": fact.id}
            for fact in pieces
        ],
    }
    confidence = min(fact_confidence(fact) for fact in pieces)
    return SourcedValue(cost, None, rf.period, confidence, source_type="calculated_capm",
                        is_reported=False, estimate=estimate)


def inferred_sourced(context: ValuationContext, key: str) -> SourcedValue | None:
    """Ultimo INFERIDO valido del tenant para ``key`` (base + URLs), etiquetado.

    Solo entra cuando no hay hecho ni extraccion del informe: es una
    inferencia del modelo sobre los documentos ingeridos (una sola fuente, no
    oficial) y asi viaja en ``estimated_inputs``.
    """
    from app.services.inferred_input_service import InferredInputService

    row = InferredInputService().latest_valid(context.db, context.company.id, key, as_of=context.as_of)
    if row is None:
        return None
    created = row.created_at.date().isoformat() if row.created_at else None
    estimate = {
        "metric": key,
        "value": float(row.value),
        "period": created,
        "status": "inferido",
        "method": f"inferido por el modelo: {row.base}",
        "note": "una sola fuente, no oficial (inferencia del modelo sobre documentos de la empresa)",
        "sources": [{"source": "documento de la empresa", "url": url} for url in (row.source_urls or [])],
        "inferred_input_id": row.id,
    }
    return SourcedValue(float(row.value), None, created or "inferido", 0.5,
                        source_type="inferred_input", is_reported=False, estimate=estimate)


def estimated_input_items(context: ValuationContext, values: dict[str, SourcedValue | None]) -> list[dict]:
    """Fichas de los inputs que no son dato reportado (formato del puente)."""
    from app.services.sector_inputs import extract_provenance

    items: list[dict] = []
    for key, value in values.items():
        if value is None or value.is_reported:
            continue
        if value.estimate is not None:
            items.append(dict(value.estimate))
            continue
        provenance = extract_provenance(context.db, value.fact_id)
        if provenance is not None:
            items.append({
                "metric": key,
                "value": value.value,
                "period": value.period,
                "status": "inferido",
                "method": f"extraído del {provenance.get('form') or 'informe anual'}: {provenance['method']}",
                "note": provenance["note"],
                "sources": [{"source": provenance["source_title"], "url": provenance["source_url"],
                             "value": value.value, "period": value.period, "quote": provenance["quote"]}],
            })
            continue
        items.append({
            "metric": key, "value": value.value, "period": value.period, "status": "inferido",
            "method": f"hecho no reportado ({value.source_type or 'origen sin declarar'})",
            "note": "no es una cifra publicada por la empresa",
            "sources": [{"source": value.source_type, "fact_id": value.fact_id, "value": value.value,
                         "period": value.period}],
        })
    return items


# --- Bancos/aseguradoras: ROE y crecimiento del libro derivados -------------
# Mismo calculo que midio el backtest del motor actual (metodo-1,
# RESULT_RINS.md, «motor actual (1 ejercicio)»): ROE = beneficio / libro medio
# del ejercicio y crecimiento = libro / libro del ejercicio anterior - 1. NO es
# la regla de ventana de 5 anos (R-INS), que no paso el holdout. En bancos el
# libro es el tangible y el ROE derivado es el ROTE; la aritmetica es la misma
# y el valor viaja etiquetado «calculado», nunca como publicado.


def _prior_year_book(
    context: ValuationContext, anchor: PeriodAnchor, metrics: tuple[str, ...]
) -> FinancialFact | None:
    """Libro del ejercicio anterior al ancla (mismo concepto primero, anual)."""
    if anchor.fiscal_year is None:
        return None
    conditions = [
        FinancialFact.company_id == context.company.id,
        FinancialFact.metric.in_(sorted(metrics)),
        FinancialFact.fiscal_year == anchor.fiscal_year - 1,
    ]
    if context.as_of is not None:
        conditions.append(FinancialFact.filed <= context.as_of)
    rows = [
        row
        for row in context.db.scalars(
            select(FinancialFact).where(*conditions).order_by(desc(FinancialFact.created_at))
        ).all()
        if usable_fact(row) and _period_kind(row) == "FY"
    ]
    rows.sort(key=lambda row: row.metric != anchor.metric)
    return rows[0] if rows else None


def _anchor_is_annual(anchor: PeriodAnchor) -> bool:
    """True si el ancla es un ejercicio completo, no un trimestre ni un TTM.

    Derivar con ancla trimestral mezcla escalas: el beneficio de un trimestre
    sobre el libro medio no es un ROE anual (falta el x4 y su estacionalidad)
    y el libro de Q3 contra el cierre del año anterior no es el crecimiento
    anual que el modelo perpetúa como ``g``.
    """
    quarter = (anchor.fiscal_quarter or "").strip().upper()
    if quarter not in {"", "FY", "ANNUAL"}:
        return False
    period = (anchor.period or "").upper()
    return "TTM" not in period and not any(token in period for token in ("Q1", "Q2", "Q3", "Q4"))


def derived_book_inputs(
    context: ValuationContext,
    resolved: ResolvedInputs,
    *,
    book_key: str,
    book_metrics: tuple[str, ...],
    book_label: str = "libro",
) -> tuple[dict[str, SourcedValue], dict[str, str]]:
    """ROE y crecimiento del libro calculados con hechos del mismo ejercicio.

    Devuelve los valores derivados y, para lo que no se pudo derivar, el motivo
    (que viaja al trace: nunca se pierde en silencio).
    """
    values = resolved.values
    book = values.get(book_key)
    income = values.get("net_income")
    anchor = resolved.anchor
    derived: dict[str, SourcedValue] = {}
    reasons: dict[str, str] = {}
    if book is None or anchor is None:
        return derived, {"roe": "sin libro del ejercicio", "book_value_growth": "sin libro del ejercicio"}
    if not _anchor_is_annual(anchor):
        reason = f"ancla no anual ({anchor.period}): no se deriva ROE ni crecimiento anual"
        return derived, {"roe": reason, "book_value_growth": reason}
    if not math.isfinite(book.value):
        reason = "libro del ejercicio no finito"
        return derived, {"roe": reason, "book_value_growth": reason}
    prior = _prior_year_book(context, anchor, book_metrics)
    prior_value = float(prior.value) if prior is not None else None
    if prior is None or prior_value is None or not math.isfinite(prior_value) or prior_value <= 0:
        reason = f"sin libro del ejercicio {anchor.fiscal_year - 1 if anchor.fiscal_year else 'anterior'}"
        return derived, {"roe": reason, "book_value_growth": reason}
    sources = [
        {"source": f"{anchor.metric} ({book.source_type})", "value": book.value, "period": book.period,
         "fact_id": book.fact_id},
        {"source": f"{prior.metric} ({prior.source_type})", "value": prior_value, "period": prior.period,
         "fact_id": prior.id},
    ]
    growth = book.value / prior_value - 1
    derived["book_value_growth"] = SourcedValue(
        growth, None, book.period, min(book.confidence, fact_confidence(prior)),
        source_type="derived_from_facts", is_reported=False,
        estimate={
            "metric": "book_value_growth", "value": growth, "period": book.period, "status": "calculado",
            "method": f"{book_label} {book.period[:10]} / {book_label} {prior.period[:10]} − 1 = {growth:.2%}",
            "note": "calculado con el patrimonio publicado de dos ejercicios; no lo publica la empresa",
            "sources": sources,
        },
    )
    if income is None or not math.isfinite(income.value):
        reasons["roe"] = "sin beneficio del ejercicio del libro"
    else:
        average = (book.value + prior_value) / 2
        roe = income.value / average if average > 0 else None
        if roe is None:
            reasons["roe"] = "libro medio no positivo"
        else:
            derived["roe"] = SourcedValue(
                roe, None, income.period, min(book.confidence, income.confidence, fact_confidence(prior)),
                source_type="derived_from_facts", is_reported=False,
                estimate={
                    "metric": "roe", "value": roe, "period": income.period, "status": "calculado",
                    "method": f"beneficio {income.value:,.0f} / {book_label} medio {average:,.0f} = {roe:.2%}",
                    "note": "calculado con el beneficio y el patrimonio publicados; no lo publica la empresa",
                    "sources": [
                        {"source": f"net_income ({income.source_type})", "value": income.value,
                         "period": income.period, "fact_id": income.fact_id},
                        *sources,
                    ],
                },
            )
    return derived, reasons


def derived_insurer_inputs(
    context: ValuationContext,
    resolved: ResolvedInputs,
    *,
    book_metrics: tuple[str, ...],
) -> tuple[dict[str, SourcedValue], dict[str, str]]:
    return derived_book_inputs(context, resolved, book_key="book_value", book_metrics=book_metrics)


def derived_bank_inputs(
    context: ValuationContext,
    resolved: ResolvedInputs,
    *,
    book_metrics: tuple[str, ...],
) -> tuple[dict[str, SourcedValue], dict[str, str]]:
    """ROTE y crecimiento del tangible book derivados (misma aritmética que aseguradoras)."""
    return derived_book_inputs(
        context, resolved, book_key="tangible_book_value", book_metrics=book_metrics,
        book_label="libro tangible",
    )


def _evidence_confidence(values: list[SourcedValue]) -> float:
    """Confianza media de los inputs que sostienen el valor.

    Misma media que pondera las probabilidades: sin este campo en la
    traza, ``guardrails._strong_evidence`` recibía ``None`` y ningún
    banco/aseguradora/REIT alcanzaba evidencia fuerte, tuviera la tasa
    trazable que tuviera. Una confianza ausente ya viaja como 0,0 en
    ``SourcedValue`` y arrastra la media: no se inventa.
    """
    confidences = [
        value.confidence for value in values if math.isfinite(value.confidence)
    ]
    return sum(confidences) / len(confidences) if confidences else 0.0


def _probabilities(values: list[SourcedValue]) -> dict[str, float]:
    """Peso base por confianza; colas simétricas.

    El nivel (spread ROE-CoE, combined ratio, cap rate) ya entra en el valor
    de cada escenario: inclinar el reparto según ese nivel lo contaba dos
    veces (en REITs, ``-cap_rate`` inclinaba siempre al bajista).
    """
    confidence = sum(value.confidence for value in values) / len(values)
    base = max(0.40, min(0.64, 0.38 + confidence * 0.26))
    tail = 1.0 - base
    bull = tail / 2
    return {"bear": tail - bull, "base": base, "bull": bull}


def _es(value: float, decimals: int = 2) -> str:
    """Formato es-ES: punto de millares y coma decimal."""
    text = f"{value:,.{decimals}f}"
    if text.startswith("-") and not any(ch in "123456789" for ch in text):
        text = text[1:]
    return text.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


PB_FLOOR = 0.25
PB_CEILING = 3.0


def _capped_pb(scenario: str, raw_pb: float, caps: list[dict]) -> float:
    """P/B acotado a [0.25, 3.0]; si el tope muerde, lo deja anotado (aviso, no oculto)."""
    applied = max(PB_FLOOR, min(PB_CEILING, raw_pb))
    if applied != raw_pb:
        caps.append(
            {
                "scenario": scenario,
                "raw_pb": raw_pb,
                "applied_pb": applied,
                "bound": "floor" if applied == PB_FLOOR else "ceiling",
            }
        )
    return applied


def _cap_warnings(caps: list[dict]) -> list[dict]:
    return [
        {
            "code": "pb_cap_applied",
            "scenario": cap["scenario"],
            "detail": (
                f"P/B justificado {_es(cap['raw_pb'])}x acotado a {_es(cap['applied_pb'])}x "
                f"({'suelo' if cap['bound'] == 'floor' else 'techo'} del modelo)."
            ),
        }
        for cap in caps
    ]


def reit_nav_warnings(specs: dict, net_debt: float, base_cap_rate: float) -> list[dict]:
    """Avisos del NAV de REIT: NAV negativo llevado a 0 y suelo del cap rate (nada oculto)."""
    out: list[dict] = []
    for name, (noi, cap) in specs.items():
        raw_nav = noi / cap - net_debt
        if raw_nav < 0:
            out.append(
                {
                    "code": "nav_floored_at_zero",
                    "scenario": name,
                    "detail": f"NAV por deuda neta superior a los activos ({_es(raw_nav, 0)}) mostrado como 0.",
                }
            )
    if "bull" in specs and specs["bull"][1] == 0.001 and base_cap_rate - 0.005 < 0.001:
        out.append(
            {
                "code": "cap_rate_floor_applied",
                "scenario": "bull",
                "detail": "Cap rate del escenario alcista llevado al suelo del 0,1 %.",
            }
        )
    return out


def _pb_sensitivity_rows(
    *,
    book_per_share: float,
    roe: float,
    cost_of_equity: float,
    growth: float,
    underwriting_factor: float = 1.0,
) -> dict:
    """Tabla de sensibilidad 1-D sobre el coste del equity (±100bp/±150bp).

    Revalúa el P/B justificado ``(ROE - g) / (CoE - g)`` acotado a [0.25, 3.0]
    en tres puntos de CoE; el resto de supuestos (ROE, g, factor de
    suscripción en aseguradoras) se mantiene en base. Devuelve el formato
    estándar ``{"rows": [...], "trace": {...}}``.
    """
    rows = []
    for label, cost in (
        ("low_coe", max(cost_of_equity - 0.01, growth + 0.005)),
        ("base_coe", cost_of_equity),
        ("high_coe", cost_of_equity + 0.015),
    ):
        raw_pb = (roe - growth) / (cost - growth)
        justified_pb = max(PB_FLOOR, min(PB_CEILING, raw_pb))
        rows.append(
            {
                "scenario": label,
                "cost_of_equity": cost,
                "roe": roe,
                "growth": growth,
                "justified_pb": justified_pb,
                "pb_cap_applied": justified_pb != raw_pb,
                "value_per_share": book_per_share * justified_pb * underwriting_factor,
            }
        )
    return {"rows": rows, "trace": {"method": "pb_cost_of_equity_sensitivity"}}


def _reit_sensitivity_rows(
    *,
    noi: float,
    cap_rate: float,
    net_debt: float,
    shares: float,
) -> dict:
    """Tabla de sensibilidad 1-D sobre el cap rate (-50bp / base / +75bp).

    Revalúa ``(NOI / cap_rate - net_debt) / acciones`` con el NOI base;
    el suelo de cap rate es 0.001 para evitar división por cero.
    """
    rows = []
    for label, cap in (
        ("low_cap_rate", max(cap_rate - 0.005, 0.001)),
        ("base_cap_rate", cap_rate),
        ("high_cap_rate", cap_rate + 0.0075),
    ):
        rows.append(
            {
                "scenario": label,
                "cap_rate": cap,
                "noi": noi,
                "value_per_share": max(0.0, noi / cap - net_debt) / shares,
            }
        )
    return {"rows": rows, "trace": {"method": "reit_cap_rate_sensitivity"}}


def _adr_refusal(context: ValuationContext, engine_key: str) -> dict | None:
    """Mismo rechazo que el DCF: libro y acciones vienen en ordinarias y el
    precio es el del ADR; sin ratio, valor y precio no son comparables."""
    if not is_adr_without_ratio(context.company):
        return None
    return insufficient_result(
        ticker=context.company.ticker,
        model_type=context.company.valuation_model,
        engine_key=engine_key,
        current_price=context.current_price,
        missing_inputs=["adr_ratio"],
        reason=(
            f"{context.company.ticker} is quoted as an ADR but the ordinary-shares-per-ADR "
            "ratio is unknown, so per-share book/NAV and the quoted price are not on the "
            "same basis."
        ),
        snapshot=context.snapshot,
    )


def _result(
    context: ValuationContext,
    *,
    engine_key: str,
    scenario_values: dict[str, float],
    probabilities: dict[str, float],
    fact_ids: dict[str, int],
    periods: dict[str, str],
    assumptions: dict,
    sensitivity: dict | None = None,
    period_anchor: dict | None = None,
    estimated_inputs: list[dict] | None = None,
    warnings: list[dict] | None = None,
    evidence_confidence: float | None = None,
) -> dict:
    expected = sum(scenario_values[name] * probabilities[name] for name in scenario_values)
    company = context.company
    sensitivity = sensitivity if sensitivity is not None else {"rows": []}
    trace = {
        "method": company.valuation_model,
        "engine": engine_key,
        "input_source": "financial_facts",
        "publishable": True,
        "status": "ok",
        "model_version": MODEL_VERSION,
        "scenario_style": f"{engine_key}_causal",
        "fact_ids": fact_ids,
        "periods": periods,
        "assumptions": assumptions,
        "probabilities": probabilities,
        "probability_method": "source_confidence_symmetric_tails",
    }
    if evidence_confidence is not None and math.isfinite(evidence_confidence):
        trace["evidence_confidence"] = evidence_confidence
    # El ancla viaja también en el resultado publicado: sin ella, un lector del
    # snapshot no puede saber que libro, acciones y ROE son del mismo ejercicio.
    if period_anchor:
        trace.update(period_anchor)
    # Valor por acción ORDINARIA (libro / acciones del filing); un ADR cotiza
    # N ordinarias. El margen se mide contra el precio por ordinaria, como en
    # standard_dcf/utilities; antes se comparaba con el precio del ADR (error xN).
    ratio = adr_ratio(company)
    price = context.current_price
    comparable_price = price / ratio if (ratio and price) else price
    trace["adr_ratio"] = ratio
    trace["comparable_price"] = comparable_price
    if estimated_inputs:
        trace["estimated_inputs"] = estimated_inputs
    if warnings:
        trace["warnings"] = warnings
    result = {
        "ticker": company.ticker,
        "model_type": company.valuation_model,
        "status": "ok",
        "publishable": True,
        "current_price": context.current_price,
        "bear_value": scenario_values["bear"],
        "base_value": scenario_values["base"],
        "bull_value": scenario_values["bull"],
        "expected_value": expected,
        "margin_of_safety": margin_of_safety(expected, comparable_price),
        "missing_inputs": [],
        "adr_ratio": ratio,
        "value_per_share_basis": "ordinary_share",
        "listed_share_values": (
            {name: value * ratio for name, value in (*scenario_values.items(), ("expected", expected))}
            if ratio
            else None
        ),
        "comparable_price_basis": "ordinary_share" if ratio else "listed_share",
        "reverse_dcf": {},
        "sensitivity": sensitivity,
        "moat": empty_moat_framework(
            company.company_type,
            company.factor_tags or [],
            company.special_risks or [],
        ),
        "trace": trace,
    }
    if warnings:
        result["warnings"] = warnings
    if estimated_inputs:
        # Mismo contrato que el puente de inputs del DCF: la tesis, el valor
        # justo y la API lo muestran etiquetado, nunca como dato oficial.
        result["estimated_inputs"] = estimated_inputs
        inferred_only = [
            item
            for item in estimated_inputs
            if "inferido por el modelo" in str(item.get("method") or "").lower()
        ]
        if inferred_only:
            # Un input sectorial inferido (cap rate, ratio combinado, descuento
            # de holding) mueve el valor materialmente y no es un hecho: el
            # resultado se publica como parcial y con blocker, nunca como final.
            blockers = ["inferred_sector_input"]
            result["status"] = "partial"
            result["publishable"] = False
            result["publication_blockers"] = blockers
            trace["status"] = "partial"
            trace["publishable"] = False
            trace["publication_blockers"] = blockers
            trace["input_source"] = "financial_facts+inferred_sector"
    return result


# Guardas de cordura del motor bancario. Las tasas del contrato son fracciones
# (14 % = 0,14): un ROTE guardado en % (14) con CoE en % (10) y g en % (3)
# supera la guarda CoE > g y publica un P/B 1,57 de aspecto plausible sobre
# otra escala. Rangos con precedente en el repo: ROTE [-1, 1] como
# declared_input_service.INPUT_BOUNDS, CoE <= 0,30 como el CAPM de arriba y
# suelo de crecimiento -0,25 como normalized_fcf/reverse_dcf.
BANK_ROE_RANGE = (-1.0, 1.0)
BANK_COE_MAX = 0.30
BANK_GROWTH_FLOOR = -0.25


def _bank_guard_failures(
    *, tangible_book: float, shares: float, roe: float, cost_equity: float, growth: float
) -> list[str]:
    """Entradas bancarias que el P/B justificado no puede admitir, nombradas."""
    failures: list[str] = []
    if not math.isfinite(tangible_book) or tangible_book <= 0:
        failures.append("positive_tangible_book_value")
    if not math.isfinite(shares) or shares <= 0:
        failures.append("positive_shares_diluted")
    if not math.isfinite(roe) or not BANK_ROE_RANGE[0] <= roe <= BANK_ROE_RANGE[1]:
        failures.append("roe_within_minus_100_to_100_percent")
    if not math.isfinite(cost_equity) or not 0.0 < cost_equity <= BANK_COE_MAX:
        failures.append("cost_of_equity_within_0_to_30_percent")
    if not math.isfinite(growth) or growth < BANK_GROWTH_FLOOR:
        failures.append("book_value_growth_above_minus_25_percent")
    return failures


class BankValuationEngine(ValuationEngine):
    """Bancos: P/B justificado sobre tangible book value.

    Supuestos: ``P/B = (ROE - g) / (CoE - g)`` acotado a [0.25, 3.0], con
    tangible book, acciones, ROTE/ROE y crecimiento del book del **mismo
    ejercicio** que el balance (ancla temporal) y ``g`` declarado o derivado
    del tangible book de dos ejercicios (etiquetado «calculado», ancla anual):
    sin ninguna de las dos vías el motor se niega, porque un ``g = 0`` supuesto
    cambia el P/B de forma material (con ROE 14% y CoE 10%, 1,40 con g=0
    frente a 1,80 con g=5%, y el múltiplo se dispara más cuanto más cerca del
    CoE esté el growth real).
    Escenarios bear/base/bull: ROE ∓3pp/+2.5pp, CoE ±1.5pp/∓1pp, g ∓1pp/+0.5pp.
    Sensibilidad: tabla CoE (-100bp / base / +150bp) a ROE y g base.
    """

    key = "bank"

    def value(self, context: ValuationContext) -> dict:
        refused = _adr_refusal(context, self.key)
        if refused is not None:
            return refused
        resolved = _resolve_inputs(
            context,
            anchor_metrics=("tangible_book_value", "tangible_common_equity"),
            inputs={
                "tangible_book_value": ("tangible_book_value", "tangible_common_equity"),
                "shares_diluted": ("shares_diluted",),
                "roe": ("return_on_tangible_equity", "roe"),
                "cost_of_equity": ("cost_of_equity",),
                "book_value_growth": ("book_value_growth", "tangible_book_growth"),
                "net_income": ("net_income",),
            },
            market_rates=("cost_of_equity",),
        )
        sourced = dict(resolved.values)
        # El beneficio solo sirve para derivar el ROTE: no es un input del P/B.
        sourced.pop("net_income", None)
        derivation_gaps: dict[str, str] = {}
        if sourced.get("roe") is None or sourced.get("book_value_growth") is None:
            # Como en aseguradoras: muchos bancos no reportan ROTE ni el
            # crecimiento del tangible book como tags, pero sí beneficio y
            # tangible book de dos ejercicios. Derivarlos (etiquetados
            # «calculado») es un dato; pedirlos ya calculados era un
            # «insufficient» evitable. Lo publicado manda sobre lo derivado.
            derived, derivation_gaps = derived_bank_inputs(
                context, resolved, book_metrics=("tangible_book_value", "tangible_common_equity")
            )
            for key, value in derived.items():
                if sourced.get(key) is None:
                    sourced[key] = value
        if sourced.get("cost_of_equity") is None:
            sourced["cost_of_equity"] = capm_cost_of_equity(context)
        missing = [key for key, value in sourced.items() if value is None]
        if missing:
            return insufficient_result(
                ticker=context.company.ticker,
                model_type=context.company.valuation_model,
                engine_key=self.key,
                current_price=context.current_price,
                missing_inputs=missing,
                reason=(
                    "Bank valuation requires sourced tangible book, diluted shares, ROTE/ROE, "
                    "cost of equity and book value growth. Every input is resolved in the fiscal "
                    "period of the balance sheet anchor, so a metric that only exists in another "
                    "year counts as missing instead of being crossed into the book value."
                ),
                snapshot=context.snapshot,
                extra_trace={
                    **resolved.as_trace(),
                    **({"derivation_gaps": derivation_gaps} if derivation_gaps else {}),
                },
            )
        tangible_book = sourced["tangible_book_value"]
        shares = sourced["shares_diluted"]
        roe = sourced["roe"]
        cost_equity = sourced["cost_of_equity"]
        growth = sourced["book_value_growth"]
        assert tangible_book and shares and roe and cost_equity and growth
        growth_value = growth.value
        guard_failures = _bank_guard_failures(
            tangible_book=tangible_book.value, shares=shares.value, roe=roe.value,
            cost_equity=cost_equity.value, growth=growth_value,
        )
        if math.isfinite(cost_equity.value) and math.isfinite(growth_value) and cost_equity.value <= growth_value:
            guard_failures.append("cost_of_equity_above_book_value_growth")
        if guard_failures:
            return insufficient_result(
                ticker=context.company.ticker,
                model_type=context.company.valuation_model,
                engine_key=self.key,
                current_price=context.current_price,
                missing_inputs=guard_failures,
                reason=(
                    "Bank price-to-book inputs are economically inconsistent or outside the "
                    "model's sanity ranges (positive tangible book and shares, ROTE within "
                    "[-100%, 100%], cost of equity within (0, 30%], book growth at or above "
                    "-25% and below the cost of equity); rates are fractions, not percents."
                ),
                snapshot=context.snapshot,
                extra_trace={
                    **resolved.as_trace(),
                    **({"derivation_gaps": derivation_gaps} if derivation_gaps else {}),
                    "guard_failures": guard_failures,
                    "inputs": {
                        "tangible_book_value": tangible_book.value,
                        "shares_diluted": shares.value,
                        "roe": roe.value,
                        "book_value_growth": growth_value,
                        "cost_of_equity": cost_equity.value,
                    },
                    "estimated_inputs": estimated_input_items(context, sourced),
                },
            )
        book_per_share = tangible_book.value / shares.value
        specs = {
            "bear": (roe.value - 0.03, cost_equity.value + 0.015, growth_value - 0.01),
            "base": (roe.value, cost_equity.value, growth_value),
            "bull": (roe.value + 0.025, cost_equity.value - 0.01, growth_value + 0.005),
        }
        # Every scenario needs cost of equity strictly above its own growth;
        # the bull growth bump alone used to make them equal (division by zero).
        specs = {
            name: (scenario_roe, max(scenario_cost, scenario_growth + 0.005), scenario_growth)
            for name, (scenario_roe, scenario_cost, scenario_growth) in specs.items()
        }
        pb_caps: list[dict] = []
        values = {
            name: book_per_share * _capped_pb(name, (scenario_roe - scenario_growth) / (scenario_cost - scenario_growth), pb_caps)
            for name, (scenario_roe, scenario_cost, scenario_growth) in specs.items()
        }
        available = [value for value in sourced.values() if value is not None]
        probabilities = _probabilities(available)
        sensitivity = _pb_sensitivity_rows(
            book_per_share=book_per_share,
            roe=roe.value,
            cost_of_equity=cost_equity.value,
            growth=growth_value,
        )
        return _result(
            context,
            engine_key=self.key,
            scenario_values=values,
            probabilities=probabilities,
            fact_ids={key: value.fact_id for key, value in sourced.items() if value and value.fact_id is not None},
            periods={key: value.period for key, value in sourced.items() if value},
            assumptions={
                "book_per_share": book_per_share,
                "scenario_roe_cost_growth": specs,
                "growth_source": (
                    "derived_from_facts" if growth.source_type == "derived_from_facts" else "financial_facts"
                ),
                "roe_source": (
                    "derived_from_facts" if roe.source_type == "derived_from_facts" else "financial_facts"
                ),
                "pb_caps_applied": pb_caps,
                "cost_of_equity": cost_equity.value,
                "cost_of_equity_source": cost_equity.source_type,
            },
            sensitivity=sensitivity,
            period_anchor={
                **resolved.as_trace(),
                **({"derivation_gaps": derivation_gaps} if derivation_gaps else {}),
            },
            estimated_inputs=estimated_input_items(context, sourced),
            warnings=_cap_warnings(pb_caps),
            evidence_confidence=_evidence_confidence(available),
        )


class InsurerValuationEngine(ValuationEngine):
    """Aseguradoras: P/B justificado ajustado por calidad de suscripción.

    Supuestos: ``valor = book/acc × P/B_justificado × factor_suscripción`` con
    ``factor = clamp(1 + (1 - combined_ratio) × 2, 0.75, 1.25)``; book value,
    acciones, ROE, combined ratio y ``g`` del **mismo ejercicio** que el balance
    (ancla temporal) y ``g`` declarado, no 0.0 supuesto. Escenarios: ROE
    ∓2.5pp/+2pp, CoE ±1.5pp/∓1pp, combined ratio ±3pp/∓2.5pp. Sensibilidad:
    tabla CoE a ROE, g y combined ratio base.
    """

    key = "insurer"

    def value(self, context: ValuationContext) -> dict:
        refused = _adr_refusal(context, self.key)
        if refused is not None:
            return refused
        resolved = _resolve_inputs(
            context,
            # total_equity: nombre canonico del hecho reportado SEC
            # (StockholdersEquity); book_value es el mismo stock con otro
            # nombre, asi que el motor lo acepta como alias en vez de pedir
            # una copia derivada del mismo dato.
            anchor_metrics=("book_value", "common_equity", "total_equity"),
            inputs={
                "book_value": ("book_value", "common_equity", "total_equity"),
                "shares_diluted": ("shares_diluted",),
                "roe": ("roe",),
                "cost_of_equity": ("cost_of_equity",),
                "combined_ratio": ("combined_ratio",),
                "book_value_growth": ("book_value_growth",),
                "net_income": ("net_income",),
            },
            market_rates=("cost_of_equity",),
        )
        sourced = dict(resolved.values)
        # El beneficio solo sirve para derivar el ROE: no es un input del P/VC.
        sourced.pop("net_income", None)
        derivation_gaps: dict[str, str] = {}
        if sourced.get("roe") is None or sourced.get("book_value_growth") is None:
            # CB (8-nov-2026): beneficio 10.310, patrimonio 73.757 y 64.021 del
            # ejercicio anterior, y el motor pedia el ROE y el crecimiento ya
            # calculados: «insufficient» en 2 de 2 aseguradoras.
            derived, derivation_gaps = derived_insurer_inputs(
                context, resolved, book_metrics=("book_value", "common_equity", "total_equity")
            )
            for key, value in derived.items():
                if sourced.get(key) is None:
                    sourced[key] = value
        if sourced.get("combined_ratio") is None:
            sourced["combined_ratio"] = inferred_sourced(context, "combined_ratio")
        if sourced.get("cost_of_equity") is None:
            sourced["cost_of_equity"] = capm_cost_of_equity(context)
        missing = [key for key, value in sourced.items() if value is None]
        if missing:
            return insufficient_result(
                ticker=context.company.ticker,
                model_type=context.company.valuation_model,
                engine_key=self.key,
                current_price=context.current_price,
                missing_inputs=missing,
                reason=(
                    "Insurer valuation requires sourced book value, shares, ROE, cost of equity, "
                    "combined ratio and book value growth. Every input is resolved in the fiscal "
                    "period of the balance sheet anchor, so a metric that only exists in another "
                    "year counts as missing instead of being crossed into the book value."
                ),
                snapshot=context.snapshot,
                extra_trace={
                    **resolved.as_trace(),
                    **({"derivation_gaps": derivation_gaps} if derivation_gaps else {}),
                },
            )
        book = sourced["book_value"]
        shares = sourced["shares_diluted"]
        roe = sourced["roe"]
        cost_equity = sourced["cost_of_equity"]
        combined_ratio = sourced["combined_ratio"]
        growth = sourced["book_value_growth"]
        assert book and shares and roe and cost_equity and combined_ratio and growth
        growth_value = growth.value
        if shares.value <= 0 or cost_equity.value <= growth_value:
            return insufficient_result(
                ticker=context.company.ticker,
                model_type=context.company.valuation_model,
                engine_key=self.key,
                current_price=context.current_price,
                missing_inputs=["valid_shares_and_cost_of_equity_spread"],
                reason=(
                    "Insurer price-to-book model inputs are economically inconsistent: "
                    f"book value growth {growth_value:.2%} is not below the cost of equity "
                    f"{cost_equity.value:.2%} (Gordon P/B undefined)."
                ),
                snapshot=context.snapshot,
                extra_trace={
                    **resolved.as_trace(),
                    "inputs": {
                        "roe": roe.value,
                        "book_value_growth": growth_value,
                        "cost_of_equity": cost_equity.value,
                        "combined_ratio": combined_ratio.value,
                        "book_per_share": book.value / shares.value if shares.value > 0 else None,
                    },
                    "estimated_inputs": estimated_input_items(context, sourced),
                },
            )
        book_per_share = book.value / shares.value
        specs = {
            "bear": (roe.value - 0.025, cost_equity.value + 0.015, combined_ratio.value + 0.03),
            "base": (roe.value, cost_equity.value, combined_ratio.value),
            "bull": (roe.value + 0.02, max(cost_equity.value - 0.01, growth_value + 0.005), combined_ratio.value - 0.025),
        }
        values = {}
        pb_caps: list[dict] = []
        for name, (scenario_roe, scenario_cost, scenario_combined) in specs.items():
            justified_pb = (scenario_roe - growth_value) / (scenario_cost - growth_value)
            underwriting_quality = max(0.75, min(1.25, 1 + (1 - scenario_combined) * 2))
            values[name] = book_per_share * _capped_pb(name, justified_pb, pb_caps) * underwriting_quality
        available = list(sourced.values())
        probabilities = _probabilities(available)
        base_uw = max(0.75, min(1.25, 1 + (1 - combined_ratio.value) * 2))
        sensitivity = _pb_sensitivity_rows(
            book_per_share=book_per_share,
            roe=roe.value,
            cost_of_equity=cost_equity.value,
            growth=growth_value,
            underwriting_factor=base_uw,
        )
        return _result(
            context,
            engine_key=self.key,
            scenario_values=values,
            probabilities=probabilities,
            fact_ids={key: value.fact_id for key, value in sourced.items() if value and value.fact_id is not None},
            periods={key: value.period for key, value in sourced.items() if value},
            assumptions={
                "book_per_share": book_per_share,
                "scenario_roe_cost_combined_ratio": specs,
                "growth_source": "financial_facts",
                "pb_caps_applied": pb_caps,
                "cost_of_equity": cost_equity.value,
                "cost_of_equity_source": cost_equity.source_type,
            },
            sensitivity=sensitivity,
            period_anchor=resolved.as_trace(),
            estimated_inputs=estimated_input_items(context, sourced),
            warnings=_cap_warnings(pb_caps),
            evidence_confidence=_evidence_confidence(available),
        )


class ReitValuationEngine(ValuationEngine):
    """REITs: NAV directo por capitalización de NOI.

    Supuestos: ``valor/acc = max(0, NOI / cap_rate - net_debt) / acciones``
    con cap rate de mercado de facts (> 0) y NOI, net debt y acciones del
    **mismo ejercicio** (ancla temporal: el NOI cierra el NAV contra el balance
    de esa fecha, así que un net debt de otro año resta deuda que no es la de
    ese NAV). Escenarios: NOI ×(0.94/1.0/1.06), cap rate +75bp/base/−50bp (suelo
    0.001). Sensibilidad: tabla cap rate (-50bp / base / +75bp) a NOI base.
    """

    key = "reit"

    def value(self, context: ValuationContext) -> dict:
        refused = _adr_refusal(context, self.key)
        if refused is not None:
            return refused
        resolved = _resolve_inputs(
            context,
            anchor_metrics=("net_operating_income", "noi"),
            inputs={
                "net_operating_income": ("net_operating_income", "noi"),
                "cap_rate": ("capitalization_rate", "cap_rate"),
                "net_debt": ("net_debt",),
                "shares_diluted": ("shares_diluted",),
            },
            market_rates=("cap_rate",),
        )
        sourced = resolved.values
        if sourced.get("cap_rate") is None:
            sourced["cap_rate"] = inferred_sourced(context, "cap_rate")
        missing = [key for key, value in sourced.items() if value is None]
        if missing:
            return insufficient_result(
                ticker=context.company.ticker,
                model_type=context.company.valuation_model,
                engine_key=self.key,
                current_price=context.current_price,
                missing_inputs=missing,
                reason=(
                    "REIT NAV requires sourced NOI, cap rate, net debt and diluted shares. Net "
                    "debt and shares are resolved in the fiscal period of the NOI anchor, so a "
                    "balance sheet from another year counts as missing instead of being netted "
                    "against this NAV."
                ),
                snapshot=context.snapshot,
                extra_trace=resolved.as_trace(),
            )
        noi = sourced["net_operating_income"]
        cap_rate = sourced["cap_rate"]
        net_debt = sourced["net_debt"]
        shares = sourced["shares_diluted"]
        assert noi and cap_rate and net_debt and shares
        if cap_rate.value <= 0 or shares.value <= 0:
            return insufficient_result(
                ticker=context.company.ticker,
                model_type=context.company.valuation_model,
                engine_key=self.key,
                current_price=context.current_price,
                missing_inputs=["positive_cap_rate_and_shares"],
                reason="REIT NAV inputs must be positive.",
                snapshot=context.snapshot,
                extra_trace=resolved.as_trace(),
            )
        specs = {
            "bear": (noi.value * 0.94, cap_rate.value + 0.0075),
            "base": (noi.value, cap_rate.value),
            "bull": (noi.value * 1.06, max(cap_rate.value - 0.005, 0.001)),
        }
        values = {
            name: max(0.0, scenario_noi / scenario_cap_rate - net_debt.value) / shares.value
            for name, (scenario_noi, scenario_cap_rate) in specs.items()
        }
        reit_warnings = reit_nav_warnings(specs, net_debt.value, cap_rate.value)
        available = list(sourced.values())
        probabilities = _probabilities(available)
        sensitivity = _reit_sensitivity_rows(
            noi=noi.value,
            cap_rate=cap_rate.value,
            net_debt=net_debt.value,
            shares=shares.value,
        )
        return _result(
            context,
            engine_key=self.key,
            scenario_values=values,
            probabilities=probabilities,
            fact_ids={key: value.fact_id for key, value in sourced.items() if value and value.fact_id is not None},
            periods={key: value.period for key, value in sourced.items() if value},
            assumptions={
                "scenario_noi_cap_rate": specs,
                "net_debt": net_debt.value,
                "cap_rate": cap_rate.value,
                "cap_rate_source": cap_rate.source_type,
            },
            sensitivity=sensitivity,
            period_anchor=resolved.as_trace(),
            estimated_inputs=estimated_input_items(context, sourced),
            warnings=reit_warnings,
            evidence_confidence=_evidence_confidence(available),
        )
