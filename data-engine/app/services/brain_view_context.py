"""Bounded view summaries from the same authorized readers as GerarAI pages."""

from __future__ import annotations

import logging
import re
from urllib.parse import quote

from sqlalchemy.orm import Session

from app.core.gc_pause import gc_paused
from app.core.tenancy import session_tenant_id
from app.schemas.api import ChatPageContext, ChatResponse, CompanyChatView, PortfolioChatView
from app.services.brain_service import ResolvedPageContext
from app.services.company_snapshot_service import CompanySnapshotService
from app.services.portfolio_intelligence_service import PortfolioIntelligenceService
from app.services.risk_service import RiskService

logger = logging.getLogger(__name__)
_COMPANY_PATH = re.compile(r"/research/([A-Z0-9][A-Z0-9.-]{0,19})", re.I | re.ASCII)
_RESERVED = frozenset({"assistant", "moat-ranking", "news", "sources"})
_PORTFOLIO_PATHS = {"resumen": "/portfolio", "riesgo": "/risk", "inteligencia": "/portfolio/intelligence"}
# Generic questions only: explicit analytic requests still use the existing
# tools even when the user adds “on this page”.
_GENERIC_VIEW = re.compile(
    r"(?:qu[eé] (?:hay|veo|se ve) (?:en (?:esta|la) (?:p[aá]gina|pantalla|secci[oó]n|pesta[ñn]a|vista)|aqu[ií]|en pantalla)"
    r"|qu[eé] (?:estoy viendo|veo aqu[ií]|hay aqu[ií])"
    r"|(?:res[uú]meme|expl[ií]came|cu[eé]ntame) (?:esta (?:p[aá]gina|pantalla|secci[oó]n|pesta[ñn]a|vista)|lo que (?:hay|veo)(?: aqu[ií]| en pantalla)?)"
    r"|resumen de (?:esta|la) (?:p[aá]gina|pantalla|secci[oó]n|pesta[ñn]a|vista)"
    r"|(?:what(?: is|'s) (?:on|in)|what do i see (?:on|in)|summari[sz]e|explain) (?:this|the current) (?:page|screen|tab|view)"
    r"|what (?:am i looking at|do i see here)"
    r"|what(?: is|'s) here)"
    r"(?:,? por favor|,? please)?",
    re.I,
)


def asks_about_view(question: str) -> bool:
    text = " ".join(question.strip().strip("¿¡?!.").split())
    return _GENERIC_VIEW.fullmatch(text) is not None


def _company_summary(db: Session, page: ResolvedPageContext, view: CompanyChatView, en: bool):
    company = page.company
    if company is None:
        return [], None, "unavailable", ""
    ticker = quote(company.ticker, safe="")
    url = f"/research/{ticker}" + (f"?view={view.tab}" if view.tab != "resumen" else "")
    if view.tab == "finanzas":
        from app.api.routes.companies import list_financial_facts

        facts = list_financial_facts(company.ticker, limit=6, db=db)
        lines = [
            f"{row.metric[:80]} ({row.period[:40]}): {row.value} {row.unit[:24]}"
            + (f" · {'filed' if en else 'publicado'}: {row.filed}" if row.filed else "")
            for row in facts
        ]
        # Period and verified filing date belong to each individual figure.
        return lines, None, "partial" if lines else "unavailable", url

    snap = CompanySnapshotService().build(db, company)
    if view.tab == "resumen":
        lines = [
            f"{snap.company.name[:120]} ({snap.company.ticker}) · {snap.company.exchange[:30]} · {snap.company.currency}"
        ]
        lines.append(
            ("Saved financial facts: " if en else "Hechos financieros guardados: ") + str(snap.counts.facts)
        )
        return lines, None, "partial", url
    if view.tab == "tesis":
        thesis = snap.latest_thesis
        if thesis is None:
            return [], None, "unavailable", url
        # Report the visible version, not arbitrary saved thesis prose.
        return [f"v{thesis.version} · {thesis.status}"], thesis.created_at.date(), "partial", url
    if view.tab == "valoracion":
        value = snap.valuation_summary
        if value.version is None:
            return [], None, "unavailable", url
        # The snapshot does not guarantee the listing/currency basis of every
        # stored value. Do not attach company.currency to an unlabelled number.
        label = "Valuation model" if en else "Modelo de valoración"
        return (
            [f"{label}: {value.model_type[:60]} · v{value.version} · {value.status[:40]}"],
            (value.updated_at.date() if value.updated_at else None),
            "partial",
            url,
        )
    if view.tab == "seguimiento":
        rows = snap.recent_changes[:3]
        label = "Recent change" if en else "Cambio reciente"
        dates = [r.created_at.date() for r in rows]
        return (
            [f"{label}: {stamp}" for stamp in dates],
            max(dates, default=None),
            ("partial" if dates else "unavailable"),
            url,
        )
    count = snap.counts.documents
    return (
        ([f"{'Registered documents' if en else 'Documentos registrados'}: {count}"] if count else []),
        None,
        "partial" if count else "unavailable",
        url,
    )


