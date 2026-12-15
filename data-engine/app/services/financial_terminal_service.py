"""Ten-year source-aware financial terminal projection."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qs, urlsplit

from sqlalchemy import and_, desc, func, select
from sqlalchemy.orm import Session

from app.core.source_urls import sec_filing_url
from app.core.tenancy import tenant_filters
from app.models import CalculatedMetric, Company, Document, FinancialFact
from app.services.financial_ingestion_service import SOURCE_PRIORITY, _is_bank_like
from app.services.metric_calculation_service import METRIC_DEFINITIONS
from app.services.split_adjustment import fact_split_factor, split_events_by_company
from app.services.shared_public_fundamentals import (
    PRIVATE_DOCUMENT_SOURCE_TYPES,
    _filter_private_calculated_metrics,
    _select_donor_tenant,
    public_financial_fact_filter,
    select_donor_tenant_for_facts,
    tenant_has_company_rows,
)

DEFAULT_TERMINAL_METRICS = (
    "revenue",
    "eps",
    "free_cash_flow",
    "fcf_per_share",
    "roic",
    "roce",
    "incremental_roic",
    "shares_diluted",
    "stock_based_compensation",
    "working_capital",
    "capital_expenditure",
    "owner_earnings",
    "gross_margin",
    "operating_margin",
    "net_margin",
    "total_assets",
    "total_debt",
    "total_equity",
    "cash_and_equivalents",
)


METRIC_DEFINITIONS_TEXT = {
    "revenue": "Reported consolidated or segment revenue.",
    "eps": "Diluted earnings per share reported for the period.",
    "free_cash_flow": "Operating cash flow less capital expenditure.",
    "fcf_per_share": "Free cash flow divided by diluted shares.",
    "roic": "After-tax operating profit divided by invested capital.",
    "roce": "Operating profit divided by capital employed.",
    "incremental_roic": "Change in operating profit after tax divided by change in invested capital.",
    "shares_diluted": "Weighted-average diluted shares for the period.",
    "stock_based_compensation": "Stock-based compensation expense.",
    "working_capital": "Operating current assets less operating current liabilities.",
    "capital_expenditure": "Cash investment in property, plant and equipment.",
    "owner_earnings": "Buffett owner earnings (Berkshire Hathaway 1986 letter): net income + D&A + change in working capital (cash-flow sign: negative when working capital absorbs cash) - maintenance capex (estimated as min(|capex|, D&A) when not reported).",
}


def _year_window(column, earliest_year: int):
    """Ventana [earliest_year, ...] dejando pasar los años NULL (una fila sin
    año no se puede descartar por ventana: mismo criterio que el filtro en
    Python que sustituye)."""
    return (column.is_(None)) | (column >= earliest_year)


# Alias canónico de BPA (auditoría 6, hallazgo 14): los hechos guardan el BPA
# diluido como «eps_diluted» (lo que usan el TTM y el modelo) y el terminal
# pide «eps». Sin el alias la serie de BPA salía vacía («faltante»,
# 0 periodos) aunque los hechos canónicos sí tienen BPA.
def _canonical_terminal_metric(metric: str) -> str:
    return "eps" if metric in {"eps", "eps_diluted"} else metric


# Recuentos de acciones y cifras por acción en base actual (auditoría 6,
# hallazgo 14): un hecho anterior a un split sigue en la base vieja y la
# TACC de acciones salía +49,7 %/año sin ajustar los splits, lo contrario
# que la dilución neta de Seguimiento. Se aplica la regla única
# fact_split_factor (la misma del TTM): un 10-K publicado tras el split ya
# viene reexpresado y no se toca dos veces; sin splits en BD, factor 1.
_SPLIT_MULTIPLY_METRICS = frozenset({"shares_diluted", "shares_outstanding"})
_SPLIT_DIVIDE_METRICS = frozenset({"eps", "eps_diluted", "fcf_per_share"})


def _dedupe_annual_points(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Una fila por (métrica, ejercicio, segmento) anual.

    Dos periodos distintos que nombran el mismo FY (p. ej. «2026-01-25:FY»
    del filing y «FY2026» de una métrica calculada) pasaban la deduplicación
    por periodo y duplicaban el ejercicio 2026 en las tablas de margen bruto,
    operativo y neto (auditoría 6, hallazgo 14). Gana el hecho publicado; a
    empate, la fila más reciente. Los trimestres no se tocan y las filas sin
    ejercicio tampoco.
    """
    annual = [
        row
        for row in points
        if row.get("frequency") == "annual" and row.get("fiscal_year")
    ]
    if len(annual) <= 1:
        return points
    keep: dict[tuple[int, str], dict[str, Any]] = {}
    for row in annual:
        key = (row["fiscal_year"], row["segment"])
        current = keep.get(key)
        if current is None or row["_precedence"] < current["_precedence"]:
            keep[key] = row
    keep_rows = {id(row) for row in keep.values()}
    return [
        row
        for row in points
        if row.get("frequency") != "annual"
        or not row.get("fiscal_year")
        or id(row) in keep_rows
    ]


