"""Cerebro: track record de ProPicks («Ganadores anteriores») en el chat.

La pregunta «¿cómo le ha ido a ProPicks?» caía en la respuesta general (último
run con ganadores) y no decía nada del historial. El historial ya se calcula en
``propicks_track_record_service.build_track_record`` (snapshots mensuales
congelados, el mismo cálculo que GET /propicks/track-record). Aquí solo se
cuenta lo que ese servicio devuelve, sin recalcular nada.

Reglas:
- Determinista, sin LLM y sin cifras propias: cada retorno sale del servicio,
  con la fecha de su precio. Retorno ausente = N/D, nunca 0.
- Un pick activo cuyo último cierre es viejo (``current_stale``) no tiene
  retorno actual: se declara «sin precio actual» con la fecha del último cierre.
- El «batió a SPY» solo se cuenta donde hay retorno del pick EN USD
  (convertido con FX fechado entrada/salida por el servicio) Y de SPY en su
  misma ventana; sin SPY o sin FX fechado no se compara: un retorno en
  divisa local frente a SPY en USD no es comparable y no se afirma.
- Sin agregado anual ni compuesto. Con menos de 12 snapshots se dice que no es
  muestra suficiente para concluir.
- Routing acotado: «propicks» + palabra de historial. Con UNA compañía
  nombrada se deja pasar (``None``): es la pregunta «por qué salió» o la ficha.
"""

from __future__ import annotations

import re
from datetime import date

from sqlalchemy.orm import Session

from app.core.i18n import current_language_is_english as _english
from app.schemas import ChatResponse
from app.services.brain_candles_tool import _companies_for_technical
from app.services.brain_data_tools import _source

_ASKS_PROPICKS_RE = re.compile(r"(?i)\bpro[\s-]?picks?\b")
_ASKS_TRACK_RE = re.compile(
    r"(?i)\btrack[\s-]?record\b|\bhistorial\b|\bganadores\s+anteriores\b"
    r"|\bhist[oó]rico\b|\bc[oó]mo\s+(?:le\s+)?(?:ha|han)\s+(?:ido|funcionado)\b"
    r"|\brentabilidad\b|\brendimiento\b|\baciertos?\b|\bbat(?:e|i[oó]|ido)\s+(?:a\s+)?(?:spy|el\s+mercado)\b"
    r"|\bhow\s+(?:has|have)\s+.*\b(?:done|performed)\b|\bperformance\b|\bpast\s+winners\b"
)
_CONCEPT_RE = re.compile(
    r"(?i)\bqu[eé]\s+es\s+(?:el\s+|la\s+|los\s+)?pro[\s-]?picks?\b|\bwhat\s+is\s+pro[\s-]?picks?\b"
)

_MAX_ROWS = 5
_MIN_SNAPSHOTS_FOR_SAMPLE = 12


def _pct(value: float | None, en: bool) -> str:
    if value is None:
        return "N/A" if en else "N/D"
    text = f"{value * 100:+.1f}"
    return f"{text} %" if en else f"{text.replace('.', ',')} %"


def _day(iso: str | None, en: bool) -> str:
    if not iso:
        return "N/A" if en else "N/D"
    d = date.fromisoformat(iso)
    return d.isoformat() if en else d.strftime("%d/%m/%Y")


def _pick_window(row: dict) -> tuple[float | None, float | None, str | None]:
    """Retorno del pick EN USD, retorno de SPY y fecha final de SU ventana.

    Solo el retorno convertido a USD (FX fechado) es comparable con SPY;
    si el servicio no pudo convertir (sin FX fechado) sale None y la fila
    no entra en ninguna afirmacion vs SPY.
    """
    if row["status"] == "activo":
        return row.get("pct_since_entry_usd"), row["spy_pct_since_entry"], row["current_price_date"]
    return row.get("exit_pct_usd"), row["spy_pct_exit"], row["exit_price_date"]


def _pick_window_local(row: dict) -> float | None:
    if row["status"] == "activo":
        return row["pct_since_entry"]
    return row["exit_pct"]


def _row_core(row: dict, en: bool, spy_ok: bool) -> str:
    ret, spy, end_date = _pick_window(row)
    if row["status"] == "activo":
        state = "active" if en else "activo"
    else:
        state = f"left in {row['exit_month']}" if en else f"salió en {row['exit_month']}"
    head = f"- {row['ticker']} (entrada {row['entry_month']}, {state}): "
    if en:
        head = f"- {row['ticker']} (entry {row['entry_month']}, {state}): "
    if row["status"] == "activo" and row["current_stale"]:
        last = _day(row["current_price_date"], en)
        return head + (
            f"no current price (last close {last})." if en else f"sin precio actual (último cierre {last})."
        )
    if ret is None:
        if _pick_window_local(row) is not None:
            note = (row.get("currency_note") or "").strip()
            text = head + (
                "return not comparable with SPY (no dated FX to convert it to USD)."
                if en
                else "retorno no comparable con SPY (sin FX fechado para pasarlo a USD)."
            )
            return f"{text} {note}" if note else text
        return head + ("no price data for the window." if en else "sin dato de precio en la ventana.")
    at = _day(end_date, en)
    text = head + (f"{_pct(ret, en)} at {at}" if en else f"{_pct(ret, en)} a {at}")
    if spy_ok and spy is not None:
        text += (
            f", SPY {_pct(spy, en)} in the same window"
            if en
            else f", SPY {_pct(spy, en)} en la misma ventana"
        )
    return text + "."


