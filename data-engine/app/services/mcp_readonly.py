"""Servidor MCP de solo lectura (estilo ROIC: muchas herramientas, una clave).

Superficie de lectura en tres niveles, todos fail-closed:

- Maestro (siempre, con el flag y el token del servidor): buscar empresa,
  ficha, cierres, variacion, comparar, screener estructurado y en lenguaje
  natural, sectores, bolsas y proximos resultados.
- Cuenta (segundo permiso: MCP_SOLO_LECTURA_CUENTA_ENABLED + tenant
  declarado en servidor): valoracion, tesis, moat, noticias, watchlist,
  alertas, DCA, screens guardados, metricas, financieros, dividendos,
  catalizadores, promesas, seguimiento, pares, insiders y plan.
- Cartera (permiso propio ya existente): posiciones y efectivo, sin costes.

El cliente nunca elige tenant: no es un argumento de ninguna herramienta.
Cada consulta de cuenta/cartera filtra por el tenant declarado en servidor.
Campos en lista blanca: ni ISIN/CIK, ni costes, ni ids internos, ni secretos.
Este modulo no autentica: la ruta aplica flag, token y limite de ritmo.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.entities import (
    AlertRule,
    CalculatedMetric,
    CashBalance,
    Catalyst,
    Company,
    DcaSignalState,
    DividendRecord,
    EarningsDate,
    FinancialFact,
    InsiderTransaction,
    InvestmentPlan,
    ManagementPromise,
    MarketPrice,
    MoatAssessment,
    NewsEvent,
    PeerRelationship,
    Position,
    ResearchAlert,
    SavedScreen,
    SavedScreenMatch,
    ThesisOfficialFactSnapshot,
    ThesisVersion,
    ThesisWatchItem,
    ValuationLevelState,
    WatchItem,
)
from app.services.mcp_account_output import ACCOUNT_OUTPUT_SCHEMAS
from app.services.mcp_output_schemas import OUTPUT_SCHEMAS
from app.services.mcp_solo_lectura import ErrorHerramienta, Herramienta, RegistroMCP
from app.services.price_units import listing_price
from app.services.screener_lenguaje_natural import (
    NaturalScreen,
    parse_natural_screen,
    run_natural_screen,
)
from app.services.thesis_version_pin import OFFICIAL_SOURCE_TYPES
from app.valuation.currency import is_currency_code

_TICKER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-^=]{0,19}$")
_METRIC_RE = re.compile(r"^[a-z][a-z0-9_]{1,119}$")
_DISCLAIMER = "Investigacion, no asesoramiento financiero."
_WATCHLIST_PAGE_LIMIT = 200

_SOURCE_LABELS = {
    "yfinance": "Yahoo Finance",
    "yahoo_finance": "Yahoo Finance",
    "yahoo_finance_intraday": "Yahoo Finance",
    "finnhub": "Finnhub",
    "fmp": "Financial Modeling Prep",
    "sec": "SEC EDGAR",
    "edgar": "SEC EDGAR",
}


def source_label(raw: str | None) -> str:
    return _SOURCE_LABELS.get((raw or "").strip().lower(), "Fuente registrada")


def _invalid(message: str) -> ErrorHerramienta:
    return ErrorHerramienta(-32602, message)


def _ticker(arguments: dict, key: str = "ticker") -> str:
    value = arguments.get(key)
    if not isinstance(value, str) or not _TICKER_RE.match(value.strip()):
        raise _invalid(f"Argumento '{key}' no valido: se espera un ticker como 'SAN' o 'AAPL'")
    return value.strip().upper()


def _tickers(arguments: dict) -> list[str]:
    value = arguments.get("tickers")
    if not isinstance(value, list) or not 2 <= len(value) <= 5:
        raise _invalid("Argumento 'tickers' no valido: lista de 2 a 5 tickers")
    tickers: list[str] = []
    for item in value:
        if not isinstance(item, str) or not _TICKER_RE.match(item.strip()):
            raise _invalid(f"Ticker no valido en la lista: {item!r}")
        ticker = item.strip().upper()
        if ticker not in tickers:
            tickers.append(ticker)
    if len(tickers) < 2:
        raise _invalid("Argumento 'tickers' no valido: hacen falta al menos 2 tickers distintos")
    return tickers


def _limit(arguments: dict, *, default: int, maximum: int) -> int:
    value = arguments.get("limit", default)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise _invalid("Argumento 'limit' no valido: entero positivo")
    return min(value, maximum)


def _offset(arguments: dict) -> int:
    value = arguments.get("offset", 0)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise _invalid("Argumento 'offset' no valido: entero no negativo")
    return value


def _text(arguments: dict, key: str, *, maximum: int, required: bool = True) -> str | None:
    value = arguments.get(key)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum:
        raise _invalid(f"Argumento '{key}' no valido: texto de 1 a {maximum} caracteres")
    return value.strip()


def _number(value: Decimal | float | int | None) -> float | None:
    return float(value) if value is not None else None


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _truncate(text: str | None, maximum: int = 600) -> str | None:
    if not text:
        return None
    clean = " ".join(str(text).split())
    return clean if len(clean) <= maximum else clean[: maximum - 1].rstrip() + "…"


def _company_payload(company: Company) -> dict:
    return {
        "ticker": company.ticker,
        "name": company.name,
        "exchange": company.exchange,
        "currency": company.currency,
        "sector": company.sector,
        "industry": company.industry,
    }


def _find_company(db: Session, ticker: str) -> Company:
    company = db.scalar(select(Company).where(Company.ticker == ticker))
    if company is None:
        raise _invalid(
            f"Empresa '{ticker}' no encontrada en el maestro; "
            "prueba consultar_empresas para buscarla por nombre"
        )
    return company


def _close_payload(company: Company, row: MarketPrice) -> dict:
    return {
        "ticker": company.ticker,
        "price": _number(row.close),
        "currency": row.quote_currency or company.currency,
        "date": _iso(row.date),
        "source": source_label(row.source),
        "registered_at": _iso(row.updated_at),
    }


def _latest_close(db: Session, company: Company) -> MarketPrice | None:
    return db.scalar(
        select(MarketPrice)
        .where(MarketPrice.company_id == company.id, MarketPrice.close > 0)
        .order_by(MarketPrice.date.desc())
        .limit(1)
    )


def search_companies(db: Session, arguments: dict) -> dict:
    query = _text(arguments, "query", maximum=80)
    limit = _limit(arguments, default=10, maximum=20)
    needle = f"%{query}%"
    rows = db.scalars(
        select(Company)
        .where(or_(Company.ticker.ilike(needle), Company.name.ilike(needle)))
        .order_by(Company.ticker)
        .limit(limit)
    ).all()
    return {"companies": [_company_payload(c) for c in rows]}


def get_company(db: Session, arguments: dict) -> dict:
    company = _find_company(db, _ticker(arguments))
    payload = _company_payload(company)
    close = _latest_close(db, company)
    payload["latest_close"] = _close_payload(company, close) if close else None
    return payload


def get_latest_close(db: Session, arguments: dict) -> dict:
    company = _find_company(db, _ticker(arguments))
    row = _latest_close(db, company)
    if row is None:
        return {"ticker": company.ticker, "price": None, "date": None, "source": None}
    return _close_payload(company, row)


def get_price_history(db: Session, arguments: dict) -> dict:
    company = _find_company(db, _ticker(arguments))
    limit = _limit(arguments, default=30, maximum=60)
    rows = db.scalars(
        select(MarketPrice)
        .where(MarketPrice.company_id == company.id, MarketPrice.close > 0)
        .order_by(MarketPrice.date.desc())
        .limit(limit)
    ).all()
    return {"ticker": company.ticker, "closes": [_close_payload(company, r) for r in rows]}


def get_price_change(db: Session, arguments: dict) -> dict:
    company = _find_company(db, _ticker(arguments))
    days = arguments.get("days", 30)
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 365:
        raise _invalid("Argumento 'days' no valido: entero entre 1 y 365")
    latest = _latest_close(db, company)
    if latest is None:
        return {"ticker": company.ticker, "change_percent": None, "note": "Sin cierres registrados"}
    target = latest.date - timedelta(days=days)
    reference = db.scalar(
        select(MarketPrice)
        .where(MarketPrice.company_id == company.id, MarketPrice.close > 0,
               MarketPrice.date <= target)
        .order_by(MarketPrice.date.desc())
        .limit(1)
    )
    if reference is None or not reference.close:
        return {
            "ticker": company.ticker, "change_percent": None,
            "latest": _close_payload(company, latest),
            "note": f"Sin cierre registrado hace {days} dias o antes para comparar",
        }
    latest_price = listing_price(latest.close, quote_currency=latest.quote_currency, company=company)
    reference_price = listing_price(reference.close, quote_currency=reference.quote_currency, company=company)
    payload = {
        "ticker": company.ticker, "days_requested": days,
        "latest": _close_payload(company, latest),
        "reference": _close_payload(company, reference),
    }
    if (latest_price is None or reference_price is None
            or latest_price[1] != reference_price[1]
            or not is_currency_code(latest_price[1], allow_subunits=False)):
        return {**payload, "change_percent": None,
                "note": "Cierres no comparables: moneda distinta o unidad no confirmada"}
    change = (latest_price[0] / reference_price[0] - 1) * 100
    return {**payload, "change_percent": float(round(change, 2))}


def compare_companies(db: Session, arguments: dict) -> dict:
    rows = []
    for ticker in _tickers(arguments):
        company = _find_company(db, ticker)
        payload = _company_payload(company)
        close = _latest_close(db, company)
        payload["latest_close"] = _close_payload(company, close) if close else None
        payload["change_30d_percent"] = get_price_change(
            db, {"ticker": ticker, "days": 30})["change_percent"]
        rows.append(payload)
    return {"companies": rows, "note": _DISCLAIMER}


def screener_companies(db: Session, arguments: dict, *, tenant_id: int | None) -> dict:
    screen = NaturalScreen(limit=_limit(arguments, default=20, maximum=50))
    sector = _text(arguments, "sector", maximum=80, required=False)
    if sector:
        screen.sector_terms = [sector.lower()]
        screen.understood.append(f"sector/industria contiene: {sector}")
    exchange = _text(arguments, "exchange", maximum=80, required=False)
    if exchange:
        screen.exchange_terms = [exchange.lower()]
        screen.understood.append(f"bolsa contiene: {exchange}")
    currency = _text(arguments, "currency", maximum=10, required=False)
    if currency:
        if not re.fullmatch(r"[A-Za-z]{3}", currency):
            raise _invalid("Argumento 'currency' no valido: codigo de 3 letras, p. ej. 'EUR'")
        screen.currency = currency.upper()
        screen.understood.append(f"divisa: {screen.currency}")
    for key in ("price_min", "price_max"):
        value = arguments.get(key)
        if value is not None:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                raise _invalid(f"Argumento '{key}' no valido: numero no negativo")
            setattr(screen, key, float(value))
            screen.understood.append(f"{key}: {value}")
    if (screen.price_min is not None and screen.price_max is not None
            and screen.price_min > screen.price_max):
        raise _invalid(
            "Argumentos 'price_min'/'price_max' no válidos: price_min "
            f"({screen.price_min}) es mayor que price_max ({screen.price_max})")
    if not screen.has_filters:
        raise _invalid(
            "Screener sin filtros: pasa al menos uno de sector, exchange, "
            "currency, price_min o price_max (o usa screener_lenguaje_natural)"
        )
    return run_natural_screen(db, screen, tenant_id=tenant_id)


def screener_natural(db: Session, arguments: dict, *, tenant_id: int | None) -> dict:
    text = _text(arguments, "query", maximum=300)
    screen = parse_natural_screen(text)
    if "limit" in arguments:
        screen.limit = _limit(arguments, default=20, maximum=50)
    if not screen.has_filters:
        raise _invalid(
            "No he entendido ningun filtro en la frase. Ejemplos: «bancos en "
            "euros con precio menor de 10», «tecnologicas en el NASDAQ con "
            "ROIC mayor del 15 %» (las metricas exigen permiso de cuenta)"
        )
    try:
        return run_natural_screen(db, screen, tenant_id=tenant_id)
    except ValueError as error:
        raise _invalid(str(error)) from error


def list_sectors(db: Session, arguments: dict) -> dict:
    if arguments:
        raise _invalid("La herramienta no admite argumentos")
    rows = db.execute(
        select(Company.sector, func.count(Company.id))
        .group_by(Company.sector)
        .order_by(func.count(Company.id).desc())
        .limit(50)
    ).all()
    return {"sectors": [{"sector": s, "companies": c} for s, c in rows]}


def list_exchanges(db: Session, arguments: dict) -> dict:
    if arguments:
        raise _invalid("La herramienta no admite argumentos")
    rows = db.execute(
        select(Company.exchange, Company.currency, func.count(Company.id))
        .group_by(Company.exchange, Company.currency)
        .order_by(func.count(Company.id).desc())
        .limit(50)
    ).all()
    return {"exchanges": [
        {"exchange": e, "currency": cur, "companies": c} for e, cur, c in rows]}


def upcoming_earnings(db: Session, arguments: dict) -> dict:
    days = arguments.get("days", 30)
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 180:
        raise _invalid("Argumento 'days' no valido: entero entre 1 y 180")
    limit = _limit(arguments, default=20, maximum=50)
    today = date.today()
    query = select(EarningsDate).where(
        EarningsDate.event_date >= today,
        EarningsDate.event_date <= today + timedelta(days=days),
    )
    if arguments.get("ticker"):
        query = query.where(EarningsDate.ticker == _ticker(arguments))
    rows = db.scalars(query.order_by(EarningsDate.event_date).limit(limit)).all()
    return {"earnings": [
        {"ticker": r.ticker, "date": _iso(r.event_date), "session": r.session,
         "fiscal_label": r.fiscal_label, "confirmed": r.confirmed,
         "source": r.source_label or source_label(r.source)}
        for r in rows]}


def _latest_thesis(db: Session, tenant_id: int, company: Company) -> ThesisVersion | None:
    return db.scalar(
        select(ThesisVersion)
        .where(ThesisVersion.tenant_id == tenant_id,
               ThesisVersion.company_id == company.id,
               ThesisVersion.status == "published")
        .order_by(ThesisVersion.version.desc(), ThesisVersion.id.desc())
        .limit(1)
    )


def _thesis_payload(company: Company, thesis: ThesisVersion, *, full: bool) -> dict:
    payload = {
        "ticker": company.ticker, "version": thesis.version, "status": thesis.status,
        "rating": thesis.rating,
        "executive_summary": _truncate(thesis.executive_summary, 1200 if full else 400),
        "current_price_at_thesis": _number(thesis.current_price),
        "bear_value": _number(thesis.bear_value), "base_value": _number(thesis.base_value),
        "bull_value": _number(thesis.bull_value),
        "expected_value": _number(thesis.expected_value),
        "margin_of_safety": _number(thesis.margin_of_safety),
        "scenario_probabilities": thesis.scenario_probabilities,
        "data_confidence_score": thesis.data_confidence_score,
        "source_coverage_score": thesis.source_coverage_score,
        "updated_at": _iso(thesis.updated_at), "note": _DISCLAIMER,
    }
    if full:
        payload["hypothesis"] = _truncate(thesis.hypothesis, 800)
        payload["invalidation_criteria"] = thesis.invalidation_criteria
    return payload


def get_valuation(db: Session, tenant_id: int, arguments: dict) -> dict:
    company = _find_company(db, _ticker(arguments))
    state = db.scalar(
        select(ValuationLevelState)
        .where(ValuationLevelState.tenant_id == tenant_id,
               ValuationLevelState.symbol == company.ticker)
        .order_by(ValuationLevelState.evaluated_at.desc()).limit(1)
    )
    thesis = _latest_thesis(db, tenant_id, company)
    close = _latest_close(db, company)
    return {
        "ticker": company.ticker, "name": company.name, "currency": company.currency,
        "latest_close": _close_payload(company, close) if close else None,
        "valuation_level": None if state is None else {
            "level": state.level, "status": state.status, "period": state.period,
            "signal_date": _iso(state.signal_date), "close": _number(state.close),
            "fair_value": _number(state.fair_value), "margin": _number(state.margin),
            "fair_value_source": state.fair_value_source,
            "evaluated_at": _iso(state.evaluated_at),
        },
        "thesis_scenarios": None if thesis is None else {
            "bear_value": _number(thesis.bear_value), "base_value": _number(thesis.base_value),
            "bull_value": _number(thesis.bull_value),
            "expected_value": _number(thesis.expected_value),
            "margin_of_safety": _number(thesis.margin_of_safety),
            "rating": thesis.rating, "thesis_version": thesis.version,
        },
        "note": _DISCLAIMER,
    }


def get_thesis(db: Session, tenant_id: int, arguments: dict) -> dict:
    company = _find_company(db, _ticker(arguments))
    thesis = _latest_thesis(db, tenant_id, company)
    if thesis is None:
        return {"ticker": company.ticker, "thesis": None,
                "note": "Sin tesis publicada registrada"}
    snapshot = ThesisOfficialFactSnapshot
    sources = db.execute(
        select(snapshot.source_type, func.count(), func.max(snapshot.filed))
        .where(
            snapshot.tenant_id == tenant_id, snapshot.company_id == company.id,
            snapshot.thesis_version_id == thesis.id,
            snapshot.source_type.in_(OFFICIAL_SOURCE_TYPES),
        )
        .group_by(snapshot.source_type)
        .order_by(snapshot.source_type)
    ).all()
    return {
        **_thesis_payload(company, thesis, full=True),
        "official_evidence": {
            "baseline": "recorded" if sources else "not_recorded",
            "sources": [
                {"source_type": source_type, "fact_count": count, "latest_filed": _iso(filed)}
                for source_type, count, filed in sources
            ],
        },
    }


def get_thesis_history(db: Session, tenant_id: int, arguments: dict) -> dict:
    company = _find_company(db, _ticker(arguments))
    limit = _limit(arguments, default=10, maximum=30)
    rows = db.scalars(
        select(ThesisVersion)
        .where(ThesisVersion.tenant_id == tenant_id,
               ThesisVersion.company_id == company.id,
               ThesisVersion.status == "published")
        .order_by(ThesisVersion.version.desc()).limit(limit)
    ).all()
    return {"ticker": company.ticker,
            "versions": [_thesis_payload(company, r, full=False) for r in rows]}


def get_moat(db: Session, tenant_id: int, arguments: dict) -> dict:
    company = _find_company(db, _ticker(arguments))
    rows = db.scalars(
        select(MoatAssessment)
        .where(MoatAssessment.tenant_id == tenant_id,
               MoatAssessment.company_id == company.id)
        .order_by(MoatAssessment.strength.desc()).limit(20)
    ).all()
    return {"ticker": company.ticker, "moat": [
        {"type": r.moat_type, "strength": r.strength, "trend": r.trend,
         "persistence": r.persistence, "confidence": _number(r.confidence),
         "status": r.status, "updated_at": _iso(r.updated_at)} for r in rows],
        "note": _DISCLAIMER}


def _news_payload(row: NewsEvent, ticker: str | None) -> dict:
    return {
        "ticker": ticker, "title": _truncate(row.title, 300), "date": _iso(row.date),
        "source": row.source, "url": row.url, "summary": _truncate(row.summary, 400),
        "event_type": row.event_type, "materiality_score": row.materiality_score,
        "impact_direction": row.impact_direction, "affected_thesis": row.affected_thesis,
    }


def get_company_news(db: Session, tenant_id: int, arguments: dict) -> dict:
    company = _find_company(db, _ticker(arguments))
    limit = _limit(arguments, default=10, maximum=30)
    rows = db.scalars(
        select(NewsEvent)
        .where(NewsEvent.tenant_id == tenant_id, NewsEvent.company_id == company.id)
        .order_by(NewsEvent.date.desc(), NewsEvent.id.desc()).limit(limit)
    ).all()
    return {"ticker": company.ticker,
            "news": [_news_payload(r, company.ticker) for r in rows]}


def get_recent_news(db: Session, tenant_id: int, arguments: dict) -> dict:
    limit = _limit(arguments, default=20, maximum=50)
    min_materiality = arguments.get("min_materiality", 0)
    if (isinstance(min_materiality, bool) or not isinstance(min_materiality, int)
            or not 0 <= min_materiality <= 100):
        raise _invalid("Argumento 'min_materiality' no valido: entero entre 0 y 100")
    rows = db.execute(
        select(NewsEvent, Company.ticker)
        .outerjoin(Company, Company.id == NewsEvent.company_id)
        .where(NewsEvent.tenant_id == tenant_id,
               NewsEvent.materiality_score >= min_materiality)
        .order_by(NewsEvent.date.desc(), NewsEvent.id.desc()).limit(limit)
    ).all()
    return {"news": [_news_payload(r, t) for r, t in rows]}


def get_watchlist(db: Session, tenant_id: int, arguments: dict) -> dict:
    if set(arguments) - {"limit", "offset"}:
        raise _invalid("La herramienta solo admite limit y offset")
    limit = _limit(arguments, default=_WATCHLIST_PAGE_LIMIT, maximum=_WATCHLIST_PAGE_LIMIT)
    if limit != arguments.get("limit", _WATCHLIST_PAGE_LIMIT):
        raise _invalid(f"Argumento 'limit' no válido: máximo {_WATCHLIST_PAGE_LIMIT}")
    offset = arguments.get("offset", 0)
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise _invalid("Argumento 'offset' no válido: entero no negativo")
    # One extra row is enough to tell the client if there is another page.
    rows = db.scalars(
        select(WatchItem).where(WatchItem.tenant_id == tenant_id)
        .order_by(WatchItem.symbol, WatchItem.id).limit(limit + 1).offset(offset)
    ).all() if offset <= 2**63 - 1 else []
    has_more = len(rows) > limit
    rows = rows[:limit]
    return {
        "watchlist": [{"ticker": r.symbol, "company": r.company, "since": _iso(r.created_at)} for r in rows],
        "count": len(rows),
        "limit": limit,
        "offset": offset,
        "has_more": has_more,
        "next_offset": offset + len(rows) if has_more else None,
    }


def get_alerts(db: Session, tenant_id: int, arguments: dict) -> dict:
    limit = _limit(arguments, default=20, maximum=50)
    status = _text(arguments, "status", maximum=40, required=False) or "open"
    rows = db.execute(
        select(ResearchAlert, Company.ticker)
        .outerjoin(Company, Company.id == ResearchAlert.company_id)
        .where(ResearchAlert.tenant_id == tenant_id, ResearchAlert.status == status)
        .order_by(ResearchAlert.created_at.desc()).limit(limit)
    ).all()
    return {"alerts": [
        {"ticker": t, "severity": r.severity, "type": r.alert_type,
         "title": _truncate(r.title, 300), "message": _truncate(r.message, 500),
         "status": r.status, "created_at": _iso(r.created_at),
         "last_triggered_at": _iso(r.last_triggered_at)} for r, t in rows]}


def get_alert_rules(db: Session, tenant_id: int, arguments: dict) -> dict:
    limit = _limit(arguments, default=50, maximum=100)
    rows = db.execute(
        select(AlertRule, Company.ticker)
        .join(Company, Company.id == AlertRule.company_id)
        .where(AlertRule.tenant_id == tenant_id)
        .order_by(Company.ticker, AlertRule.name).limit(limit)
    ).all()
    return {"rules": [
        {"ticker": t, "name": r.name, "type": r.rule_type, "severity": r.severity,
         "active": r.active, "last_triggered_at": _iso(r.last_triggered_at),
         "trigger_count": r.trigger_count, "last_value": r.last_value}
        for r, t in rows]}


def _dca_payload(row: DcaSignalState) -> dict:
    return {
        "ticker": row.symbol, "level": row.level, "previous_level": row.previous_level,
        "status": row.status, "period": row.period, "signal_date": _iso(row.signal_date),
        "close": _number(row.close), "currency": row.currency,
        "level_prices": row.level_prices, "evaluated_at": _iso(row.evaluated_at),
    }


def get_dca(db: Session, tenant_id: int, arguments: dict) -> dict:
    query = select(DcaSignalState).where(DcaSignalState.tenant_id == tenant_id)
    if arguments.get("ticker"):
        query = query.where(DcaSignalState.symbol == _ticker(arguments))
    rows = db.scalars(query.order_by(DcaSignalState.symbol).limit(200)).all()
    return {"dca": [_dca_payload(r) for r in rows], "note": _DISCLAIMER}


def get_dca_summary(db: Session, tenant_id: int, arguments: dict) -> dict:
    if arguments:
        raise _invalid("La herramienta no admite argumentos")
    rows = db.execute(
        select(DcaSignalState.level, func.count(DcaSignalState.id))
        .where(DcaSignalState.tenant_id == tenant_id)
        .group_by(DcaSignalState.level).order_by(DcaSignalState.level)
    ).all()
    return {"by_level": [{"level": lv, "companies": c} for lv, c in rows],
            "total": sum(c for _, c in rows), "note": _DISCLAIMER}


def get_saved_screens(db: Session, tenant_id: int, arguments: dict) -> dict:
    if arguments:
        raise _invalid("La herramienta no admite argumentos")
    rows = db.scalars(
        select(SavedScreen).where(SavedScreen.tenant_id == tenant_id)
        .order_by(SavedScreen.name).limit(100)
    ).all()
    return {"screens": [
        {"name": r.name, "description": _truncate(r.description, 300),
         "criteria_count": len(r.criteria or []), "active": r.active,
         "alerts_enabled": r.alerts_enabled, "last_run_at": _iso(r.last_run_at)}
        for r in rows]}


def get_screen_results(db: Session, tenant_id: int, arguments: dict) -> dict:
    name = _text(arguments, "name", maximum=240)
    limit = _limit(arguments, default=50, maximum=100)
    screen = db.scalar(
        select(SavedScreen).where(
            SavedScreen.tenant_id == tenant_id,
            func.lower(SavedScreen.name) == name.lower(),
        )
    )
    if screen is None:
        raise _invalid(
            f"Screen guardado '{name}' no encontrado; "
            "lista los tuyos con consultar_screens_guardados")
    rows = db.execute(
        select(SavedScreenMatch, Company)
        .join(Company, Company.id == SavedScreenMatch.company_id)
        .where(SavedScreenMatch.tenant_id == tenant_id,
               SavedScreenMatch.saved_screen_id == screen.id,
               SavedScreenMatch.active.is_(True))
        .order_by(Company.ticker).limit(limit)
    ).all()
    return {"screen": screen.name, "matches": [
        {**_company_payload(company),
         "first_matched_at": _iso(match.first_matched_at),
         "last_matched_at": _iso(match.last_matched_at)}
        for match, company in rows]}


def _metric_name(arguments: dict) -> str:
    value = arguments.get("metric")
    if not isinstance(value, str) or not _METRIC_RE.match(value.strip().lower()):
        raise _invalid(
            "Argumento 'metric' no valido: clave en minusculas con guiones "
            "bajos, p. ej. 'roic'")
    return value.strip().lower()


def get_company_metrics(db: Session, tenant_id: int, arguments: dict) -> dict:
    company = _find_company(db, _ticker(arguments))
    limit = _limit(arguments, default=30, maximum=60)
    rows = db.scalars(
        select(CalculatedMetric)
        .where(CalculatedMetric.tenant_id == tenant_id,
               CalculatedMetric.company_id == company.id,
               CalculatedMetric.value.is_not(None),
               CalculatedMetric.status == "ok")
        .order_by(CalculatedMetric.metric,
                  CalculatedMetric.fiscal_year.desc().nullslast(),
                  CalculatedMetric.id.desc())
        .limit(500)
    ).all()
    latest: dict[str, CalculatedMetric] = {}
    for row in rows:
        latest.setdefault(row.metric, row)
    return {"ticker": company.ticker, "metrics": [
        {"metric": r.metric, "value": _number(r.value), "unit": r.unit,
         "period": r.period, "fiscal_year": r.fiscal_year,
         "confidence": _number(r.confidence)}
        for r in list(latest.values())[:limit]]}


def get_metric_history(db: Session, tenant_id: int, arguments: dict) -> dict:
    company = _find_company(db, _ticker(arguments))
    metric = _metric_name(arguments)
    limit = _limit(arguments, default=20, maximum=60)
    rows = db.scalars(
        select(CalculatedMetric)
        .where(CalculatedMetric.tenant_id == tenant_id,
               CalculatedMetric.company_id == company.id,
               CalculatedMetric.metric == metric,
               CalculatedMetric.value.is_not(None))
        .order_by(CalculatedMetric.fiscal_year.desc().nullslast(),
                  CalculatedMetric.id.desc())
        .limit(limit)
    ).all()
    return {"ticker": company.ticker, "metric": metric, "values": [
        {"value": _number(r.value), "unit": r.unit, "period": r.period,
         "fiscal_year": r.fiscal_year, "fiscal_quarter": r.fiscal_quarter,
         "status": r.status} for r in rows]}


def get_financials(db: Session, tenant_id: int, arguments: dict) -> dict:
    company = _find_company(db, _ticker(arguments))
    limit = _limit(arguments, default=30, maximum=60)
    query = select(FinancialFact).where(
        FinancialFact.tenant_id == tenant_id,
        FinancialFact.company_id == company.id)
    if arguments.get("metric"):
        query = query.where(FinancialFact.metric == _metric_name(arguments))
    rows = db.scalars(
        query.order_by(FinancialFact.metric,
                       FinancialFact.fiscal_year.desc().nullslast(),
                       FinancialFact.id.desc()).limit(500)
    ).all()
    latest: dict[str, FinancialFact] = {}
    for row in rows:
        latest.setdefault(row.metric, row)
    return {"ticker": company.ticker, "facts": [
        {"metric": r.metric, "value": _number(r.value), "unit": r.unit,
         "period": r.period, "fiscal_year": r.fiscal_year,
         "is_reported": r.is_reported, "filed": _iso(r.filed),
         "confidence": _number(r.confidence)}
        for r in list(latest.values())[:limit]]}


def get_dividends(db: Session, tenant_id: int, arguments: dict) -> dict:
    company = _find_company(db, _ticker(arguments))
    limit = _limit(arguments, default=20, maximum=60)
    rows = db.scalars(
        select(DividendRecord)
        .where(DividendRecord.tenant_id == tenant_id,
               DividendRecord.company_id == company.id)
        .order_by(DividendRecord.ex_date.desc()).limit(limit)
    ).all()
    return {"ticker": company.ticker, "dividends": [
        {"ex_date": _iso(r.ex_date), "pay_date": _iso(r.pay_date),
         "amount": _number(r.amount), "currency": r.currency,
         "source": source_label(r.source)} for r in rows]}


def get_catalysts(db: Session, tenant_id: int, arguments: dict) -> dict:
    company = _find_company(db, _ticker(arguments))
    limit = _limit(arguments, default=20, maximum=50)
    rows = db.scalars(
        select(Catalyst)
        .where(Catalyst.tenant_id == tenant_id, Catalyst.company_id == company.id)
        .order_by(Catalyst.due_date.asc().nullslast(),
                  Catalyst.materiality_score.desc()).limit(limit)
    ).all()
    return {"ticker": company.ticker, "catalysts": [
        {"title": _truncate(r.title, 300), "due_date": _iso(r.due_date),
         "type": r.catalyst_type, "materiality_score": r.materiality_score,
         "status": r.status} for r in rows]}


def get_management_promises(db: Session, tenant_id: int, arguments: dict) -> dict:
    company = _find_company(db, _ticker(arguments))
    limit = _limit(arguments, default=20, maximum=50)
    rows = db.scalars(
        select(ManagementPromise)
        .where(ManagementPromise.tenant_id == tenant_id,
               ManagementPromise.company_id == company.id)
        .order_by(ManagementPromise.promise_date.desc()).limit(limit)
    ).all()
    return {"ticker": company.ticker, "promises": [
        {"promise": _truncate(r.promise, 400), "promise_date": _iso(r.promise_date),
         "expected_period": r.expected_period, "metric": r.metric,
         "target_value": _number(r.target_value),
         "actual_value": _number(r.actual_value), "unit": r.unit,
         "status": r.status} for r in rows]}


def get_thesis_watch(db: Session, tenant_id: int, arguments: dict) -> dict:
    company = _find_company(db, _ticker(arguments))
    limit = _limit(arguments, default=30, maximum=60)
    rows = db.scalars(
        select(ThesisWatchItem)
        .where(ThesisWatchItem.tenant_id == tenant_id,
               ThesisWatchItem.company_id == company.id)
        .order_by(ThesisWatchItem.materiality_score.desc()).limit(limit)
    ).all()
    return {"ticker": company.ticker, "watch_items": [
        {"kind": r.kind, "label": _truncate(r.label, 300),
         "expected_window": r.expected_window, "state": r.state,
         "materiality_score": r.materiality_score} for r in rows]}


def get_peers(db: Session, tenant_id: int, arguments: dict) -> dict:
    company = _find_company(db, _ticker(arguments))
    limit = _limit(arguments, default=10, maximum=30)
    rows = db.execute(
        select(PeerRelationship, Company)
        .join(Company, Company.id == PeerRelationship.peer_company_id)
        .where(PeerRelationship.tenant_id == tenant_id,
               PeerRelationship.company_id == company.id,
               PeerRelationship.selected.is_(True))
        .order_by(PeerRelationship.score.desc()).limit(limit)
    ).all()
    return {"ticker": company.ticker, "peers": [
        {**_company_payload(peer), "score": _number(rel.score)}
        for rel, peer in rows]}


def get_insiders(db: Session, tenant_id: int, arguments: dict) -> dict:
    ticker = _ticker(arguments)
    _find_company(db, ticker)
    limit = _limit(arguments, default=20, maximum=50)
    rows = db.scalars(
        select(InsiderTransaction)
        .where(InsiderTransaction.tenant_id == tenant_id,
               InsiderTransaction.issuer_ticker == ticker)
        .order_by(InsiderTransaction.id.desc()).limit(limit)
    ).all()
    return {"ticker": ticker, "insider_transactions": [
        {"insider": r.insider, "role": r.role or r.officer_title, "code": r.code,
         "acquired_disposed": r.acquired_disposed, "shares": r.shares,
         "price": r.price, "value": r.value, "date": r.tx_date,
         "rule_10b5_1": r.rule_10b5_1, "source_url": r.source_url}
        for r in rows]}


def _sanitize_allocations(raw: object) -> list[dict]:
    allocations: list[dict] = []
    if not isinstance(raw, list):
        return allocations
    for item in raw[:30]:
        if not isinstance(item, dict):
            continue
        entry = {}
        for key in ("ticker", "symbol", "name", "weight", "target_weight",
                    "percent", "percentage"):
            value = item.get(key)
            if isinstance(value, (str, int, float)) and not isinstance(value, bool):
                entry[key] = value[:40] if isinstance(value, str) else value
        if entry:
            allocations.append(entry)
    return allocations


def get_investment_plan(db: Session, tenant_id: int, arguments: dict) -> dict:
    if arguments:
        raise _invalid("La herramienta no admite argumentos")
    rows = db.scalars(
        select(InvestmentPlan)
        .where(InvestmentPlan.tenant_id == tenant_id,
               InvestmentPlan.status == "active")
        .order_by(InvestmentPlan.start_date.desc()).limit(10)
    ).all()
    return {"plans": [
        {"monthly_contribution": _number(r.monthly_contribution),
         "currency": r.monthly_contribution_currency,
         "start_date": _iso(r.start_date), "horizon_years": r.horizon_years,
         "status": r.status,
         "target_allocations": _sanitize_allocations(r.target_allocations)}
        for r in rows], "note": _DISCLAIMER}


def get_propicks(db: Session, tenant_id: int, arguments: dict) -> dict:
    """Selección ProPicks vigente: mismo payload que la API pública v1."""
    if set(arguments) - {"limit", "offset"}:
        raise _invalid("La herramienta solo admite limit y offset")
    from app.services.public_api import propicks_payload

    return propicks_payload(db, tenant_id, _limit(arguments, default=20, maximum=100),
                            offset=_offset(arguments))


def get_portfolio_summary(db: Session, tenant_id: int) -> dict:
    """Resumen de cartera del tenant autorizado en servidor, sin costes."""
    rows = db.execute(
        select(Position, Company)
        .join(Company, Company.id == Position.company_id)
        .where(Position.tenant_id == tenant_id, Position.quantity != 0)
        .order_by(Company.ticker).limit(100)
    ).all()
    positions = [
        {"ticker": company.ticker, "quantity": _number(position.quantity),
         "market_value_base": _number(position.market_value_base),
         "base_currency": position.base_currency, "as_of": _iso(position.as_of)}
        for position, company in rows
    ]
    return {"positions": positions, "count": len(positions),
            "total_market_value_base": sum(p["market_value_base"] or 0 for p in positions)}


def get_cash(db: Session, tenant_id: int) -> dict:
    rows = db.scalars(
        select(CashBalance).where(CashBalance.tenant_id == tenant_id)
        .order_by(CashBalance.currency).limit(20)
    ).all()
    return {"cash": [
        {"currency": r.currency, "balance": _number(r.balance),
         "settled_cash": _number(r.settled_cash), "as_of": _iso(r.as_of)}
        for r in rows]}



def get_community_feed(db: Session, arguments: dict) -> dict:
    from app.services import public_api

    query = _text(arguments, "query", maximum=120, required=False) or ""
    try:
        return public_api.community_feed_payload(
            db, limit=_limit(arguments, default=20, maximum=100),
            offset=_offset(arguments), query=query)
    except public_api.PublicApiError as exc:
        raise ErrorHerramienta(-32602, exc.message) from exc


def get_community_thesis(db: Session, arguments: dict) -> dict:
    from app.services import public_api

    pub_id = arguments.get("publication_id")
    if isinstance(pub_id, bool) or not isinstance(pub_id, int) or pub_id < 1:
        raise _invalid("Argumento 'publication_id' no valido: entero positivo del feed")
    include = arguments.get("include_content", False)
    if not isinstance(include, bool):
        raise _invalid("Argumento 'include_content' no valido: booleano")
    try:
        return public_api.community_detail_payload(db, pub_id, include_content=include)
    except public_api.PublicApiError as exc:
        raise ErrorHerramienta(-32602, exc.message) from exc


def _schema(properties: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": properties, "required": required,
            "additionalProperties": False}


# Fragmentos de inputSchema reutilizados. Cada argumento lleva descripcion
# (que es, de donde sale el valor, que pasa si se omite), default real del
# manejador y ejemplos cuando el formato no es obvio: un cliente IA debe
# poder llamar bien a la primera solo con tools/list, sin leer la doc.
_TICKER_PATTERN = r"^\s*[A-Za-z0-9][A-Za-z0-9.\-^=]{0,19}\s*$"
_TICKER_PROP = {
    "type": "string", "minLength": 1, "maxLength": 20,
    "pattern": _TICKER_PATTERN, "examples": ["SAN", "AAPL"],
    "description": "Ticker exacto del maestro de empresas, p. ej. 'SAN' o "
                   "'AAPL' (mayúsculas o minúsculas). Si solo conoces el "
                   "nombre, búscalo antes con consultar_empresas.",
}
_TICKER_OPCIONAL_PROP = {
    **_TICKER_PROP,
    "description": "Ticker exacto para filtrar por una empresa, p. ej. "
                   "'SAN'. Omítelo para no filtrar por empresa.",
}
_METRIC_PROP = {
    "type": "string", "minLength": 2, "maxLength": 120,
    "pattern": r"^\s*[A-Za-z][A-Za-z0-9_]{1,119}\s*$",
    "examples": ["roic", "net_margin"],
    "description": "Clave de métrica en minúsculas con guiones bajos, "
                   "p. ej. 'roic'. Descubre las claves disponibles de una "
                   "empresa con consultar_metricas_empresa / "
                   "consultar_financieros.",
}


def _limit_prop(default: int, maximum: int) -> dict:
    return {
        "type": "integer", "minimum": 1, "maximum": maximum,
        "default": default,
        "description": f"Máximo de filas a devolver (por defecto {default}; "
                       f"como máximo {maximum} por llamada).",
    }


def _offset_prop() -> dict:
    return {
        "type": "integer", "minimum": 0, "default": 0,
        "description": "Filas a saltar para paginar (por defecto 0). Si la "
                       "respuesta trae has_more=true, repite con "
                       "offset=next_offset.",
    }


def _ticker_limit_schema(default: int, maximum: int) -> dict:
    # El maximum anunciado es el del manejador: antes varias herramientas
    # anunciaban 60 y el servidor recortaba en silencio a 30/50.
    return _schema({"ticker": _TICKER_PROP,
                    "limit": _limit_prop(default, maximum)}, ["ticker"])


_TICKER_SCHEMA = _schema({"ticker": _TICKER_PROP}, ["ticker"])
_NO_ARGS_SCHEMA = _schema({}, [])
# Todas las herramientas devuelven un objeto JSON (structuredContent); las
# claves concretas las describe la descripcion de cada herramienta.
_OUTPUT_SCHEMA = {
    "type": "object", "additionalProperties": True,
    "description": "Objeto JSON con los datos pedidos (también en "
                   "structuredContent). Una lista vacía o un campo null "
                   "significa «sin datos registrados», no un error.",
}


# Contrato de la herramienta de último cierre. No normaliza el payload:
# cuando no existe una fila, currency y registered_at siguen ausentes.
_LATEST_CLOSE_OUTPUT_SCHEMA = {
    "type": "object",
    "description": "Último cierre registrado, no una cotización en tiempo real.",
    "properties": {
        "ticker": {"type": "string", "description": "Ticker del maestro de empresas."},
        "price": {
            "type": ["number", "null"],
            "description": "Precio de cierre en la unidad de currency. Null si no hay cierre registrado; no es cero ni un error.",
        },
        "currency": {
            "type": "string",
            "description": "Unidad de cotización (p. ej. GBp no equivale a GBP). Si falta en la fila, se usa la divisa de la ficha. Ausente sin cierre.",
        },
        "date": {
            "type": ["string", "null"], "format": "date",
            "description": "Fecha de mercado (AAAA-MM-DD) del cierre, no la hora de registro ni la de consulta. Null sin cierre.",
        },
        "source": {
            "type": ["string", "null"],
            "description": "Etiqueta de la fuente registrada. 'Fuente registrada' no identifica un proveedor. Null sin cierre.",
        },
        "registered_at": {
            "type": ["string", "null"],
            "description": "Fecha y hora ISO 8601 de actualización de la fila, si consta. No mide la vigencia del precio. Ausente sin cierre.",
        },
    },
    "required": ["ticker", "price", "date", "source"],
    "additionalProperties": False,
    "if": {"properties": {"price": {"type": "null"}}, "required": ["price"]},
    "then": {"properties": {"date": {"type": "null"}, "source": {"type": "null"},
                             "currency": False, "registered_at": False}},
    "else": {"properties": {"date": {"type": "string"}, "source": {"type": "string"}},
             "required": ["currency", "registered_at"]},
}


_WATCHLIST_OUTPUT_SCHEMA = {
    "type": "object",
    "description": "Una página de la watchlist de la cuenta autorizada, ordenada por símbolo.",
    "properties": {
        "watchlist": {
            "type": "array", "maxItems": _WATCHLIST_PAGE_LIMIT,
            "description": "Filas de esta página. Una lista vacía significa que no hay filas en el tramo solicitado.",
            "items": {
                "type": "object",
                "properties": {
                    "ticker": {"type": "string", "description": "Símbolo guardado en la watchlist."},
                    "company": {
                        "type": ["string", "null"],
                        "description": "Nombre de empresa registrado; null si no consta.",
                    },
                    "since": {
                        "type": ["string", "null"],
                        "description": "Fecha y hora ISO 8601 de alta de la fila, si consta. No es fecha de mercado.",
                    },
                },
                "required": ["ticker", "company", "since"],
                "additionalProperties": False,
            },
        },
        "count": {
            "type": "integer", "minimum": 0, "maximum": _WATCHLIST_PAGE_LIMIT,
            "description": "Número de filas de esta página, no total de la cuenta.",
        },
        "limit": {
            "type": "integer", "minimum": 1, "maximum": _WATCHLIST_PAGE_LIMIT,
            "description": "Tamaño máximo solicitado o aplicado por defecto.",
        },
        "offset": {"type": "integer", "minimum": 0, "description": "Desplazamiento aplicado a esta página."},
        "has_more": {"type": "boolean", "description": "Indica si queda otra página."},
        "next_offset": {
            "type": ["integer", "null"], "minimum": 1,
            "description": "Valor que se envía como offset para seguir. Null en la última página, también si está vacía.",
        },
    },
    "required": ["watchlist", "count", "limit", "offset", "has_more", "next_offset"],
    "additionalProperties": False,
    "if": {"properties": {"has_more": {"const": True}}, "required": ["has_more"]},
    "then": {"properties": {"next_offset": {"type": "integer"}}, "required": ["next_offset"]},
    "else": {"properties": {"next_offset": {"type": "null"}}, "required": ["next_offset"]},
}


# Scope de clave de usuario que exige cada herramienta (autoservicio MCP:
# la clave se crea en Ajustes con los scopes de la API pública v1 y solo
# ve datos del tenant dueño de la clave). Lo no listado es research:read.
TOOL_SCOPES = {
    "screener_empresas": "screener:read",
    "screener_lenguaje_natural": "screener:read",
    "consultar_screens_guardados": "screener:read",
    "consultar_screen_resultados": "screener:read",
    "consultar_valoracion": "valuation:read",
    "consultar_dca": "valuation:read",
    "consultar_dca_resumen": "valuation:read",
    "consultar_tesis": "thesis:read",
    "consultar_tesis_historial": "thesis:read",
    "consultar_seguimiento_tesis": "thesis:read",
    "consultar_watchlist": "watchlist:read",
    "consultar_alertas": "watchlist:read",
    "consultar_reglas_alerta": "watchlist:read",
    "consultar_cartera": "portfolio:read",
    "consultar_efectivo": "portfolio:read",
    "consultar_plan_inversion": "portfolio:read",
    "consultar_comunidad": "community:read",
    "consultar_tesis_comunidad": "community:read",
}


def build_registry(
    db: Session,
    *,
    portfolio_tenant_id: int | None,
    account_tenant_id: int | None = None,
    scopes: set[str] | None = None,
) -> RegistroMCP:
    """39 herramientas con maestro + cuenta + cartera habilitados.

    Sin permiso de cuenta solo se anuncian las 11 del maestro; sin permiso
    de cartera no existen consultar_cartera ni consultar_efectivo. Con
    ``scopes`` (clave API de usuario) solo se anuncian las herramientas
    cuyo scope tenga la clave: ni se listan ni responden las demás.
    """
    registro = RegistroMCP()

    def add(name, description, handler, schema, *, output_schema=None):
        if scopes is not None and TOOL_SCOPES.get(name, "research:read") not in scopes:
            return
        registro.registrar(Herramienta(
            name, description, handler, esquema=schema,
            esquema_salida=output_schema or OUTPUT_SCHEMAS.get(name, ACCOUNT_OUTPUT_SCHEMAS.get(name, _OUTPUT_SCHEMA))))

    add("consultar_empresas",
        "Busca empresas del maestro por ticker o por parte del nombre. "
        "Úsala primero cuando solo conoces el nombre: devuelve el ticker "
        "exacto (companies[].ticker) que piden el resto de herramientas, "
        "con bolsa, divisa, sector e industria. Solo lectura.",
        lambda args: search_companies(db, args),
        _schema({"query": {
                     "type": "string", "minLength": 1, "maxLength": 80,
                     "examples": ["Santander", "SAN", "Apple"],
                     "description": "Texto a buscar en ticker y nombre "
                                    "(contiene, sin distinguir mayúsculas)."},
                 "limit": _limit_prop(10, 20)}, ["query"]))
    add("consultar_empresa",
        "Ficha de una empresa (nombre, bolsa, divisa, sector, industria) "
        "con su último cierre registrado en latest_close (null si no hay "
        "cierre). Solo lectura.",
        lambda args: get_company(db, args), _TICKER_SCHEMA)
    add("consultar_ultimo_cierre",
        "Último cierre registrado de una empresa: price, currency, date y "
        "source. Es el cierre registrado, no cotización en tiempo real; "
        "cita siempre su fecha. price null = sin cierres registrados. "
        "Solo lectura.",
        lambda args: get_latest_close(db, args), _TICKER_SCHEMA,
        output_schema=_LATEST_CLOSE_OUTPUT_SCHEMA)
    add("consultar_historico_precios",
        "Cierres recientes de una empresa, del más nuevo al más viejo, "
        "cada uno con fecha, divisa y fuente (closes[]). Solo lectura.",
        lambda args: get_price_history(db, args), _ticker_limit_schema(30, 60))
    add("consultar_variacion_precio",
        "Variación porcentual del cierre en los últimos N días naturales "
        "(change_percent: 10 = 10 %, con los cierres latest y reference usados). "
        "Si la moneda se hereda de la ficha, no confirma la unidad del cierre. "
        "Normaliza subunidades de la misma moneda sin aplicar FX. "
        "change_percent null = faltan cierres o no son comparables. "
        "Solo lectura.",
        lambda args: get_price_change(db, args),
        _schema({"ticker": _TICKER_PROP,
                 "days": {"type": "integer", "minimum": 1, "maximum": 365,
                          "default": 30,
                          "description": "Ventana en días naturales hacia "
                                         "atrás desde el último cierre "
                                         "(por defecto 30)."}}, ["ticker"]))
    add("comparar_empresas",
        "Compara de 2 a 5 empresas en una llamada: ficha, último cierre y "
        "variación de 30 días de cada una (companies[]). Para una sola "
        "empresa usa consultar_empresa. Solo lectura.",
        lambda args: compare_companies(db, args),
        _schema({"tickers": {
            "type": "array", "items": _TICKER_PROP,
            "minItems": 2, "maxItems": 5, "uniqueItems": True,
            "examples": [["SAN", "BBVA", "CABK"]],
            "description": "De 2 a 5 tickers exactos y distintos."}},
            ["tickers"]))
    add("screener_empresas",
        "Screener estructurado del maestro por sector, bolsa, divisa y "
        "rango de precio de cierre. Pasa al menos un filtro; la respuesta "
        "dice qué filtros se entendieron. Para filtrar por métricas "
        "(ROIC, PER...) usa screener_lenguaje_natural. Solo lectura.",
        lambda args: screener_companies(db, args, tenant_id=account_tenant_id),
        _schema({"sector": {
                     "type": "string", "minLength": 1, "maxLength": 80,
                     "examples": ["Finanzas", "Technology"],
                     "description": "Texto que debe contener el sector o "
                                    "la industria. Descubre valores con "
                                    "consultar_sectores."},
                 "exchange": {
                     "type": "string", "minLength": 1, "maxLength": 80,
                     "examples": ["BME", "NASDAQ"],
                     "description": "Texto que debe contener la bolsa. "
                                    "Descubre valores con consultar_bolsas."},
                 "currency": {
                     "type": "string", "minLength": 3, "maxLength": 3,
                     "pattern": r"^[A-Za-z]{3}$", "examples": ["EUR", "USD"],
                     "description": "Divisa de cotización, código de 3 "
                                    "letras (EUR, USD...)."},
                 "price_min": {
                     "type": "number", "minimum": 0,
                     "description": "Precio de cierre mínimo registrado, "
                                    "en la divisa de cotización."},
                 "price_max": {
                     "type": "number", "minimum": 0,
                     "description": "Precio de cierre máximo registrado, "
                                    "en la divisa de cotización. Debe ser "
                                    ">= price_min."},
                 "limit": _limit_prop(20, 50)}, []))
    add("screener_lenguaje_natural",
        "Screener en lenguaje natural: «bancos en euros con ROIC mayor "
        "del 12 %». Entiende sector, bolsa, divisa, precio y métricas "
        "(ROIC, ROE, PER, EV/EBITDA, márgenes...); las métricas exigen "
        "permiso de cuenta. La respuesta lista los filtros entendidos: "
        "compruébalos antes de citar resultados. Solo lectura.",
        lambda args: screener_natural(db, args, tenant_id=account_tenant_id),
        _schema({"query": {
                     "type": "string", "minLength": 1, "maxLength": 300,
                     "examples": ["bancos en euros con ROIC mayor del 12 %",
                                  "tecnológicas en el NASDAQ con PER menor de 15"],
                     "description": "Frase con los filtros, en español o "
                                    "inglés."},
                 "limit": _limit_prop(20, 50)}, ["query"]))
    add("consultar_sectores",
        "Sectores del maestro con número de empresas (sectors[]). Úsala "
        "para descubrir valores válidos del filtro sector del screener. "
        "Sin argumentos. Solo lectura.",
        lambda args: list_sectors(db, args), _NO_ARGS_SCHEMA)
    add("consultar_bolsas",
        "Bolsas y divisas del maestro con número de empresas "
        "(exchanges[]). Úsala para descubrir valores válidos de los "
        "filtros exchange y currency del screener. Sin argumentos. "
        "Solo lectura.",
        lambda args: list_exchanges(db, args), _NO_ARGS_SCHEMA)
    add("consultar_resultados_proximos",
        "Próximas fechas de resultados registradas (earnings[]: ticker, "
        "date, session, confirmed, source), opcionalmente de una sola "
        "empresa. Solo lectura.",
        lambda args: upcoming_earnings(db, args),
        _schema({"ticker": _TICKER_OPCIONAL_PROP,
                 "days": {"type": "integer", "minimum": 1, "maximum": 180,
                          "default": 30,
                          "description": "Ventana en días desde hoy "
                                         "(por defecto 30)."},
                 "limit": _limit_prop(20, 50)}, []))

    if account_tenant_id is not None:
        tenant = account_tenant_id
        add("consultar_valoracion",
            "Valoración de una empresa en tu cuenta: nivel actual "
            "(valuation_level), valor justo, margen y escenarios de la "
            "tesis (thesis_scenarios), con el último cierre. Campos null "
            "= aún sin valoración/tesis registrada. Solo lectura.",
            lambda args: get_valuation(db, tenant, args), _TICKER_SCHEMA)
        add("consultar_tesis",
            "Última tesis publicada de una empresa en tu cuenta: resumen "
            "ejecutivo, rating, escenarios (bear/base/bull), hipótesis y "
            "criterios de invalidación. thesis null = sin tesis publicada. "
            "Para versiones anteriores usa consultar_tesis_historial. "
            "Solo lectura.",
            lambda args: get_thesis(db, tenant, args), _TICKER_SCHEMA)
        add("consultar_tesis_historial",
            "Historial de versiones publicadas de la tesis de una empresa, "
            "de la más nueva a la más vieja (versions[], resumen corto). "
            "Solo lectura.",
            lambda args: get_thesis_history(db, tenant, args),
            _ticker_limit_schema(10, 30))
        add("consultar_moat",
            "Foso competitivo (moat) de una empresa por tipo, fuerza, "
            "tendencia y persistencia (moat[]). Lista vacía = sin "
            "evaluación registrada. Solo lectura.",
            lambda args: get_moat(db, tenant, args), _TICKER_SCHEMA)
        add("consultar_noticias_empresa",
            "Noticias registradas de una empresa, de la más nueva a la más "
            "vieja (news[]: título, fecha, fuente, url, resumen y "
            "materialidad 0-100). Solo lectura.",
            lambda args: get_company_news(db, tenant, args),
            _ticker_limit_schema(10, 30))
        add("consultar_noticias_recientes",
            "Noticias recientes de tu cuenta (todas las empresas), de la "
            "más nueva a la más vieja, filtrables por materialidad mínima. "
            "Para una empresa concreta usa consultar_noticias_empresa. "
            "Solo lectura.",
            lambda args: get_recent_news(db, tenant, args),
            _schema({"limit": _limit_prop(20, 50),
                     "min_materiality": {
                         "type": "integer", "minimum": 0, "maximum": 100,
                         "default": 0,
                         "description": "Materialidad mínima 0-100 "
                                        "(por defecto 0 = todas)."}}, []))
        add("consultar_watchlist",
            "Watchlist de tu cuenta, ordenada por símbolo (watchlist[], "
            "count de la página). Si has_more es true, usa next_offset "
            "como offset en otra llamada hasta agotar la lista. "
            "Solo lectura.",
            lambda args: get_watchlist(db, tenant, args),
            _schema({"limit": _limit_prop(_WATCHLIST_PAGE_LIMIT,
                                          _WATCHLIST_PAGE_LIMIT),
                     "offset": _offset_prop()}, []),
            output_schema=_WATCHLIST_OUTPUT_SCHEMA)
        add("consultar_alertas",
            "Alertas de investigación de tu cuenta por estado (alerts[]: "
            "ticker, severidad, tipo, título, mensaje y fechas), de la más "
            "nueva a la más vieja. Solo lectura.",
            lambda args: get_alerts(db, tenant, args),
            _schema({"status": {
                         "type": "string", "minLength": 1, "maxLength": 40,
                         "default": "open", "examples": ["open"],
                         "description": "Estado de la alerta (por defecto "
                                        "'open' = abiertas)."},
                     "limit": _limit_prop(20, 50)}, []))
        add("consultar_reglas_alerta",
            "Reglas de alerta de tu cuenta y su último disparo (rules[]: "
            "ticker, nombre, tipo, severidad, activa, disparos). "
            "Solo lectura.",
            lambda args: get_alert_rules(db, tenant, args),
            _schema({"limit": _limit_prop(50, 100)}, []))
        add("consultar_dca",
            "Estado DCA (compra periódica por niveles de precio) de tu "
            "cuenta: nivel actual, precios de nivel y fecha de señal por "
            "ticker (dca[]). Sin ticker, todos. Para el conteo por nivel "
            "usa consultar_dca_resumen. Solo lectura.",
            lambda args: get_dca(db, tenant, args),
            _schema({"ticker": _TICKER_OPCIONAL_PROP}, []))
        add("consultar_dca_resumen",
            "Resumen DCA de tu cuenta: cuántas empresas hay en cada nivel "
            "(by_level[]) y total. Sin argumentos. Solo lectura.",
            lambda args: get_dca_summary(db, tenant, args), _NO_ARGS_SCHEMA)
        add("consultar_screens_guardados",
            "Screens guardados de tu cuenta (screens[]: nombre, "
            "descripción, nº de criterios, activo, última ejecución). El "
            "nombre exacto es el que pide consultar_screen_resultados. "
            "Sin argumentos. Solo lectura.",
            lambda args: get_saved_screens(db, tenant, args), _NO_ARGS_SCHEMA)
        add("consultar_screen_resultados",
            "Empresas que cumplen hoy un screen guardado de tu cuenta "
            "(matches[] con ficha y fechas de coincidencia). Descubre los "
            "nombres con consultar_screens_guardados. Solo lectura.",
            lambda args: get_screen_results(db, tenant, args),
            _schema({"name": {
                         "type": "string", "minLength": 1, "maxLength": 240,
                         "description": "Nombre exacto del screen guardado "
                                        "(sin distinguir mayúsculas), tal "
                                        "como sale en "
                                        "consultar_screens_guardados."},
                     "limit": _limit_prop(50, 100)}, ["name"]))
        add("consultar_metricas_empresa",
            "Últimas métricas calculadas de una empresa (metrics[]: clave, "
            "valor, unidad, periodo y confianza). Úsala para descubrir "
            "qué claves de métrica existen antes de pedir su histórico "
            "con consultar_metrica. Solo lectura.",
            lambda args: get_company_metrics(db, tenant, args),
            _ticker_limit_schema(30, 60))
        add("consultar_metrica",
            "Histórico de una métrica calculada de una empresa (values[] "
            "por año/trimestre fiscal). Descubre la clave exacta con "
            "consultar_metricas_empresa. Solo lectura.",
            lambda args: get_metric_history(db, tenant, args),
            _schema({"ticker": _TICKER_PROP, "metric": _METRIC_PROP,
                     "limit": _limit_prop(20, 60)},
                    ["ticker", "metric"]))
        add("consultar_financieros",
            "Últimos datos financieros reportados de una empresa por "
            "métrica (facts[]: clave, valor, unidad, periodo, fecha de "
            "presentación). Con metric, solo esa clave. Difiere de "
            "consultar_metricas_empresa (métricas calculadas por "
            "GerarAI). Solo lectura.",
            lambda args: get_financials(db, tenant, args),
            _schema({"ticker": _TICKER_PROP,
                     "metric": {**_METRIC_PROP,
                                "description": "Clave financiera opcional "
                                               "para filtrar por una sola "
                                               "métrica. Omítela para "
                                               "todas."},
                     "limit": _limit_prop(30, 60)}, ["ticker"]))
        add("consultar_dividendos",
            "Dividendos registrados de una empresa (dividends[]: fecha "
            "ex-dividendo, fecha de pago, importe, divisa y fuente), del "
            "más reciente al más antiguo. Solo lectura.",
            lambda args: get_dividends(db, tenant, args),
            _ticker_limit_schema(20, 60))
        add("consultar_catalizadores",
            "Catalizadores registrados de una empresa (catalysts[]: "
            "título, fecha prevista, tipo, materialidad y estado). "
            "Solo lectura.",
            lambda args: get_catalysts(db, tenant, args),
            _ticker_limit_schema(20, 50))
        add("consultar_promesas_directivos",
            "Promesas de los directivos de una empresa y su cumplimiento "
            "(promises[]: promesa, fecha, periodo esperado, métrica, "
            "objetivo, valor real y estado). Solo lectura.",
            lambda args: get_management_promises(db, tenant, args),
            _ticker_limit_schema(20, 50))
        add("consultar_seguimiento_tesis",
            "Cuellos de botella e hitos en seguimiento de la tesis de una "
            "empresa (watch_items[]: tipo, etiqueta, ventana esperada, "
            "estado y materialidad). Solo lectura.",
            lambda args: get_thesis_watch(db, tenant, args),
            _ticker_limit_schema(30, 60))
        add("consultar_pares",
            "Empresas pares seleccionadas para comparar con una empresa "
            "(peers[] con ficha y score de similitud). Para compararlas "
            "después usa comparar_empresas con sus tickers. Solo lectura.",
            lambda args: get_peers(db, tenant, args),
            _ticker_limit_schema(10, 30))
        add("consultar_insiders",
            "Operaciones de insiders registradas de una empresa "
            "(insider_transactions[]: insider, cargo, código, acciones, "
            "precio, fecha y fuente; Form 4 en EE. UU.). Solo lectura.",
            lambda args: get_insiders(db, tenant, args),
            _ticker_limit_schema(20, 50))
        add("consultar_propicks",
            "Selección ProPicks vigente: run, fecha y empresas aptas "
            "ordenadas por rank con score y métricas. shared=true si es "
            "la selección pública de otro workspace porque tu cuenta aún "
            "no tiene run útil. Pagina con limit/offset si has_more. "
            "Solo lectura.",
            lambda args: get_propicks(db, tenant, args),
            _schema({"limit": _limit_prop(20, 100),
                     "offset": _offset_prop()}, []))
        add("consultar_plan_inversion",
            "Plan de inversión activo de tu cuenta: aportación mensual, "
            "divisa, horizonte y asignación objetivo (plans[]). Sin "
            "argumentos. Solo lectura.",
            lambda args: get_investment_plan(db, tenant, args), _NO_ARGS_SCHEMA)
        add("consultar_comunidad",
            "Feed de tesis de la comunidad visible para tu cuenta "
            "(públicas y tuyas; nunca privadas ajenas). Busca por título, "
            "ticker o autor con query; el id de cada tesis es el "
            "publication_id de consultar_tesis_comunidad. Pagina con "
            "limit/offset si has_more. Solo lectura.",
            lambda args: get_community_feed(db, args),
            _schema({"query": {
                         "type": "string", "minLength": 1, "maxLength": 120,
                         "description": "Texto opcional a buscar en título, "
                                        "ticker o autor. Omítelo para el "
                                        "feed completo."},
                     "limit": _limit_prop(20, 100),
                     "offset": _offset_prop()}, []))
        add("consultar_tesis_comunidad",
            "Detalle de una tesis de la comunidad por publication_id del "
            "feed (consultar_comunidad). include_content=true adjunta el "
            "texto acotado solo si puedes leerla entera. Solo lectura.",
            lambda args: get_community_thesis(db, args),
            _schema({"publication_id": {
                         "type": "integer", "minimum": 1,
                         "description": "Id de la publicación tal como sale "
                                        "en consultar_comunidad."},
                     "include_content": {
                         "type": "boolean", "default": False,
                         "description": "true para adjuntar el texto de la "
                                        "tesis (acotado); por defecto "
                                        "false = solo metadatos y resumen."}},
                    ["publication_id"]))

    if portfolio_tenant_id is not None:
        def cartera(args: dict) -> dict:
            if args:
                raise _invalid("La herramienta no admite argumentos")
            return get_portfolio_summary(db, portfolio_tenant_id)

        def efectivo(args: dict) -> dict:
            if args:
                raise _invalid("La herramienta no admite argumentos")
            return get_cash(db, portfolio_tenant_id)

        add("consultar_cartera",
            "Cartera de tu cuenta: posiciones (ticker, cantidad, valor de "
            "mercado en divisa base y fecha) y total, sin costes. Sin "
            "argumentos. Solo lectura.",
            cartera, _NO_ARGS_SCHEMA)
        add("consultar_efectivo",
            "Efectivo de tu cuenta por divisa (cash[]: saldo, efectivo "
            "liquidado y fecha). Sin argumentos. Solo lectura.",
            efectivo, _NO_ARGS_SCHEMA)
    return registro
