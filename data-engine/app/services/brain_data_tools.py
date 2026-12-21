"""Read-only, tenant-scoped answers to concrete Cerebro data questions.

No provider calls, ingestion, writes or invented current quotes. A stored price
is always dated. Ratios reuse the screener's audited annual EPS/currency rules.
"""
from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from urllib.parse import quote

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.i18n import current_language_is_english as _english
from app.core.local_date import local_today
from app.models import (
    Company,
    ConnectorState,
    DividendRecord,
    EarningsDate,
    InsiderTransaction,
    MarketPrice,
    NewsEvent,
    Position,
    ThesisVersion,
)
from app.schemas import ChatResponse
from app.services.investment_plan_service import InvestmentPlanService, sector_label_es
from app.services.portfolio_fx_service import PortfolioFXService
from app.services.screener_fundamentals import load_screener_ratios
from app.valuation.margin_convention import (
    guarded_stored_margin,
    historical_margin_note,
    percent_sanity_reason_es,
)

_MAX_DRAFTS_SHOWN = 5
# Con cientos de tesis publicadas, volcarlas todas ahogaba la respuesta y
# adjuntaba una fuente por tesis (contador de fuentes imposible de cuadrar
# con lo visible). Se resume: total, las prioritarias y cuántas quedan.
_MAX_ACTIVE_SHOWN = 10


def _number(value) -> str:
    return f"{float(value):,.2f}".replace(",", "\x07").replace(".", ",").replace("\x07", ".")


def _money(value, currency) -> str:
    """USD en formato en-US ($120.50); el resto de divisas, es-ES con su código."""
    if currency == "USD":
        return f"${float(value):,.2f}"
    return f"{_number(value)} {currency or ''}".strip()


from app.services.company_catalog import all_companies
from app.services.display_es import fecha_es as _fecha_es
from app.services.display_es import source_label as _source_label
from app.services.dividend_records import records_in_position_currency, resolve_yahoo_events
from app.services.position_value import gross_weight_pct, position_base_value


def _link(company: Company, view: str = "financials") -> str:
    return f"/research/{quote(company.ticker, safe='')}?view={view}"


def _response(lines: list[str], sources: list[dict], path: str) -> ChatResponse:
    return ChatResponse(answer="\n\n".join(lines), sources=sources, model="deterministic",
                        prompt_version="brain-data-v1", confidence=0,
                        llm_trace={"path": path, "provider_calls": 0, "generated": False})


def _source(kind: str, ident, title: str, url: str) -> dict:
    return {"type": kind, "id": ident, "title": title, "url": url}


def _company_data(db: Session, company: Company) -> tuple[list[str], list[dict]]:
    price = db.scalar(select(MarketPrice).where(
        MarketPrice.company_id == company.id, MarketPrice.date <= date.today(),
        MarketPrice.close > 0, MarketPrice.source.not_in(["seed", "test", "mock", "dummy", "placeholder"]),
    ).order_by(MarketPrice.date.desc()).limit(1))
    lines = [f"**{company.ticker} · {company.name}**"]
    sources: list[dict] = []
    if price is None:
        lines.append("Precio: sin cotización válida almacenada.")
    else:
        # Unidad real de la cotización (A19): el cierre guardado puede venir
        # en peniques (GBp) o en otra divisa que las cuentas (SHEL.L); se
        # rotulaba con company.currency tal cual (2500 GBp como «2.500 GBP»,
        # x100 frente a la ficha). listing_price pasa a la divisa principal
        # de SU cotización; sin unidad verificable no se enseña con divisa
        # supuesta, como ya hace chat_service.
        from app.services.price_units import listing_price

        shown = listing_price(
            Decimal(str(price.close)), quote_currency=price.quote_currency, company=company,
        )
        if shown is None:
            lines.append(f"Último precio almacenado: sin unidad verificable "
                         f"({_fecha_es(price.date)}, {_source_label(price.source)}); "
                         "no lo muestro con una divisa supuesta.")
        else:
            lines.append(f"Último precio almacenado: {_money(shown[0], shown[1])} "
                         f"({_fecha_es(price.date)}, {_source_label(price.source)}). No es una cotización en directo.")
        sources.append(_source("market_price", price.id, f"Precio {company.ticker} · {price.date}", _link(company)))
    ratio = load_screener_ratios(db, {company.ticker}).get(company.ticker, {}) if price else {}
    pe = ratio.get("pe")
    if pe is None:
        lines.append("PER: sin dato calculable guardado; hace falta un precio reciente y un BPA TTM o anual positivo, verificado y en la misma moneda.")
    else:
        fact = ratio.get("ratioProvenance", {}).get("facts", {}).get("pe", {})
        # Fecha del precio que entra en el PER (A19): la línea decía
        # «cierre {period_end}» con el cierre del BPA, que se lee como la
        # fecha del precio; son dos fechas distintas y se nombran las dos.
        price_date = ratio.get("ratioProvenance", {}).get("price", {}).get("date")
        price_note = f"precio del {str(price_date)[:10]}; " if price_date else ""
        if fact.get("kind") == "ttm":
            # PER canónico TTM (A17): no es anual ni previsto; etiquetarlo
            # como BPA anual sería falso.
            lines.append(f"PER TTM: {_number(pe)} veces ({price_note}BPA TTM con cierre {fact.get('period_end')}); "
                         "precio / beneficio diluido por acción de los últimos doce meses, "
                         "misma definición que la ficha. No es un PER previsto.")
            sources.append(_source("financial_fact", None, f"BPA TTM {company.ticker} · {fact.get('period_end')}", _link(company)))
        else:
            lines.append(f"PER sobre BPA anual: {_number(pe)} veces ({price_note}ejercicio {fact.get('year')}); "
                         "precio / beneficio diluido por acción. No es un PER previsto ni de los últimos doce meses.")
            sources.append(_source("financial_fact", fact.get("id"), f"BPA anual {company.ticker} · {fact.get('year')}", _link(company)))
    return lines, sources


_NAME_NOISE = {"inc", "corp", "co", "company", "the", "sa", "plc", "ltd", "nv", "ag", "se", "holdings", "group"}


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _company_in_question(db: Session, question: str) -> Company | None:
    """Empresa del catalogo nombrada por ticker o nombre; None si hay 0 o varias."""
    squashed = _squash(question)
    found: dict[int, Company] = {}
    for company in all_companies(db):
        core = _squash(" ".join(w for w in re.split(r"[\s,.]+", company.name.lower()) if w and w not in _NAME_NOISE))
        by_ticker = re.search(rf"(?<![A-Za-z0-9]){re.escape(company.ticker)}(?![A-Za-z0-9])", question) is not None
        if by_ticker or (len(core) >= 4 and core in squashed):
            found[company.id] = company
    return next(iter(found.values())) if len(found) == 1 else None


_MONTHS_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _date_en(value) -> str:
    """«Aug 20, 2026» (date/datetime o ISO); None → «N/A»."""
    if value is None:
        return "N/A"
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value[:10])
        except ValueError:
            return value
    return f"{_MONTHS_EN[value.month - 1]} {value.day}, {value.year}"


def _money_en(value, currency) -> str:
    """$120.50 para USD; el resto, 1,234.50 con su código."""
    if currency == "USD":
        return f"${float(value):,.2f}"
    return f"{float(value):,.2f} {currency or ''}".strip()


def _dividend_line_en(company: Company, record: DividendRecord) -> str:
    pay = f", paid {_date_en(record.pay_date)}" if record.pay_date else ""
    source = _source_label(record.source) if record.source else "source not recorded"
    return (f"{company.ticker}: {_money_en(record.amount, record.currency)} per share, "
            f"ex-dividend {_date_en(record.ex_date)}{pay} ({source}).")


# Con el inglés elegido: «How much MSFT dividends have I received?», «What
# dividends have I received this year?» son de tu cartera (en español,
# «cobrado» / «mis dividendos»).
_PORTFOLIO_DIVIDENDS_EN_RE = re.compile(
    r"(?i)\bmy\s+(?:portfolio|positions|holdings|shares|stocks|dividends)\b"
    r"|\b(?:receive[ds]?|collect(?:ed)?|earned|been\s+paid|did\s+I\s+(?:get|earn))\b|\bmy\s+dividend\s+(?:yield|income)\b"
)
_LAST_YEAR_EN_RE = re.compile(r"(?i)\blast\s+(?:year|fiscal\s+year)\b")


def _dividend_line(company: Company, record: DividendRecord) -> str:
    pay = f", pago {_fecha_es(record.pay_date)}" if record.pay_date else ""
    return (f"{company.ticker}: {_money(record.amount, record.currency)} por acción, "
            f"ex-dividendo {_fecha_es(record.ex_date)}{pay} ({_source_label(record.source)}).")


_YEAR_IN_QUESTION_RE = re.compile(r"\b(20\d{2})\b(?!\s*(?:acci[oó]n(?:es)?|t[ií]tulos?|participaciones|euros?|eur|€"
                                  r"|d[oó]lar(?:es)?|usd|shares?|stocks?|dollars?)(?!\w))", re.IGNORECASE)