def _assets_comparison_basis(fact: FinancialFact, document: Any, company: Company, today: date) -> str | None:
    """Only dated, unadjusted SEC US GAAP Assets mapped at this exact close."""
    if (
        document is None or document.company_id != company.id or document.source_type != "SEC"
        or document.retention_tombstoned_at is not None
        or document.taxonomy != "us-gaap" or document.provider != "SEC"
        or fact.source_type != "SEC" or not fact.is_reported or fact.is_adjusted
        or fact.fiscal_quarter != "FY" or not fact.fiscal_year or not fact.period.endswith(":FY")
        or document.segment not in (None, "", "consolidated")
        or sec_filing_url(None, fact.accession_number, company.cik) is None
    ):
        return None
    raw_end = fact.period.removesuffix(":FY")
    try:
        end = date.fromisoformat(raw_end)
        linked = urlsplit(document.source_url or "")
        query = parse_qs(linked.query, keep_blank_values=True, strict_parsing=True, max_num_fields=3)
        if (
            linked.scheme != "https" or linked.hostname not in {"www.sec.gov", "sec.gov"}
            or linked.username is not None or linked.password is not None or linked.port not in {None, 443}
            or linked.path != "/cgi-bin/browse-edgar" or linked.fragment
            or query != {"action": ["getcompany"], "ticker": [company.ticker.upper()], "type": ["10-K"]}
        ):
            return None
    except ValueError:
        return None
    if raw_end != end.isoformat() or fact.filed is None or not end <= fact.filed <= today:
        return None
    observed = document.assets_closes
    return "sec-us-gaap-assets" if isinstance(observed, dict) and observed.get(raw_end) == "Assets" else None


def _assets_comparison_is_unambiguous(
    contenders: list[tuple[FinancialFact, Any]], winner_id: int, company: Company, cutoff: date,
) -> bool:
    if len({(fact.period, fact.unit) for fact, _ in contenders}) > 1:
        return False
    if len({fact.value for fact, _ in contenders}) <= 1:
        return True
    # Conflicting amounts at the same close are comparable only if the existing
    # history winner is the unique latest documented restatement.
    if any(_assets_comparison_basis(fact, doc, company, cutoff) is None for fact, doc in contenders):
        return False
    # Use the same accession parser as the provenance gate. A dashed and
    # compact spelling of one accession are not two independent filings.
    versions = {
        (fact.filed, sec_filing_url(None, fact.accession_number, company.cik), fact.value)
        for fact, _ in contenders if fact.filed is not None
    }
    if len({filed for filed, _, _ in versions}) != len(versions) or len({url for _, url, _ in versions}) != len(versions):
        return False
    latest = max(filed for filed, _, _ in versions if filed is not None)
    return any(fact.id == winner_id and fact.filed == latest for fact, _ in contenders)


