"""Contexto personal del Cerebro: TODO lo del usuario, compacto y con procedencia.

Prueba real 2026-10-27: «¿qué está barato de mi watchlist?» → «no tengo acceso a
tu watchlist»; «¿qué riesgo tengo?» → preguntaba si era riesgo de salud. El
Cerebro tenía respuestas sueltas para la cartera, pero ninguna pieza le daba
una foto única de los datos del usuario.

``build_user_context`` reúne, por tenant y SOLO de la base de GerarAI:

* ``cartera``: posiciones (peso, valor, P&L, divisa base) y nivel DCA;
* ``watchlist``: valor justo único (``fair_value_service``), último cierre,
  margen de seguridad (V − P) / V (Graham) y nivel DCA 1X–4X / recorte;
* ``tesis``: última versión por empresa con criterios de invalidación;
* ``avisos``: avisos abiertos y reglas activas;
* ``diario``: últimas decisiones registradas;
* ``plan``: aportación mensual y asignación objetivo;
* ``screener``: pantallas guardadas activas y sus valores, con el mismo
  margen de seguridad y nivel DCA que la watchlist;
* ``noticias``: noticias recientes sobre la cartera y la watchlist;
* ``insider``: compras y ventas recientes en mercado abierto (Form 4, SEC)
  de las empresas seguidas;
* ``propicks``: última pasada del embudo ProPicks, con margen y nivel DCA;
* ``paper``: operaciones abiertas de paper-trading y resultado de las cerradas;
* ``fiscal``: resumen del ejercicio con detalle por empresa (dividendos y
  ventas realizadas), solo si se pide.

Cada línea dice de qué página sale (``/portfolio``, ``/watchlist``…), así el
LLM puede citarla y la comprobación de cifras puede verificarla. Sin dato no
hay línea inventada: se escribe «sin dato». El texto queda acotado
(``max_chars``) para no disparar tokens.

Degradación: si el motor DCA (tabla ``dca_signal_states``) o el lector
``dca_level_reader`` no están aún en ``main``, cada valor dice «nivel DCA no
disponible» en vez de inventar uno.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.local_date import local_today
from app.core.tenancy import session_tenant_id as _tenant
from app.models import (
    AlertRule,
    Company,
    DecisionJournalEntry,
    InsiderTransaction,
    InvestmentPlan,
    MarketPrice,
    NewsEvent,
    PaperTrade,
    Portfolio,
    Position,
    ProPickCandidate,
    ProPickRun,
    ResearchAlert,
    SavedScreen,
    SavedScreenMatch,
    ThesisVersion,
    WatchItem,
)
from app.services.date_format import format_date_en
from app.services.decision_memory import decision_memory
from app.services.display_es import fecha_es
from app.services.portfolio_ledger_service import trade_price_fallbacks
from app.services.position_value import position_base_value
from app.services.price_units import listing_price
from app.valuation.currency import normalize_currency

SECTIONS: tuple[str, ...] = (
    "cartera", "watchlist", "tesis", "avisos", "diario", "plan",
    "screener", "noticias", "insider", "propicks", "paper",
    "principios", "lecciones", "fiscal",
)
DEFAULT_SECTIONS: tuple[str, ...] = (
    "cartera", "watchlist", "tesis", "avisos", "diario", "plan",
    "screener", "noticias", "insider", "propicks", "paper",
    "principios", "lecciones",
)
SECTION_PAGES: dict[str, str] = {
    "cartera": "/portfolio",
    "watchlist": "/watchlist",
    "tesis": "/research/TICKER",
    "avisos": "/alerts",
    "diario": "/research/TICKER/decision-lessons",
    "plan": "/plan",
    "screener": "/screener",
    "noticias": "/research/news",
    "insider": "/insider",
    "propicks": "/propicks",
    "paper": "/paper-trading",
    "principios": "/knowledge",
    "lecciones": "/research/TICKER/decision-lessons",
    "fiscal": "/taxes",
}
SECTION_TITLES: dict[str, str] = {
    "cartera": "Cartera",
    "watchlist": "Watchlist",
    "tesis": "Tesis",
    "avisos": "Avisos",
    "diario": "Diario de decisiones",
    "plan": "Plan de aportación",
    "screener": "Screener guardado",
    "noticias": "Noticias recientes",
    "insider": "Insiders",
    "propicks": "ProPicks",
    "paper": "Paper-trading",
    "principios": "Principios de inversión",
    "lecciones": "Lecciones aprobadas",
    "fiscal": "Resumen fiscal",
}
# Límites por bloque: el contexto entero cabe en ~2.000 tokens.
MAX_POSITIONS = 20
MAX_WATCH = 30
MAX_THESES = 12
MAX_ALERTS = 8
MAX_JOURNAL = 6
MAX_ALLOCATIONS = 12
MAX_SCREENER_MATCHES = 10
MAX_NEWS = 8
MAX_INSIDER = 8
MAX_PROPICKS = 10
MAX_PAPER = 8
MAX_FISCAL_ROWS = 5
# Ventanas de frescura de los bloques nuevos: solo lo reciente pondera.
NEWS_WINDOW_DAYS = 14
INSIDER_WINDOW_DAYS = 90
DEFAULT_MAX_CHARS = 9000
# Un V/P fuera de la banda de plausibilidad del motor [0,2; 5] no es una
# señal legible (AMD -779,5 % a 0,11x pasaba con la antigua [0,1; 10]):
# el margen no se calcula y se dice por qué.
_MOS_SANE_RATIO = 5.0
_NO_DCA = "nivel DCA no disponible (el motor DCA aún no ha evaluado)"
_DCA_LABELS = {
    4: "4X DCA",
    3: "3X DCA",
    2: "2X DCA",
    1: "1X DCA",
    -1: "RECORTE LIGERO",
    -2: "RECORTE FUERTE",
}
_INACTIVE_THESIS = {"archived", "rejected", "draft_failed_audit"}
_THESIS_STATUS_ES = {
    "draft": "borrador",
    "final": "final",
    "published": "publicada",
    "approved": "aprobada",
    "active": "activa",
    "review": "en revisión",
    "stale": "desactualizada",
    "changes_requested": "cambios solicitados",
}
_THESIS_RATING_ES = {
    "buy": "compra",
    "accumulate": "acumular",
    "add": "añadir",
    "hold": "mantener",
    "watch": "vigilar",
    "sell": "venta",
    "exit": "salir",
    "overweight": "sobreponderar",
    "underweight": "infraponderar",
}
_DECISION_ES = {
    "buy": "compra",
    "add": "ampliación",
    "sell": "venta",
    "trim": "recorte",
    "hold": "mantener",
    "watch": "vigilar",
    "pass": "descartar",
}
_ENTRY_STATUS_ES = {"open": "abierta", "closed": "cerrada", "reviewed": "revisada"}


def num_es(value: float, digits: int = 2) -> str:
    """Número en formato es-ES (1.234,56)."""
    text = f"{value:,.{digits}f}"
    return text.replace(",", "\u2009").replace(".", ",").replace("\u2009", ".")


def pct_es(fraction: float, digits: int = 1, *, signed: bool = False) -> str:
    text = num_es(fraction * 100, digits)
    if signed and fraction > 0:
        text = "+" + text
    return f"{text} %"


def mos_pct_es(mos: float) -> str:
    """Margen para mostrar: ≤-100 % se acota; fuera de banda, no calculable.

    Un margen de -1.546 % (valor estimado diminuto frente al precio) no
    se acota a «≤ -100 %» como si fuera una señal: se declara no
    calculable con el motivo en llano (guarda general de porcentajes).
    """
    from app.valuation.margin_convention import guarded_stored_margin, percent_sanity_reason_es

    guarded, reason = guarded_stored_margin(mos)
    if guarded is None:
        return "no calculable (" + (percent_sanity_reason_es(reason) or "sin cifras comparables") + ")"
    return "≤ -100,0 %" if guarded < -1 else pct_es(guarded, signed=True)


def money_es(value: float, currency: str | None, *, signed: bool = False) -> str:
    text = num_es(value, 2)
    if signed and value > 0:
        text = "+" + text
    return f"{text} {currency or '¿divisa?'}"


def margin_of_safety(value: float | None, price: float | None) -> float | None:
    """(V − P) / V, estándar de Graham. None sin dato, con V ≤ 0 o fuera de banda.

    Guarda general: con V/P fuera de 0,2x-5x el porcentaje sale
    desproporcionado (denominador casi cero) y no se publica.
    """
    from app.valuation.margin_convention import guarded_margin_of_safety

    margin, _reason = guarded_margin_of_safety(value, price)
    return margin


@dataclass
class ContextBlock:
    key: str
    lines: list[str] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)
    # Las mismas líneas en inglés, solo para la respuesta determinista en
    # inglés; nunca van al contexto del modelo (``render`` usa ``lines``).
    lines_en: list[str] = field(default_factory=list)

    @property
    def title(self) -> str:
        return f"{SECTION_TITLES[self.key]} ({SECTION_PAGES[self.key]})"


@dataclass
class UserContext:
    tenant_id: int
    blocks: dict[str, ContextBlock]
    as_of: date
    truncated: bool = False

    def block(self, key: str) -> ContextBlock | None:
        return self.blocks.get(key)

    @property
    def sources(self) -> list[dict]:
        return [source for block in self.blocks.values() for source in block.sources]

    def render(self, max_chars: int = DEFAULT_MAX_CHARS) -> str:
        """Texto compacto para el LLM, bloque a bloque, acotado a ``max_chars``."""
        out: list[str] = [f"Datos del usuario en GerarAI a {self.as_of.isoformat()} (única fuente válida):"]
        used = len(out[0])
        truncated = False
        for key in SECTIONS:
            block = self.blocks.get(key)
            if block is None:
                continue
            chunk = [f"## {block.title}", *block.lines]
            for line in chunk:
                if used + len(line) + 1 > max_chars:
                    truncated = True
                    break
                out.append(line)
                used += len(line) + 1
            if truncated:
                out.append("(contexto recortado por longitud; el resto está en la página citada)")
                break
        self.truncated = truncated
        return "\n".join(out)


def _f(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _day(value: datetime | date | None) -> str:
    """«30 oct 2026»: estas líneas salen tal cual en la respuesta sin modelo
    (antes «2026-10-30»). Un instante se lee en el día de Madrid."""
    if value is None:
        return "sin fecha"
    return fecha_es(value)


def _day_en(value: datetime | date | None) -> str:
    """«Oct 30, 2026» para las líneas en inglés."""
    if value is None:
        return "no date"
    if isinstance(value, datetime):
        value = local_today(value)
    return format_date_en(value) or "no date"


def _short(text: str | None, limit: int = 140) -> str:
    clean = " ".join((text or "").split())
    return clean if len(clean) <= limit else clean[: limit - 1].rstrip() + "…"


def _source(kind: str, ident: Any, title: str, url: str) -> dict:
    return {"type": kind, "id": str(ident), "title": title, "url": url}


# ------------------------------------------------------------------ DCA


DcaReader = Callable[[Session, int, list[str]], "dict[str, Any] | None"]


def default_dca_reader(db: Session, tenant: int, symbols: list[str]) -> dict[str, Any] | None:
    """Lee el nivel DCA con ``dca_level_reader`` si existe; si no, None."""
    try:
        reader = importlib.import_module("app.services.dca_level_reader")
    except ImportError:
        return None
    read = getattr(reader, "read_dca_levels", None)
    if read is None:
        return None
    try:
        return read(db, tenant, symbols)
    except SQLAlchemyError:
        db.rollback()
        return None


def _dca_text(
    levels: dict[str, Any] | None, symbol: str, today: date | None = None
) -> tuple[str, int | None]:
    if levels is None:
        return _NO_DCA, None
    reading = levels.get(symbol.upper())
    if reading is None:
        return "sin nivel DCA evaluado", None
    level = int(getattr(reading, "level", 0) or 0)
    label = getattr(reading, "label", None) or _DCA_LABELS.get(level, f"{level}X DCA")
    status = getattr(reading, "status", "") or ""
    when = getattr(reading, "signal_date", None)
    extra = " (en formación)" if status == "forming" else ""
    stale = ""
    if today is not None and isinstance(when, date):
        from app.core.config import get_settings

        age = (today - when).days
        if age > int(get_settings().dca_max_data_age_days):
            # Mismo límite que la watchlist («desactualizado»): no es el nivel de hoy.
            stale = f" [desactualizado: último cierre de hace {age} días]"
    return f"nivel DCA {label}{extra} ({_day(when)}){stale}", level


_DCA_LABELS_EN = {"RECORTE LIGERO": "LIGHT TRIM", "RECORTE FUERTE": "STRONG TRIM"}


def _dca_text_en(levels: dict[str, Any] | None, symbol: str, today: date | None = None) -> str:
    """``_dca_text`` en inglés, para la respuesta determinista (no para el modelo)."""
    if levels is None:
        return "DCA level not available (the DCA engine hasn't evaluated it yet)"
    reading = levels.get(symbol.upper())
    if reading is None:
        return "no DCA level evaluated"
    level = int(getattr(reading, "level", 0) or 0)
    label = getattr(reading, "label", None) or _DCA_LABELS.get(level, f"{level}X DCA")
    label = _DCA_LABELS_EN.get(label, label)
    extra = " (forming)" if (getattr(reading, "status", "") or "") == "forming" else ""
    when = getattr(reading, "signal_date", None)
    stale = ""
    if today is not None and isinstance(when, date):
        from app.core.config import get_settings

        age = (today - when).days
        if age > int(get_settings().dca_max_data_age_days):
            stale = f" [stale: last close {age} days ago]"
    return f"DCA level {label}{extra} ({_day_en(when)}){stale}"


def _num_en(value: float, digits: int = 2) -> str:
    return f"{value:,.{digits}f}"


def _pct_en(fraction: float, digits: int = 1, *, signed: bool = False) -> str:
    return f"{'+' if signed and fraction > 0 else ''}{_num_en(fraction * 100, digits)}%"


def _money_en(value: float, currency: str | None, *, signed: bool = False) -> str:
    return f"{'+' if signed and value > 0 else ''}{_num_en(value)} {currency or '(currency?)'}"


def _fair_label_en(reading: dict) -> str:
    source = reading.get("source")
    if source == "tesis":
        return f"published thesis v{reading.get('thesis_version')}" + (" (old)" if reading.get("stale") else "")
    if source == "motor":
        return "valuation engine"
    return "valuation engine (indicative)"


# ------------------------------------------------------------------ bloques


def _latest_closes(db: Session, company_ids: Iterable[int]) -> dict[int, tuple[float, date, str | None]]:
    ids = sorted({int(i) for i in company_ids})
    if not ids:
        return {}
    latest = (
        select(MarketPrice.company_id, func.max(MarketPrice.date).label("d"))
        .where(MarketPrice.company_id.in_(ids))
        .group_by(MarketPrice.company_id)
        .subquery()
    )
    rows = db.execute(
        select(MarketPrice.company_id, MarketPrice.close, MarketPrice.date, MarketPrice.quote_currency).join(
            latest, (latest.c.company_id == MarketPrice.company_id) & (latest.c.d == MarketPrice.date)
        )
    ).all()
    out: dict[int, tuple[float, date, str | None]] = {}
    for company_id, close, day, quote_currency in rows:
        value = _f(close)
        if value is not None and value > 0:
            out[int(company_id)] = (value, day, quote_currency)
    return out


def _fair_values(db: Session, companies: list[Company], today: date) -> dict[int, dict]:
    if not companies:
        return {}
    from app.services.fair_value_service import resolve_fair_values

    try:
        return resolve_fair_values(db, companies, today=today)
    except SQLAlchemyError:
        db.rollback()
        return {}


def _priced_mos(
    comp: Company, reading: dict, raw_close: tuple[float, date, str | None] | None
) -> dict[str, Any]:
    """Precio en unidad mayor, valor justo y margen de seguridad de una empresa.

    Misma regla que la watchlist: el cierre guardado va en la unidad de SU
    cotización (Londres: GBp) y se pasa a la unidad mayor antes de compararlo
    con el valor justo; sin unidad verificable no hay precio; si la divisa
    del precio no casa con la del valor justo no hay margen; un V/P fuera de
    [0,2; 5] (banda del motor) no se lee como señal y tampoco hay margen.
    ``price_state`` distingue «sin precio guardado» de «precio guardado sin
    unidad verificable», para que cada bloque diga lo que falta sin inventar.
    """
    value = _f((reading or {}).get("value"))
    listed = (
        listing_price(Decimal(str(raw_close[0])), quote_currency=raw_close[2], company=comp)
        if raw_close is not None
        else None
    )
    out: dict[str, Any] = {"fair_value": value, "price": None, "price_currency": None,
                           "price_day": None, "price_state": "sin_precio", "mos": None,
                           "mos_blocked": False}
    if raw_close is not None and listed is not None:
        out["price"] = float(listed[0])
        out["price_currency"] = listed[1]
        out["price_day"] = raw_close[1]
        out["price_state"] = "ok"
    elif raw_close is not None:
        out["price_state"] = "sin_unidad"
    fair_major = normalize_currency(comp.currency)[0]
    close_for_mos = None
    if out["price_state"] == "ok" and (fair_major is None or out["price_currency"] == fair_major):
        close_for_mos = out["price"]
    mos = margin_of_safety(value, close_for_mos)
    if mos is not None and value is not None and close_for_mos is not None:
        ratio = value / close_for_mos
        if ratio <= _MOS_SANE_RATIO and ratio >= 1 / _MOS_SANE_RATIO:
            out["mos"] = mos
        else:
            out["mos_blocked"] = True
    return out


def _portfolio_block(
    db: Session, tenant: int, levels: dict[str, Any] | None, today: date | None = None
) -> ContextBlock:
    block = ContextBlock("cartera")
    rows = db.execute(
        select(Position, Company)
        .join(Company, Company.id == Position.company_id)
        .where(Position.tenant_id == tenant, Position.quantity > 0)
    ).all()
    portfolio = db.scalar(
        select(Portfolio).where(Portfolio.tenant_id == tenant).order_by(Portfolio.is_default.desc(), Portfolio.id)
    )
    if not rows:
        block.lines.append("- Sin posiciones guardadas.")
        block.lines_en.append("- No saved positions.")
        return block

    def value_of(pos: Position) -> float:
        # Regla unica: sin valor en base, el nativo en otra divisa NO se
        # suma ni se rotula en base (antes un USD sin FX contaba como EUR
        # y un GBp como GBP x100 en el contexto del Cerebro, cifra distinta
        # de Inicio/Cartera). Desconocido = 0 en el total y declarado
        # «sin valorar» por unvalued().
        value = position_base_value(pos)
        return float(value) if value is not None else 0.0

    bases = {(pos.base_currency or "").upper() for pos, _ in rows}
    base = portfolio.base_currency.upper() if portfolio and portfolio.base_currency else None
    if len(bases) == 1:
        base = next(iter(bases)) or base
    single_base = len(bases) == 1
    # Sin cotización real el precio es el de la última operación (auditoría A3):
    # su P&L latente no está medido, ni por posición ni en el total.
    quote_missing = trade_price_fallbacks(db, [pos for pos, _ in rows], tenant_id=tenant)
    total = sum(value_of(pos) for pos, _ in rows)
    # Valoración en blanco (sin cotización: valor y P&L en base a NULL, 0 como
    # centinela en market_value): ni su valor ni su coste cuentan en el P&L, y
    # su línea no dice «P&L +0,00» (antes rebajaba el % total y lo mostraba).
    def unvalued(pos: Position) -> bool:
        if position_base_value(pos) is None:
            return True
        return pos.market_value_base is None and pos.unrealized_pnl_base is None and not _f(pos.market_value)

    blank = [comp.ticker for pos, comp in rows if unvalued(pos)]
    known = [pos for pos, _ in rows if pos.company_id not in quote_missing and pos.unrealized_pnl_base is not None]
    total_cost = sum(_f(pos.cost_basis_base) or 0.0 for pos in known)
    total_pnl = sum(_f(pos.unrealized_pnl_base) or 0.0 for pos in known)
    ordered = sorted(rows, key=lambda row: value_of(row[0]), reverse=True)
    as_of = min(pos.as_of for pos, _ in rows)
    header = f"- {len(rows)} posiciones; divisa base {base or 'sin fijar'}; datos a {_day(as_of)}."
    if single_base and total > 0:
        header += f" Valor total {money_es(total, base)}."
        if total_cost > 0:
            header += f" P&L latente {money_es(total_pnl, base, signed=True)} ({pct_es(total_pnl / total_cost, signed=True)} sobre coste)."
    elif not single_base:
        header += " Divisas base mezcladas: sin total ni pesos."
    if blank:
        header += f" Sin valorar (fuera del total): {', '.join(sorted(blank))}."
    block.lines.append(header)
    header_en = (f"- {len(rows)} position{'s' if len(rows) != 1 else ''}; base currency {base or 'not set'}; "
                 f"data as of {_day_en(as_of)}.")
    if single_base and total > 0:
        header_en += f" Total value {_money_en(total, base)}."
        if total_cost > 0:
            header_en += (f" Unrealized P&L {_money_en(total_pnl, base, signed=True)} "
                          f"({_pct_en(total_pnl / total_cost, signed=True)} on cost).")
    elif not single_base:
        header_en += " Mixed base currencies: no total or weights."
    if blank:
        header_en += f" Not valued (left out of the total): {', '.join(sorted(blank))}."
    block.lines_en.append(header_en)
    for pos, comp in ordered[:MAX_POSITIONS]:
        value = value_of(pos)
        weight = value / total if single_base and total > 0 else None
        cost = _f(pos.cost_basis_base)
        pnl = _f(pos.unrealized_pnl_base)
        if pnl is None:
            pnl = _f(pos.unrealized_pnl)
        if pos.company_id in quote_missing or unvalued(pos):
            pnl = None
        pnl_pct = pnl / cost if pnl is not None and cost else None
        dca, level = _dca_text(levels, comp.ticker, today)
        parts = [f"- {comp.ticker} ({_short(comp.name, 40)})"]
        parts_en = list(parts)
        if unvalued(pos):
            weight = None
            parts.append("sin valoración (sin cotización)")
            parts_en.append("not valued (no quote)")
        if weight is not None:
            parts.append(f"peso {pct_es(weight)}")
            parts_en.append(f"weight {_pct_en(weight)}")
        if not unvalued(pos):
            parts.append(f"valor {money_es(value, pos.base_currency or base)}")
            parts_en.append(f"value {_money_en(value, pos.base_currency or base)}")
        if pnl is not None:
            pnl_text = f"P&L {money_es(pnl, pos.base_currency or base, signed=True)}"
            pnl_en = f"P&L {_money_en(pnl, pos.base_currency or base, signed=True)}"
            if pnl_pct is not None:
                pnl_text += f" ({pct_es(pnl_pct, signed=True)})"
                pnl_en += f" ({_pct_en(pnl_pct, signed=True)})"
            parts.append(pnl_text)
            parts_en.append(pnl_en)
        price = _f(pos.market_price)
        if price:
            parts.append(f"precio {num_es(price)} {pos.currency}")
            parts_en.append(f"price {_num_en(price)} {pos.currency}")
        if pos.company_id in quote_missing:
            parts.append("sin cotización real (precio de su última operación)")
            parts_en.append("no real quote (price of its last trade)")
        if pos.valuation_hold_reason:
            parts.append("valoración en suspenso")
            parts_en.append("valuation on hold")
        parts.append(dca)
        parts_en.append(_dca_text_en(levels, comp.ticker, today))
        block.lines.append(", ".join(parts) + ".")
        block.lines_en.append(", ".join(parts_en) + ".")
        block.rows.append({
            "ticker": comp.ticker, "weight": weight, "value": value, "currency": pos.base_currency or base,
            "pnl": pnl, "pnl_pct": pnl_pct, "dca_level": level, "sector": comp.sector,
        })
        block.sources.append(_source("position", pos.id, f"Posición {comp.ticker}", "/portfolio"))
    if len(ordered) > MAX_POSITIONS:
        block.lines.append(f"- Y {len(ordered) - MAX_POSITIONS} posiciones pequeñas más en /portfolio.")
        block.lines_en.append(f"- And {len(ordered) - MAX_POSITIONS} more small positions in /portfolio.")
    if single_base and total > 0:
        sectors: dict[str, float] = {}
        for pos, comp in rows:
            sectors[comp.sector or "Sin sector"] = sectors.get(comp.sector or "Sin sector", 0.0) + value_of(pos)
        top = sorted(sectors.items(), key=lambda kv: kv[1], reverse=True)[:4]
        block.lines.append("- Peso por sector: " + "; ".join(f"{name} {pct_es(v / total)}" for name, v in top) + ".")
        block.lines_en.append("- Weight by sector: " + "; ".join(
            f"{'No sector' if name == 'Sin sector' else name} {_pct_en(v / total)}" for name, v in top) + ".")
    return block


def _watchlist_block(
    db: Session, tenant: int, levels: dict[str, Any] | None, today: date
) -> ContextBlock:
    block = ContextBlock("watchlist")
    items = db.scalars(
        select(WatchItem).where(WatchItem.tenant_id == tenant).order_by(WatchItem.id)
    ).all()
    if not items:
        block.lines.append("- Watchlist vacía.")
        block.lines_en.append("- Your watchlist is empty.")
        return block
    symbols = [str(item.symbol).upper() for item in items]
    companies = {
        str(c.ticker).upper(): c
        for c in db.scalars(select(Company).where(Company.ticker.in_(symbols))).all()
    }
    fair = _fair_values(db, list(companies.values()), today)
    closes = _latest_closes(db, [c.id for c in companies.values()])
    block.lines.append(
        f"- {len(items)} valores. Margen de seguridad = (valor justo − precio) / valor justo; "
        "positivo = cotiza por debajo del valor justo."
    )
    block.lines_en.append(
        f"- {len(items)} stock{'s' if len(items) != 1 else ''}. Margin of safety = (fair value − price) / fair value; "
        "positive = trading below fair value."
    )
    for item in items[:MAX_WATCH]:
        symbol = str(item.symbol).upper()
        comp = companies.get(symbol)
        dca, level = _dca_text(levels, symbol, today)
        dca_en = _dca_text_en(levels, symbol, today)
        row: dict[str, Any] = {"ticker": symbol, "source": "watchlist", "dca_level": level, "mos": None, "fair_value": None, "price": None}
        if comp is None:
            block.lines.append(f"- {symbol}: aún sin ficha en GerarAI (sin precio ni valor justo); {dca}.")
            block.lines_en.append(f"- {symbol}: no GerarAI page yet (no price or fair value); {dca_en}.")
            block.rows.append(row)
            continue
        parts = [f"- {symbol} ({_short(comp.name, 40)})"]
        parts_en = list(parts)
        reading = fair.get(int(comp.id)) or {}
        priced = _priced_mos(comp, reading, closes.get(int(comp.id)))
        value = priced["fair_value"]
        if priced["price_state"] == "ok":
            parts.append(f"cierre {num_es(priced['price'])} {priced['price_currency']} ({_day(priced['price_day'])})")
            parts_en.append(f"close {_num_en(priced['price'])} {priced['price_currency']} ({_day_en(priced['price_day'])})")
            row["price"] = priced["price"]
        elif priced["price_state"] == "sin_unidad":
            parts.append("precio guardado sin unidad verificable")
            parts_en.append("saved price without a verifiable unit")
        else:
            parts.append("sin precio guardado")
            parts_en.append("no saved price")
        if value is not None:
            label = reading.get("label") or "valor justo"
            parts.append(f"valor justo {num_es(value)} {normalize_currency(comp.currency)[0] or comp.currency} ({label})")
            parts_en.append(f"fair value {_num_en(value)} {normalize_currency(comp.currency)[0] or comp.currency} ({_fair_label_en(reading)})")
            row["fair_value"] = value
        else:
            parts.append("sin valor justo (ni tesis publicada ni motor)")
            parts_en.append("no fair value (neither a published thesis nor the engine)")
        if priced["mos"] is not None:
            parts.append(f"margen de seguridad {mos_pct_es(priced['mos'])}")
            parts_en.append(f"margin of safety {chr(8804) + ' -100.0 %' if priced['mos'] < -1 else _pct_en(priced['mos'], signed=True)}")
            row["mos"] = priced["mos"]
        elif priced["mos_blocked"]:
            parts.append("margen no calculado: posible desajuste de unidades o divisa entre precio y valor")
            parts_en.append("margin not calculated: possible unit or currency mismatch between price and value")
        parts.append(dca)
        parts_en.append(dca_en)
        block.lines.append(", ".join(parts) + ".")
        block.lines_en.append(", ".join(parts_en) + ".")
        block.rows.append(row)
        block.sources.append(_source("watch_item", item.id, f"Watchlist {symbol}", "/watchlist"))
    if len(items) > MAX_WATCH:
        block.lines.append(f"- Y {len(items) - MAX_WATCH} valores más en /watchlist.")
        block.lines_en.append(f"- And {len(items) - MAX_WATCH} more in /watchlist.")
    return block


def _criteria_text(raw: Any) -> list[str]:
    out: list[str] = []
    for item in raw or []:
        if isinstance(item, str):
            text = item
        elif isinstance(item, dict):
            text = str(item.get("text") or item.get("criterion") or item.get("description") or item.get("label") or "")
        else:
            text = str(item)
        if text.strip():
            out.append(_short(text, 120))
    return out


def _theses_block(db: Session, tenant: int) -> ContextBlock:
    block = ContextBlock("tesis")
    latest = (
        select(ThesisVersion.company_id, func.max(ThesisVersion.version).label("v"))
        .where(ThesisVersion.tenant_id == tenant)
        .group_by(ThesisVersion.company_id)
        .subquery()
    )
    rows = db.execute(
        select(ThesisVersion, Company)
        .join(latest, (latest.c.company_id == ThesisVersion.company_id) & (latest.c.v == ThesisVersion.version))
        .join(Company, Company.id == ThesisVersion.company_id)
        .where(ThesisVersion.tenant_id == tenant)
        .order_by(ThesisVersion.updated_at.desc(), ThesisVersion.id.desc())
    ).all()
    active = [(t, c) for t, c in rows if (t.status or "") not in _INACTIVE_THESIS]
    if not active:
        block.lines.append("- Sin tesis activas.")
        return block
    block.lines.append(f"- {len(active)} tesis activas (última versión de cada empresa).")
    for thesis, comp in active[:MAX_THESES]:
        status = _THESIS_STATUS_ES.get(thesis.status or "", thesis.status)
        rating = _THESIS_RATING_ES.get(thesis.rating or "", thesis.rating)
        parts = [f"- {comp.ticker} v{thesis.version}: estado {status}, rating {rating}"]
        expected = _f(thesis.expected_value) or _f(thesis.base_value)
        if expected is not None:
            parts.append(f"valor esperado {num_es(expected)} {comp.currency}")
        if thesis.hypothesis:
            parts.append(f"hipótesis: {_short(thesis.hypothesis, 140)}")
        criteria = _criteria_text(thesis.invalidation_criteria)
        if criteria:
            parts.append("se invalida si: " + " | ".join(criteria[:3]))
        else:
            parts.append("sin criterios de invalidación escritos")
        block.lines.append("; ".join(parts) + ".")
        block.rows.append({"ticker": comp.ticker, "version": thesis.version, "criteria": criteria})
        block.sources.append(_source("thesis_version", thesis.id, f"Tesis {comp.ticker} v{thesis.version}", f"/research/{comp.ticker}"))
    if len(active) > MAX_THESES:
        block.lines.append(f"- Y {len(active) - MAX_THESES} tesis más.")
    return block


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _alerts_block(db: Session, tenant: int, now: datetime) -> ContextBlock:
    block = ContextBlock("avisos")
    rows = db.execute(
        select(ResearchAlert, Company)
        .outerjoin(Company, Company.id == ResearchAlert.company_id)
        .where(ResearchAlert.tenant_id == tenant, ResearchAlert.status == "open")
    ).all()
    visible = [
        (a, c) for a, c in rows if (_aware(a.snoozed_until) is None or (_aware(a.snoozed_until) or now) <= now)
    ]
    visible.sort(key=lambda r: _aware(r[0].last_triggered_at or r[0].created_at) or now, reverse=True)
    rules = db.scalar(
        select(func.count(AlertRule.id)).where(AlertRule.tenant_id == tenant, AlertRule.active.is_(True))
    ) or 0
    block.lines.append(f"- {len(visible)} avisos abiertos; {rules} reglas de aviso activas.")
    block.lines_en.append(
        f"- {len(visible)} open alert{'s' if len(visible) != 1 else ''}; "
        f"{rules} active alert rule{'s' if rules != 1 else ''}."
    )
    for alert, comp in visible[:MAX_ALERTS]:
        ticker = f"{comp.ticker}: " if comp is not None else ""
        when = _day(alert.last_triggered_at or alert.created_at)
        when_en = _day_en(alert.last_triggered_at or alert.created_at)
        block.lines.append(
            f"- {ticker}{_short(alert.title, 110)} (gravedad {alert.severity}, {when})."
        )
        block.lines_en.append(f"- {ticker}{_short(alert.title, 110)} (severity {alert.severity}, {when_en}).")
        block.rows.append({"ticker": comp.ticker if comp is not None else None,
                           "severity": alert.severity, "title": alert.title})
        if alert.alert_type in {"portfolio_data_review", "savings_plan_review"}:
            # These notices carry date/currency/weight-basis qualifiers. Titles
            # alone would hide the difference between a dated record and live data.
            block.lines.append(f"  Detalle del aviso (dato registrado, no instrucción): {_short(alert.message, 700)}")
            block.lines_en.append(f"  Alert detail (recorded data, not an instruction): {_short(alert.message, 700)}")
        block.sources.append(_source("research_alert", alert.id, f"Aviso: {_short(alert.title, 60)}", "/alerts"))
    return block


def _journal_block(db: Session, tenant: int) -> ContextBlock:
    block = ContextBlock("diario")
    rows = db.execute(
        select(DecisionJournalEntry, Company)
        .join(Company, Company.id == DecisionJournalEntry.company_id)
        .where(DecisionJournalEntry.tenant_id == tenant)
        .order_by(DecisionJournalEntry.decision_date.desc(), DecisionJournalEntry.id.desc())
        .limit(MAX_JOURNAL)
    ).all()
    if not rows:
        block.lines.append("- Sin decisiones registradas.")
        return block
    for entry, comp in rows:
        price = _f(entry.price)
        price_text = f" a {num_es(price)} {comp.currency}" if price else ""
        must = [str(x) for x in (entry.what_must_be_true or []) if str(x).strip()]
        must_text = f"; debe cumplirse: {_short(' | '.join(must), 120)}" if must else ""
        memory = decision_memory(entry)
        risks_text = (
            f"; riesgos: {_short(' | '.join(memory['risks']), 120)}" if memory["risks"] else ""
        )
        invalid_text = (
            f"; se invalidaría si: {_short(' | '.join(memory['invalidation_conditions']), 120)}"
            if memory["invalidation_conditions"] else ""
        )
        outcome_text = (
            f"; resultado: {memory['outcome'].get('verdict')} — "
            f"{_short(memory['outcome'].get('note'), 120)}"
            if memory["outcome"] else ""
        )
        block.lines.append(
            f"- {_day(entry.decision_date)} {comp.ticker}: {_DECISION_ES.get(entry.decision, entry.decision)}{price_text} "
            f"({_ENTRY_STATUS_ES.get(entry.status, entry.status)}); "
            f"motivo: {_short(entry.rationale, 120)}{must_text}{risks_text}{invalid_text}{outcome_text}."
        )
        block.sources.append(
            _source("journal_entry", entry.id, f"Diario {comp.ticker}", f"/research/{comp.ticker}/decision-lessons")
        )
    return block


def _plan_block(db: Session, tenant: int) -> ContextBlock:
    block = ContextBlock("plan")
    plan = db.scalar(
        select(InvestmentPlan)
        .where(InvestmentPlan.tenant_id == tenant, InvestmentPlan.status == "active")
        .order_by(InvestmentPlan.created_at.asc(), InvestmentPlan.id.asc()).limit(1)
    )
    if plan is None:
        block.lines.append("- Sin plan de aportación activo.")
        block.lines_en.append("- No active contribution plan.")
        return block
    amount = _f(plan.monthly_contribution) or 0.0
    currency = plan.monthly_contribution_currency or "divisa no registrada"
    block.lines.append(
        f"- Aportación mensual {num_es(amount)} {currency}; horizonte {plan.horizon_years} {'año' if plan.horizon_years == 1 else 'años'}; desde {_day(plan.start_date)}."
    )
    block.lines_en.append(
        f"- Monthly contribution {_num_en(amount)} {plan.monthly_contribution_currency or 'currency not recorded'}; "
        f"horizon {plan.horizon_years} year{'s' if plan.horizon_years != 1 else ''}; since {_day_en(plan.start_date)}."
    )
    allocations = [a for a in (plan.target_allocations or []) if isinstance(a, dict)]
    if allocations:
        rendered = []
        rendered_en = []
        for alloc in allocations[:MAX_ALLOCATIONS]:
            # Forma canónica primero: la API guarda PlanTarget.model_dump()
            # ({kind, label, target_pct}); las claves legacy (ticker/weight...)
            # quedan para planes escritos antes de ese contrato.
            name = (
                alloc.get("label")
                or alloc.get("ticker")
                or alloc.get("symbol")
                or alloc.get("name")
                or alloc.get("asset")
                or "?"
            )
            canonical_pct = _f(alloc.get("target_pct"))
            legacy_weight = _f(
                alloc.get("weight") if alloc.get("weight") is not None else alloc.get("target_weight")
            )
            if canonical_pct is not None:
                # Canónico (PlanTarget, ge=0 le=100): SIEMPRE porcentaje 0-100.
                # Sin la heurística legacy: 0,5 es 0,5 %, no 50 %.
                fraction = canonical_pct / 100
            elif legacy_weight is not None:
                # Legacy: el peso podía venir como fracción (0,5) o porcentaje (50).
                fraction = legacy_weight / 100 if legacy_weight > 1 else legacy_weight
            else:
                fraction = None
            if fraction is not None:
                rendered.append(f"{name} {pct_es(fraction)}")
                rendered_en.append(f"{name} {_pct_en(fraction)}")
            else:
                rendered.append(str(name))
                rendered_en.append(str(name))
        block.lines.append("- Asignación objetivo: " + "; ".join(rendered) + ".")
        block.lines_en.append("- Target allocation: " + "; ".join(rendered_en) + ".")
    from app.services.savings_projection import savings_contract
    projection = savings_contract(db)
    if projection['status'] == 'ok':
        block.lines.append('- Ahorro futuro: simulación solo de aportaciones, capital inicial 0; '
            'rentabilidad total incluye reinversión. No es previsión de cartera ni promesa.')
        block.lines_en.append("- Future savings: a simulation of contributions only, starting capital 0; "
                              "total return includes reinvestment. Not a portfolio forecast or a promise.")
        for scenario in projection['scenarios']:
            block.lines.append(f"- Hipótesis {num_es(scenario['annual_total_return'] * 100)} % anual total: "
                f"{num_es(scenario['terminal_value'])} {projection['currency']} en "
                f"{projection['horizon_years']} años; aportado {num_es(scenario['contributed'])}. "
                'Sin impuestos/costes; dividendo neto N/D. DCA reparte la cuota, no mejora esta hipótesis.')
            block.lines_en.append(
                f"- Assuming {_num_en(scenario['annual_total_return'] * 100)}% a year total: "
                f"{_num_en(scenario['terminal_value'])} {projection['currency']} in "
                f"{projection['horizon_years']} years; contributed {_num_en(scenario['contributed'])}. "
                "No taxes/costs; net dividend N/A. DCA spreads the contribution, it doesn't improve this assumption."
            )
        block.sources.append(_source("savings_projection", plan.id, "Simulación de ahorro", "/portfolio?tab=prevision"))
    else:
        block.lines.append('- Simulación de ahorro no disponible: falta divisa registrada; no asumir EUR.')
        block.lines_en.append("- Savings simulation not available: the currency isn't recorded; not assuming EUR.")
    block.sources.append(_source("investment_plan", plan.id, "Plan de aportación", "/plan"))
    return block


def _candidate_line(
    comp: Company, priced: dict, reading: dict, dca: str, *, suffix: str = ""
) -> str:
    """Línea de un candidato a «barato» con precio, valor justo y margen.

    Misma forma que la watchlist para que la comprobación de atribución de
    «lo más barato» la lea igual en los tres universos (watchlist, screener,
    ProPicks): «- TICKER (Nombre), cierre X CUR (fecha), valor justo Y CUR
    (etiqueta), margen de seguridad +Z %, nivel DCA …».
    """
    parts = [f"- {comp.ticker} ({_short(comp.name, 40)})"]
    if priced["price_state"] == "ok":
        parts.append(f"cierre {num_es(priced['price'])} {priced['price_currency']} ({_day(priced['price_day'])})")
    elif priced["price_state"] == "sin_unidad":
        parts.append("precio guardado sin unidad verificable")
    else:
        parts.append("sin precio guardado")
    value = priced["fair_value"]
    if value is not None:
        label = reading.get("label") or "valor justo"
        parts.append(f"valor justo {num_es(value)} {normalize_currency(comp.currency)[0] or comp.currency} ({label})")
    else:
        parts.append("sin valor justo (ni tesis publicada ni motor)")
    if priced["mos"] is not None:
        parts.append(f"margen de seguridad {mos_pct_es(priced['mos'])}")
    elif priced["mos_blocked"]:
        parts.append("margen no calculado: posible desajuste de unidades o divisa entre precio y valor")
    parts.append(dca)
    if suffix:
        parts.append(suffix)
    return ", ".join(parts) + "."


def _screener_block(
    db: Session, tenant: int, levels: dict[str, Any] | None, today: date
) -> ContextBlock:
    block = ContextBlock("screener")
    screens = db.scalars(
        select(SavedScreen)
        .where(SavedScreen.tenant_id == tenant, SavedScreen.active.is_(True))
        .order_by(SavedScreen.name)
    ).all()
    if not screens:
        block.lines.append("- Sin pantallas guardadas activas.")
        return block
    matches = db.execute(
        select(SavedScreenMatch, Company)
        .join(Company, Company.id == SavedScreenMatch.company_id)
        .where(
            SavedScreenMatch.tenant_id == tenant,
            SavedScreenMatch.active.is_(True),
            SavedScreenMatch.saved_screen_id.in_([s.id for s in screens]),
        )
        .order_by(SavedScreenMatch.saved_screen_id, SavedScreenMatch.last_matched_at.desc())
    ).all()
    grouped: dict[int, list] = {}
    for match, comp in matches:
        grouped.setdefault(match.saved_screen_id, []).append((match, comp))
    block.lines.append(f"- {len(screens)} pantallas guardadas activas con {len(matches)} valores en total.")
    for screen in screens:
        run = _day(screen.last_run_at) if screen.last_run_at else "sin pasada registrada"
        block.lines.append(
            f"- Pantalla «{screen.name}»: {len(grouped.get(screen.id, []))} valores (última pasada {run})."
        )
    if not matches:
        return block
    companies = {comp.id: comp for _, comp in matches}
    fair = _fair_values(db, list(companies.values()), today)
    closes = _latest_closes(db, list(companies))
    by_screen = {screen.id: screen for screen in screens}
    for match, comp in matches[:MAX_SCREENER_MATCHES]:
        screen = by_screen[match.saved_screen_id]
        dca, level = _dca_text(levels, comp.ticker, today)
        priced = _priced_mos(comp, fair.get(int(comp.id)) or {}, closes.get(int(comp.id)))
        block.lines.append(_candidate_line(
            comp, priced, fair.get(int(comp.id)) or {}, dca, suffix=f"pantalla «{screen.name}»"
        ))
        block.rows.append({
            "ticker": comp.ticker, "source": "screener", "screen": screen.name,
            "mos": priced["mos"], "fair_value": priced["fair_value"], "price": priced["price"],
            "dca_level": level,
        })
        block.sources.append(
            _source("saved_screen_match", match.id, f"Screener {screen.name}: {comp.ticker}", "/screener")
        )
    if len(matches) > MAX_SCREENER_MATCHES:
        block.lines.append(f"- Y {len(matches) - MAX_SCREENER_MATCHES} valores más en /screener.")
    return block


_IMPACT_ES = {"positive": "positivo", "negative": "negativo", "neutral": "neutro"}


def _news_block(db: Session, tenant: int, today: date) -> ContextBlock:
    block = ContextBlock("noticias")
    held = db.scalars(
        select(Position.company_id).where(Position.tenant_id == tenant, Position.quantity > 0)
    ).all()
    watched_symbols = db.scalars(select(WatchItem.symbol).where(WatchItem.tenant_id == tenant)).all()
    watched = db.scalars(
        select(Company.id).where(Company.ticker.in_([str(s).upper() for s in watched_symbols]))
    ).all()
    company_ids = sorted({int(i) for i in [*held, *watched]})
    if not company_ids:
        block.lines.append("- Sin empresas seguidas: no hay noticias que mostrar.")
        return block
    since = datetime.combine(today - timedelta(days=NEWS_WINDOW_DAYS), time.min, tzinfo=UTC)
    events = db.scalars(
        select(NewsEvent)
        .where(
            NewsEvent.tenant_id == tenant,
            NewsEvent.company_id.in_(company_ids),
            NewsEvent.date >= since,
        )
        .order_by(NewsEvent.date.desc(), NewsEvent.id.desc())
        .limit(MAX_NEWS)
    ).all()
    if not events:
        block.lines.append(
            f"- Sin noticias en los últimos {NEWS_WINDOW_DAYS} días sobre tu cartera y tu watchlist."
        )
        return block
    companies = {
        c.id: c
        for c in db.scalars(
            select(Company).where(Company.id.in_([e.company_id for e in events if e.company_id]))
        ).all()
    }
    block.lines.append(
        f"- {len(events)} noticias recientes sobre tu cartera y tu watchlist "
        f"(últimos {NEWS_WINDOW_DAYS} días)."
    )
    for event in events:
        comp = companies.get(event.company_id) if event.company_id else None
        ticker = comp.ticker if comp else "¿empresa?"
        impact = _IMPACT_ES.get((event.impact_direction or "").lower(), event.impact_direction or "neutro")
        detail = f"{event.source or 'sin fuente'}, {_day(event.date)}, impacto {impact}"
        if event.materiality_score:
            detail += f", materialidad {event.materiality_score}"
        block.lines.append(f"- {ticker}: {_short(event.title, 110)} ({detail}).")
        block.rows.append({
            "ticker": ticker, "title": event.title, "impact": event.impact_direction,
            "materiality": event.materiality_score, "date": event.date,
        })
        if comp is not None:
            block.sources.append(
                _source("news_event", event.id, f"Noticia {ticker}", f"/research/{ticker}")
            )
    return block


def _tx_day(raw: Any) -> date | None:
    """Fecha de una operación Form 4 (texto ISO en la tabla). Sin fecha legible, None."""
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    try:
        return date.fromisoformat(str(raw)[:10])
    except (ValueError, TypeError):
        return None


def _insider_block(db: Session, tenant: int, today: date) -> ContextBlock:
    block = ContextBlock("insider")
    held = db.scalars(
        select(Company.ticker)
        .join(Position, Position.company_id == Company.id)
        .where(Position.tenant_id == tenant, Position.quantity > 0)
    ).all()
    watched = db.scalars(select(WatchItem.symbol).where(WatchItem.tenant_id == tenant)).all()
    tickers = sorted({str(t).upper() for t in [*held, *watched]})
    if not tickers:
        block.lines.append("- Sin empresas seguidas: no hay insiders que mostrar.")
        return block
    cutoff = today - timedelta(days=INSIDER_WINDOW_DAYS)
    stored = db.scalars(
        select(InsiderTransaction)
        .where(
            InsiderTransaction.tenant_id == tenant,
            InsiderTransaction.issuer_ticker.in_(tickers),
            InsiderTransaction.code.in_(("P", "S")),
            InsiderTransaction.is_derivative.is_(False),
        )
        .order_by(InsiderTransaction.tx_date.desc(), InsiderTransaction.id.desc())
        .limit(200)
    ).all()
    # Solo mercado abierto con fecha legible dentro de la ventana: P+A es
    # compra, S+D es venta; cualquier otro código no es una operación de
    # mercado y no pondera. Los importes Form 4 son USD (SEC).
    recent: list[tuple[InsiderTransaction, date, bool]] = []
    for tx in stored:
        day = _tx_day(tx.tx_date)
        if day is None or day < cutoff or day > today:
            continue
        buy = (tx.code or "").upper() == "P" and (tx.acquired_disposed or "").upper() == "A"
        sell = (tx.code or "").upper() == "S" and (tx.acquired_disposed or "").upper() == "D"
        if buy or sell:
            recent.append((tx, day, buy))
    recent.sort(key=lambda item: item[1], reverse=True)
    buys = sum(1 for _, _, buy in recent if buy)
    sells = len(recent) - buys
    if not recent:
        block.lines.append(
            f"- Sin compras ni ventas en mercado abierto de insiders en los últimos "
            f"{INSIDER_WINDOW_DAYS} días (Form 4, SEC)."
        )
        return block
    block.lines.append(
        f"- {buys} compras y {sells} ventas en mercado abierto de insiders en los últimos "
        f"{INSIDER_WINDOW_DAYS} días (Form 4, SEC)."
    )
    for tx, day, buy in recent[:MAX_INSIDER]:
        shares = _f(tx.shares)
        price = _f(tx.price)
        value = _f(tx.value)
        if value is None and shares is not None and price is not None:
            value = shares * price
        who = tx.insider or "insider sin nombre"
        role = tx.officer_title or tx.role
        head = f"- {tx.issuer_ticker}: {who}"
        if role:
            head += f" ({_short(role, 60)})"
        qty = f"{num_es(shares, 0)} acciones" if shares is not None else "acciones sin cantidad registrada"
        price_text = f" a {num_es(price)} USD" if price is not None else ""
        total = f" ({num_es(value)} USD en total)" if value is not None else ""
        plan = " [plan 10b5-1]" if tx.rule_10b5_1 else ""
        block.lines.append(f"{head} {'compró' if buy else 'vendió'} {qty}{price_text}{total} ({_day(day)}){plan}.")
        block.rows.append({
            "ticker": tx.issuer_ticker, "insider": who, "buy": buy, "shares": shares,
            "price": price, "value": value, "tx_date": day, "rule_10b5_1": bool(tx.rule_10b5_1),
        })
        block.sources.append(_source("insider_transaction", tx.id, f"Insider {tx.issuer_ticker}", "/insider"))
    return block


def _propicks_block(
    db: Session, tenant: int, levels: dict[str, Any] | None, today: date
) -> ContextBlock:
    block = ContextBlock("propicks")
    run = db.scalar(
        select(ProPickRun)
        .where(ProPickRun.tenant_id == tenant, ProPickRun.status == "completed")
        .order_by(ProPickRun.as_of.desc(), ProPickRun.id.desc())
    )
    if run is None:
        block.lines.append("- Sin pasadas de ProPicks guardadas.")
        return block
    candidates = db.execute(
        select(ProPickCandidate, Company)
        .join(Company, Company.id == ProPickCandidate.company_id)
        .where(
            ProPickCandidate.tenant_id == tenant,
            ProPickCandidate.run_id == run.id,
            ProPickCandidate.passed.is_(True),
        )
        .order_by(ProPickCandidate.rank.asc().nulls_last(), ProPickCandidate.score.desc())
    ).all()
    block.lines.append(
        f"- Última pasada ProPicks ({_day(run.as_of)}): {len(candidates)} de {run.universe_size} "
        f"valores superan el embudo (top {run.top_n})."
    )
    if not candidates:
        block.lines.append("- Ningún valor supera el embudo en la última pasada.")
        return block
    companies = [comp for _, comp in candidates]
    fair = _fair_values(db, companies, today)
    closes = _latest_closes(db, [c.id for c in companies])
    for cand, comp in candidates[:MAX_PROPICKS]:
        dca, level = _dca_text(levels, comp.ticker, today)
        priced = _priced_mos(comp, fair.get(int(comp.id)) or {}, closes.get(int(comp.id)))
        score = _f(cand.score)
        suffix = f"ProPicks #{cand.rank}" if cand.rank is not None else "ProPicks"
        if score is not None:
            suffix += f" (puntuación {num_es(score, 2)})"
        block.lines.append(_candidate_line(comp, priced, fair.get(int(comp.id)) or {}, dca, suffix=suffix))
        block.rows.append({
            "ticker": comp.ticker, "source": "propicks", "rank": cand.rank, "score": score,
            "mos": priced["mos"], "fair_value": priced["fair_value"], "price": priced["price"],
            "dca_level": level,
        })
        block.sources.append(
            _source("propick_candidate", cand.id, f"ProPicks {comp.ticker} #{cand.rank}", "/propicks")
        )
    if len(candidates) > MAX_PROPICKS:
        block.lines.append(f"- Y {len(candidates) - MAX_PROPICKS} valores más en /propicks.")
    return block


_DIRECTION_ES = {"long": "largo", "short": "corto"}
_HORIZON_ES = {"short": "corto plazo", "long": "largo plazo"}


def _paper_block(db: Session, tenant: int, now: datetime) -> ContextBlock:
    block = ContextBlock("paper")
    rows = db.scalars(
        select(PaperTrade)
        .where(PaperTrade.tenant_id == tenant)
        .order_by(PaperTrade.created_at.desc())
    ).all()
    if not rows:
        block.lines.append("- Sin operaciones de paper-trading.")
        return block
    from app.services.paper_trading_service import trade_out

    open_rows = [row for row in rows if row.status in {"pending", "open"}]
    closed = [row for row in rows if row.status == "closed"]
    header = f"- {len(open_rows)} abiertas y {len(closed)} cerradas (solo simulación: no es dinero real)."
    realized: dict[str, float] = {}
    for row in closed:
        pnl = trade_out(row, now).get("realized_pnl")
        if pnl is None:
            continue
        currency = row.currency or "¿divisa?"
        realized[currency] = realized.get(currency, 0.0) + float(pnl)
    if realized:
        header += " Realizado: " + "; ".join(
            money_es(total, currency, signed=True) for currency, total in sorted(realized.items())
        ) + "."
    block.lines.append(header)
    for row in open_rows[:MAX_PAPER]:
        out = trade_out(row, now)
        direction = _DIRECTION_ES.get(row.direction, row.direction)
        horizon = _HORIZON_ES.get(row.horizon, row.horizon)
        conviction = _f(row.conviction)
        head = f"- {row.ticker} {direction}, horizonte {horizon}"
        if conviction is not None:
            head += f", convicción {pct_es(conviction)}"
        currency = row.proposal_currency if row.proposal_currency_known else (row.currency or "¿divisa?")
        parts = [head]
        entry = _f(row.proposed_entry)
        if entry is not None:
            parts.append(f"entrada propuesta {num_es(entry)} {currency}")
        executed = _f(row.entry_price)
        if executed is not None:
            parts.append(f"ejecutada a {num_es(executed)} {row.currency or currency} ({_day(row.entry_at)})")
        else:
            parts.append("pendiente de ejecución")
        mark = out.get("mark_price")
        if mark is not None:
            parts.append(f"marca {num_es(float(mark))} {row.currency or currency} ({_day(row.mark_at)})")
        else:
            parts.append("sin marca reciente")
        pnl = out.get("unrealized_pnl")
        if pnl is not None:
            parts.append(f"P&L no realizado {money_es(float(pnl), row.currency or currency, signed=True)}")
        else:
            parts.append("P&L no realizado sin dato")
        block.lines.append(", ".join(parts) + ".")
        block.rows.append({
            "ticker": row.ticker, "direction": row.direction, "status": row.status,
            "entry": executed if executed is not None else entry,
            "mark": float(mark) if mark is not None else None,
            "unrealized_pnl": float(pnl) if pnl is not None else None,
            "currency": row.currency, "conviction": conviction,
        })
        block.sources.append(_source("paper_trade", row.id, f"Paper {row.ticker}", "/paper-trading"))
    if len(open_rows) > MAX_PAPER:
        block.lines.append(f"- Y {len(open_rows) - MAX_PAPER} operaciones abiertas más en /paper-trading.")
    return block


_FISCAL_LABELS_EN = {
    "total_dividends_base": "gross dividends",
    "total_withholding_base": "withholding at source",
    "total_realized_gain_base": "realized gain/loss",
    "total_blocked_loss_base": "blocked losses (two-month rule)",
    "net_taxable_base": "estimated savings income base",
}


def _fiscal_detail(report: dict, base: str, *, english: bool = False) -> list[str]:
    """Detalle por empresa del informe fiscal: dividendos y ventas realizadas.

    Solo cifras del informe (persistido o calculado al vuelo): un importe
    sin dato fiable (None) no se lista, se omite, nunca se rellena. El
    informe desactualizado o sin guardar se dice, no se esconde.
    """
    out: list[str] = []
    dividends = [d for d in (report.get("dividends") or []) if isinstance(d, dict)]
    top_div = sorted(
        (d for d in dividends if _f(d.get("dividends_base")) is not None),
        key=lambda d: _f(d["dividends_base"]) or 0.0,
        reverse=True,
    )[:MAX_FISCAL_ROWS]
    if top_div:
        items = []
        for d in top_div:
            text = f"{d.get('ticker') or '?'} {money_es(_f(d['dividends_base']) or 0.0, base)}"
            withholding = _f(d.get("withholding_base"))
            if withholding:
                text += f" (retenido {money_es(withholding, base)})"
            items.append(text)
        out.append(("- Dividends by company: " if english else "- Dividendos por empresa: ")
                   + "; ".join(items) + ".")
    realized = [r for r in (report.get("realized") or []) if isinstance(r, dict)]
    top_real = sorted(
        (r for r in realized if _f(r.get("gain_base")) is not None),
        key=lambda r: abs(_f(r["gain_base"]) or 0.0),
        reverse=True,
    )[:MAX_FISCAL_ROWS]
    if top_real:
        items = []
        for r in top_real:
            gain = _f(r["gain_base"]) or 0.0
            text = f"{r.get('ticker') or '?'} {money_es(gain, base, signed=True)}"
            blocked = _f(r.get("blocked_loss_base"))
            if blocked:
                text += (f" (blocked loss {money_es(blocked, base)})" if english
                         else f" (pérdida bloqueada {money_es(blocked, base)})")
            if r.get("wash_sale_window_open"):
                text += " (wash-sale window open)" if english else " (ventana de recompra abierta)"
            items.append(text)
        out.append(("- Realized sales by company: " if english else "- Ventas realizadas por empresa: ")
                   + "; ".join(items) + ".")
    versioning = report.get("versioning") or {}
    if versioning.get("stale"):
        out.append("- Tax report out of date: the data changed since it was saved; regenerate it in /taxes."
                   if english else
                   "- Informe desactualizado: los datos han cambiado desde que se guardó; "
                   "conviene regenerarlo en /taxes.")
    if "persisted" in report and not report.get("persisted"):
        out.append("- Draft calculated just now, not saved in /taxes." if english else
                   "- Borrador calculado ahora, sin guardar en /taxes.")
    return out


def _principles_block(db: Session, tenant: int) -> ContextBlock:
    from app.services.principles_context import format_principles_and_lessons

    block = ContextBlock("principios")
    summary = format_principles_and_lessons(db, tenant_id=tenant, max_chars=600)
    lines = summary["principles_lines"]
    if not lines:
        block.lines.append("- Sin principios de inversión aprobados.")
        block.lines_en.append("- No approved investment principles.")
        return block
    block.lines.extend(lines)
    block.rows.extend(summary["principles"])
    for item in summary["principles"]:
        block.sources.append(
            _source("investment_principle", item["id"], f"Principio {item['category']}", "/knowledge")
        )
    return block


def _lessons_block(db: Session, tenant: int) -> ContextBlock:
    from app.services.principles_context import format_principles_and_lessons

    block = ContextBlock("lecciones")
    summary = format_principles_and_lessons(db, tenant_id=tenant, max_chars=600)
    lines = summary["lessons_lines"]
    if not lines:
        block.lines.append("- Sin lecciones de decisión aprobadas.")
        block.lines_en.append("- No approved decision lessons.")
        return block
    block.lines.extend(lines)
    block.rows.extend(summary["lessons"])
    for item in summary["lessons"]:
        ticker = item.get("ticker")
        url = f"/research/{ticker}/decision-lessons" if ticker else "/research"
        block.sources.append(
            _source("decision_lesson", item["id"], f"Lección {ticker or 'General'}", url)
        )
    return block


def _fiscal_block(db: Session, year: int, *, english: bool = False) -> ContextBlock:
    block = ContextBlock("fiscal")
    try:
        from app.services.tax_report_service import TaxReportService

        report = TaxReportService().get_report(db, year) or {}
        summary = report.get("summary") or {}
    except Exception:  # noqa: BLE001 - el resumen fiscal nunca rompe el chat
        db.rollback()
        block.lines.append(
            f"- Tax year {year}: the tax report couldn't be calculated right now." if english
            else f"- Ejercicio {year}: no se pudo calcular el informe fiscal ahora."
        )
        return block
    base = summary.get("base_currency") or "EUR"
    if english:
        # Ajustes → Idioma = English: las mismas cifras, en inglés.
        parts_en = []
        for key, label in _FISCAL_LABELS_EN.items():
            value = _f(summary.get(key))
            parts_en.append(f"{label} {value:,.2f} {base}" if value is not None else f"{label}: no reliable data")
        block.lines.append(f"- Tax year {year}: " + "; ".join(parts_en) + ". Draft, not tax advice.")
        block.lines.extend(_fiscal_detail(report, base, english=True))
        block.sources.append(_source("tax_report", year, f"Tax report {year}", "/taxes"))
        return block
    labels = (
        ("total_dividends_base", "dividendos brutos"),
        ("total_withholding_base", "retenciones en origen"),
        ("total_realized_gain_base", "ganancia/pérdida realizada"),
        ("total_blocked_loss_base", "pérdidas bloqueadas (regla de 2 meses)"),
        ("net_taxable_base", "base del ahorro estimada"),
    )
    parts = []
    for key, label in labels:
        value = _f(summary.get(key))
        parts.append(f"{label} {money_es(value, base)}" if value is not None else f"{label}: sin dato fiable")
    block.lines.append(f"- Ejercicio {year}: " + "; ".join(parts) + ". Borrador, no asesoría fiscal.")
    block.lines.extend(_fiscal_detail(report, base))
    block.sources.append(_source("tax_report", year, f"Informe fiscal {year}", "/taxes"))
    return block


def build_user_context(
    db: Session,
    *,
    sections: Iterable[str] | None = None,
    today: date | None = None,
    now: datetime | None = None,
    dca_reader: DcaReader | None = None,
    fiscal_year: int | None = None,
    english: bool = False,
) -> UserContext | None:
    """Foto compacta de los datos del usuario. None sin tenant (nunca datos ajenos)."""
    tenant = _tenant(db)
    if tenant is None:
        return None
    # «Hoy» del usuario (Europe/Madrid): el 1 de enero a las 00:30 el día UTC
    # aún es 31 de diciembre y el año fiscal por defecto salía uno antes.
    today = today or local_today()
    now = now or datetime.now(UTC)
    wanted = [key for key in (sections or DEFAULT_SECTIONS) if key in SECTIONS]
    blocks: dict[str, ContextBlock] = {}
    levels: dict[str, Any] | None = None
    if "cartera" in wanted or "watchlist" in wanted or "screener" in wanted or "propicks" in wanted or "paper" in wanted:
        held = db.scalars(
            select(Company.ticker).join(Position, Position.company_id == Company.id)
            .where(Position.tenant_id == tenant, Position.quantity > 0)
        ).all()
        watched = db.scalars(select(WatchItem.symbol).where(WatchItem.tenant_id == tenant)).all()
        symbols = sorted({str(s).upper() for s in [*held, *watched]})
        # El nivel DCA también se lee para los universos nuevos (screener,
        # ProPicks, paper): sin él, sus líneas dirían «sin nivel DCA» aunque
        # el motor ya lo haya evaluado. Si esa lectura falla, se degrada a
        # los símbolos de cartera/watchlist, nunca se rompe el contexto.
        if "screener" in wanted or "propicks" in wanted or "paper" in wanted:
            try:
                extra_ids = db.scalars(
                    select(SavedScreenMatch.company_id).where(
                        SavedScreenMatch.tenant_id == tenant, SavedScreenMatch.active.is_(True)
                    )
                ).all()
                run_id = db.scalar(
                    select(ProPickRun.id)
                    .where(ProPickRun.tenant_id == tenant, ProPickRun.status == "completed")
                    .order_by(ProPickRun.as_of.desc(), ProPickRun.id.desc())
                )
                if run_id is not None:
                    extra_ids = [
                        *extra_ids,
                        *db.scalars(
                            select(ProPickCandidate.company_id).where(
                                ProPickCandidate.tenant_id == tenant,
                                ProPickCandidate.run_id == run_id,
                                ProPickCandidate.passed.is_(True),
                            )
                        ).all(),
                    ]
                extra_tickers = db.scalars(
                    select(Company.ticker).where(Company.id.in_([int(i) for i in extra_ids]))
                ).all() if extra_ids else []
                paper_tickers = db.scalars(
                    select(PaperTrade.ticker).where(
                        PaperTrade.tenant_id == tenant, PaperTrade.status.in_(["pending", "open"])
                    )
                ).all()
                symbols = sorted({*symbols, *(str(s).upper() for s in [*extra_tickers, *paper_tickers])})
            except SQLAlchemyError:
                db.rollback()
        levels = (dca_reader or default_dca_reader)(db, tenant, symbols)
    builders: dict[str, Callable[[], ContextBlock]] = {
        "cartera": lambda: _portfolio_block(db, tenant, levels, today),
        "watchlist": lambda: _watchlist_block(db, tenant, levels, today),
        "tesis": lambda: _theses_block(db, tenant),
        "avisos": lambda: _alerts_block(db, tenant, now),
        "diario": lambda: _journal_block(db, tenant),
        "plan": lambda: _plan_block(db, tenant),
        "screener": lambda: _screener_block(db, tenant, levels, today),
        "noticias": lambda: _news_block(db, tenant, today),
        "insider": lambda: _insider_block(db, tenant, today),
        "propicks": lambda: _propicks_block(db, tenant, levels, today),
        "paper": lambda: _paper_block(db, tenant, now),
        "principios": lambda: _principles_block(db, tenant),
        "lecciones": lambda: _lessons_block(db, tenant),
        "fiscal": lambda: (
            _fiscal_block(db, fiscal_year or (today.year - 1), english=True) if english
            else _fiscal_block(db, fiscal_year or (today.year - 1))
        ),
    }
    for key in wanted:
        try:
            blocks[key] = builders[key]()
        except SQLAlchemyError:
            # Una tabla sin migrar degrada a «sin dato», no a error del chat.
            db.rollback()
            block = ContextBlock(key)
            block.lines.append("- No disponible ahora mismo.")
            blocks[key] = block
    return UserContext(tenant_id=tenant, blocks=blocks, as_of=today)