_LAST_YEAR_IN_QUESTION_RE = re.compile(r"(?i)\b(?:a[nñ]o|ejercicio)\s+pasado\b")


def _year_in_question(question: str, today: date) -> int:
    """Año que pide la pregunta («2025», «el año pasado»); si no, el actual.

    «con mis 2000 acciones» o «2025 euros» son cantidades, no el año.
    """
    explicit = _YEAR_IN_QUESTION_RE.search(question or "")
    if explicit:
        return int(explicit.group(1))
    if _LAST_YEAR_IN_QUESTION_RE.search(question or ""):
        return today.year - 1
    return today.year


def _ledger_dividends_line(db: Session, year: int, english: bool, ticker: str | None = None) -> str | None:
    """Dividendos COBRADOS según tus operaciones guardadas (filas de dividendo del
    libro, en euros como el informe fiscal), o None si no hay o no se pueden calcular.

    El resto de la respuesta lee los dividendos DECLARADOS por el proveedor; sin
    ellos decía «No hay dividendos guardados…» aunque tu libro (p. ej. el CSV de
    IBKR) tuviera los cobros, y el bloque fiscal del mismo chat los contaba.
    """
    from app.services.tax_report_service import TaxReportService

    try:
        data = TaxReportService().compute_report(db, year, include_filing=False)
    except Exception:  # noqa: BLE001 - el informe nunca rompe el chat
        db.rollback()
        return None
    summary = (data or {}).get("summary") or {}
    gross = summary.get("total_dividends_base")
    withheld = summary.get("total_withholding_base")
    if ticker is not None:
        # «¿cuánto cobré de dividendos de MSFT?»: solo esa empresa (antes, con una
        # empresa nombrada no se miraba el libro y decía «No hay dividendos guardados»).
        bucket = next((b for b in (data or {}).get("dividends") or [] if b.get("ticker") == ticker), None)
        gross = bucket.get("dividends_base") if bucket else None
        withheld = bucket.get("withholding_base") if bucket else None
    if not gross:
        return None
    of = "" if ticker is None else (f" from {ticker}" if english else f" de {ticker}")
    withheld_display = (
        "N/A" if english else "N/D"
    ) if withheld is None else (_money_en(withheld, "EUR") if english else _money(withheld, "EUR"))
    if english:
        return (f"In your saved trades for {year}: {_money_en(gross, 'EUR')} of gross dividends received{of} and "
                f"{withheld_display} withheld at source (in euros, as in the tax report).")
    return (f"En tus operaciones guardadas de {year} constan {_money(gross, 'EUR')} de dividendos brutos cobrados{of} "
            f"y {withheld_display} de retención en origen (en euros, como en el informe fiscal).")


def _dividend_answer(db: Session, question: str, tenant: int) -> ChatResponse | None:
    """Dividendos GUARDADOS (declarados por el proveedor); nada proyectado ni inventado."""
    today = local_today()  # año/día del usuario (Madrid), no el UTC del servidor
    # «¿Cuál es mi rentabilidad por dividendo?» / «¿cuáles son mis dividendos?»
    # también son de la cartera (antes, la rentabilidad sobre coste o nada).
    english = _english()
    portfolio = bool(re.search(
        r"(?i)\bmi\s+cartera\b|\bmis\s+(?:posiciones|acciones|empresas|dividendos)\b|\bcobr\w*\b"
        r"|\bmi\s+(?:rentabilidad|rendimiento)\s+(?:por|de|del)\s+dividendos?\b",
        question,
    )) or (english and bool(_PORTFOLIO_DIVIDENDS_EN_RE.search(question)))
    line_for = _dividend_line_en if english else _dividend_line
    money = _money_en if english else _money
    named = _company_in_question(db, question)
    company = None if portfolio else named
    if company is not None:
        kept, uncertain = resolve_yahoo_events(db.scalars(select(DividendRecord).where(
            DividendRecord.company_id == company.id, DividendRecord.tenant_id == tenant,
        ).order_by(DividendRecord.ex_date.desc()).limit(40)).all())
        records = sorted(kept, key=lambda r: r.ex_date, reverse=True)
        label = "Dividend" if english else "Dividendo"
        sources = [_source("dividend_record", r.id, f"{label} {company.ticker} · {r.ex_date}", _link(company)) for r in records[:1]]
        upcoming = sorted((r for r in records if r.ex_date >= today), key=lambda r: r.ex_date)
        past = [r for r in records if r.ex_date < today]
        if not records and not uncertain:
            return _response([
                f"I don't have any saved dividends for {company.ticker}. I haven't checked the provider live."
                if english else
                f"No tengo dividendos guardados de {company.ticker}. No he consultado el proveedor en directo."
            ], [], "company_dividends")
        lines = [f"**{'Saved dividends for' if english else 'Dividendos guardados de'} {company.ticker} · {company.name}**"]
        if upcoming:
            lines.append(("Next declared: " if english else "Próximo declarado: ") + line_for(company, upcoming[0]))
            sources = [_source("dividend_record", upcoming[0].id, f"{label} {company.ticker} · {upcoming[0].ex_date}", _link(company))]
        else:
            lines.append("There is no saved upcoming declared dividend." if english
                         else "No hay un próximo dividendo declarado guardado.")
        if past:
            lines.append(("Last paid (saved): " if english else "Último pagado guardado: ") + line_for(company, past[0]))
            sources.append(_source("dividend_record", past[0].id, f"{label} {company.ticker} · {past[0].ex_date}", _link(company)))
        for event in uncertain:
            amounts = f"{', '.join(str(a.normalize()) for a in event.amounts)} {event.currency}"
            lines.append(
                f"Uncertain amount on {_date_en(event.ex_date)}: {amounts}; I don't treat it as valid."
                if english else
                f"Importe incierto el {_fecha_es(event.ex_date)}: {amounts}; no lo doy por válido.")
        return _response(lines, sources, "company_dividends")
    if not portfolio:
        return None
    rows = db.execute(select(Position, Company).join(Company, Company.id == Position.company_id).where(
        Position.tenant_id == tenant, Position.quantity > 0)).all()
    if not rows:
        ledger = (_ledger_dividends_line(db, _year_in_question(question, today), english)
                  if re.search(r"(?i)\bcobr\w*|\b(?:received|collected|earned)\b", question) else None)
        return _response([*([ledger] if ledger else []),
                          "There are no open positions in your portfolio." if english
                          else "No hay posiciones abiertas en tu cartera."], [], "portfolio_dividends")
    # «¿Cuántos dividendos he cobrado de MSFT?»: solo esa posición (antes,
    # toda la cartera).
    if named is not None:
        rows = [row for row in rows if row[1].id == named.id]
        if not rows:
            # Ya vendida: lo cobrado de ella sigue en tu libro.
            sold_ledger = (_ledger_dividends_line(db, _year_in_question(question, today), english, named.ticker)
                           if re.search(r"(?i)\bcobr\w*|\b(?:received|collected|earned)\b", question) else None)
            if sold_ledger:
                return _response([sold_ledger], [], "portfolio_dividends")
            return _response([
                f"You don't hold {named.ticker} in your portfolio right now; portfolio dividends "
                "are calculated with the shares you hold today."
                if english else
                f"No tienes {named.ticker} en tu cartera ahora mismo; los dividendos de la cartera "
                "se calculan con las acciones que tienes hoy."
            ], [], "portfolio_dividends")
    lines, sources, totals, without, uncertain_tickers = [], [], {}, [], []
    # Lote anti N+1: una consulta de dividendos del año para TODAS las
    # posiciones (misma ventana y orden por ex_date), agrupada por empresa.
    # «¿Cuántos dividendos he cobrado en 2025?» / «el año pasado»: antes
    # respondía siempre con el año en curso («… para 2026»).
    year = _year_in_question(question, today)
    if english and not _YEAR_IN_QUESTION_RE.search(question or "") and _LAST_YEAR_EN_RE.search(question or ""):
        year = today.year - 1
    year_start, year_end = date(year, 1, 1), date(year, 12, 31)
    company_ids = sorted({comp.id for _, comp in rows})
    dividends_by_company: dict[int, list[DividendRecord]] = {cid: [] for cid in company_ids}
    if company_ids:
        for record in db.scalars(select(DividendRecord).where(
            DividendRecord.company_id.in_(company_ids), DividendRecord.tenant_id == tenant,
            DividendRecord.ex_date >= year_start, DividendRecord.ex_date <= year_end,
        ).order_by(DividendRecord.company_id, DividendRecord.ex_date)).all():
            dividends_by_company[record.company_id].append(record)
    for position, comp in sorted(rows, key=lambda r: r[1].ticker):
        kept, uncertain = resolve_yahoo_events(dividends_by_company[comp.id])
        if uncertain:
            uncertain_tickers.append(comp.ticker)
            continue
        # GBX (peniques) frente a GBp/GBP de la posicion: misma moneda, sin FX.
        records = records_in_position_currency(kept, position.currency)
        if not records:
            without.append(comp.ticker)
            continue
        amount = sum((r.amount for r in records), Decimal("0")) * Decimal(str(position.quantity))
        totals[position.currency] = totals.get(position.currency, Decimal("0")) + amount
        if english:
            lines.append(f"- {comp.ticker}: {len(records)} payment{'' if len(records) == 1 else 's'} in {year}, "
                         f"{_money_en(amount, position.currency)} ({float(position.quantity):,.2f} shares, gross amounts "
                         "from the provider; Yahoo's are split-adjusted).")
        else:
            lines.append(f"- {comp.ticker}: {len(records)} pago(s) en {year}, {_money(amount, position.currency)} "
                         f"({_number(position.quantity)} acciones, importes brutos del proveedor; los de Yahoo van ajustados por splits).")
        sources.append(_source("dividend_record", records[-1].id,
                               f"{'Dividend' if english else 'Dividendo'} {comp.ticker} · {records[-1].ex_date}", _link(comp)))
    if not lines and not uncertain_tickers:
        ledger = _ledger_dividends_line(db, year, english, named.ticker if named is not None else None)
        if ledger:
            whose = ("your open positions" if english else "tus posiciones abiertas") if named is None else named.ticker
            return _response([
                ledger,
                f"The provider has no saved declared dividends from {whose} for {year}."
                if english else
                f"El proveedor no tiene dividendos declarados guardados de {whose} para {year}.",
            ], [_source("tax_report", year, f"{'Tax report' if english else 'Informe fiscal'} {year}", "/taxes")],
                "portfolio_dividends")
        if named is not None:
            return _response([
                f"There are no saved dividends from {named.ticker} for {year}. I haven't checked the provider live."
                if english else
                f"No hay dividendos guardados de {named.ticker} para {year}. No he consultado el proveedor en directo."
            ], [], "portfolio_dividends")
        return _response([
            f"There are no saved dividends from your positions for {year}. I haven't checked the provider live."
            if english else
            f"No hay dividendos guardados de tus posiciones para {year}. No he consultado el proveedor en directo."
        ], [], "portfolio_dividends")
    if english:
        head = (f"Saved declared dividends from your open positions in {year} "
                "(gross, current share count per share as reported by the provider):")
    else:
        head = f"Dividendos declarados guardados de tus posiciones abiertas en {year} (brutos, cantidad actual por acción según el proveedor):"
    total = "Total: " + " · ".join(f"{money(v, cur)}" for cur, v in sorted(totals.items())) + "."
    if english:
        tail = [f"No saved dividends: {', '.join(without)}."] if without else []
        if uncertain_tickers:
            tail.append(f"Left out of the total because the amount is uncertain: {', '.join(uncertain_tickers)}.")
    else:
        tail = [f"Sin dividendos guardados: {', '.join(without)}."] if without else []
        if uncertain_tickers:
            tail.append(f"Excluidos del total por importe incierto: {', '.join(uncertain_tickers)}.")
    return _response([head, *lines, total, *tail], sources, "portfolio_dividends")


