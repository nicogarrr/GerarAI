"""Herramientas de SOLO lectura del equipo de expertos.

Reglas: cada herramienta recibe únicamente el ``RunContext`` (tenant, usuario y
ticker los fija el servidor), filtra SIEMPRE por ``ctx.tenant_id`` y solo hace
SELECT (o llama a un servicio de cálculo que no escribe). Cada resultado lleva
su fuente (tabla, id, filing, fecha) para que una afirmación pueda citarlo.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.local_date import local_today
from app.models.entities import (
    Company,
    Document,
    FinancialFact,
    NewsEvent,
    Position,
    RiskEvent,
    ThesisVersion,
)
from app.models.value_driver import ValueDriver
from app.services.expert_team.models import RunContext, ToolOutput, ToolSpec

FACT_YEARS = 2
FACT_ROWS_MAX = 80
NEWS_DAYS = 90
NEWS_MAX = 8
_VALUATION_KEYS = (
    "model_type", "current_price", "bear_value", "base_value", "bull_value", "expected_value",
    "margin_of_safety", "publishable", "missing_inputs",
)


def _day(value: date | datetime | None) -> str:
    if value is None:
        return ""
    return (value.date() if isinstance(value, datetime) else value).isoformat()


def _num(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _app_path(ticker: str, view: str) -> str:
    """Pantalla de la app que enseña ese dato (enlace interno real, nunca inventado)."""
    return f"/research/{quote(ticker, safe='')}?view={view}"


def _company(db: Session, ctx: RunContext) -> Company | None:
    if not ctx.ticker:
        return None
    return db.scalars(select(Company).where(Company.ticker == ctx.ticker.strip().upper())).first()


def _filing_links(
    db: Session, company: Company, groups: dict[tuple, Any], accessions: dict[tuple, str]
) -> dict[tuple, str]:
    """URL del archivo SEC de cada grupo de cifras: la del documento guardado si
    es un archivo inmutable de la SEC; si no, el índice EDGAR por accession."""
    from app.services.document_visibility import is_immutable_archive_url
    from app.services.sec_filing_evidence import derive_index_url

    doc_ids = {key[3] for key in groups if isinstance(key[3], int)}
    urls: dict[int, str] = {}
    if doc_ids:
        urls = {
            doc_id: str(url)
            for doc_id, url in db.execute(select(Document.id, Document.source_url).where(Document.id.in_(doc_ids)))
            if url and is_immutable_archive_url(url)
        }
    cik = "".join(ch for ch in str(company.cik or "") if ch.isdigit())
    links: dict[tuple, str] = {}
    for key in groups:
        if isinstance(key[3], int) and key[3] in urls:
            links[key] = urls[key[3]]
        elif cik and int(cik) and key in accessions:
            links[key] = derive_index_url(cik, accessions[key])
    return links


def build_tools(db: Session, *, today: date | None = None) -> dict[str, ToolSpec]:
    """Herramientas ligadas a la sesión de ESTA petición (una por corrida)."""

    def financial_facts(ctx: RunContext) -> list[ToolOutput]:
        company = _company(db, ctx)
        if company is None:
            return []
        rows = db.scalars(
            select(FinancialFact)
            .where(
                FinancialFact.tenant_id == ctx.tenant_id,
                FinancialFact.company_id == company.id,
                FinancialFact.is_reported.is_(True),
            )
            .order_by(FinancialFact.fiscal_year.desc().nullslast(), FinancialFact.id.desc())
            .limit(FACT_ROWS_MAX)
        ).all()
        years = sorted({r.fiscal_year for r in rows if r.fiscal_year is not None}, reverse=True)[:FACT_YEARS]
        groups: dict[tuple, dict[str, Any]] = {}
        accessions: dict[tuple, str] = {}
        for row in rows:
            if row.fiscal_year not in years or row.value is None:
                continue
            key = (row.period, row.fiscal_year, row.source_type, row.source_id)
            group = groups.setdefault(key, {"values": {}, "units": {}})
            group["values"].setdefault(row.metric, float(row.value))
            group["units"].setdefault(row.metric, row.unit or "")
            if row.accession_number and key not in accessions:
                accessions[key] = row.accession_number
        links = _filing_links(db, company, groups, accessions)
        out: list[ToolOutput] = []
        for key, group in groups.items():
            period, fiscal_year, source_type, source_id = key
            source = {
                "table": "financial_facts",
                "filing": f"{source_type or '-'}:{source_id or '-'}",
                "period": str(period or ""),
                "date": str(fiscal_year or ""),
            }
            if key in links:
                # Enlace al filing de la SEC del que sale la cifra (se abre desde «Fuentes»).
                source.update({"source": "SEC EDGAR", "url": links[key]})
            out.append(ToolOutput(source=source, data={"ticker": company.ticker, **group}))
        return out

    def valuation_engine(ctx: RunContext) -> list[ToolOutput]:
        company = _company(db, ctx)
        if company is None:
            return []
        out: list[ToolOutput] = []
        from app.services.valuation_service import ValuationService

        try:
            result = ValuationService().value_company(db, company)
        except Exception:  # noqa: BLE001 - un motor caído no es evidencia
            result = None
        if isinstance(result, dict):
            data = {k: result.get(k) for k in _VALUATION_KEYS if result.get(k) is not None}
            if data:
                as_of = (result.get("trace") or {}).get("price_as_of")
                out.append(
                    ToolOutput(
                        source={"table": "valuation_engine", "date": str(as_of or ""),
                                "url": _app_path(company.ticker, "valoracion")},
                        data=data,
                    )
                )
        thesis = db.scalars(
            select(ThesisVersion)
            .where(ThesisVersion.tenant_id == ctx.tenant_id, ThesisVersion.company_id == company.id)
            .order_by(ThesisVersion.version.desc())
        ).first()
        if thesis is not None:
            data = {
                k: _num(getattr(thesis, k))
                for k in ("current_price", "bear_value", "base_value", "bull_value", "expected_value", "margin_of_safety")
                if getattr(thesis, k, None) is not None
            }
            out.append(
                ToolOutput(
                    source={"table": "thesis_versions", "id": str(thesis.id), "version": str(thesis.version),
                            "date": _day(getattr(thesis, "created_at", None)),
                            "url": _app_path(company.ticker, "tesis")},
                    data={"rating": thesis.rating, **data},
                )
            )
        return out

    def thesis_value_drivers(ctx: RunContext) -> list[ToolOutput]:
        """Impulsores del pipeline de la tesis (Recopilador) para el panel.

        A21: los dos grupos de expertos no se nutrían entre sí — el panel
        no veía el inventario de impulsores con cita que el Recopilador
        persiste en cada tesis, ni el juicio de tratamiento/valoración.
        Solo vigentes (superseded_at nulo), de este tenant y empresa, con
        su cita literal y fecha para que la afirmación pueda citarlos; un
        impulsor sin cita sigue siendo inventario, no evidencia: se marca
        has_quote para que el experto no lo presente como probado.
        """
        company = _company(db, ctx)
        if company is None:
            return []
        rows = db.scalars(
            select(ValueDriver)
            .where(
                ValueDriver.tenant_id == ctx.tenant_id,
                ValueDriver.company_id == company.id,
                ValueDriver.superseded_at.is_(None),
            )
            .order_by(ValueDriver.headline.desc(), ValueDriver.id.desc())
            .limit(12)
        ).all()
        out: list[ToolOutput] = []
        for r in rows:
            source = {"table": "value_drivers", "id": str(r.id),
                      "date": _day(r.as_of), "url": r.source_url or _app_path(company.ticker, "tesis")}
            out.append(ToolOutput(source=source, data={
                "ticker": company.ticker, "name": r.name, "category": r.category,
                "status": r.status, "treatment": r.treatment, "evidence": r.evidence,
                "timing": r.timing, "confidence": _num(r.confidence),
                "value_per_share_marginal": _num(r.value_per_share_marginal),
                "reason_if_not_valued": r.reason_if_not_valued,
                "has_quote": bool((r.source_quote or "").strip()),
                "quote": (r.source_quote or "")[:500] or None,
            }))
        return out

    def risk_events(ctx: RunContext) -> list[ToolOutput]:
        company = _company(db, ctx)
        if company is None:
            return []
        rows = db.scalars(
            select(RiskEvent)
            .where(RiskEvent.tenant_id == ctx.tenant_id, RiskEvent.company_id == company.id)
            .order_by(RiskEvent.id.desc())
            .limit(10)
        ).all()
        return [
            ToolOutput(
                source={"table": "risk_events", "id": str(r.id), "date": _day(getattr(r, "created_at", None))},
                data={"severity": r.severity, "type": r.event_type, "message": r.message, "status": r.status,
                      "metric_value": _num(r.metric_value), "threshold": _num(r.threshold)},
            )
            for r in rows
        ]

    def _positions(ctx: RunContext) -> list[Position]:
        return list(db.scalars(select(Position).where(Position.tenant_id == ctx.tenant_id)).all())

    def portfolio_concentration(ctx: RunContext) -> ToolOutput | None:
        company = _company(db, ctx)
        positions = _positions(ctx)
        # market_value_base es None cuando falta el tipo de cambio: esa
        # posición NO vale 0 en el total. Se excluye y se declara (misma
        # doctrina que user_position: mejor vacío que una suma parcial que
        # el experto tomaría por la total); un None contado como 0 inflaría
        # el peso de todas las demás posiciones.
        # Canonico en la divisa principal de cada base (fuente unica):
        # suspendida desconocida y derivable GBp/eur con valor, no el
        # ledger crudo mezclando unidades.
        from app.services.position_value import gross_weight_pct, position_base_value
        from app.valuation.currency import normalize_currency

        valued = []
        for p in positions:
            major = normalize_currency(p.base_currency)[0]
            canonical = position_base_value(p, major) if major else None
            valued.append((p, _num(canonical)))
        excluded_ids = sorted(
            {p.company_id for p, v in valued if v is None and (_num(p.quantity) or 0.0) != 0}
        )
        # Denominador bruto canonico de Cartera sobre las posiciones
        # valoradas (las excluidas se declaran en weight_basis): el total
        # firmado rivalia con Cartera cuando habia un corto.
        valued_values = [v for _p, v in valued if v is not None]
        if company is None or sum(abs(v) for v in valued_values) <= 0:
            return None
        own_open = [v for p, v in valued if p.company_id == company.id and (_num(p.quantity) or 0.0) != 0]
        weight: float | None
        if not own_open:
            weight = 0.0
        elif all(v is not None for v in own_open):
            weight = gross_weight_pct(
                sum(v for v in own_open if v is not None), valued_values
            )
        else:
            # La propia posición no tiene valor en base: el peso es
            # desconocido, no 0 %.
            weight = None
        return ToolOutput(
            source={"table": "positions", "date": _day(today or local_today()), "url": "/portfolio"},
            data={"ticker": company.ticker, "weight_pct": weight,
                  "positions_count": len(positions),
                  "positions_excluded_missing_fx": len(excluded_ids),
                  # Base del denominador: con exclusiones el peso es entre las
                  # posiciones VALORADAS, no de toda la cartera; el experto
                  # debe decirlo y no presentarlo como peso total.
                  "weight_basis": "valued_positions_only" if excluded_ids else "all_positions"},
        )

    def news_events(ctx: RunContext) -> list[ToolOutput]:
        company = _company(db, ctx)
        if company is None:
            return []
        # Agente de noticias: solo material (misma puerta que el Cerebro,
        # is_material_news) y titular en el idioma de la interfaz. Antes
        # entraba todo lo de 90 días por fecha, con el titular crudo en
        # inglés: ruido local tipo «conductor fallecido» o «reunión de AA en
        # Brookfield pueblo» llegaba al experto como si moviera la tesis.
        from app.services.brain_data_tools import is_material_news, spanish_news_headline

        since = (today or local_today()) - timedelta(days=NEWS_DAYS)
        rows = db.scalars(
            select(NewsEvent)
            .where(NewsEvent.tenant_id == ctx.tenant_id, NewsEvent.company_id == company.id, NewsEvent.date >= since)
            .order_by(NewsEvent.materiality_score.desc(), NewsEvent.date.desc(), NewsEvent.id.desc())
            .limit(NEWS_MAX * 4)
        ).all()
        material = [n for n in rows if is_material_news(n)][:NEWS_MAX]
        return [
            ToolOutput(
                source={"table": "news_events", "id": str(n.id), "source": n.source or "", "url": n.url or "",
                        "date": _day(n.date)},
                data={"title": spanish_news_headline(n), "summary": (n.summary or "")[:300],
                      "materiality_score": _num(n.materiality_score), "direction": n.impact_direction},
            )
            for n in material
        ]

    def user_position(ctx: RunContext) -> ToolOutput | None:
        company = _company(db, ctx)
        if company is None:
            return None
        rows = [p for p in _positions(ctx) if p.company_id == company.id and (_num(p.quantity) or 0) > 0]
        if not rows:
            return None

        def total(attr: str) -> float | None:
            # Suma de todas las carteras; si a alguna fila le falta el dato, mejor
            # vacío que una suma parcial que el experto tomaría por la total.
            values = [_num(getattr(p, attr)) for p in rows]
            return None if any(v is None for v in values) else round(sum(v for v in values if v is not None), 6)

        quantity = sum(_num(p.quantity) or 0.0 for p in rows)
        currencies = {p.currency for p in rows}
        costs = [_num(p.average_cost) for p in rows]
        same_currency = len(currencies) == 1
        average_cost = None
        if same_currency and quantity > 0 and all(c is not None for c in costs):
            weighted = sum((_num(p.quantity) or 0.0) * (c or 0.0) for p, c in zip(rows, costs, strict=True))
            average_cost = round(weighted / quantity, 6)
        source = {"table": "positions", "date": _day(today or local_today())}
        if len(rows) == 1:
            source["id"] = str(rows[0].id)
        return ToolOutput(
            source=source,
            data={"ticker": company.ticker, "quantity": round(quantity, 6), "average_cost": average_cost,
                  "currency": next(iter(currencies)) if same_currency else None,
                  "cost_basis_base": total("cost_basis_base"), "market_value_base": total("market_value_base"),
                  "unrealized_pnl_base": total("unrealized_pnl_base"), "positions_count": len(rows)},
        )

    def irpf_savings_bands(ctx: RunContext) -> ToolOutput:
        from app.services.tax_irpf_filing import savings_bands

        year = (today or local_today()).year
        bands = [
            {"from": _num(low), "to": _num(high), "rate_pct": round(float(rate) * 100, 2)}
            for low, high, rate in savings_bands(year)
        ]
        return ToolOutput(
            source={"table": "code:tax_irpf_filing.savings_bands", "law": "LIRPF art. 66 y 76", "date": str(year)},
            data={"year": year, "bands": bands},
        )

    def sale_tax_estimate(ctx: RunContext) -> ToolOutput | None:
        """IRPF del ahorro si vendieras hoy toda la posición (cálculo del código,
        no del modelo): así el experto fiscal cita la cifra en vez de razonar
        tramo a tramo (prueba real 2026-11-03: agotaba su tope y se perdía)."""
        from decimal import Decimal

        from app.services.tax_irpf_filing import calculate_savings_tax

        position = user_position(ctx)
        if position is None:
            return None
        company = _company(db, ctx)
        rows = [p for p in _positions(ctx) if company is not None and p.company_id == company.id
                and (_num(p.quantity) or 0) > 0]
        bases = {p.base_currency for p in rows}
        gain = position.data.get("unrealized_pnl_base")
        if gain is None and position.data.get("market_value_base") is not None \
                and position.data.get("cost_basis_base") is not None:
            gain = position.data["market_value_base"] - position.data["cost_basis_base"]
        if gain is None or len(bases) != 1 or not next(iter(bases)):
            return None
        year = (today or local_today()).year
        gain = round(float(gain), 2)
        tax = float(calculate_savings_tax(Decimal(str(gain)), year)) if gain > 0 else 0.0
        return ToolOutput(
            source={"table": "code:tax_irpf_filing.calculate_savings_tax", "law": "LIRPF art. 66 y 76",
                    "date": _day(today or local_today())},
            data={"ticker": position.data["ticker"], "base_currency": next(iter(bases)), "year": year,
                  "gain_if_sold_all": gain, "irpf_if_sold_all": round(tax, 2),
                  "effective_rate_pct": round(100 * tax / gain, 2) if gain > 0 else 0.0,
                  "assumes": "sin otras ganancias o pérdidas del año; pérdida: compensa si no recompras en 2 meses"},
        )

    def investment_principles_and_lessons(ctx: RunContext) -> ToolOutput | None:
        if type(ctx.tenant_id) is not int or ctx.tenant_id <= 0:
            return None
        from app.services.principles_context import format_principles_and_lessons

        company = _company(db, ctx)
        payload = format_principles_and_lessons(
            db,
            tenant_id=ctx.tenant_id,
            company_id=company.id if company is not None else None,
        )
        if not payload["principles"] and not payload["lessons"]:
            return None
        return ToolOutput(
            source={
                "table": "investment_principles,decision_lessons",
                "provenance": payload["provenance"],
                "url": "/knowledge",
                "date": _day(today or local_today()),
            },
            data={
                "ticker": company.ticker if company is not None else None,
                "provenance": payload["provenance"],
                "summary": payload["summary"],
                "principles": payload["principles"],
                "lessons": payload["lessons"],
            },
        )

    def library_document_excerpts(ctx: RunContext) -> list[ToolOutput]:
        """Fragmentos de documentos propios solo para el turno privado del chat."""
        # Una tesis puede publicarse. No llevar estas notas crudas a ese flujo.
        # Los recuperadores de biblioteca usan la sesión, no el tenant del modelo.
        if (ctx.mode != "chat" or type(ctx.tenant_id) is not int or ctx.tenant_id <= 0
                or db.info.get("tenant_id") != ctx.tenant_id or not ctx.question):
            return []
        from app.services.library_context import (
            company_library_context,
            lexical_library_context,
            named_investors,
        )

        question = ctx.question[:800]
        company = _company(db, ctx)
        if company is None:
            return []
        rows = company_library_context(db, company, question, limit=2)
        authors = named_investors(question)
        if authors:
            rows.extend(
                row for row in lexical_library_context(db, question, authors=authors, limit=2)
                if not row.get("ticker") or str(row["ticker"]).strip().upper() == company.ticker
            )
        out: list[ToolOutput] = []
        seen: set[int] = set()
        for row in rows:
            chunk_id, doc_id = row.get("chunk_id"), row.get("knowledge_document_id")
            excerpt = str(row.get("text") or "").strip()[:900]
            if type(chunk_id) is not int or type(doc_id) is not int or doc_id <= 0 or chunk_id in seen or not excerpt:
                continue
            seen.add(chunk_id)
            source = {
                "table": "knowledge_chunks", "id": str(chunk_id),
                "source": str(row.get("title") or "Biblioteca")[:180],
                "url": f"/knowledge?document={doc_id}",
            }
            chunk_index = row.get("chunk_index")
            if chunk_id > 0 and type(chunk_index) is int and chunk_index >= 0:
                source.update({"library_document_id": str(doc_id), "library_chunk_id": str(chunk_id), "library_chunk_index": str(chunk_index)})
            if row.get("year"):
                source["date"] = str(row["year"])
            if type(row.get("page_number")) is int and row["page_number"] > 0:
                source["page"] = str(row["page_number"])
            out.append(ToolOutput(source=source, data={
                "excerpt": excerpt, "evidence_role": row["evidence_role"],
            }))
            if len(out) >= 3:
                break
        return out

    def moat_quality(ctx: RunContext) -> ToolOutput | None:
        """Marco de calidad MOAT V2 guardado: score, checks evaluables/no y
        source_fact_ids como cita. Sin dato evaluable devuelve el estado
        not_evaluable/sin_datos declarado, nunca un score inventado."""
        company = _company(db, ctx)
        if company is None or type(ctx.tenant_id) is not int:
            return None
        from app.services.brain_moat_tool import moat_context

        ctx_data = moat_context(db, ctx.tenant_id, company)
        return ToolOutput(
            source={
                "table": "calculated_metrics",
                "id": str(ctx_data.get("calculated_metric_id") or ""),
                "metric": "quality_moat_score_v2",
                "date": str(ctx_data.get("updated_at") or "")[:10],
                "url": _app_path(company.ticker, "thesis"),
            },
            data=ctx_data,
        )

    specs = [
        ("financial_facts", financial_facts, "Hechos financieros reportados (SEC/ESEF), 2 últimos ejercicios"),
        ("valuation_engine", valuation_engine, "Motor de valoración y última versión de tesis"),
        ("moat_quality", moat_quality,
         "Marco de calidad MOAT V2 guardado: score, checks evaluables y no evaluables con valor/umbral y source_fact_ids; not_evaluable/sin_datos = abstención, no hay score"),
        ("thesis_value_drivers", thesis_value_drivers,
         "Impulsores de valor vigentes del pipeline de la tesis (Recopilador), con cita, estado y tratamiento; has_quote=false no es evidencia probada"),
        ("risk_events", risk_events, "Eventos de riesgo registrados de la empresa"),
        ("portfolio_concentration", portfolio_concentration,
         "Peso de la empresa entre las posiciones valoradas de la cartera del usuario "
         "(weight_basis lo declara; positions_excluded_missing_fx cuenta las excluidas por falta de tipo de cambio)"),
        ("news_events", news_events, "Noticias de los últimos 90 días con materialidad"),
        ("user_position", user_position, "Posición del usuario en la empresa"),
        ("irpf_savings_bands", irpf_savings_bands, "Tramos de la base del ahorro del IRPF del año"),
        ("sale_tax_estimate", sale_tax_estimate, "IRPF estimado si vendes hoy toda la posición"),
        ("library_document_excerpts", library_document_excerpts,
         "Fragmentos citables de documentos privados de la biblioteca (solo chat, no hechos oficiales)"),
        ("investment_principles_and_lessons", investment_principles_and_lessons,
         "Principios de inversión aprobados y lecciones de decisiones del usuario (OFICIAL)"),
    ]
    return {name: ToolSpec(name=name, fn=fn, description=desc) for name, fn, desc in specs}
