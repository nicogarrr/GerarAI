"""Commodity-cycle engine — requires volume/cost facts; no bootstrap.

Supuestos: flujo = max(precio − coste_unitario, 0) × volumen × (1 − tasa);
equity = flujo × múltiplo − net_debt (múltiplo y tasa de facts, tasa en
[0, 1), múltiplo > 0). Escenarios bear/base/bull = grid de precios
×(0.75/1.0/1.25) sobre el precio realizado/spot; probabilidades ponderadas
por confianza de evidencia y spread operativo (precio − coste)/precio.
Sensibilidad: la propia tabla de 3 filas del grid de precios.
"""

from __future__ import annotations

from sqlalchemy import desc, select

from app.models import FinancialFact
from app.valuation.commodity_sensitivity import commodity_price_sensitivity
from app.valuation.engines.base import (
    MODEL_VERSION,
    ValuationContext,
    ValuationEngine,
    adr_ratio,
    insufficient_result,
    is_adr_without_ratio,
    margin_of_safety,
)
from app.valuation.engines.sector_specific import _same_anchor_period
from app.valuation.fact_reference import mean_fact_confidence, usable_fact
from app.valuation.moat_framework import empty_moat_framework
from app.valuation.scenario_definitions import evidence_weighted_probabilities
from app.valuation.scenario_model import Scenario, probability_weighted_value