# --- Noticias del Cerebro: materiales y en español -------------------------
# Capturas 2026-12-21: «¿Qué noticias hay de mis empresas?» volcaba titulares
# en inglés y ruido local (conductor de Uber fallecido, reunión de AA en
# Brookfield pueblo) porque la ruta ordenaba solo por fecha y no miraba la
# materialidad ya calculada en ingesta. Regla: solo hechos materiales
# (score >= 5, nivel B o superior) y nunca titular en inglés sin traducir:
# traducción cacheada si existe; si no, descriptor español del tipo de hecho
# (sin inventar detalle) y el original queda en la fuente enlazada.
MATERIAL_NEWS_MIN_SCORE = 5
_EVENT_TYPE_ES = {
    "dilution": "Emisión o dilución de acciones",
    "earnings": "Resultados o previsiones",
    "regulatory": "Hecho regulatorio",
    "financiacion": "Financiación",
    "cliente": "Cliente o acuerdo comercial",
    "contract": "Contrato o acuerdo",
    "capital_allocation": "Asignación de capital",
    "produccion": "Producción u operaciones",
    "lanzamiento": "Lanzamiento",
    "permiso": "Permiso o autorización",
    "capacidad": "Capacidad operativa",
    "filing": "Documento oficial presentado",
    "dividend": "Dividendo",
    "insider": "Movimiento de insiders",
    "analyst": "Nota de analistas",
}


def is_material_news(event) -> bool:
    return int(getattr(event, "materiality_score", 0) or 0) >= MATERIAL_NEWS_MIN_SCORE


def spanish_news_headline(event, title: str | None = None) -> str:
    """Titular en español para el Cerebro; nunca inglés crudo en modo es."""
    raw = " ".join((title if title is not None else getattr(event, "title", "") or "").split())
    if _english():
        return raw
    try:
        from app.services.news_headline_translation import (
            display_translation,
            translation_still_english,
        )

        cached = display_translation(event)
        if cached and str(cached.get("text") or "").strip():
            return " ".join(str(cached["text"]).split())
        # Solo se conserva el original con marcas españolas positivas: la
        # ausencia de marcas inglesas no basta («Apple stock is at a record
        # high…» no lleva ninguna y se colaba en inglés crudo).
        from app.services.public_headline_translation import _has_spanish_marks

        if raw and _has_spanish_marks(raw) and not translation_still_english(raw):
            return raw
    except Exception:  # noqa: BLE001 — sin traducción cacheada, descriptor
        pass
    label = _EVENT_TYPE_ES.get(str(getattr(event, "event_type", "") or ""), "Hecho relevante")
    return f"{label} (titular original en la fuente enlazada)"

def _company_news_answer(db: Session, company: Company, tenant: int) -> ChatResponse:
    """Noticias GUARDADAS de una empresa concreta (mencionada en la pregunta).

    Antes, "que noticias hay de ASTS y como afectan a mi cartera" caia en el
    volcado de cartera por llevar "mi cartera": la respuesta eran titulares de
    OTRAS posiciones (el spam 13F de AMZN) y cero de ASTS. Con empresa nombrada
    la respuesta se acota a ella: solo noticias que la citan de verdad, sin el
    ticker pegado del feed y sin duplicados. Si la tiene en cartera se declara
    la posicion (es lo que "como me afecta" permite decir con datos guardados,
    sin inventar un impacto por noticia).
    """
    from app.services.materiality_service import mentions_company
    from app.services.ticker_news_lane import _cites_company

    rows = db.scalars(select(NewsEvent).where(
        NewsEvent.tenant_id == tenant, NewsEvent.company_id == company.id,
    ).order_by(NewsEvent.materiality_score.desc(), NewsEvent.date.desc(), NewsEvent.id.desc()).limit(120)).all()
    lines, sources, seen = [], [], set()
    for event in rows:
        if not is_material_news(event):
            continue
        if not _cites_company(company, event.title or "", event.summary or ""):
            continue
        if not mentions_company(f"{event.title or ''} {event.summary or ''}", company):
            continue
        raw_title = re.sub(
            rf"^\s*{re.escape(company.ticker)}\s*[:\-\u2013]?\s+",
            "", event.title or "", count=1, flags=re.IGNORECASE,
        ).strip()
        title = spanish_news_headline(event, raw_title)
        if not title:
            continue
        key = " ".join(raw_title.lower().split())
        if key in seen:
            continue
        seen.add(key)
        lines.append(f"- '{title}' ({_fecha_es(local_today(event.date))}, {_source_label(event.source)}).")
        sources.append(_source("news_event", event.id, f"{company.ticker}: {title}", event.url or _link(company, "news")))
        if len(lines) == 6:
            break
    holding_lines: list[str] = []
    book = list(db.scalars(select(Position).where(
        Position.tenant_id == tenant, Position.quantity != 0,
    )).all())
    own_rows = [row for row in book if row.company_id == company.id]
    if own_rows:
        # Base bruta canonica de Cartera (cortos incluidos, denominador
        # completo y una sola divisa base): antes solo largos y un valor
        # desconocido contaba 0, asi que el peso rivalia con Cartera.
        book_values = [position_base_value(row) for row in book]
        own_values = [position_base_value(row) for row in own_rows]
        own = (
            sum((v for v in own_values if v is not None), Decimal(0))
            if all(v is not None for v in own_values) else None
        )
        bases = {(row.base_currency or "EUR") for row in book}
        weight_pct = gross_weight_pct(own, book_values) if len(bases) == 1 else None
        weight = f", el {_number(weight_pct)} % de tu cartera" if weight_pct is not None else ""
        quantity = sum((row.quantity for row in own_rows), Decimal(0))
        holding_lines.append(
            f"Tienes {_number(quantity)} acciones de {company.ticker} en cartera{weight}. "
            "No calculo el impacto de cada noticia: eso pediria un analisis nuevo."
        )
    if not lines:
        head = (f"No hay noticias materiales guardadas de {company.ticker}: lo reciente es ruido "
                "local o sin impacto en la tesis y no te lo vuelco. No he consultado noticias en directo.")
        return _response([head, *holding_lines], [], "company_news")
    return _response(
        [f"Noticias materiales de {company.ticker} · {company.name}, en español:", *lines, *holding_lines],
        sources, "company_news",
    )