def _portfolio_summary(db: Session, view: PortfolioChatView, en: bool):
    url = _PORTFOLIO_PATHS[view.tab]
    if view.tab == "inteligencia":
        years = view.years or 5
        with gc_paused():
            report = PortfolioIntelligenceService().build(db, years=years)
        performance, risk = report["performance"], report["risk"]
        # The reader's XIRR is not bounded by its years filter. Its top-level
        # as_of is the computation day, not the last date with data.
        labels = (
            ("TWR", performance["twr"]),
            ("Maximum drawdown" if en else "Caída máxima", risk["max_drawdown"]),
        )
        lines = [f"{label}: {value:.2%}" for label, value in labels if value is not None]
        url = f"{url}?years={years}"
        if not lines:
            return [], None, "unavailable", url
        if performance["twr"] is not None and not performance["twr_is_exact"]:
            lines.append(
                "TWR: estimate, not a complete daily return series."
                if en
                else "TWR estimada, sin una serie diaria completa de rentabilidades."
            )
        lines.append(("Selected horizon (years): " if en else "Horizonte seleccionado (años): ") + str(years))
        return lines, (performance.get("twr_period") or {}).get("end"), "partial", url

    if view.tab == "resumen":
        from app.services.cached_portfolio_valuation import risk_dashboard

        risk = risk_dashboard(db)
    else:
        risk = RiskService().dashboard(db)
    # A balance can be dated but still excluded by the ordinary FX reader.
    cash_converted = risk["base_currency"] in risk.get("cash_native", {}) or any(
        rate.get("scope") == "cash" for rate in risk.get("fx_rates", ())
    )
    dates = [
        stamp
        for stamp in (risk.get("data_as_of"), risk.get("cash_as_of") if cash_converted else None)
        if stamp
    ]
    as_of = min(dates, default=None)
    if not as_of:
        return [], None, "unavailable", url
    value_label = "Portfolio valued amount" if en else "Importe valorado de la cartera"
    lines = [f"{value_label}: {risk['total_value']:,.2f} {risk['base_currency']}"]
    if risk.get("status") != "ok":
        lines.append(
            "Partial valuation: some items are excluded."
            if en
            else "Valoración parcial: hay partidas excluidas."
        )
    if risk.get("valuation_dates_differ"):
        lines.append("Data are from different dates." if en else "Los datos tienen fechas distintas.")
    if view.tab == "riesgo" and risk.get("positions"):
        lines.append(f"{'Largest position' if en else 'Posición de mayor peso'}: {risk['top_1_weight']:.2%}")
        lines.append(
            "Concentration uses the risk dashboard's weight basis."
            if en
            else "La concentración usa la base de ponderación del panel de riesgo."
        )
    return lines, as_of, "partial", url


def answer_view_context(
    db: Session, page: ChatPageContext, resolved: ResolvedPageContext, *, en: bool
) -> ChatResponse:
    """Read only after the signed principal and the canonical view match."""
    view = page.view
    lines: list[str] = []
    as_of = None
    coverage = "unavailable"
    url = ""
    tenant_id = session_tenant_id(db)
    user_id = db.info.get("user_id")
    if tenant_id is not None and isinstance(user_id, str) and user_id.strip():
        try:
            if isinstance(view, CompanyChatView):
                path = _COMPANY_PATH.fullmatch(page.path)
                if (
                    path
                    and path[1].lower() not in _RESERVED
                    and page.ticker
                    and path[1].upper() == page.ticker.upper()
                    and resolved.company is not None
                ):
                    lines, as_of, coverage, url = _company_summary(db, resolved, view, en)
            elif (
                isinstance(view, PortfolioChatView)
                and page.path == _PORTFOLIO_PATHS[view.tab]
                and page.ticker is None
            ):
                lines, as_of, coverage, url = _portfolio_summary(db, view, en)
        except TimeoutError:
            raise
        except Exception:
            logger.warning("Cerebro view reader unavailable")
            db.rollback()
    if not lines:
        answer = (
            "I don't have verified data for this view."
            if en
            else "No tengo datos verificados para esta vista."
        )
    else:
        answer = (
            "Authorized data from this view (summary):"
            if en
            else "Datos autorizados de esta vista (resumen):"
        )
        answer += "\n\n" + "\n".join(f"- {line}" for line in lines)
        answer += "\n\n" + (
            (f"Data reference date: {as_of}" if en else f"Fecha de referencia: {as_of}")
            if as_of
            else ("Source date not recorded." if en else "Fecha de la fuente no registrada.")
        )
    sources = (
        [
            {
                "type": "authorized_view",
                "id": url,
                "title": "GerarAI",
                "url": url,
                "as_of": str(as_of) if as_of else None,
                "coverage": coverage,
            }
        ]
        if lines and url
        else []
    )
    return ChatResponse(
        answer=answer,
        sources=sources,
        model="deterministic",
        insufficient_data=not lines,
        llm_trace={"path": "authorized_view", "provider_calls": 0, "coverage": coverage},
        # For an invalid/missing descriptor, echo the submitted view identity
        # only, not a separately resolved company name/availability.
        context={
            **(resolved.echo() if url else {"path": page.path, "label": page.label}),
            "view_used": bool(lines),
        },
    )
