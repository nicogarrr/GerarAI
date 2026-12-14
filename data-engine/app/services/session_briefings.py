"""Briefings de sesión y resumen semanal del lunes.

Tres avisos por usuario en día de sesión de SU bolsa (la que concentra más
valores de cartera y watchlist): antes de la apertura, a mediodía y al
cierre. El horario sale de ``exchange_calendars`` (festivo = no hay sesión;
medio día = cierre real, no las 16:00). El lunes, aunque sea festivo, sale
además un resumen de la semana: los briefings de sesión ese día no.

El texto de sesión es plantilla sobre datos ya guardados (cierres, noticias,
cambios de tesis), con fecha y fuente. El del lunes puede añadir una lectura
del modelo ya configurado: como máximo ``WEEKLY_MAX_TOKENS`` tokens, una
llamada por usuario y semana, cacheada. Si el modelo no está, falla, o
escribe una cifra o un enlace que no estaba en los hechos, se queda la
plantilla. Nada se inventa como 0.

Entrega: alerta ``session_briefing`` por el outbox (in-app siempre; Telegram,
push y correo solo si el usuario ya activó el tipo «resumen diario»). La
severidad es baja, así que el silencio nocturno difiere los canales externos.
El flag ``SESSION_BRIEFINGS_ENABLED`` apagado no emite ni llama al modelo.
Sin la fila de opt-in del usuario, tampoco.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.i18n import generation_language
from app.core.tenancy import tenant_filters
from app.models import (
    MarketPrice,
    NewsEvent,
    ResearchAlert,
    SessionBriefingPreference,
    ThesisChange,
    ThesisWatchEvent,
)
from app.services.date_format import readable_date
from app.services.earnings_dates_service import followed_companies, watch_symbols_without_company
from app.services.market_calendar import exchange_for_ticker, is_market_open_day, session_bounds

logger = logging.getLogger(__name__)

VERSION = "session-briefing-v1"
ALERT_TYPE = "session_briefing"
# El opt-in de canal ya existente del resumen diario cubre también estos
# avisos: no se añade un tipo nuevo a Telegram/push/correo.
CHANNEL_EVENT = "daily_digest"

EXCHANGE_TZ = {
    "XNYS": ZoneInfo("America/New_York"),
    "XLON": ZoneInfo("Europe/London"),
    "XMAD": ZoneInfo("Europe/Madrid"),
}
# Empate de bolsa: Nueva York, luego Madrid, luego Londres.
_EXCHANGE_RANK = {"XNYS": 0, "XMAD": 1, "XLON": 2}

PRE_OPEN_LEAD = timedelta(minutes=75)
MIDDAY_HALF = timedelta(minutes=20)
CLOSE_LAG = timedelta(minutes=75)
MIN_MIDDAY = timedelta(hours=3)
WEEKLY_START = time(7, 0)
WEEKLY_END = time(12, 0)
WEEKLY_MAX_TOKENS = 480

MAX_LINES = 12
MAX_NEWS = 6
MAX_THESIS = 5
PRICE_LOOKBACK_DAYS = 21
STALE_CLOSE_DAYS = 5
_TEXT_CAP = 240

_PCT = re.compile(r"[-+]?\d+(?:[.,]\d+)?\s*%")
_URL = re.compile(r"https?://\S+")

_PLACE_ES = {"XNYS": "Nueva York", "XMAD": "Madrid", "XLON": "Londres"}
_PLACE_EN = {"XNYS": "New York", "XMAD": "Madrid", "XLON": "London"}
_SLOT_ES = {
    "pre_open": "antes de la apertura",
    "midday": "de mediodía",
    "close": "de cierre",
    "weekly": "semanal",
}
_SLOT_EN = {
    "pre_open": "pre-open",
    "midday": "midday",
    "close": "close",
    "weekly": "weekly",
}

Completer = Callable[[str, int], str | None]


def dominant_exchange(tickers: list[str]) -> str | None:
    """Bolsa con más símbolos conocidos. None si ninguno mapea a XMAD/XNYS/XLON."""
    counts: dict[str, int] = {}
    for ticker in tickers:
        code = exchange_for_ticker(ticker)
        if code:
            counts[code] = counts.get(code, 0) + 1
    if not counts:
        return None
    return min(counts, key=lambda code: (-counts[code], _EXCHANGE_RANK[code]))


def due_slots(exchange: str, now: datetime) -> list[str]:
    """Ranuras que tocan en ``now`` para esa bolsa.

    ``weekly`` el lunes 07:00–12:00 hora de la bolsa, haya sesión o no.
    Apertura, mediodía y cierre solo si el calendario tiene sesión ese día.
    Mediodía no existe si la sesión dura menos de tres horas.
    """
    code = (exchange or "").strip().upper()
    tz = EXCHANGE_TZ.get(code)
    if tz is None:
        raise ValueError(f"Bolsa no soportada: {exchange!r}")
    if now.tzinfo is None:
        raise ValueError("now debe llevar zona horaria")
    instant = now.astimezone(UTC)
    local = instant.astimezone(tz)
    due: list[str] = []
    if local.weekday() == 0 and WEEKLY_START <= local.time() < WEEKLY_END:
        due.append("weekly")
    bounds = session_bounds(code, local.date())
    if bounds is None:
        return due
    opened, closed = bounds
    if opened - PRE_OPEN_LEAD <= instant < opened:
        due.append("pre_open")
    if closed - opened >= MIN_MIDDAY:
        mid = opened + (closed - opened) / 2
        if mid - MIDDAY_HALF <= instant < mid + MIDDAY_HALF:
            due.append("midday")
    if closed <= instant < closed + CLOSE_LAG:
        due.append("close")
    return due


def _fingerprint(tenant_id: int, exchange: str, slot: str, session_day: date) -> str:
    if slot == "weekly":
        year, week, _ = session_day.isocalendar()
        raw = f"{VERSION}:{tenant_id}:{exchange}:weekly:{year}-W{week:02d}"
    else:
        raw = f"{VERSION}:{tenant_id}:{exchange}:{slot}:{session_day.isoformat()}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _fmt_pct(value: float, en: bool) -> str:
    if en:
        return f"{value:+.2f}%"
    text = f"{value:+,.2f}".replace(",", "@").replace(".", ",").replace("@", ".")
    return f"{text} %"


def _clip(value: object) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= _TEXT_CAP:
        return text
    return text[: _TEXT_CAP - 1].rstrip() + "…"


def _px(row: MarketPrice, adjusted: bool) -> float:
    if adjusted and row.adj_close is not None and float(row.adj_close) > 0:
        return float(row.adj_close)
    return float(row.close)


def _move_for(
    rows: list[MarketPrice],
    *,
    ticker: str,
    origin: str,
    exchange: str | None,
    session_day: date,
    slot: str,
) -> dict[str, Any]:
    base = {"ticker": ticker, "origin": origin, "exchange": exchange, "pct": None,
            "as_of": None, "source": None, "adjusted": False}
    usable = [row for row in rows if row.close is not None and float(row.close) > 0]
    if slot != "weekly" and exchange and not is_market_open_day(exchange, session_day):
        return {**base, "status": "cerrado"}
    if len(usable) < 2 or (session_day - usable[0].date).days > STALE_CLOSE_DAYS:
        return {**base, "status": "sin_datos"}
    latest, prev = usable[0], usable[1]
    if not str(latest.source or "").strip():
        return {**base, "status": "sin_datos"}
    both_adj = (
        latest.adj_close is not None and float(latest.adj_close) > 0
        and prev.adj_close is not None and float(prev.adj_close) > 0
    )
    new, old = _px(latest, both_adj), _px(prev, both_adj)
    if old <= 0:
        return {**base, "status": "sin_datos"}
    return {
        **base,
        "status": "oficial",
        "pct": (new - old) / old * 100,
        "as_of": latest.date.isoformat(),
        "source": latest.source or None,
        "adjusted": both_adj,
    }


def _listed_exchange(db: Session) -> str | None:
    """Bolsa dominante de cartera y watchlist, sin leer precios ni noticias."""
    followed = followed_companies(db)
    orphans = watch_symbols_without_company(db)
    return dominant_exchange(list(followed) + list(orphans))


def _collect(db: Session, session_day: date, slot: str) -> tuple[str | None, dict[str, Any]]:
    followed = followed_companies(db)
    orphans = watch_symbols_without_company(db)
    tickers = list(followed) + list(orphans)
    exchange = dominant_exchange(tickers)
    moves: list[dict[str, Any]] = []
    news: list[dict[str, Any]] = []
    thesis: list[dict[str, Any]] = []
    if exchange is None:
        return None, {"moves": moves, "news": news, "thesis": thesis}
    ids = [info["company"].id for info in followed.values()]
    by_company = {info["company"].id: (ticker, info) for ticker, info in followed.items()}
    start_day = session_day - timedelta(days=PRICE_LOOKBACK_DAYS)
    prices: dict[int, list[MarketPrice]] = {}
    if ids:
        for row in db.scalars(select(MarketPrice).where(
            MarketPrice.company_id.in_(ids),
            MarketPrice.date >= start_day,
        ).order_by(MarketPrice.company_id, MarketPrice.date.desc())):
            bucket = prices.setdefault(row.company_id, [])
            if len(bucket) < 2:
                bucket.append(row)
    for ticker, info in followed.items():
        company = info["company"]
        moves.append(_move_for(
            prices.get(company.id, []),
            ticker=ticker,
            origin=str(info["origin"]),
            exchange=exchange_for_ticker(ticker),
            session_day=session_day,
            slot=slot,
        ))
    for symbol in orphans:
        moves.append({
            "ticker": symbol, "origin": "watchlist", "exchange": exchange_for_ticker(symbol),
            "status": "sin_datos", "pct": None, "as_of": None, "source": None, "adjusted": False,
        })
    window_days = 7 if slot == "weekly" else 2
    window_start = datetime.combine(session_day - timedelta(days=window_days), time.min, tzinfo=UTC)
    if ids:
        for row in db.scalars(select(NewsEvent).where(
            NewsEvent.company_id.in_(ids),
            NewsEvent.date >= window_start,
            *tenant_filters(db, NewsEvent),
        ).order_by(NewsEvent.date.desc(), NewsEvent.id.desc()).limit(MAX_NEWS)):
            title, source = _clip(row.title), _clip(row.source)
            if not title or not source:
                continue
            ticker = by_company[row.company_id][0]
            news.append({
                "ticker": ticker, "title": title, "source": source,
                "url": (row.url or "").strip() or None,
                "date": _day_of(row.date),
                "provenance": "OFICIAL",
            })
        changes = list(db.scalars(select(ThesisChange).where(
            ThesisChange.company_id.in_(ids),
            ThesisChange.created_at >= window_start,
            *tenant_filters(db, ThesisChange),
        ).order_by(ThesisChange.created_at.desc(), ThesisChange.id.desc()).limit(MAX_THESIS)))
        events = list(db.scalars(select(ThesisWatchEvent).where(
            ThesisWatchEvent.company_id.in_(ids),
            ThesisWatchEvent.created_at >= window_start,
            *tenant_filters(db, ThesisWatchEvent),
        ).order_by(ThesisWatchEvent.created_at.desc(), ThesisWatchEvent.id.desc()).limit(MAX_THESIS)))
        stamped: list[tuple[datetime, dict[str, Any]]] = []
        for row in changes:
            summary = _clip(row.summary)
            if not summary or row.company_id not in by_company:
                continue
            stamped.append(( _aware(row.created_at), {
                "ticker": by_company[row.company_id][0],
                "summary": summary,
                "kind": _clip(row.change_type) or "update",
                "date": _day_of(row.created_at),
                "source": "registro de cambios de tesis",
                "url": None,
                "provenance": "OFICIAL",
            }))
        for row in events:
            quote = _clip(row.quote)
            if not quote or row.company_id not in by_company:
                continue
            when = row.observed_date or _day_of(row.created_at)
            stamped.append((_aware(row.created_at), {
                "ticker": by_company[row.company_id][0],
                "summary": quote,
                "kind": _clip(row.relation) or "actualiza",
                "date": when if isinstance(when, str) else when.isoformat(),
                "source": "hito de tesis",
                "url": (row.source_url or "").strip() or None,
                "provenance": "OFICIAL",
            }))
        stamped.sort(key=lambda item: item[0], reverse=True)
        thesis = [item for _, item in stamped[:MAX_THESIS]]
    return exchange, {"moves": moves, "news": news, "thesis": thesis}


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _day_of(value: datetime | date) -> str:
    if isinstance(value, datetime):
        return _aware(value).date().isoformat()
    return value.isoformat()


def _render(packet: dict[str, Any], language: str) -> str:
    en = language == "en"
    place = (_PLACE_EN if en else _PLACE_ES)[packet["exchange"]]
    code = packet["exchange"]
    day = readable_date(packet["session_date"], "en" if en else "es")
    slot = packet["slot"]
    if en:
        if slot == "weekly":
            intro = (f"Weekly summary for {place} ({code}) as of {day}. "
                     "Holdings and watchlist facts with their date and source. "
                     "A holiday Monday still gets this summary; session briefings do not.")
        else:
            intro = (f"{place} ({code}) session on {day}, {_SLOT_EN[slot]}. "
                     "Sent only on a real session day: the exchange calendar drops holidays, "
                     "and an early close uses its real closing time.")
        move_h, news_h, thesis_h = "Holdings and watchlist", "News", "Thesis changes"
        no_news, no_thesis = "News: SIN_DATOS in this window.", "Thesis changes: SIN_DATOS in this window."
        closed = "has no session on"
        no_var = "SIN_DATOS for the move (no data, not 0)."
        src_change = "thesis change log"
        src_watch = "thesis milestone"
    else:
        if slot == "weekly":
            intro = (f"Resumen semanal de {place} ({code}) al {day}. "
                     "Hechos de cartera y watchlist con su fecha y su fuente. "
                     "Un lunes festivo recibe este resumen; los briefings de sesión, no.")
        else:
            intro = (f"Sesión de {place} ({code}) del {day}, {_SLOT_ES[slot]}. "
                     "Solo sale en día de sesión: el calendario de la bolsa quita los festivos "
                     "y un medio día usa su cierre real.")
        move_h, news_h, thesis_h = "Cartera y watchlist", "Noticias", "Cambios de tesis"
        no_news, no_thesis = "Noticias: SIN_DATOS en esta ventana.", "Cambios de tesis: SIN_DATOS en esta ventana."
        closed = "no tiene sesión el"
        no_var = "SIN_DATOS de variación (sin datos, no 0)."
        src_change = "registro de cambios de tesis"
        src_watch = "hito de tesis"
    lines = [intro, "", move_h]
    moves = packet["moves"]
    ranked = sorted(moves, key=lambda item: (item["status"] != "oficial", -(abs(item["pct"] or 0))))
    shown = ranked[:MAX_LINES]
    if not shown:
        lines.append(no_var if en else "SIN_DATOS: no hay posiciones ni símbolos en seguimiento.")
    for item in shown:
        origin = item["origin"]
        if item["status"] == "oficial" and item["pct"] is not None and item["as_of"] and item["source"]:
            adj = " adjusted" if en and item["adjusted"] else (" ajustado" if item["adjusted"] else "")
            close_word = "close" if en else "cierre"
            lines.append(
                f"- {item['ticker']} {_fmt_pct(item['pct'], en)} "
                f"({close_word}{adj} {readable_date(item['as_of'], 'en' if en else 'es')}, "
                f"{'source' if en else 'fuente'}: {item['source']}). "
                f"{'Origin' if en else 'Origen'}: {origin}. OFICIAL"
            )
        elif item["status"] == "cerrado":
            lines.append(
                f"- {item['ticker']}: SIN_DATOS. "
                f"{item['exchange'] or code} {closed} {day}. "
                f"{'Origin' if en else 'Origen'}: {origin}."
            )
        else:
            lines.append(f"- {item['ticker']}: {no_var} {'Origin' if en else 'Origen'}: {origin}.")
    hidden = len(ranked) - len(shown)
    if hidden:
        lines.append(f"{'Showing' if en else 'Mostradas'} {len(shown)} / {len(ranked)}.")
    lines.append("")
    lines.append(news_h)
    if not packet["news"]:
        lines.append(no_news)
    for item in packet["news"]:
        url = f" {item['url']}" if item.get("url") else ""
        lines.append(
            f"- {readable_date(item['date'], 'en' if en else 'es')} · {item['source']} · "
            f"{item['ticker']}: {item['title']}.{url} OFICIAL"
        )
    lines.append("")
    lines.append(thesis_h)
    if not packet["thesis"]:
        lines.append(no_thesis)
    for item in packet["thesis"]:
        source = src_watch if item["source"] == "hito de tesis" else src_change
        url = f" {item['url']}" if item.get("url") else ""
        lines.append(
            f"- {readable_date(item['date'], 'en' if en else 'es')} · {item['ticker']} · "
            f"{item['kind']}: {item['summary']}. "
            f"{'Source' if en else 'Fuente'}: {source}.{url} OFICIAL"
        )
    return "\n".join(lines)


def _percent_values(blob: str) -> set[float] | None:
    found: set[float] = set()
    for match in _PCT.finditer(blob):
        raw = match.group(0).replace("%", "").replace(" ", "").replace(",", ".")
        try:
            found.add(round(float(raw), 2))
        except ValueError:
            return None
    return found


def reading_allowed(text: str, packet_text: str) -> bool:
    """La lectura no puede traer un porcentaje o un enlace que no esté en los hechos."""
    cleaned = text.strip()
    if not cleaned or len(cleaned) > 1200:
        return False
    found = _percent_values(cleaned)
    allowed = _percent_values(packet_text)
    if found is None or allowed is None or not found <= allowed:
        return False
    known = {url.rstrip(").,") for url in _URL.findall(packet_text)}
    return all(url.rstrip(").,") in known for url in _URL.findall(cleaned))


def _worth_reading(facts: dict[str, Any]) -> bool:
    return any(item["status"] == "oficial" for item in facts["moves"]) or bool(facts["news"]) or bool(facts["thesis"])


def default_weekly_reading(prompt: str, tenant_id: int) -> str | None:
    """Una completación acotada y cacheada. None si no hay modelo o la llamada falla."""
    try:
        from app.llm.chat_provider import create_background_llm_provider
        from app.llm.contracts import LLMRequest, Message
        from app.llm.response_cache import tenant_cache_scope
        from app.services.async_bridge import run_from_any_context

        provider = create_background_llm_provider()
        if getattr(provider, "name", "") == "disabled":
            return None
        request = LLMRequest(
            messages=[
                Message(
                    "system",
                    "Resume solo los hechos del usuario, en el mismo idioma que esos hechos. "
                    "Cada cifra, fecha y fuente tiene que estar ya en ellos. No añadas "
                    "porcentajes, tickers ni enlaces nuevos. Si falta un dato, di que no hay "
                    "datos. Máximo 120 palabras.",
                ),
                Message("user", prompt),
            ],
            task="session_briefing_weekly",
            temperature=0,
            max_tokens=WEEKLY_MAX_TOKENS,
            cache=True,
            metadata={"tenant_id": str(tenant_id)},
        )
        with tenant_cache_scope(tenant_id):
            response = run_from_any_context(provider.complete(request))
    except Exception:  # noqa: BLE001 - sin modelo, el resumen sigue en plantilla
        logger.warning("session briefing weekly reading failed", exc_info=True)
        return None
    if getattr(response, "degraded", False):
        return None
    reason = getattr(response, "finish_reason", None)
    if reason not in (None, "stop", "end_turn"):
        return None
    text = (getattr(response.message, "content", "") or "").strip()
    return text or None


def _title(packet: dict[str, Any], language: str) -> str:
    en = language == "en"
    place = (_PLACE_EN if en else _PLACE_ES)[packet["exchange"]]
    day = readable_date(packet["session_date"], "en" if en else "es")
    if packet["slot"] == "weekly":
        head = "Weekly summary" if en else "Resumen semanal"
    else:
        head = f"{'Briefing' if en else 'Briefing'} {_SLOT_EN[packet['slot']] if en else _SLOT_ES[packet['slot']]}"
    return f"{head} · {place} · {day}"[:300]


def user_opted_in(db: Session) -> bool:
    tenant, user = db.info.get("tenant_id"), db.info.get("user_id")
    if tenant is None or not user:
        return False
    row = db.scalar(select(SessionBriefingPreference.id).where(
        SessionBriefingPreference.tenant_id == tenant,
        SessionBriefingPreference.user_id == user,
        SessionBriefingPreference.enabled.is_(True),
    ))
    return row is not None


def preference_state(db: Session) -> dict[str, bool]:
    """Estado del interruptor. Con el flag apagado no lee ni escribe la preferencia."""
    if not get_settings().session_briefings_enabled:
        return {"available": False, "enabled": False}
    return {"available": True, "enabled": user_opted_in(db)}


def set_preference(db: Session, enabled: bool) -> dict[str, bool]:
    """Guarda el opt-in. Con el flag apagado no persiste nada."""
    if not get_settings().session_briefings_enabled:
        return {"available": False, "enabled": False}
    tenant, user = db.info.get("tenant_id"), db.info.get("user_id")
    if tenant is None or not user:
        raise ValueError("Tenant context required")
    row = db.scalar(select(SessionBriefingPreference).where(
        SessionBriefingPreference.tenant_id == tenant,
        SessionBriefingPreference.user_id == user,
    ))
    if row is None:
        row = SessionBriefingPreference(tenant_id=tenant, user_id=user, enabled=enabled)
        db.add(row)
    else:
        row.enabled = enabled
    db.commit()
    return {"available": True, "enabled": bool(row.enabled)}


def emit_session_briefings(
    db: Session,
    *,
    now: datetime | None = None,
    completer: Completer | None = None,
) -> dict[str, Any]:
    """Persiste los briefings que tocan ahora. Idempotente por ranura y día."""
    tenant_id = db.info.get("tenant_id")
    if tenant_id is None:
        raise ValueError("Tenant context required")
    settings = get_settings()
    summary: dict[str, Any] = {
        "enabled": bool(settings.session_briefings_enabled),
        "opted_in": False,
        "created": 0,
        "existing": 0,
        "slots": [],
        "alert_ids": [],
        "errors": [],
        "llm_calls": 0,
    }
    if not settings.session_briefings_enabled:
        return summary
    if not user_opted_in(db):
        return summary
    summary["opted_in"] = True
    moment = (now or datetime.now(UTC)).astimezone(UTC)
    language = generation_language(db)
    probe_exchange = _listed_exchange(db)
    if probe_exchange is None:
        summary["reason"] = "no_exchange"
        return summary
    local_day = moment.astimezone(EXCHANGE_TZ[probe_exchange]).date()
    slots = due_slots(probe_exchange, moment)
    summary["slots"] = slots
    if not slots:
        return summary
    read = completer if completer is not None else default_weekly_reading
    created: list[ResearchAlert] = []
    for slot in slots:
        fingerprint = _fingerprint(tenant_id, probe_exchange, slot, local_day)
        if db.scalar(select(ResearchAlert.id).where(
            ResearchAlert.tenant_id == tenant_id,
            ResearchAlert.fingerprint == fingerprint,
        )) is not None:
            summary["existing"] += 1
            continue
        exchange, facts = _collect(db, local_day, slot)
        if exchange is None:
            continue
        packet = {
            "exchange": exchange,
            "session_date": local_day.isoformat(),
            "slot": slot,
            **facts,
            "rule_version": VERSION,
            "generation": "plantilla",
            "channel_event": CHANNEL_EVENT,
        }
        body = _render(packet, language)
        if slot == "weekly" and _worth_reading(facts):
            summary["llm_calls"] += 1
            reading = read(body, tenant_id)
            if reading and reading_allowed(reading, body):
                label = (
                    f"Reading (INFERIDO, from the facts above): {reading.strip()}"
                    if language == "en"
                    else f"Lectura (INFERIDO, a partir de los hechos anteriores): {reading.strip()}"
                )
                body = f"{body}\n\n{label}"
                packet["generation"] = "inferido"
                packet["reading"] = reading.strip()
        alert = ResearchAlert(
            tenant_id=tenant_id,
            company_id=None,
            severity="low",
            status="open",
            alert_type=ALERT_TYPE,
            title=_title(packet, language),
            message=body,
            fingerprint=fingerprint,
            channels=["in_app"],
            last_triggered_at=moment,
            metadata_=packet,
        )
        try:
            with db.begin_nested():
                db.add(alert)
                db.flush()
        except IntegrityError:
            summary["existing"] += 1
            continue
        created.append(alert)
    db.commit()
    from app.services.notification_service import NotificationService

    service = NotificationService()
    for alert in created:
        try:
            service.dispatch(db, alert)
        except Exception:  # noqa: BLE001 - el aviso queda en la app si un canal falla
            logger.warning("session briefing dispatch failed alert_id=%s", alert.id, exc_info=True)
            db.rollback()
            summary["errors"].append(f"alert_id={alert.id}")
    summary["created"] = len(created)
    summary["alert_ids"] = [alert.id for alert in created]
    return summary