def _plan_answer(db: Session) -> ChatResponse:
    """Plan de inversion guardado y su desviacion actual; solo las cifras del plan, sin ordenes."""
    drift = InvestmentPlanService().drift_analysis(db)
    sources = [_source("investment_plan", "plan", "Plan de inversión", "/plan")]
    if not drift.get("plan_exists"):
        return _response(["No tienes un plan de inversión guardado."], [], "investment_plan")
    cur = PortfolioFXService().base_currency(db)
    lines = [f"Tu plan guardado marca una aportación de {_money(drift['next_contribution'], cur)} al mes."]
    if drift.get("suggestions_blocked"):
        # suggestions_blocked tambien se activa con patrimonio neto cero o
        # negativo (nonpositive_equity): ahi la causa no es el FX y decir
        # «faltan tipos de cambio» mandaria a buscar un tipo que no falta.
        if drift.get("status") == "nonpositive_equity":
            lines.append(
                "No calculo desviaciones ni importes: tu patrimonio neto es cero o negativo, "
                "así que los pesos netos no se pueden calcular."
            )
        else:
            lines.append("No calculo desviaciones ni importes: faltan tipos de cambio de alguna posición o saldo.")
        return _response(lines, sources, "investment_plan")
    below = [d for d in drift["deviations"] if d["current_pct"] < d["target_pct"] - d["band_pct"]]
    if below:
        lines.append("Objetivos por debajo de su banda según tu plan:")
        # El hueco bruto (sin tope de caja): la aportacion del mes no sale de la caja.
        by_label = {x["label"]: x for x in drift.get("underweight_gaps", [])}
        for d in sorted(below, key=lambda d: d["deviation_pct"]):
            amount = by_label.get(d["label"], {}).get("gap_base")
            extra = f", hueco de {_money(amount, cur)} para llegar al objetivo" if amount is not None else ""
            lines.append(f"- {_plan_target_label(d)}: {_number(d['current_pct'])} % actual frente a {_number(d['target_pct'])} % objetivo{extra}.")
    elif drift["deviations"]:
        lines.append("Ningún objetivo del plan está por debajo de su banda.")
    else:
        lines.append("El plan no tiene objetivos de asignación guardados.")
    lines.append(
        f"Porcentajes sobre el valor total de la cartera, caja incluida "
        f"({_money(drift['portfolio_value_base'], cur)}); el gráfico de cartera reparte solo entre posiciones. "
        "Son las cifras de tu plan, no una orden ni una recomendación nueva."
    )
    return _response(lines, sources, "investment_plan")


def _plan_target_label(deviation: dict) -> str:
    """Etiqueta del objetivo tal y como la ve el usuario en /plan.

    Los sectores llegan en inglés del maestro («Financials») y la caja como
    «Cash»: el chat los escribe como la web («Servicios financieros», «Caja»).
    """
    label = str(deviation["label"])
    if deviation.get("kind") == "sector":
        return sector_label_es(label)
    if deviation.get("kind") == "asset_class" and label == "Cash":
        return "Caja"
    return label


def _pct(value) -> str:
    return _number(float(value) * 100) + " %"


def _thesis_valuation_answer(db: Session, question: str, tenant: int) -> ChatResponse | None:
    """Margen y escenarios de la tesis PUBLICADA de una empresa; solo lo guardado en la tesis."""
    company = _company_in_question(db, question)
    if company is None:
        return None
    published = db.scalar(select(ThesisVersion).where(
        ThesisVersion.tenant_id == tenant, ThesisVersion.company_id == company.id, ThesisVersion.status == "published",
    ).order_by(ThesisVersion.version.desc()).limit(1))
    if published is None:
        latest = db.scalar(select(ThesisVersion).where(
            ThesisVersion.tenant_id == tenant, ThesisVersion.company_id == company.id,
        ).order_by(ThesisVersion.version.desc()).limit(1))
        if latest is None:
            return _response([f"No hay ninguna tesis guardada de {company.ticker}."], [], "thesis_valuation")
        return _response([f"{company.ticker} solo tiene una versión no publicada (v{latest.version}, {latest.status}); no la uso para dar el margen de seguridad. Publica la tesis para ver el margen."],
                         [_source("thesis_version", latest.id, f"Tesis {company.ticker} v{latest.version}", _link(company, "thesis"))], "thesis_valuation")
    ccy = company.currency
    lines = [f"**Tesis de {company.ticker} · v{published.version} (publicada)**"]
    if published.margin_of_safety is None:
        lines.append("Margen de seguridad: pendiente en la tesis.")
    else:
        mos, mos_reason = guarded_stored_margin(published.margin_of_safety)
        if mos is not None:
            lines.append(f"Margen de seguridad archivado de la tesis: {_pct(mos)}. "
                         + historical_margin_note(published.valuation_basis))
        else:
            lines.append(
                "Margen de seguridad archivado de la tesis: no calculable ("
                + (percent_sanity_reason_es(mos_reason) or "sin cifras comparables")
                + "). " + historical_margin_note(published.valuation_basis)
            )
    parts = [f"{label} {_money(value, ccy)}" for label, value in (
        ("bajista", published.bear_value), ("base", published.base_value), ("alcista", published.bull_value),
        ("esperado", published.expected_value)) if value is not None]
    if parts:
        lines.append("Valores de la tesis: " + ", ".join(parts) + ".")
    if published.current_price is not None:
        lines.append(f"Precio usado al generar la tesis: {_money(published.current_price, ccy)} (no es la cotización actual).")
    return _response(lines, [_source("thesis_version", published.id, f"Tesis {company.ticker} v{published.version}", _link(company, "thesis"))], "thesis_valuation")


def _insider_tx_line(tx: InsiderTransaction, ticker: str) -> str:
    side = "compró" if tx.code == "P" else "vendió"
    parts = [f"- {ticker}: {tx.insider or 'Insider'} {side}"]
    if tx.shares is not None:
        parts.append(f"{_number(tx.shares)} acciones")
    if tx.value is not None:
        parts.append(f"por {_money(tx.value, 'USD')}")
    when = _fecha_es(tx.tx_date) if tx.tx_date else "fecha no declarada"
    return " ".join(parts) + f" ({when}, SEC Form 4)."


def _recent_insider_txs(db: Session, tenant: int, ticker: str, limit: int) -> list[InsiderTransaction]:
    return list(db.scalars(select(InsiderTransaction).where(
        InsiderTransaction.tenant_id == tenant,
        InsiderTransaction.issuer_ticker == ticker,
        InsiderTransaction.code.in_(["P", "S"]),
            InsiderTransaction.form.in_(("4", "4/A", "5", "5/A")),
    ).order_by(InsiderTransaction.tx_date.desc(), InsiderTransaction.id.desc()).limit(limit)).all())


def _insider_source(tx: InsiderTransaction, ticker: str) -> dict:
    return _source("insider_transaction", tx.id, f"Form 4 {ticker} · {tx.tx_date}",
                   tx.source_url or f"/insider?ticker={ticker}")


def _insider_answer(db: Session, question: str, tenant: int) -> ChatResponse | None:
    """Operaciones insider GUARDADAS (Form 4 SEC): compras/ventas P/S con fecha y fuente; nada en directo."""
    portfolio = bool(re.search(r"(?i)\bmi\s+cartera\b|\bmis\s+(?:posiciones|acciones|empresas)\b", question))
    company = None if portfolio else _insider_company_in_question(db, question)
    if company is not None:
        txs = _recent_insider_txs(db, tenant, company.ticker, 5)
        if not txs:
            return _response([_insider_no_records_line(db, tenant, company)], [], "company_insider")
        lines = [f"**Operaciones insider guardadas de {company.ticker} · {company.name}** "
                 "(compras/ventas código P/S del Form 4; no es el historial completo):"]
        lines.extend(_insider_tx_line(tx, company.ticker) for tx in txs)
        return _response(lines, [_insider_source(tx, company.ticker) for tx in txs], "company_insider")
    if not portfolio:
        return None
    rows = db.execute(select(Position, Company).join(Company, Company.id == Position.company_id).where(
        Position.tenant_id == tenant, Position.quantity > 0)).all()
    if not rows:
        return _response(["No hay posiciones abiertas en tu cartera."], [], "portfolio_insider")
    lines, sources, without = [], [], []
    for _position, comp in sorted(rows, key=lambda r: r[1].ticker):
        txs = _recent_insider_txs(db, tenant, comp.ticker, 3)
        if not txs:
            without.append(comp.ticker)
            continue
        lines.append(f"**{comp.ticker}**")
        lines.extend(_insider_tx_line(tx, comp.ticker) for tx in txs)
        sources.extend(_insider_source(tx, comp.ticker) for tx in txs)
    if not lines:
        return _response(
            ["No tengo operaciones insider guardadas de tus posiciones. No he consultado la SEC en directo."],
            [], "portfolio_insider")
    head = "Operaciones insider guardadas de tus posiciones abiertas (últimas compras/ventas código P/S del Form 4 SEC):"
    tail = [f"Sin operaciones insider guardadas: {', '.join(without)}."] if without else []
    return _response([head, *lines, *tail], sources, "portfolio_insider")