def _currency_suffix(row: dict, en: bool) -> str:
    """Pick fuera de USD: el retorno mostrado va convertido a USD con FX
    fechado de entrada/salida (misma moneda que SPY); se dice.

    Sin divisa declarada pero con nota, la nota es lo único que se sabe y se
    muestra (el caso más dudoso no se calla).
    """
    currency = (row.get("currency") or "").strip()
    note = (row.get("currency_note") or "").strip()
    if currency.upper() == "USD":
        return ""
    if not currency:
        return f" {note}" if note else ""
    text = (
        f" Return converted from {currency} to USD with dated FX."
        if en
        else f" Retorno convertido de {currency} a USD con FX fechado."
    )
    return f"{text} {note}" if note else text


def _row_line(row: dict, en: bool, spy_ok: bool) -> str:
    core = _row_core(row, en, spy_ok)
    # Solo las filas que muestran un retorno llevan aviso de moneda (un activo
    # con cierre viejo ya trae retorno None desde el servicio).
    if _pick_window(row)[0] is None:
        return core
    return core + _currency_suffix(row, en)


def answer_propicks_track_question(db: Session, question: str) -> ChatResponse | None:
    """Historial de ProPicks desde los snapshots guardados, o ``None``."""
    text = (question or "").strip()
    if not text or not _ASKS_PROPICKS_RE.search(text) or not _ASKS_TRACK_RE.search(text):
        return None
    if _CONCEPT_RE.search(text):
        return None
    if len(_companies_for_technical(db, text, None)) == 1:
        return None

    from app.services.propicks_track_record_service import build_track_record

    en = _english()
    # El chat nunca sale a la red: solo la serie de SPY ya ingerida.
    track = build_track_record(db, allow_live_spy=False)
    sources = [_source("propick_snapshot", "track-record", "Track record ProPicks", "/propicks")]
    count = track["snapshots_count"]
    if count == 0:
        return ChatResponse(
            answer=(
                "There are no monthly ProPicks snapshots saved yet, so there is no track record to report."
                if en
                else "Todavía no hay snapshots mensuales de ProPicks guardados, así que no hay historial que contar."
            ),
            confidence=0,
            insufficient_data=True,
            llm_trace={"path": "propicks_track", "provider_calls": 0, "generated": False},
            sources=sources,
        )

    picks = track["picks"]
    spy_ok = bool(track["spy"]["available"])
    active = sum(1 for p in picks if p["status"] == "activo")
    left = len(picks) - active
    # Un activo con cierre viejo ya viene con retorno None desde el servicio.
    windows = [_pick_window(p) for p in picks]
    with_return = [w for w in windows if w[0] is not None]
    comparable = [w for w in with_return if spy_ok and w[1] is not None]
    beat = sum(1 for w in comparable if w[0] > w[1])

    if en:
        lines = [
            f"ProPicks track record ({track['history_label']}): {len(picks)} picks, {active} active and {left} already out.",
        ]
    else:
        lines = [
            f"Historial de ProPicks ({track['history_label']}): {len(picks)} picks, {active} activos y {left} ya fuera.",
        ]
    if comparable:
        lines.append(
            f"{beat} of {len(comparable)} picks with data beat SPY over their own window."
            if en
            else f"{beat} de {len(comparable)} picks con dato superan a SPY en su propia ventana."
        )
    elif not spy_ok:
        lines.append(
            "SPY has no stored series, so I do not compare against it."
            if en
            else "SPY no tiene serie guardada, así que no comparo contra SPY."
        )
    omitted = len(picks) - len(with_return)
    if omitted:
        lines.append(
            f"{omitted} picks have no USD-comparable return (stale price, missing data or no dated FX); they are not counted against SPY."
            if en
            else f"{omitted} picks no tienen retorno comparable en USD (precio viejo, sin dato o sin FX fechado); no se cuentan frente a SPY."
        )
    lines.append("Most recent entries:" if en else "Últimas entradas:")
    lines.extend(_row_line(p, en, spy_ok) for p in picks[:_MAX_ROWS])
    if count < _MIN_SNAPSHOTS_FOR_SAMPLE:
        lines.append(
            f"With {count} months of history this is not enough sample to conclude anything."
            if en
            else f"Con {count} {'mes' if count == 1 else 'meses'} de historial no hay muestra suficiente para concluir."
        )
    from app.services.propicks_track_record_service import AVISOS_PIT, AVISOS_PIT_EN

    lines.append("Measurement limits:" if en else "Límites de medición:")
    lines.extend(f"• {aviso}" for aviso in (AVISOS_PIT_EN if en else AVISOS_PIT))
    lines.append(
        "It is the saved history of your own funnel, not a promise of future returns."
        if en
        else "Es el historial guardado de tu propio funnel, no una promesa de rentabilidad futura."
    )
    return ChatResponse(
        answer="\n".join(lines),
        confidence=0,
        insufficient_data=False,
        llm_trace={"path": "propicks_track", "provider_calls": 0, "generated": False},
        sources=sources,
    )