class CommodityCycleEngine(ValuationEngine):
    """Cíclicas de materias primas: valor sobre grid de precios.

    Supuestos: margen unitario floorado en 0 (precio bajo coste = flujo 0,
    nunca negativo); múltiplo sobre flujo después de impuestos.
    Expone bear/base/bull del grid y la tabla de sensibilidad de precios.
    """

    key = "commodity"

    def value(self, context: ValuationContext) -> dict:
        company = context.company
        snapshot = context.snapshot
        current_price = context.current_price
        if is_adr_without_ratio(company):
            # Producción y acciones vienen en ordinarias; el precio es del ADR.
            result = insufficient_result(
                ticker=company.ticker,
                model_type=company.valuation_model,
                engine_key=self.key,
                current_price=current_price,
                missing_inputs=["adr_ratio"],
                reason=(
                    f"{company.ticker} is quoted as an ADR but the ordinary-shares-per-ADR "
                    "ratio is unknown, so value per share and the quoted price are not on "
                    "the same basis."
                ),
                snapshot=snapshot,
            )
            result["moat"] = empty_moat_framework(
                company.company_type, company.factor_tags or [], company.special_risks or []
            )
            return result

        def latest(metric: str) -> FinancialFact | None:
            # Sin LIMIT 1 + filtro de cuarentena: la fila mas reciente puede
            # estar envenenada (cuarentena ESEF); la usable es la anterior.
            conditions = [
                FinancialFact.company_id == company.id,
                FinancialFact.metric == metric,
            ]
            if context.as_of is not None:
                # Misma regla punto-en-el-tiempo que sector_specific y sotp: un
                # hecho presentado despues de as_of no existia en esa foto.
                conditions.append(FinancialFact.filed <= context.as_of)
            return next(
                (
                    candidate
                    for candidate in context.db.scalars(
                        select(FinancialFact)
                        .where(*conditions)
                        .order_by(FinancialFact.fiscal_year.desc().nullslast(), desc(FinancialFact.created_at))
                    ).all()
                    if usable_fact(candidate)
                ),
                None,
            )

        volume_fact = latest("production_volume") or latest("sales_volume")
        cost_fact = latest("cash_cost_per_unit") or latest("all_in_sustaining_cost")
        price_fact = latest("realized_commodity_price") or latest("spot_commodity_price")
        tax_fact = latest("effective_tax_rate")
        multiple_fact = latest("commodity_earnings_multiple")
        shares = snapshot.value("shares_diluted")
        net_debt = snapshot.value("net_debt")

        missing: list[str] = []
        if volume_fact is None:
            missing.append("production_volume_or_sales_volume")
        if cost_fact is None:
            missing.append("cash_cost_per_unit")
        if price_fact is None:
            missing.append("realized_or_spot_commodity_price")
        if tax_fact is None:
            missing.append("effective_tax_rate")
        if multiple_fact is None:
            missing.append("commodity_earnings_multiple")
        if shares is None or shares <= 0:
            missing.append("shares_diluted")
        if net_debt is None:
            # A commodity NAV is an enterprise value; converting it to equity
            # value requires net debt. Zero is not the same as unknown.
            missing.append("net_debt")

        if missing:
            result = insufficient_result(
                ticker=company.ticker,
                model_type=company.valuation_model,
                engine_key=self.key,
                current_price=current_price,
                missing_inputs=missing,
                reason="Commodity valuation requires volume, unit cost, price and shares — not a generic DCF.",
                snapshot=snapshot,
            )
            result["moat"] = empty_moat_framework(
                company.company_type, company.factor_tags or [], company.special_risks or []
            )
            return result

        assert volume_fact and cost_fact and price_fact and tax_fact and multiple_fact and shares

        def _period_key(fact: FinancialFact):
            text = (fact.period or "").upper()
            raw_q = (fact.fiscal_quarter or "").strip().upper()
            if "TTM" in text:
                kind, q = "TTM", None
            elif raw_q in {"Q1", "Q2", "Q3", "Q4"}:
                kind, q = "Q", raw_q
            elif any(token in text for token in ("Q1", "Q2", "Q3", "Q4")):
                kind = "Q"
                q = next(token for token in ("Q1", "Q2", "Q3", "Q4") if token in text)
            elif raw_q and raw_q not in {"FY", "ANNUAL"}:
                kind, q = "Q", raw_q
            else:
                kind, q = "FY", None
            if fact.fiscal_year is not None:
                return (kind, fact.fiscal_year, q)
            return (kind, text, q)

        # Cada hecho se elige por separado ("el ultimo"): volumen y coste de
        # periodos distintos dan un margen que nunca existio. El precio spot es
        # por definicion de hoy; el realizado debe ser del mismo periodo.
        flow_facts = [volume_fact, cost_fact]
        if price_fact.metric == "realized_commodity_price":
            flow_facts.append(price_fact)
        if len({_period_key(fact) for fact in flow_facts}) > 1:
            result = insufficient_result(
                ticker=company.ticker,
                model_type=company.valuation_model,
                engine_key=self.key,
                current_price=current_price,
                missing_inputs=["consistent_period_volume_cost_price"],
                reason="Commodity volume, unit cost and realized price come from different periods.",
                snapshot=snapshot,
            )
            result["moat"] = empty_moat_framework(
                company.company_type, company.factor_tags or [], company.special_risks or []
            )
            return result
        # Ancla: el periodo de los flujos (volumen/coste). La deuda neta es un
        # stock del ejercicio; si el snapshot trae otro, el equity mezclaria un
        # NAV de un ano con el balance de otro. Las acciones se exceptuan cuando
        # el snapshot las sustituyo a proposito por las del ultimo informe
        # (``shares_fiscal_year``): valor por accion de hoy. Misma regla de
        # periodo que sector_specific (ejercicio, y texto del periodo si falta).
        # Un hecho sin periodo no se puede comprobar: se declara null en el trace.
        anchor_key = _period_key(volume_fact)
        balance_trace: dict[str, dict] = {}
        out_of_anchor: list[str] = []
        snapshot_facts = getattr(snapshot, "facts", None) or {}
        shares_substituted = bool(getattr(snapshot, "shares_fiscal_year", None))
        for metric in ("shares_diluted", "net_debt"):
            fact = snapshot_facts.get(metric)
            if metric == "shares_diluted" and shares_substituted:
                balance_trace[metric] = {
                    "period": getattr(fact, "period", None),
                    "fiscal_year": getattr(fact, "fiscal_year", None),
                    "same_fiscal_year_as_anchor": None,
                    "exempt": "latest_report_shares_substituted_on_purpose",
                }
                continue
            same = None
            if fact is not None and (
                getattr(fact, "fiscal_year", None) is not None or getattr(fact, "period", None)
            ):
                same = _same_anchor_period(volume_fact, fact)
                if not same:
                    out_of_anchor.append(metric)
            balance_trace[metric] = {
                "period": getattr(fact, "period", None) if fact is not None else None,
                "fiscal_year": getattr(fact, "fiscal_year", None) if fact is not None else None,
                "same_fiscal_year_as_anchor": same,
            }
        if out_of_anchor:
            result = insufficient_result(
                ticker=company.ticker,
                model_type=company.valuation_model,
                engine_key=self.key,
                current_price=current_price,
                missing_inputs=[f"{metric}_in_anchor_period" for metric in out_of_anchor],
                reason=(
                    "Commodity shares or net debt belong to a different fiscal year than the "
                    f"volume and unit cost ({anchor_key[1]}), so the NAV would mix periods."
                ),
                snapshot=snapshot,
                extra_trace={
                    "period_anchor": {
                        "kind": anchor_key[0], "fiscal_year": anchor_key[1], "quarter": anchor_key[2],
                        "balance_inputs": balance_trace,
                    }
                },
            )
            result["moat"] = empty_moat_framework(
                company.company_type, company.factor_tags or [], company.special_risks or []
            )
            return result
        if not 0 <= float(tax_fact.value) < 1 or float(multiple_fact.value) <= 0:
            result = insufficient_result(
                ticker=company.ticker,
                model_type=company.valuation_model,
                engine_key=self.key,
                current_price=current_price,
                missing_inputs=["valid_effective_tax_rate_and_commodity_earnings_multiple"],
                reason="Commodity tax and valuation multiple assumptions must be sourced and economically valid.",
                snapshot=snapshot,
            )
            result["moat"] = empty_moat_framework(
                company.company_type, company.factor_tags or [], company.special_risks or []
            )
            return result

        base_price = float(price_fact.value)
        grid = commodity_price_sensitivity(
            base_volume=float(volume_fact.value),
            cash_cost_per_unit=float(cost_fact.value),
            commodity_prices=[base_price * 0.75, base_price, base_price * 1.25],
            tax_rate=float(tax_fact.value),
            multiple=float(multiple_fact.value),
            net_debt=net_debt,
            shares_outstanding=shares,
        )
        rows = grid["rows"]
        bear_v, base_v, bull_v = rows[0]["value_per_share"], rows[1]["value_per_share"], rows[2]["value_per_share"]
        sourced_facts = [volume_fact, cost_fact, price_fact, tax_fact, multiple_fact]
        evidence_confidence = mean_fact_confidence(sourced_facts)
        operating_spread = (base_price - float(cost_fact.value)) / max(abs(base_price), 1e-9)
        probabilities = evidence_weighted_probabilities(
            evidence_confidence=evidence_confidence,
            directional_signal=operating_spread,
            downside_risk=max(0.0, -operating_spread),
        )
        weighted = probability_weighted_value(
            [
                Scenario("bear", probabilities["bear"], bear_v),
                Scenario("base", probabilities["base"], base_v),
                Scenario("bull", probabilities["bull"], bull_v),
            ]
        )
        expected = weighted["expected_value"]
        # Valor por acción ordinaria; un ADR cotiza N ordinarias (BHP, VALE...).
        ratio = adr_ratio(company)
        comparable_price = current_price / ratio if (ratio and current_price) else current_price

        return {
            "ticker": company.ticker,
            "model_type": company.valuation_model,
            "status": "ok",
            "publishable": True,
            "current_price": current_price,
            "bear_value": bear_v,
            "base_value": base_v,
            "bull_value": bull_v,
            "expected_value": expected,
            "margin_of_safety": margin_of_safety(expected, comparable_price),
            "missing_inputs": [],
            "adr_ratio": ratio,
            "value_per_share_basis": "ordinary_share",
            "listed_share_values": (
                {
                    "bear": bear_v * ratio,
                    "base": base_v * ratio,
                    "bull": bull_v * ratio,
                    "expected": expected * ratio,
                }
                if ratio
                else None
            ),
            "comparable_price_basis": "ordinary_share" if ratio else "listed_share",
            "reverse_dcf": {},
            "sensitivity": grid,
            "moat": empty_moat_framework(
                company.company_type, company.factor_tags or [], company.special_risks or []
            ),
            "trace": {
                "method": company.valuation_model,
                "engine": self.key,
                "input_source": "financial_facts",
                "publishable": True,
                "status": "ok",
                "model_version": MODEL_VERSION,
                "scenario_style": "commodity_price_grid",
                "fact_ids": {
                    **snapshot.fact_ids(),
                    # Key by the fact's REAL metric name: the engine resolves
                    # aliases (production_volume/sales_volume), and labelling a
                    # sales_volume row as "production_volume" makes the
                    # provenance trail a lie for anyone auditing it.
                    volume_fact.metric: volume_fact.id,
                    cost_fact.metric: cost_fact.id,
                    price_fact.metric: price_fact.id,
                    tax_fact.metric: tax_fact.id,
                    multiple_fact.metric: multiple_fact.id,
                },
                # The commodity inputs drive 100% of this NAV but are not part
                # of the snapshot, so they must be listed here: the
                # point-in-time guard only inspects trace["periods"], and
                # without them an as_of valuation silently accepted facts from
                # a later fiscal year.
                "periods": {
                    **snapshot.periods(),
                    volume_fact.metric: volume_fact.period,
                    cost_fact.metric: cost_fact.period,
                    price_fact.metric: price_fact.period,
                    tax_fact.metric: tax_fact.period,
                    multiple_fact.metric: multiple_fact.period,
                },
                "commodity_input_metrics": {
                    "volume": volume_fact.metric,
                    "cost": cost_fact.metric,
                    "price": price_fact.metric,
                    "effective_tax_rate": tax_fact.metric,
                    "earnings_multiple": multiple_fact.metric,
                },
                "period_anchor": {
                    "kind": anchor_key[0], "fiscal_year": anchor_key[1], "quarter": anchor_key[2],
                    "balance_inputs": balance_trace,
                },
                "commodity_sensitivity": grid,
                "probabilities": probabilities,
                "probability_method": "source_confidence_plus_operating_spread",
                "evidence_confidence": evidence_confidence,
                "weighted": weighted["trace"],
            },
        }