def dividend_ticker_without_records(db: Session, question: str) -> str | None:
    """Ticker nombrado en una pregunta de dividendos sin ningun DividendRecord del tenant.

    El chat lo sincroniza bajo demanda (proveedor gratuito) antes de responder, en
    vez de decir «no tengo» de una empresa que nunca estuvo en cartera ni watchlist.
    """
    tenant = db.info.get("tenant_id")
    if type(tenant) is not int or tenant <= 0:
        return None
    if not re.search(r"(?i)\bdividend\w*", question):
        return None
    if re.search(r"(?i)\bmi\s+cartera\b|\bmis\s+(?:posiciones|acciones|empresas)\b|\bcobrar\w*\b", question):
        return None
    if re.search(r"(?i)\b(?:compra|comprar|vende|vender|ejecuta|buy|sell)\b", question):
        return None
    company = _company_in_question(db, question)
    if company is None:
        return None
    has_records = db.scalar(select(DividendRecord.id).where(
        DividendRecord.company_id == company.id, DividendRecord.tenant_id == tenant,
    ).limit(1))
    return None if has_records is not None else company.ticker


_INSIDER_SYNC_CONNECTOR = "sec_form4_chat"
# Cortesia con sec.gov: tras un intento (exito, no-SEC o fallo) no se vuelve a
# llamar para el mismo valor en 12 h, aunque no quede ninguna fila P/S.
_INSIDER_SYNC_COOLDOWN = timedelta(hours=12)


def _insider_company_in_question(db: Session, question: str) -> Company | None:
    """Empresa de una pregunta insider; admite el ticker en minuscula («insiders de asts»)."""
    company = _company_in_question(db, question)
    if company is not None:
        return company
    from app.services.brain_technical_tools import _companies_for_technical

    found = _companies_for_technical(db, question, None)
    return found[0] if len(found) == 1 else None


def _insider_sync_mark(db: Session, tenant: int, company: Company) -> ConnectorState | None:
    return db.scalars(
        select(ConnectorState)
        .where(
            ConnectorState.tenant_id == tenant,
            ConnectorState.connector == _INSIDER_SYNC_CONNECTOR,
            ConnectorState.company_id == company.id,
        )
        .limit(1)
    ).first()


def record_insider_sync_attempt(
    db: Session, *, tenant: int, company: Company, outcome: str, detail: str | None = None
) -> None:
    """Marca el intento de sync Form 4 (ok/no_cik/error/timeout) para cooldown y veracidad."""
    now = datetime.now(UTC)
    mark = _insider_sync_mark(db, tenant, company)
    if mark is None:
        mark = ConnectorState(tenant_id=tenant, connector=_INSIDER_SYNC_CONNECTOR, company_id=company.id)
        db.add(mark)
    mark.last_started_at = now
    metadata = dict(mark.metadata_ or {})
    metadata["outcome"] = outcome
    mark.metadata_ = metadata
    if outcome in ("ok", "no_cik"):
        mark.last_success_at = now
        mark.consecutive_errors = 0
        mark.last_error = None
    else:
        mark.consecutive_errors = (mark.consecutive_errors or 0) + 1
        mark.last_error = (detail or outcome)[:500]
    db.commit()


def _insider_no_records_line(db: Session, tenant: int, company: Company) -> str:
    """La verdad del hueco: nunca consultado / consultado y vacio / consulta fallida."""
    otros = (
        db.scalar(
            select(func.count(InsiderTransaction.id)).where(
                InsiderTransaction.tenant_id == tenant,
                InsiderTransaction.issuer_ticker == company.ticker,
                InsiderTransaction.form.in_(("4", "4/A", "5", "5/A")),
                InsiderTransaction.code.notin_(["P", "S"]),
            )
        )
        or 0
    )
    extra = (
        f"; hay {otros} con otros codigos (A/M/F: adjudicaciones, ejercicios de opciones "
        "o retenciones fiscales) que no se muestran"
        if otros
        else ""
    )
    mark = _insider_sync_mark(db, tenant, company)
    if mark is None or mark.last_started_at is None:
        return (
            f"No tengo operaciones insider guardadas de {company.ticker}{extra}. "
            "No he consultado la SEC en directo."
        )
    fecha = _fecha_es(mark.last_started_at)
    outcome = (mark.metadata_ or {}).get("outcome")
    if outcome in ("ok", "no_cik"):
        return (
            f"Consulte la SEC EDGAR en directo ({fecha}) y no hay compras/ventas (codigos P/S) "
            f"registradas en los Form 4 de {company.ticker}{extra}."
        )
    motivo = (
        "la descarga supero el tiempo limite"
        if outcome == "timeout"
        else (mark.last_error or "fallo de red o de la SEC")
    )
    return (
        f"Intenté consultar la SEC EDGAR en directo ({fecha}) y no pude ({motivo}); "
        f"cuando haya compras/ventas P/S guardadas de {company.ticker} aparecerán aquí{extra}."
    )


def insider_ticker_without_records(db: Session, question: str) -> str | None:
    """Ticker nombrado en una pregunta insider sin ninguna operacion Form 4 del tenant.

    El chat lo sincroniza bajo demanda (SEC EDGAR, gratuito) antes de responder,
    en vez de decir «no tengo» de una empresa cuyos Form 4 nunca se ingirieron.
    La misma puerta que la ruta guardada: solo insider a secas, sin otra
    intencion (noticias/tesis/comparacion/valoracion/dividendos), sin verbos de
    operar y sin «mi cartera» (la sincronizacion es por ticker, no por cartera).
    """
    tenant = db.info.get("tenant_id")
    if type(tenant) is not int or tenant <= 0:
        return None
    if not re.search(r"(?i)\binsiders?\b", question):
        return None
    if re.search(r"(?i)\bmi\s+cartera\b|\bmis\s+(?:posiciones|acciones|empresas)\b", question):
        return None
    # «compra/venta de insiders» es pregunta insider legitima, no verbo de operar.
    if re.search(
        r"(?i)\b(?:comprar|vender|ejecuta|buy|sell|vende)\b|\b(?:compra|venta)\b(?!\s+de\s+insiders?)",
        question,
    ):
        return None
    # La ruta guardada solo responde insider cuando no hay otra intencion en
    # la pregunta; con otra intencion no se dispara la sincronizacion tampoco.
    if re.search(r"(?i)\bnoticias?\b|\btesis\b|\bcompara\w*\b|\bdividend\w*|\bcobrar\w*", question):
        return None
    if re.search(r"(?i)\b(?:precio|PER|cotiza\w*)\b|\ba\s+cu[aá]nto\s+est[aá]n?\b", question):
        return None
    company = _insider_company_in_question(db, question)
    if company is None:
        return None
    has_records = db.scalar(
        select(InsiderTransaction.id)
        .where(
            InsiderTransaction.tenant_id == tenant,
            InsiderTransaction.issuer_ticker == company.ticker,
            InsiderTransaction.code.in_(["P", "S"]),
            InsiderTransaction.form.in_(("4", "4/A", "5", "5/A")),
        )
        .limit(1)
    )
    if has_records is not None:
        return None
    mark = _insider_sync_mark(db, tenant, company)
    if mark is not None and mark.last_started_at is not None:
        started = mark.last_started_at
        if started.tzinfo is not None:
            # sqlite pierde el tzinfo al releer; se compara en UTC naive.
            started = started.astimezone(UTC).replace(tzinfo=None)
        if datetime.now(UTC).replace(tzinfo=None) - started < _INSIDER_SYNC_COOLDOWN:
            return None
    return company.ticker


_EARN_ASK_RE = re.compile(
    r"(?i)\bcu[aá]ndo\s+(?:\w+\s+){0,3}?(?:present\w*|public\w*|anunci\w*|dan|da|sal\w*)\s+(?:\w+\s+){0,2}?resultados\b"
    r"|\b(?:fecha|pr[oó]xim[oa]s?\s+(?:fecha|presentaci\w+))\s+(?:de\s+)?(?:los\s+)?resultados\b"
    r"|\bwhen\s+(?:\w+\s+){0,4}?report\w*\s+(?:\w+\s+){0,2}?earnings\b"
    r"|\bnext\s+earnings\s+(?:date|report)\b|\bearnings\s+date\b"
)
_EARN_SESSION = {"pre_market": ("antes de la apertura", "before the open"),
                 "after_market": ("tras el cierre", "after the close")}


