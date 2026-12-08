"""Velas japonesas reales (OHLC) pedidas EN VIVO a yfinance, con snapshot.

El historico guardado en market_prices no conserva OHLC (open/high/low se
escriben igual al close en la ingesta actual), asi que una vela real solo se
puede leer de la fuente. La descarga se hace en directo con yfinance
(auto_adjust=False, €0) y el ultimo resultado queda guardado como snapshot
en ConnectorState.metadata_ ("yfinance_candles_chat"): si la pregunta se
repite dentro del cooldown se responde desde el snapshot DECLARANDO su
fecha, nunca presentandolo como dato de hoy.

Veracidad ("avisar en vez de ocultar"):
- medido en vivo: fecha y hora de la descarga en la respuesta;
- snapshot guardado: fecha de captura declarada, sin nueva consulta;
- sin datos: si yfinance no da la serie o falla, el hueco se dice y no se
  inventa ninguna vela ni ningun patron.

Los patrones (doji, martillo, envolvente) son umbrales deterministicos y
explicitos; el ruido de floats se trata con Decimal desde la propia barra.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.i18n import current_language_is_english as _english
from app.models import Company, ConnectorState
from app.schemas import ChatResponse
from app.services.brain_data_tools import _number, _source
from app.services.brain_technical_tools import _companies_for_technical

_CANDLES_CONNECTOR = "yfinance_candles_chat"
_CANDLES_COOLDOWN = timedelta(hours=12)
_CANDLES_TIMEOUT_S = 22
_SNAPSHOT_BARS = 60  # barras guardadas en el snapshot; se muestran las ultimas 5

# «velas» a secas solo enruta con una compañía resuelta (guardia de ticker en
# _companies_for_technical); «vela» de cumpleaños o de cera no llega aquí.
_CANDLES_ASK_RE = re.compile(
    r"(?i)\b(?:velas?(?:\s+japonesas?)?|candlesticks?|candles?)\b"
    r"|\bpatr[oó]n\s+de\s+velas\b|\bgr[aá]fic[oa]\s+de\s+velas\b"
)
# Pregunta de concepto: «qué es un doji/una vela» pide explicación, no datos.
_CONCEPT_RE = re.compile(
    r"(?i)\bqu[eé]\s+es\s+(?:un[ao]?\s+)?(?:vela|doji|martillo|envolvente|candlestick)\b"
)
_NON_MARKET_RE = re.compile(r"(?i)\bcumplea[nñ]os\b|\bcera\b|\bencerar\b|\brom[aá]ntic")

_BODY_DOJI_MAX = Decimal("0.1")  # cuerpo <= 10% del rango => doji
_HAMMER_SHADOW_MIN = Decimal("2")  # mecha inferior >= 2x cuerpo => martillo


def _fetch_ohlc(ticker: str) -> list[dict]:
    """OHLCV diario real de yfinance. Aislado para inyectarlo en tests."""
    import yfinance as yf

    hist = yf.Ticker(ticker).history(period="3mo", auto_adjust=False)
    bars: list[dict] = []
    for idx, row in hist.iterrows():
        try:
            o, h, l, c = (float(row.get(k)) for k in ("Open", "High", "Low", "Close"))
        except (TypeError, ValueError):
            continue
        if not all(v == v and abs(v) != float("inf") for v in (o, h, l, c)):
            continue  # NaN/inf: la barra entera se salta, nunca se publica a medias
        bars.append(
            {
                "d": idx.date().isoformat(),
                "o": str(Decimal(str(round(o, 6)))),
                "h": str(Decimal(str(round(h, 6)))),
                "l": str(Decimal(str(round(l, 6)))),
                "c": str(Decimal(str(round(c, 6)))),
                "v": int(row["Volume"]) if row.get("Volume") is not None else None,
            }
        )
    return bars


def _candles_mark(db: Session, tenant: int, company: Company) -> ConnectorState | None:
    return db.scalar(
        select(ConnectorState).where(
            ConnectorState.tenant_id == tenant,
            ConnectorState.connector == _CANDLES_CONNECTOR,
            ConnectorState.company_id == company.id,
        )
    )


def _record_attempt(
    db: Session, tenant: int, company: Company, outcome: str, bars: list[dict] | None, detail: str | None
) -> None:
    """Guarda el intento (ok/error/timeout) y, si lo hay, el snapshot OHLC."""
    now = datetime.now(UTC)
    mark = _candles_mark(db, tenant, company)
    if mark is None:
        mark = ConnectorState(
            tenant_id=tenant, connector=_CANDLES_CONNECTOR, company_id=company.id, consecutive_errors=0
        )
        db.add(mark)
    mark.last_started_at = now
    meta = dict(mark.metadata_ or {})
    meta["outcome"] = outcome
    if detail:
        meta["detail"] = detail[:200]
    if bars:
        meta["bars"] = bars[-_SNAPSHOT_BARS:]
        meta["captured_at"] = now.isoformat()
    mark.metadata_ = meta
    if outcome == "ok":
        mark.last_success_at = now
        mark.consecutive_errors = 0
        mark.last_error = None
    else:
        mark.consecutive_errors = (mark.consecutive_errors or 0) + 1
        mark.last_error = detail or outcome


def _patterns(bars: list[dict]) -> list[tuple[str, str]]:
    """Patrones deterministicos sobre las barras; (fecha, nombre_es)."""
    found: list[tuple[str, str]] = []
    for i, bar in enumerate(bars):
        o, h, l, c = (Decimal(bar[k]) for k in ("o", "h", "l", "c"))
        rng = h - l
        if rng <= 0:
            continue
        body = abs(c - o)
        if body <= _BODY_DOJI_MAX * rng:
            found.append((bar["d"], "doji"))
            continue  # un doji no es tambien martillo: una etiqueta por vela
        lower = min(o, c) - l
        upper = h - max(o, c)
        if body > 0 and lower >= _HAMMER_SHADOW_MIN * body and upper <= body:
            found.append((bar["d"], "martillo"))
        if i > 0:
            po, pc = Decimal(bars[i - 1]["o"]), Decimal(bars[i - 1]["c"])
            if pc < po and c > o and o <= pc and c >= po:
                found.append((bar["d"], "envolvente alcista"))
            elif pc > po and c < o and o >= pc and c <= po:
                found.append((bar["d"], "envolvente bajista"))
    return found


def _fmt_bar(bar: dict, english: bool) -> str:
    o, h, l, c = (Decimal(bar[k]) for k in ("o", "h", "l", "c"))
    direction = "▲" if c > o else "▼" if c < o else "="
    if english:
        return f"{bar['d']} {direction} O {_number(o)} · H {_number(h)} · L {_number(l)} · C {_number(c)}"
    return f"{bar['d']} {direction} A {_number(o)} · Máx {_number(h)} · Mín {_number(l)} · C {_number(c)}"


async def answer_candles_question(
    db: Session, question: str, page_company: Company | None = None
) -> ChatResponse | None:
    """Velas reales de la compañía nombrada, o ``None`` si no es su pregunta."""
    import asyncio

    text = (question or "").strip()
    if not text or not _CANDLES_ASK_RE.search(text):
        return None
    if _CONCEPT_RE.search(text) or _NON_MARKET_RE.search(text):
        return None
    companies = _companies_for_technical(db, text, page_company)
    if len(companies) != 1:
        return None
    company = companies[0]
    tenant = db.info.get("tenant_id")
    english = _english()

    mark = _candles_mark(db, tenant, company) if tenant is not None else None
    meta = (mark.metadata_ or {}) if mark is not None else {}
    cached_bars = meta.get("bars") or []
    captured_at = meta.get("captured_at")

    in_cooldown = False
    if mark is not None and mark.last_started_at is not None:
        started = mark.last_started_at
        if started.tzinfo is not None:
            # sqlite pierde el tzinfo al releer; se compara en UTC naive.
            started = started.astimezone(UTC).replace(tzinfo=None)
        in_cooldown = datetime.now(UTC).replace(tzinfo=None) - started < _CANDLES_COOLDOWN

    bars, live = cached_bars, False
    error_detail: str | None = None
    if not in_cooldown:
        outcome, detail = "error", None
        try:
            fetched = await asyncio.wait_for(
                asyncio.to_thread(_fetch_ohlc, company.ticker), timeout=_CANDLES_TIMEOUT_S
            )
            if fetched:
                outcome, bars, live = "ok", fetched, True
            else:
                outcome, detail = "error", "yfinance no devolvió la serie"
        except (asyncio.TimeoutError, TimeoutError):  # noqa: UP041 - 3.10 compatible
            outcome, detail = "timeout", f">{_CANDLES_TIMEOUT_S} s"
        except Exception as exc:  # noqa: BLE001 - sin red se responde con el snapshot
            outcome, detail = "error", str(exc)[:200]
        if tenant is not None:
            try:
                _record_attempt(db, tenant, company, outcome, bars if live else None, detail)
            except Exception:  # noqa: BLE001 - la marca nunca rompe la respuesta
                db.rollback()
        if not live:
            error_detail = detail

    head = f"**{company.ticker} · {company.name}**"
    if not bars:
        reason = f" ({error_detail})" if error_detail else ""
        return ChatResponse(
            answer="\n".join(
                [
                    head,
                    (
                        f"I couldn't get the real candles{reason}. No candle or pattern is made up; "
                        "the saved history only stores closes."
                        if english
                        else f"No pude obtener las velas reales{reason}. No invento ninguna vela ni "
                        "patrón; el histórico guardado solo conserva cierres."
                    ),
                ]
            ),
            sources=[],
            model="deterministic",
            prompt_version="brain-candles-v1",
            confidence=0.2,
            llm_trace={"path": "candles", "provider_calls": 0, "generated": False},
        )

    last = bars[-1]
    patterns = _patterns(bars)
    recent = patterns[-4:]
    if english:
        when = (
            f"downloaded just now from yfinance" if live else f"snapshot saved {captured_at}; not re-checked"
        )
        lines = [
            f"{head} — real daily candles ({when}).",
            f"Last candle: {_fmt_bar(last, english)}.",
            "Recent candles:",
            *[_fmt_bar(b, english) for b in bars[-5:]],
        ]
        if recent:
            lines.append("Patterns found: " + "; ".join(f"{name} ({day})" for day, name in recent) + ".")
        else:
            lines.append("No doji, hammer or engulfing pattern in the saved window.")
        if not live:
            lines.append("Shown from the saved snapshot; I did not download again (cooldown).")
    else:
        when = (
            "descargadas ahora mismo de yfinance"
            if live
            else f"snapshot guardado el {captured_at}; no lo he vuelto a consultar"
        )
        lines = [
            f"{head} — velas diarias reales ({when}).",
            f"Última vela: {_fmt_bar(last, english)}.",
            "Últimas velas:",
            *[_fmt_bar(b, english) for b in bars[-5:]],
        ]
        if recent:
            lines.append(
                "Patrones encontrados: " + "; ".join(f"{name} ({day})" for day, name in recent) + "."
            )
        else:
            lines.append("Sin doji, martillo ni envolvente en la ventana guardada.")
        if not live:
            lines.append("Respuesta desde el snapshot guardado; no he vuelto a descargar (cooldown).")
    if error_detail and not live:
        lines.append(f"El intento de actualizar falló: {error_detail}.")

    src = [
        _source(
            "yfinance_candles",
            company.id,
            f"OHLC diario {company.ticker} (yfinance)"
            if not english
            else f"Daily OHLC {company.ticker} (yfinance)",
            f"https://finance.yahoo.com/quote/{company.ticker}/history",
        )
    ]
    return ChatResponse(
        answer="\n".join(lines),
        sources=src,
        model="deterministic",
        prompt_version="brain-candles-v1",
        confidence=0.85 if live else 0.6,
        llm_trace={"path": "candles", "provider_calls": 0, "generated": False},
    )