class FinancialTerminalService:
    def build(
        self,
        db: Session,
        company: Company,
        *,
        metrics: list[str] | None = None,
        years: int = 10,
        periodicity: str = "all",
    ) -> dict[str, Any]:
        requested = list(dict.fromkeys(metrics or DEFAULT_TERMINAL_METRICS))
        years = max(1, min(years, 20))
        if periodicity not in {"all", "annual", "quarterly"}:
            raise ValueError("periodicity must be all, annual or quarterly")
        # Métricas pedidas + alias de BPA: los hechos de «eps_diluted»
        # alimentan la serie pedida como «eps» (ver _canonical_terminal_metric).
        fact_metrics = set(requested)
        if "eps" in requested or "eps_diluted" in requested:
            fact_metrics |= {"eps", "eps_diluted"}
        # La ventana de años se acota ANTES de leer las series: dos MAX
        # agregados baratos fijan el ultimo año y cada lectura grande trae
        # solo su ventana (las filas con fiscal_year NULL pasan, igual que
        # con el filtro en Python de abajo).
        tenant_id = db.info.get("tenant_id")
        fact_donor = None
        if tenant_id is not None and not tenant_has_company_rows(db, FinancialFact, company.id):
            fact_donor = select_donor_tenant_for_facts(
                db, company.id, current_tenant_id=tenant_id
            )
        calc_donor = None
        if tenant_id is not None and not tenant_has_company_rows(db, CalculatedMetric, company.id):
            calc_donor = _select_donor_tenant(
                db, CalculatedMetric, company.id, current_tenant_id=tenant_id
            )

        fact_max_stmt = select(func.max(FinancialFact.fiscal_year)).where(
            FinancialFact.company_id == company.id,
            FinancialFact.metric.in_(sorted(fact_metrics)),
        )
        if fact_donor is not None:
            fact_max_stmt = fact_max_stmt.where(
                FinancialFact.tenant_id == fact_donor,
                public_financial_fact_filter(),
            ).execution_options(include_all_tenants=True)

        calc_max_stmt = select(func.max(CalculatedMetric.fiscal_year)).where(
            CalculatedMetric.company_id == company.id,
            CalculatedMetric.metric.in_(sorted(fact_metrics)),
        )
        if calc_donor is not None:
            calc_max_stmt = calc_max_stmt.where(
                CalculatedMetric.tenant_id == calc_donor,
            ).execution_options(include_all_tenants=True)

        latest_year = max(
            db.scalar(fact_max_stmt) or 0,
            db.scalar(calc_max_stmt) or 0,
        ) or date.today().year
        earliest_year = latest_year - years + 1

        facts_stmt = (
            select(FinancialFact)
            .where(
                FinancialFact.company_id == company.id,
                FinancialFact.metric.in_(sorted(fact_metrics)),
                _year_window(FinancialFact.fiscal_year, earliest_year),
            )
            .order_by(
                FinancialFact.metric,
                desc(FinancialFact.fiscal_year),
                desc(FinancialFact.created_at),
            )
        )
        if fact_donor is not None:
            facts_stmt = facts_stmt.where(
                FinancialFact.tenant_id == fact_donor,
                public_financial_fact_filter(),
            ).execution_options(include_all_tenants=True)
        facts = list(db.scalars(facts_stmt).all())

        calc_stmt = (
            select(CalculatedMetric)
            .where(
                CalculatedMetric.company_id == company.id,
                CalculatedMetric.metric.in_(sorted(fact_metrics)),
                _year_window(CalculatedMetric.fiscal_year, earliest_year),
            )
            .order_by(
                CalculatedMetric.metric,
                desc(CalculatedMetric.fiscal_year),
                desc(CalculatedMetric.created_at),
            )
        )
        if calc_donor is not None:
            calc_stmt = calc_stmt.where(
                CalculatedMetric.tenant_id == calc_donor,
            ).execution_options(include_all_tenants=True)
        calculated = list(db.scalars(calc_stmt).all())
        if calc_donor is not None:
            calculated = _filter_private_calculated_metrics(db, calculated)

        document_ids = {fact.source_id for fact in facts if fact.source_id}
        if document_ids:
            comparison_columns = ([
                Document.company_id,
                Document.source_type,
                Document.retention_tombstoned_at,
                Document.metadata_["provider"].label("provider"),
                Document.metadata_["xbrl_taxonomy"].label("taxonomy"),
                Document.metadata_["xbrl_concept_by_metric_period"]["total_assets"].label("assets_closes"),
            ] if "total_assets" in fact_metrics else [])
            doc_stmt = select(
                Document.id,
                Document.title,
                Document.source_url,
                Document.metadata_["segment"].label("segment"),
                *comparison_columns,
            ).where(Document.id.in_(document_ids))
            if fact_donor is not None:
                doc_stmt = doc_stmt.where(
                    Document.tenant_id == fact_donor,
                    Document.retention_tombstoned_at.is_(None),
                    ~and_(
                        Document.source_type.is_not(None),
                        func.lower(Document.source_type).in_(PRIVATE_DOCUMENT_SOURCE_TYPES),
                    ),
                ).execution_options(include_all_tenants=True)
            else:
                doc_stmt = doc_stmt.where(*tenant_filters(db, Document))
            documents = {row.id: row for row in db.execute(doc_stmt)}
        else:
            documents = {}
        # Splits de la empresa (una sola lectura): los recuentos y las cifras
        # por acción anteriores a un split se llevan a la base actual con la
        # regla única fact_split_factor (ver _SPLIT_*_METRICS).
        split_metrics = _SPLIT_MULTIPLY_METRICS | _SPLIT_DIVIDE_METRICS
        split_events = split_events_by_company(db, [company.id]).get(company.id, []) if fact_metrics & split_metrics else []
        today = date.today()
        series: dict[str, list[dict[str, Any]]] = defaultdict(list)
        # Deduplicacion con criterio explicito: un (metrica, periodo, segmento)
        # tenia DOS filas cuando convivian el dato del filing (reported) y la
        # refundicion del proveedor (normalized) — MSFT/V mostraban dos
        # «Deuda total» distintas para el mismo FY. Gana la fuente con mejor
        # SOURCE_PRIORITY (filing regulador > vendor > manual), y a empate la
        # ingesta mas reciente. El segmento sigue en la identidad: una fila
        # por segmento, no por proveedor.
        best_fact: dict[tuple[str, str, str, str], tuple[float, ...]] = {}
        last_fact_id: dict[tuple[str, str, str, str], int] = {}
        asset_close_inputs: dict[int, list[tuple[FinancialFact, Any]]] = defaultdict(list)
        for fact in facts:
            if fact.fiscal_year and fact.fiscal_year < earliest_year:
                continue
            frequency = self._frequency(fact.fiscal_quarter, fact.period)
            if periodicity != "all" and frequency != periodicity:
                continue
            metric = _canonical_terminal_metric(fact.metric)
            value: Any = fact.value
            adjusted = bool(fact.is_adjusted)
            if (
                split_events
                and value is not None
                and fact.metric in split_metrics
            ):
                factor = fact_split_factor(
                    split_events,
                    period=fact.period,
                    filed=getattr(fact, "filed", None),
                    cutoff=today,
                )
                if factor != 1:
                    amount = Decimal(str(value))
                    value = (
                        amount * factor
                        if fact.metric in _SPLIT_MULTIPLY_METRICS
                        else amount / factor
                    )
                    adjusted = True
            document = documents.get(fact.source_id)
            segment = str(document.segment or "consolidated") if document else "consolidated"
            # Record conflicting closes/units before either existing dedupe can
            # discard a constituent. Same-close same-unit restatements remain valid.
            if (
                metric == "total_assets" and frequency == "annual" and fact.fiscal_year
                and segment in {"consolidated", "total"} and fact.source_type == "SEC" and fact.is_reported
            ):
                asset_close_inputs[fact.fiscal_year].append((fact, document))
            key = (metric, fact.period, segment, frequency)
            rank = (
                SOURCE_PRIORITY.get(fact.source_type or "", 50),
                -(fact.created_at.timestamp() if fact.created_at else 0.0),
                -fact.id,
            )
            if key in best_fact and best_fact[key] <= rank:
                continue
            if key in best_fact:
                series[metric] = [
                    row for row in series[metric] if row["id"] != last_fact_id[key]
                ]
            best_fact[key] = rank
            last_fact_id[key] = fact.id
            comparison_basis = _assets_comparison_basis(fact, document, company, today) if metric == "total_assets" else None
            series[metric].append(
                {
                    "id": fact.id,
                    "_precedence": (0, *rank),
                    "period": fact.period,
                    "fiscal_year": fact.fiscal_year,
                    "fiscal_quarter": fact.fiscal_quarter,
                    "frequency": frequency,
                    "segment": segment,
                    "value": value,
                    "unit": fact.unit,
                    "reported": fact.is_reported,
                    "adjusted": adjusted,
                    **({"comparison_basis": comparison_basis} if comparison_basis else {}),
                    "source": {
                        "type": fact.source_type,
                        "document_id": fact.source_id,
                        "title": document.title if document else None,
                        "url": document.source_url if document else None,
                    },
                    # Frescura por cifra: fecha de publicacion del filing
                    # (fact.filed), nunca la de ingesta. null si no se conoce.
                    "published_at": fact.filed.isoformat() if getattr(fact, "filed", None) else None,
                    "computed_at": None,
                    "confidence": fact.confidence,
                    "status": "reported" if fact.is_reported else "calculated",  # no-reportado = cifra derivada/calculada (FCF, margenes, acciones
                    # derivadas): la UI la marca "Calculado", nunca como publicada
                    "formula": None,
                    "definition_version": None,
                }
            )
        for row in series.get("total_assets", []):
            if "comparison_basis" in row and not _assets_comparison_is_unambiguous(
                asset_close_inputs.get(row["fiscal_year"], []), row["id"], company, today,
            ):
                row.pop("comparison_basis", None)
        seen: set[tuple[str, str, str, str]] = set()
        for metric in calculated:
            if metric.fiscal_year and metric.fiscal_year < earliest_year:
                continue
            frequency = self._frequency(metric.fiscal_quarter, metric.period)
            if periodicity != "all" and frequency != periodicity:
                continue
            canonical_metric = _canonical_terminal_metric(metric.metric)
            key = (canonical_metric, metric.period, "consolidated", "calculated")
            if key in seen:
                continue
            seen.add(key)
            series[canonical_metric].append(
                {
                    "id": metric.id,
                    "_precedence": (1, -(metric.created_at.timestamp() if metric.created_at else 0.0), -metric.id),
                    "period": metric.period,
                    "fiscal_year": metric.fiscal_year,
                    "fiscal_quarter": metric.fiscal_quarter,
                    "frequency": frequency,
                    "segment": "consolidated",
                    "value": metric.value,
                    "unit": metric.unit,
                    "reported": False,
                    "adjusted": False,
                    "source": {
                        "type": "calculated_metric",
                        "source_fact_ids": metric.source_fact_ids,
                    },
                    # Una metrica calculada no se "publica": se fecha su
                    # calculo y la UI lo etiqueta como tal.
                    "published_at": None,
                    "computed_at": metric.created_at.isoformat() if getattr(metric, "created_at", None) else None,
                    "confidence": metric.confidence,
                    "status": metric.status,
                    "formula": metric.formula,
                    "definition_version": metric.definition_version,
                    "calculation_trace": metric.calculation_trace,
                }
            )
        # El motivo «FCF sin capex» necesita saber si hay CFO AUNQUE no se
        # haya pedido esa serie: consulta minima, solo cuando falta el FCF.
        ocf_available = False
        if "free_cash_flow" in requested and not series.get("free_cash_flow"):
            ocf_stmt = select(FinancialFact.id).where(
                FinancialFact.company_id == company.id,
                FinancialFact.metric == "operating_cash_flow",
            )
            if fact_donor is not None:
                ocf_stmt = ocf_stmt.where(
                    FinancialFact.tenant_id == fact_donor,
                    public_financial_fact_filter(),
                ).execution_options(include_all_tenants=True)
            else:
                ocf_stmt = ocf_stmt.where(*tenant_filters(db, FinancialFact))
            ocf_available = bool(db.scalar(ocf_stmt.limit(1)))
        available_metrics = {
            metric for metric in requested if series.get(_canonical_terminal_metric(metric))
        }
        metric_payloads = []
        for metric in requested:
            canonical_metric = _canonical_terminal_metric(metric)
            points = sorted(
                series.get(canonical_metric, []),
                key=lambda row: (
                    row["fiscal_year"] or 0,
                    self._quarter_order(row["fiscal_quarter"]),
                    row["period"],
                ),
            )
            # Solo es observación una fila con valor real. Una métrica
            # calculada sin entradas persiste su fila de trazabilidad
            # (value=None, a menudo period="unknown") para constar los
            # missing_inputs, pero NO es un dato: si cuenta, la tarjeta dice
            # «disponible / 1 periodo» sobre un cuerpo «Sin observaciones»
            # (ROIC de ASTS en prod) y los márgenes salen «disponible» con
            # único valor N/D. Status y periods se derivan de observaciones
            # válidas; la fila de trazabilidad sigue en BD.
            points = [row for row in points if row["value"] is not None]
            # Una fila por ejercicio anual y segmento: sin esto, dos periodos que nombran
            # el mismo FY duplicaban 2026 en las tablas de márgenes.
            points = [{k: v for k, v in row.items() if k != "_precedence"} for row in _dedupe_annual_points(points)]
            formula_spec = METRIC_DEFINITIONS.get(canonical_metric)
            metric_payloads.append(
                {
                    "metric": metric,
                    "definition": METRIC_DEFINITIONS_TEXT.get(
                        canonical_metric, metric.replace("_", " ").title()
                    ),
                    "canonical_formula": formula_spec[1] if formula_spec else None,
                    "definition_version": formula_spec[0] if formula_spec else None,
                    "status": "available" if points else "missing",
                    "missing_reason": self._missing_reason(
                        metric,
                        available=bool(points),
                        available_metrics=available_metrics,
                        ocf_available=ocf_available,
                        bank_like=_is_bank_like(company),
                    ),
                    "periods": len(points),
                    "segments": sorted({row["segment"] for row in points}),
                    "series": points,
                    "chart": {
                        "x": [row["period"] for row in points],
                        "y": [row["value"] for row in points],
                        "unit": next((row["unit"] for row in reversed(points)), None),
                    },
                }
            )
        available = sum(item["status"] == "available" for item in metric_payloads)
        return {
            "ticker": company.ticker,
            "company": company.name,
            "periodicity": periodicity,
            "years": years,
            "range": {"from_fiscal_year": earliest_year, "to_fiscal_year": latest_year},
            "metrics": metric_payloads,
            "coverage": {
                "requested": len(requested),
                "available": available,
                "percent": round(100 * available / len(requested), 1) if requested else 100,
                "missing": [
                    item["metric"] for item in metric_payloads if item["status"] == "missing"
                ],
            },
        }

    @staticmethod
    def _missing_reason(
        metric: str,
        *,
        available: bool,
        available_metrics: set[str],
        ocf_available: bool,
        bank_like: bool,
    ) -> str | None:
        """Por que falta una metrica, cuando se sabe decir sin inventar.

        QA datos (hallazgo 7): GOOGL/AMZN/JPM sin capex ni FCF aunque hay
        CFO. Dos casos distinguibles: FCF sin capex (no se deriva, no se
        sustituye por cero) y bancos sin capex desglosado en XBRL (JPM no
        lleva ningun tag de capex en companyfacts). Lo demas queda en la
        explicacion generica de «sin observaciones».
        """
        if available:
            return None
        if metric == "free_cash_flow" and ocf_available:
            return "Sin capex reportado: el FCF no se deriva sin capex (no se sustituye por cero)."
        if metric == "capital_expenditure" and bank_like:
            return "Los bancos no reportan capex desglosado en XBRL."
        return None

    @staticmethod
    def _frequency(quarter: str | None, period: str) -> str:
        return (
            "quarterly"
            if (quarter or "").upper().startswith("Q") or period.upper().startswith("Q")
            else "annual"
        )

    @staticmethod
    def _quarter_order(quarter: str | None) -> int:
        return {"Q1": 1, "Q2": 2, "Q3": 3, "Q4": 4, "FY": 5}.get(
            (quarter or "FY").upper(), 5
        )