def _company_earnings_answer(db: Session, question: str) -> ChatResponse | None:
    """Fecha de resultados GUARDADA (earnings_dates) de la empresa nombrada; nada inventado."""
    from app.services.earnings_dates_service import is_fresh

    if not _EARN_ASK_RE.search(question or ""):
        return None
    if re.search(r"(?i)\b(?:mis|mi\s+cartera|my\s+(?:portfolio|holdings|positions))\b", question):
        return None
    company = _company_in_question(db, question)
    if company is None:
        return None
    english = _english()
    today = local_today()
    rows = db.scalars(select(EarningsDate).where(
        EarningsDate.ticker == company.ticker, EarningsDate.event_date >= today,
    ).order_by(EarningsDate.event_date, EarningsDate.id)).all()
    fresh = [r for r in rows if is_fresh(r)]
    link = f"/calendar?ticker={quote(company.ticker, safe='')}"
    head = f"**{company.ticker} · {company.name}**"
    if not rows:
        return _response([head, (
            "I don't have a saved earnings date for it. I haven't checked the provider live." if english else
            "No tengo guardada una fecha de resultados. No he consultado el proveedor en directo.")],
            [], "company_earnings_date")
    chosen_pool = fresh or rows
    chosen = next((r for r in chosen_pool if r.source == "manual"), chosen_pool[0])
    day = _date_en(chosen.event_date) if english else _fecha_es(chosen.event_date)
    session = _EARN_SESSION.get(chosen.session or "")
    when = day + (f", {session[1] if english else session[0]}" if session else "")
    if chosen.confirmed is True:
        state = "confirmed date" if english else "fecha confirmada"
    elif chosen.confirmed is False:
        state = "estimated date" if english else "fecha estimada"
    else:
        state = "the source does not say whether it is confirmed" if english else "la fuente no indica si está confirmada"
    captured = _date_en(chosen.fetched_at) if english else _fecha_es(chosen.fetched_at)
    if english:
        lines = [head, f"Next earnings: {when} ({state}). Source: {chosen.source_label}, saved {captured}."]
    else:
        lines = [head, f"Próximos resultados: {when} ({state}). Fuente: {chosen.source_label}, guardado el {captured}."]
    if not fresh:
        lines.append("This date has not been refreshed in over 3 days; the provider may have moved it." if english
                     else "Esta fecha lleva más de 3 días sin renovarse; el proveedor pudo moverla.")
    lines.append("Saved calendar; I haven't checked the provider live." if english
                 else "Calendario guardado; no he consultado el proveedor en directo.")
    src = [_source("earnings_date", chosen.id, f"{'Earnings' if english else 'Resultados'} {company.ticker} · {chosen.event_date}",
                   chosen.source_url or link)]
    return _response(lines, src, "company_earnings_date")


_CONSENSUS_ASK_RE = re.compile(
    r"(?i)\bconsenso\b|\brecomendaciones?\s+de\s+(?:los\s+)?analistas\b|\bqu[eé]\s+(?:dicen|opinan)\s+los\s+analistas\b"
    r"|\banalyst\s+(?:consensus|ratings?|recommendations?)\b|\bwhat\s+do\s+analysts\s+(?:say|think)\b"
)


def _company_consensus_answer(db: Session, question: str, tenant: int) -> ChatResponse | None:
    """Consenso de recomendaciones de analistas GUARDADO (snapshot Finnhub, con atribución y fecha)."""
    from app.services.consensus_snapshots import latest_consensus

    if not _CONSENSUS_ASK_RE.search(question or ""):
        return None
    if re.search(r"(?i)\b(?:precio|price)\s+(?:objetivo|target)\b|\bBPA\b|\bEPS\b|\bbeneficio\b", question):
        return None
    company = _company_in_question(db, question)
    if company is None:
        return None
    english = _english()
    head = f"**{company.ticker} · {company.name}**"
    snap = latest_consensus(db, company, tenant)
    if snap is None:
        return _response([head, (
            "I don't have a saved analyst consensus for it. I haven't checked the provider live." if english else
            "No tengo guardado un consenso de analistas. No he consultado el proveedor en directo.")],
            [], "company_consensus")
    names = (("strong_buy", "strong buy", "compra fuerte"), ("buy", "buy", "compra"), ("hold", "hold", "mantener"),
             ("sell", "sell", "venta"), ("strong_sell", "strong sell", "venta fuerte"))
    parts = [f"{snap[key]} {en if english else es}" if snap[key] is not None
             else f"{en if english else es}: {'not published' if english else 'sin publicar'}"
             for key, en, es in names]
    period = _date_en(snap["period"]) if english else _fecha_es(snap["period"])
    captured = snap.get("captured_at")
    captured_text = (_date_en(captured) if english else _fecha_es(captured)) if captured else ("N/A" if english else "N/D")
    if english:
        lines = [head, f"Saved analyst recommendation counts for the period starting {period}: {', '.join(parts)}."]
        if snap["firms"] is not None:
            lines.append(f"Total: {snap['firms']} firms.")
        lines.append(f"{snap['attribution']}. Saved on {captured_text}. Recommendation counts only: no price targets or "
                     "estimates. I haven't checked the provider live.")
    else:
        lines = [head, f"Recomendaciones de analistas guardadas del periodo que empieza el {period}: {', '.join(parts)}."]
        if snap["firms"] is not None:
            lines.append(f"Total: {snap['firms']} firmas.")
        lines.append(f"{snap['attribution']}. Guardado el {captured_text}. Solo recuentos de recomendación: sin precios "
                     "objetivo ni estimaciones. No he consultado el proveedor en directo.")
    src = [_source("analyst_consensus", f"{company.ticker}:{snap['period']}",
                   f"{'Consensus' if english else 'Consenso'} {company.ticker} · {snap['period']}", _link(company))]
    return _response(lines, src, "company_consensus")


_ESTIMATE_METRICS = {
    "eps": (re.compile(r"(?i)\b(?:EPS|BPA|earnings per share|beneficio por acci[oó]n)\b"), "EPS", "BPA"),
    "revenue": (re.compile(r"(?i)\b(?:revenues?|sales|ingresos|ventas)\b"), "revenue", "ingresos"),
    "target": (re.compile(r"(?i)\b(?:precios?\s+objetivos?|price\s+targets?|targets?\s+prices?)\b"), "price target", "precio objetivo"),
}
_ESTIMATE_CONTEXT_RE = re.compile(
    r"(?i)\b(?:analysts?|analistas|consenso|consensus|estimat\w*|estimaci[oó]n|estimaciones|"
    r"forecast\w*|previsi[oó]n|previsiones|proyecci[oó]n|proyecciones|expect\w*|esperan?)\b"
)
_ANALYST_RE = re.compile(r"(?i)\b(?:analysts?|analistas)\b")
_EXPLICIT_FORECAST_RE = re.compile(
    r"(?i)\b(?:estimat\w*|estimaci[oó]n|estimaciones|forecasts?|previsi[oó]n|previsiones|proyecci[oó]n|proyecciones)\b"
)


_ANALYST_NOTES_INTENT_RE = re.compile(
    r"(?i)\b(?:notas?|notes?|historial|history|cambios?|changes?)\b"
)
_EXPLICIT_NUMERIC_RE = re.compile(r"(?i)\b(?:cu[aá]nt[oa]s?|qu[eé]\s+cifras?|how much|what number|what figures?)\b")
_EXPLICIT_YEAR_RE = re.compile(r"(?i)(?<![\w])(?:FY\s*)?(\d{4})(?![\w])")


def _estimate_intent(question: str) -> list[str]:
    metrics = [key for key, (pattern, _, _) in _ESTIMATE_METRICS.items() if pattern.search(question)]
    if not _ESTIMATE_CONTEXT_RE.search(question):
        return []
    # Asking to see notes or their history is not asking for a standalone
    # numeric estimate, even when the notes are about a particular metric.
    if _ANALYST_NOTES_INTENT_RE.search(question) and not _EXPLICIT_NUMERIC_RE.search(question):
        return []
    if metrics:
        if metrics == ["target"] and re.search(r"(?i)\b(?:tesis|thesis|DCF)\b", question) and not _ANALYST_RE.search(question):
            return []
        if metrics == ["target"] and re.search(
            r"(?i)\b(?:subi[oó]|baj[oó]|changed?|raised?|lowered?|upgrade[ds]?|downgrade[ds]?)\b", question,
        ):
            return []
        return metrics
    if _ANALYST_RE.search(question) and _EXPLICIT_FORECAST_RE.search(question):
        return list(_ESTIMATE_METRICS)
    return []


def _estimate_source_url(url: str | None) -> str | None:
    from urllib.parse import urlsplit

    try:
        parsed = urlsplit(url or "")
        return url if parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password else None
    except ValueError:
        return None


def _estimate_unit(unit: str | None) -> bool:
    return bool(unit and re.fullmatch(r"[A-Z]{3}", unit))


def answer_company_estimates(db: Session, question: str) -> ChatResponse | None:
    """Return dated, attributed saved estimates, never scores or live prices."""
    from datetime import UTC

    from app.models.analyst_note import AnalystNote
    from app.models.declared_input_value import DeclaredInputValue
    from app.models.public_market_data import PublicAnalystTargets, PublicSourceDocument

    tenant = db.info.get("tenant_id")
    if type(tenant) is not int or tenant <= 0:
        return None
    metrics = _estimate_intent(question or "")
    if not metrics:
        return None
    company = _company_in_question(db, question)
    if company is None:
        return None
    english = _english()
    date_label = _date_en if english else _fecha_es
    fmt_money = _money_en if english else _money
    today = local_today()
    years = {int(year) for year in _EXPLICIT_YEAR_RE.findall(question)}
    lines = [f"**{company.ticker} · {company.name}**"]
    sources = []
    count = 0
    for metric in metrics:
        _pattern, label_en, label_es = _ESTIMATE_METRICS[metric]
        label = label_en if english else label_es
        label = label[:1].upper() + label[1:]
        if metric == "target":
            now = datetime.now(UTC)
            public = db.execute(
                select(PublicAnalystTargets, PublicSourceDocument)
                .join(PublicSourceDocument, PublicSourceDocument.id == PublicAnalystTargets.source_document_id)
                .where(PublicSourceDocument.company_id == company.id, PublicSourceDocument.official.is_(True),
                       PublicAnalystTargets.published_on <= today, PublicAnalystTargets.expires_at > now,
                       PublicAnalystTargets.value > 0)
                .order_by(PublicAnalystTargets.published_on.desc(), PublicAnalystTargets.id.desc())
            ).all()
            notes = db.scalars(select(AnalystNote).where(
                AnalystNote.tenant_id == tenant, AnalystNote.company_id == company.id,
                AnalystNote.note_date <= today, AnalystNote.verification == "verificado",
                AnalystNote.source_type.in_(("news", "press")), AnalystNote.pt_new > 0,
            ).order_by(AnalystNote.note_date.desc(), AnalystNote.id.desc())).all()
            candidates = [
                (target.published_on, target.firm, target.value, target.unit, doc.source_url, target.id,
                 "public_analyst_target", doc.provider)
                for target, doc in public
            ] + [
                (note.note_date, note.firm, note.pt_new, note.currency, note.source_url, note.id,
                 "analyst_note", "reported by the press" if english else "recogido en prensa")
                for note in notes if note.quote
            ]
        else:
            values = db.scalars(select(DeclaredInputValue).where(
                DeclaredInputValue.tenant_id == tenant, DeclaredInputValue.company_id == company.id,
                DeclaredInputValue.method == "analyst", DeclaredInputValue.segment_key == "",
                DeclaredInputValue.superseded_at.is_(None), DeclaredInputValue.as_of <= today,
                DeclaredInputValue.input_key.startswith(f"analyst.{metric}."),
            ).order_by(DeclaredInputValue.as_of.desc(), DeclaredInputValue.id.desc())).all()
            candidates = []
            for row in values:
                metadata = row.metadata_ or {}
                year = metadata.get("year")
                if (metadata.get("kind") != "analyst_press" or metadata.get("metric") != metric
                        or type(year) is not int or (years and year not in years) or not row.source_quote):
                    continue
                period = f"FY {year}" if english else f"ejercicio {year}"
                candidates.append((row.as_of, row.analyst_firm, row.base, row.unit, row.source_url, row.id,
                                   "analyst_estimate", period))
        shown = set()
        for when, firm, value, unit, raw_url, ident, source_kind, detail in sorted(candidates, key=lambda row: row[0], reverse=True):
            url = _estimate_source_url(raw_url)
            if not (when and firm and value is not None and value.is_finite() and _estimate_unit(unit) and url):
                continue
            key = (firm.casefold(), detail if metric != "target" else "")
            if key in shown:
                continue
            shown.add(key)
            lines.append(f"{label}: {fmt_money(value, unit)} ({firm}, {detail}, {date_label(when)}).")
            sources.append(_source(source_kind, ident, f"{label} · {firm} · {date_label(when)}", url))
            count += 1
            if len(shown) >= 5:
                break
        if not shown:
            scope = (("official saved targets and verified saved notes", "objetivos oficiales guardados y notas verificadas guardadas")
                     if metric == "target" else ("saved, attributed press estimates", "estimaciones de prensa guardadas y atribuidas"))
            lines.append(f"{label}: N/A in the {scope[0]} checked." if english
                         else f"{label}: N/D en: {scope[1]}.")
    lines.append("Saved figures only; no live provider was checked. Individual analyst figures are not a consensus." if english
                 else "Solo datos guardados; no he consultado proveedores en directo. Las cifras por firma no son un consenso.")
    return _response(lines, sources, "company_estimates" if count else "company_estimates_unavailable")


_MY_THESES_EN_RE = re.compile(
    r"(?i)\b(?:my|active|current|open)\s+(?:investment\s+)?theses\b"
    r"|\b(?:what|which)\s+(?:investment\s+)?theses\s+(?:do\s+i\s+have|have\s+i)\b"
    r"|\bhow\s+many\s+(?:investment\s+)?theses\b"
)


_ASKS_OWN_CASH_RE = re.compile(r"(?i)\b(?:efectivo|liquidez|caja)\b")
_OTHER_CASH_RE = re.compile(r"(?i)\bflujo\s+de\s+caja|\bcaja\s+(?:libre|neta)\b")


def answer_data_question(db: Session, question: str) -> ChatResponse | None:
    """None means this tool does not own the question; never guess user intent."""
    tenant = db.info.get("tenant_id")
    if type(tenant) is not int or tenant <= 0:
        return None
    # Avisos, riesgo de cartera (panel + histórico) y diario de decisiones.
    from app.services.brain_context_tools import answer_context_question

    context_answer = answer_context_question(
        db, question, tenant, lambda: _company_in_question(db, question)
    )
    if context_answer is not None:
        return context_answer
    earnings_answer = _company_earnings_answer(db, question)
    if earnings_answer is not None:
        return earnings_answer
    consensus_answer = _company_consensus_answer(db, question, tenant)
    if consensus_answer is not None:
        return consensus_answer
    news = bool(re.search(r"(?i)\bnoticias?\b", question)) and bool(re.search(r"(?i)\bmis\s+(?:empresas|acciones|posiciones)\b|\bmi\s+cartera\b", question))
    theses = bool(re.search(r"(?i)\btesis\b", question)) and bool(re.search(r"(?i)\b(?:tengo|mis|activas|vigentes)\b", question))
    # «What's the status of my theses?» / «my theses»: antes iban al modelo
    # general (solo se reconocía «tesis»). Los criterios de invalidación
    # siguen su ruta propia.
    english = _english()
    theses = theses or (english and bool(_MY_THESES_EN_RE.search(question)) and "invalid" not in question.lower())
    comparison = bool(re.search(r"(?i)\bcompara\w*\b", question))
    valuation = bool(re.search(r"(?i)\b(?:precio|PER|cotiza\w*)\b|\ba\s+cu[aá]nto\s+est[aá]n?\b", question)) and not re.search(r"(?i)\b(?:medio|coste|peso|posici[oó]n|tengo|compr[eé]|pagu[eé])\b|\bprecio\s+de\s+compra\b", question)
    plan = bool(re.search(r"(?i)\b(?:mi|el|tu)\s+plan\b|\bplan\s+de\s+(?:inversi[oó]n|aportaci\w+)", question))
    if plan and not re.search(r"(?i)\b(?:compra|comprar|vende|vender|ejecuta|buy|sell)\b", question):
        answer = _plan_answer(db)
        # «¿Cuánto efectivo tengo y cuánto debería aportar según mi plan?»: las
        # dos partes. Antes solo salía el plan y el efectivo se perdía.
        if _ASKS_OWN_CASH_RE.search(question) and not _OTHER_CASH_RE.search(question):
            from app.services.brain_account_tools import _cash_answer

            cash = _cash_answer(db, tenant)
            answer.answer = f"{cash.answer}\n{answer.answer}"
            answer.sources = [*cash.sources, *answer.sources]
        return answer
    thesis_valuation = bool(re.search(r"(?i)\btesis\b", question)) and bool(
        re.search(r"(?i)\b(?:margen\s+de\s+seguridad|valor\s+esperado|escenarios?|valor\s+objetivo|precio\s+objetivo)\b", question))
    if thesis_valuation and not re.search(r"(?i)\b(?:compra|comprar|vende|vender|ejecuta|buy|sell)\b", question):
        answer = _thesis_valuation_answer(db, question, tenant)
        if answer is not None:
            return answer
    dividends = bool(re.search(r"(?i)\bdividend\w*|\bcobrar\w*", question))
    insider = bool(re.search(r"(?i)\binsiders?\b", question))
    if not (news or theses or comparison or valuation or dividends or insider):
        return None
    if re.search(
        r"(?i)\b(?:comprar|vender|ejecuta|buy|sell|vende)\b|\b(?:compra|venta)\b(?!\s+de\s+insiders?)",
        question,
    ):
        return None
    if insider and not (news or theses or comparison or valuation or dividends):
        return _insider_answer(db, question, tenant)
    if dividends and not (news or theses or comparison or valuation):
        return _dividend_answer(db, question, tenant)
    if not (news or theses or comparison or valuation):
        return None
    if news:
        mentioned = _company_in_question(db, question)
        if mentioned is not None:
            return _company_news_answer(db, mentioned, tenant)
        from app.services.materiality_service import mentions_company
        from app.services.ticker_news_lane import _cites_company

        company_ids = select(Position.company_id).where(Position.tenant_id == tenant, Position.quantity > 0)
        rows = db.execute(select(NewsEvent, Company).join(Company, Company.id == NewsEvent.company_id).where(
            NewsEvent.tenant_id == tenant, NewsEvent.company_id.in_(company_ids),
        ).order_by(NewsEvent.materiality_score.desc(), NewsEvent.date.desc(), NewsEvent.id.desc()).limit(160)).all()
        lines, sources, seen = [], [], set()
        kept_signatures: list[tuple[set[str], datetime]] = []
        from app.services.news_story_cluster import event_signature, same_story
        for event, company in rows:
            if not is_material_news(event):
                continue
            if not mentions_company(f"{event.title or ''} {event.summary or ''}", company):
                continue
            # El feed liga la noticia al ticker aunque trate de otra empresa
            # (un articulo de AEP etiquetado GOOGL): se descarta lo que no la
            # cita de verdad. Misma regla que la ruta de empresa.
            if not _cites_company(company, event.title or "", event.summary or ""):
                continue
            # El titular del feed ya trae el ticker pegado delante
            # ("MSFT The Bet Behind..."): no repetirlo tras "MSFT:".
            raw_title = re.sub(
                rf"^\s*{re.escape(company.ticker)}\s*[:\-–]?\s+",
                "", event.title or "", count=1, flags=re.IGNORECASE,
            ).strip()
            title = spanish_news_headline(event, raw_title)
            if not title:
                continue
            key = " ".join(raw_title.lower().split())
            if key in seen:
                continue
            # Dedup por historia, no por titular literal (la misma noticia
            # llega con titular solo y con titular+entrada pegada: la
            # coincidencia exacta no las casaba y salía dos veces).
            signature = event_signature(event, company)
            if any(same_story(signature, kept_sig, event.date, kept_date) for kept_sig, kept_date in kept_signatures):
                continue
            seen.add(key)
            kept_signatures.append((signature, event.date))
            lines.append(f"- {company.ticker}: '{title}' ({_fecha_es(local_today(event.date))}, {_source_label(event.source)}).")
            sources.append(_source("news_event", event.id, f"{company.ticker}: {title}", event.url or _link(company, "news")))
            if len(lines) == 6:
                break
        return _response(["Noticias materiales de tus empresas, en español (sin ruido local):", *lines] if lines else ["No hay noticias materiales guardadas de tus empresas: lo reciente es ruido local o sin impacto en la tesis y no te lo vuelco. No he consultado noticias en directo."], sources, "portfolio_news")
    if theses:
        thesis_company = _company_in_question(db, question)
        rows = db.execute(select(ThesisVersion, Company).join(Company, Company.id == ThesisVersion.company_id).where(
            ThesisVersion.tenant_id == tenant,
            *([ThesisVersion.company_id == thesis_company.id] if thesis_company is not None else []),
        ).order_by(Company.ticker, ThesisVersion.version.desc())).all()
        latest, published = {}, {}
        for thesis, company in rows:
            latest.setdefault(company.id, (thesis, company))
            if thesis.status == "published":
                published.setdefault(company.id, (thesis, company))
        # Prioridad explicable: primero las empresas en cartera (por valor
        # de la posición), después las tesis publicadas más recientes y, a
        # igualdad, orden alfabético. Solo se citan como fuentes las tesis
        # mostradas: el contador de fuentes cuadra con lo visible.
        weights: dict[int, float] = {}
        if len(published) > _MAX_ACTIVE_SHOWN:
            for position in db.scalars(select(Position).where(
                Position.tenant_id == tenant, Position.quantity > 0,
                Position.company_id.in_(list(published)),
            )).all():
                value = position.market_value_base
                if value is None:
                    value = position.market_value
                weights[position.company_id] = weights.get(position.company_id, 0.0) + float(value or 0)
        ranked = sorted(published.values(), key=lambda pair: pair[1].ticker)
        if len(ranked) > _MAX_ACTIVE_SHOWN:
            # Orden estable: el alfabético queda como desempate final.
            ranked.sort(
                key=lambda pair: (
                    weights.get(pair[1].id, 0.0),
                    (pair[0].updated_at or pair[0].created_at).isoformat()
                    if (pair[0].updated_at or pair[0].created_at) else "",
                ),
                reverse=True,
            )
        total_active = len(ranked)
        shown_active = ranked[:_MAX_ACTIVE_SHOWN]
        extra_active = total_active - len(shown_active)
        active, drafts, sources = [], [], []
        for thesis, company in shown_active:
            active.append(f"- {company.ticker}: thesis v{thesis.version} (published)." if english
                          else f"- {company.ticker}: tesis v{thesis.version} (publicada).")
            sources.append(_source("thesis_version", thesis.id,
                                   f"{'Thesis' if english else 'Tesis'} {company.ticker} v{thesis.version}",
                                   _link(company, "thesis")))
        # Con cientos de borradores la lista alfabética ahogaba la respuesta:
        # se muestran unos pocos y se cuenta el resto.
        extra = 0
        for thesis, company in latest.values():
            if thesis.status != "published":
                if len(drafts) >= _MAX_DRAFTS_SHOWN:
                    extra += 1
                    continue
                drafts.append(f"- {company.ticker}: v{thesis.version}, not active (draft or pending publication)." if english
                              else f"- {company.ticker}: v{thesis.version}, no activa (borrador o pendiente de publicación).")
                sources.append(_source("thesis_version", thesis.id,
                                       f"{'Latest version' if english else 'Última versión'} {company.ticker} v{thesis.version}",
                                       _link(company, "thesis")))
        if english:
            lines = ["Active theses (latest published per company):", *active] if active else ["There are no published theses saved."]
            if extra_active:
                lines.insert(1, f"You have {total_active} active theses. These are the {len(active)} "
                                "priority ones (companies you hold first, by position value; then "
                                "the most recently published).")
                lines.append(f"- … and {extra_active} more active theses. Ask me about a specific "
                             "company (for example, \"what thesis do I have on MSFT?\") to see theirs.")
            if drafts:
                lines += ["Other latest saved versions (not active):", *drafts]
                if extra:
                    lines.append(f"- … and {extra} more companies with a draft or pending version.")
            return _response(lines, sources, "portfolio_theses")
        lines = ["Tesis activas (última publicada por empresa):", *active] if active else ["No hay tesis publicadas guardadas."]
        if extra_active:
            lines.insert(1, f"Tienes {total_active} tesis activas. Te muestro las {len(active)} "
                            "prioritarias (primero las de empresas en cartera, por valor de la "
                            "posición; después, las publicadas más recientes).")
            lines.append(f"- … y {extra_active} tesis activas más. Pídeme una empresa concreta "
                         "(por ejemplo, «¿qué tesis tengo de MSFT?») para ver la suya.")
        if drafts:
            lines += ["Otras últimas versiones guardadas (no activas):", *drafts]
            if extra:
                lines.append(f"- … y {extra} empresas más con borrador o versión pendiente.")
        return _response(lines, sources, "portfolio_theses")
    # Exact catalog matches only. Comparisons need at least two explicit tickers;
    # a single-price query needs exactly one. No page-context guess here.
    tokens = re.findall(r"\b[A-Z][A-Z0-9.-]{1,14}\b", question)
    companies = list(db.scalars(select(Company).where(Company.ticker.in_(set(tokens)))).all()) if tokens else []
    # «PER de CB y UNH» / «precio de AAPL, MSFT y KKR»: varios tickers sin la
    # palabra «compara». Antes exigía exactamente uno, devolvía None y la
    # pregunta caía en el generador general sin fuentes («No puedo
    # responderte con fuentes», prueba real realqa-14). Se listan los datos
    # guardados de cada uno, en el orden en que los nombra el usuario.
    multi_valuation = valuation and not comparison and 2 <= len(companies) <= 4
    if (comparison and len(companies) < 2) or (not comparison and not multi_valuation and len(companies) != 1):
        return None
    order = {ticker: index for index, ticker in reversed(list(enumerate(tokens)))}
    ordered = (
        sorted(companies, key=lambda item: order.get(item.ticker, len(tokens)))
        if multi_valuation else sorted(companies, key=lambda item: item.ticker)
    )
    lines, sources = [], []
    for company in ordered[:4]:
        company_lines, company_sources = _company_data(db, company)
        lines.extend(company_lines)
        sources.extend(company_sources)
    if comparison:
        lines.append("Comparativa de los datos guardados de precio y PER; no basta para decidir qué empresa es mejor inversión.")
    if multi_valuation:
        return _response(lines, sources, "company_quotes")
    return _response(lines, sources, "company_comparison" if comparison else "company_quote")
