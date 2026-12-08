"""Herramienta técnica del Cerebro: lectura del gráfico con los cierres guardados.

Responde a «¿cómo ves el gráfico de ASTS, bullish o bearish?» con la serie
diaria de ``market_prices`` (cierres oficiales yfinance, la misma que leen
Movers y la watchlist) y los indicadores de ``technical_indicators``.

Veracidad:

- Veredicto medido, no relleno: alcista/bajista/neutral con nota técnica
  0-10 sobre las señales con datos (contraída hacia 5 cuando faltan) y
  confianza por cobertura. La evidencia se cita con cifras (precio frente
  a medias, RSI con su zona, MACD, rango, retornos, volumen). La nota de
  resultados y la nota de inversión a precio actual no salen del gráfico:
  se declara que piden fundamentales y valoración en vez de inventarlas.
- Cada hueco se declara: si no llegan las sesiones para la SMA200, la
  respuesta lo dice con el número que hay y el que hace falta; si la fuente
  no da volumen, lo dice. Nada de valores de relleno.
- Sin llamadas a proveedores ni a modelos: solo lectura de la base de
  datos. Si la compañía no se resuelve o no hay serie, ``None`` y la
  pregunta sigue su ruta normal.
"""

from __future__ import annotations

import math
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.i18n import current_language_is_english as _english
from app.models import Company, MarketPrice
from app.schemas import ChatResponse
from app.services.brain_data_tools import _date_en, _link, _money, _source
from app.services.brain_live_tools import _companies_in_question
from app.services.company_resolver import resolve_company
from app.services.display_es import fecha_es as _fecha_es
from app.services.technical_indicators import (
    MACD_MIN_SESSIONS_LINE,
    MACD_MIN_SESSIONS_SIGNAL,
    RANGE_52W_SESSIONS,
    RSI_MIN_SESSIONS,
    SMA_PERIODS,
    PricePoint,
    TechnicalSnapshot,
    build_snapshot,
)

# Sesiones que se cargan de una vez: cubre la SMA200, el rango de 52s y el
# retorno de 252 sesiones con margen para huecos de calendario.
_SERIES_LIMIT = 400

# Términos inequívocos: basta con que aparezcan para enrutar aquí.
_TECHNICAL_CLEAR_RE = re.compile(
    r"(?i)\b(?:bullish|bearish|t[eé]cnic\w*|"
    r"rsi|macd|sma|ema|"
    r"medi[ae]s?\s+m[oó]vil(?:es)?|moving\s+averages?|"
    r"soportes?|resistencias?|support|resistance|"
    r"sobrecompr\w*|sobrevend\w*|overbought|oversold|"
    r"cruce\s+(?:dorado|de\s+oro|de\s+la\s+muerte)|golden\s+cross|death\s+cross)\b"
)
# Términos ambiguos: «tendencia», «gráfico», «momentum», «impulso» y las
# direcciones en español («alcista», «bajista») también se usan para
# fundamentales («tendencia de los ingresos», «margen bajista»). Solo
# enrutan aquí si la pregunta NO menciona una métrica fundamental; con
# métrica la responde la ruta de datos guardados.
_TECHNICAL_AMBIGUOUS_RE = re.compile(
    r"(?i)\b(?:tendencia|gr[aá]fic\w*|chart\w*|momentum|impulso|alcista|bajista)\b"
)
_FUNDAMENTAL_RE = re.compile(
    r"(?i)\b(?:ingresos?|ventas|beneficios?|m[aá]rgen(?:es)?|deuda|dividendos?|"
    r"eps|bpa|fcf|ebitda|flujo\s+de\s+caja|resultados?|"
    r"revenue|sales|earnings|profits?|margins?|debt|dividends?|"
    r"free\s+cash|cash\s+flow)\b"
)


def _is_technical_ask(text: str) -> bool:
    if _TECHNICAL_CLEAR_RE.search(text):
        return True
    return bool(_TECHNICAL_AMBIGUOUS_RE.search(text)) and not _FUNDAMENTAL_RE.search(text)


# «¿Qué es el RSI?» es una pregunta de concepto: la responde la ruta
# general/LLM, que explica; esta herramienta mide una empresa concreta.
_CONCEPT_RE = re.compile(
    r"(?i)\b(?:qu[eé]\s+es|qu[eé]\s+significa|what\s+is|what's|"
    r"what\s+does\s+\w+\s+mean|significa|meaning\s+of|c[oó]mo\s+se\s+calcula)\b"
)


def _pct(value: float, english: bool) -> str:
    rendered = f"{value:+.2f}"
    # -0.00 no es un signo: es redondeo de un valor casi nulo.
    if rendered == "-0.00":
        rendered = "0.00"
    return rendered if english else rendered.replace(".", ",")


def _plain(value: float, english: bool, digits: int = 2) -> str:
    rendered = f"{value:.{digits}f}"
    if rendered == "-0.00":
        rendered = "0.00"
    return rendered if english else rendered.replace(".", ",")


def _millions(value: float, english: bool) -> str:
    """5,2 M / 5.2M de unidades; bajo el millón, el número redondeado."""
    if abs(value) >= 1_000_000:
        rendered = f"{value / 1_000_000:.1f}"
        rendered = rendered if english else rendered.replace(".", ",")
        return f"{rendered}M"
    return f"{value:,.0f}".replace(",", " " if not english else ",")


def _rsi_zone(rsi_value: float, english: bool) -> str:
    if rsi_value >= 70:
        return "in overbought territory (70)" if english else "en sobrecompra (70)"
    if rsi_value >= 60:
        return (
            "in the upper zone, nearing overbought (70)"
            if english
            else "en zona alta, cerca de sobrecompra (70)"
        )
    if rsi_value <= 30:
        return "in oversold territory (30)" if english else "en sobreventa (30)"
    if rsi_value <= 40:
        return (
            "in the lower zone, nearing oversold (30)"
            if english
            else "en zona baja, cerca de sobreventa (30)"
        )
    return "in the neutral zone" if english else "en zona neutral"


def _field_label(field: str, english: bool) -> str:
    labels = {
        "adj_close": ("adjusted closes", "cierres ajustados"),
        "close": ("closes", "cierres"),
    }
    pair = labels.get(field, labels["close"])
    return pair[0] if english else pair[1]


def _series(db: Session, company: Company) -> list[MarketPrice]:
    rows = db.scalars(
        select(MarketPrice)
        .where(
            MarketPrice.company_id == company.id,
            MarketPrice.close > 0,
            MarketPrice.source.not_in(["seed", "test", "mock", "dummy", "placeholder"]),
        )
        .order_by(MarketPrice.date.desc())
        .limit(_SERIES_LIMIT)
    ).all()
    # El SQL filtra close <= 0, pero en Postgres un close NaN cumple "> 0":
    # se vuelve a filtrar aquí para que ningún cierre no finito llegue a la serie.
    return [
        row for row in reversed(rows) if row.close is not None and math.isfinite(row.close) and row.close > 0
    ]


# Señales del veredicto técnico: 3 medias + RSI + MACD + posición en el
# rango. Cada señal ausente (sin datos suficientes) no vota y baja la
# confianza; nunca se supone un valor.
_VERDICT_SIGNALS = 6


def _technical_score(snapshot: TechnicalSnapshot) -> tuple[int, int, int]:
    """Puntos (-1/0/+1 por señal) y cuántas señales tenían datos."""
    points = 0
    available = 0
    nonzero = 0
    for period in SMA_PERIODS:
        value = snapshot.sma.get(period)
        if value is None or value <= 0:
            continue
        available += 1
        if snapshot.last_series_value > value:
            points += 1
            nonzero += 1
        elif snapshot.last_series_value < value:
            points -= 1
            nonzero += 1
        # En empate exacto la media no dice nada: vota 0.
    if snapshot.rsi is not None:
        available += 1
        if snapshot.rsi >= 60:
            points += 1
            nonzero += 1
        elif snapshot.rsi <= 40:
            points -= 1
            nonzero += 1
    if snapshot.macd is not None and snapshot.macd.histogram is not None:
        available += 1
        # Ruido de coma flotante (~1e-16) no es un signo: vota 0.
        if snapshot.macd.histogram > 1e-9:
            points += 1
            nonzero += 1
        elif snapshot.macd.histogram < -1e-9:
            points -= 1
            nonzero += 1
    result = snapshot.range_52w
    if result is not None and result.high > result.low:
        available += 1
        position = (snapshot.last_series_value - result.low) / (result.high - result.low)
        if position >= 0.9:
            points += 1
            nonzero += 1
        elif position <= 0.1:
            points -= 1
            nonzero += 1
    return points, available, nonzero


def _technical_grade(points: int, available: int) -> float:
    """Nota 0-10 de lo medido, contraída hacia 5 cuando faltan señales.

    Con todas las señales a favor es un 10; cada señal sin datos acerca la
    nota a 5: pocas señales nunca producen una nota firme.
    """
    if available == 0:
        return 5.0
    raw = (points + available) / (2 * available) * 10
    return round(5 + (raw - 5) * available / _VERDICT_SIGNALS, 1)


def _verdict_line(snapshot: TechnicalSnapshot, english: bool) -> str:
    """Veredicto con nota y confianza: la respuesta directa a la pregunta."""
    points, available, nonzero = _technical_score(snapshot)
    grade = _technical_grade(points, available)
    if points >= 2:
        label = "bullish" if english else "alcista"
    elif points <= -2:
        label = "bearish" if english else "bajista"
    else:
        label = "neutral"
    if nonzero == 0:
        # Todo lo medido empató a 0 (serie plana o sin señales): no hay
        # información de dirección; la confianza es baja en cualquier caso.
        confidence = "low" if english else "baja"
    elif available >= 5:
        confidence = "high" if english else "alta"
    elif available >= 3:
        confidence = "medium" if english else "media"
    else:
        confidence = "low" if english else "baja"
    if english:
        return (
            f"Technical verdict: **{label}**, grade {_plain(grade, english, 1)}/10 "
            f"({available} of {_VERDICT_SIGNALS} signals measured). Confidence: {confidence}."
        )
    return (
        f"Veredicto técnico: **{label}**, nota {_plain(grade, english, 1)}/10 "
        f"({available} de {_VERDICT_SIGNALS} señales medidas). Confianza: {confidence}."
    )


def _gap_line(gaps: list[str], english: bool) -> str | None:
    if not gaps:
        return None
    if english:
        return "Not calculated: " + "; ".join(gaps) + "."
    return "Sin calcular: " + "; ".join(gaps) + "."


def _sma_lines(
    snapshot: TechnicalSnapshot, currency: str | None, english: bool
) -> tuple[list[str], list[str]]:
    """Precio frente a las medias disponibles + huecos declarados."""
    parts: list[str] = []
    gaps: list[str] = []
    for period in SMA_PERIODS:
        value = snapshot.sma.get(period)
        if value is None:
            if english:
                gaps.append(f"SMA{period} ({snapshot.sessions} sessions stored; it needs {period})")
            else:
                gaps.append(f"SMA{period} (hay {snapshot.sessions} sesiones guardadas; hacen falta {period})")
            continue
        diff = snapshot.last_series_value / value - 1.0 if value > 0 else 0.0
        position = (
            ("above" if diff >= 0 else "below") if english else ("por encima" if diff >= 0 else "por debajo")
        )
        scale_note = ""
        if snapshot.price_field == "adj_close":
            scale_note = "adjusted, " if english else "ajustada, "
        parts.append(
            f"SMA{period} {_money(value, currency)} ({scale_note}{_pct(diff * 100, english)} % {position})"
        )
    close_line = ("Close: " if english else "Cierre: ") + _money(snapshot.last_close, currency) + "."
    label = "Price vs moving averages: " if english else "Precio frente a las medias: "
    if not parts:
        return [close_line], gaps
    return [close_line, label + "; ".join(parts) + "."], gaps


def _momentum_lines(snapshot: TechnicalSnapshot, english: bool) -> tuple[list[str], list[str]]:
    lines: list[str] = []
    gaps: list[str] = []
    if snapshot.rsi is None:
        gaps.append(
            f"RSI(14) ({snapshot.sessions} sessions stored; it needs {RSI_MIN_SESSIONS})"
            if english
            else f"RSI(14) (hay {snapshot.sessions} sesiones guardadas; hacen falta {RSI_MIN_SESSIONS})"
        )
    else:
        if english:
            lines.append(f"RSI(14): {_plain(snapshot.rsi, english, 1)}, {_rsi_zone(snapshot.rsi, english)}.")
        else:
            lines.append(f"RSI(14): {_plain(snapshot.rsi, english, 1)}, {_rsi_zone(snapshot.rsi, english)}.")
    macd = snapshot.macd
    if macd.line is None:
        gaps.append(
            f"MACD ({snapshot.sessions} sessions stored; it needs {MACD_MIN_SESSIONS_LINE})"
            if english
            else f"MACD (hay {snapshot.sessions} sesiones guardadas; hacen falta {MACD_MIN_SESSIONS_LINE})"
        )
    elif macd.signal is None:
        if english:
            lines.append(
                f"MACD: {_plain(macd.line, english)}; the signal cannot be calculated yet "
                f"({snapshot.sessions} sessions stored; it needs {MACD_MIN_SESSIONS_SIGNAL})."
            )
        else:
            lines.append(
                f"MACD: {_plain(macd.line, english)}; la señal no se puede calcular aún "
                f"(hay {snapshot.sessions} sesiones guardadas; hacen falta {MACD_MIN_SESSIONS_SIGNAL})."
            )
    else:
        sign_line = (
            ("positive" if macd.line >= 0 else "negative")
            if english
            else ("positiva" if macd.line >= 0 else "negativa")
        )
        if english:
            position = "above" if (macd.histogram or 0) >= 0 else "below"
            lines.append(
                f"MACD: {sign_line} ({_plain(macd.line, english)}), {position} its signal "
                f"(histogram {_plain(macd.histogram or 0.0, english)})."
            )
        else:
            position = "por encima de" if (macd.histogram or 0) >= 0 else "por debajo de"
            lines.append(
                f"MACD: {sign_line} ({_plain(macd.line, english)}), {position} su señal "
                f"(histograma {_plain(macd.histogram or 0.0, english)})."
            )
    return lines, gaps


def _range_line(snapshot: TechnicalSnapshot, currency: str | None, english: bool) -> str | None:
    result = snapshot.range_52w
    if result is None or result.high <= result.low:
        return None
    distance_high = snapshot.last_series_value / result.high - 1.0
    window = f"last {result.sessions} sessions" if english else f"últimas {result.sessions} sesiones"
    if result.sessions < RANGE_52W_SESSIONS and english:
        window += " stored (a full year needs 252)"
    elif result.sessions < RANGE_52W_SESSIONS:
        window += " guardadas (un año completo son 252)"
    scale_note = ""
    if snapshot.price_field == "adj_close":
        scale_note = " adjusted" if english else " ajustados"
    if english:
        return (
            f"Range over the {window}: {_money(result.low, currency)} – {_money(result.high, currency)}{scale_note}; "
            f"the close is {_pct(distance_high * 100, english)} % from the high."
        )
    return (
        f"Rango de las {window}: {_money(result.low, currency)} – {_money(result.high, currency)}{scale_note}; "
        f"el cierre está un {_pct(distance_high * 100, english)} % respecto al máximo."
    )


def _returns_line(snapshot: TechnicalSnapshot, english: bool) -> str | None:
    parts = [
        f"{window} ses. {_pct(value * 100, english)} %"
        for window, value in snapshot.returns.items()
        if value is not None
    ]
    if not parts:
        return None
    label = "Returns (trading sessions): " if english else "Retornos (sesiones bursátiles): "
    return label + " · ".join(parts) + "."


def _volume_line(snapshot: TechnicalSnapshot, english: bool) -> tuple[str | None, str | None]:
    """Línea de volumen o hueco declarado; None si no se pedía ni hay dato."""
    if snapshot.last_volume is not None and snapshot.volume_avg is not None:
        diff = snapshot.last_volume / snapshot.volume_avg - 1.0 if snapshot.volume_avg > 0 else 0.0
        if english:
            return (
                f"Volume last session: {_millions(snapshot.last_volume, english)} "
                f"(20-session average {_millions(snapshot.volume_avg, english)}; {_pct(diff * 100, english)} %).",
                None,
            )
        return (
            f"Volumen de la última sesión: {_millions(snapshot.last_volume, english)} "
            f"(media de 20 sesiones {_millions(snapshot.volume_avg, english)}; {_pct(diff * 100, english)} %).",
            None,
        )
    gap = (
        "volume (the source does not provide it for this ticker)"
        if english
        else "volumen (la fuente no lo da para este valor)"
    )
    return None, gap


# Palabras corrientes que no se prueban como ticker en minúscula («san» sí
# puede ser Santander: así escriben los usuarios; el catálogo decide).
_CI_STOPWORDS = frozenset(
    {
        "de",
        "del",
        "el",
        "la",
        "los",
        "las",
        "un",
        "una",
        "unos",
        "unas",
        "en",
        "y",
        "o",
        "con",
        "sin",
        "que",
        "qué",
        "es",
        "al",
        "lo",
        "su",
        "sus",
        "mi",
        "mis",
        "tu",
        "tus",
        "como",
        "cómo",
        "ves",
        "ver",
        "vista",
        "esta",
        "está",
        "este",
        "esto",
        "muy",
        "mas",
        "más",
        "menos",
        "hoy",
        "ahora",
        "ser",
        "ir",
        "va",
        "viene",
        "hace",
        "tiene",
        "hay",
        "fue",
        "son",
        "por",
        "para",
        "the",
        "is",
        "a",
        "an",
        "of",
        "at",
        "it",
        "its",
        "on",
        "in",
        "to",
        "do",
        "does",
        "look",
        "looks",
        "se",
        "le",
        "les",
        "me",
        "te",
        "nos",
        "ya",
        "ni",
        "si",
        "sí",
        "no",
        "pero",
        "poco",
        "mucho",
        "tan",
        "así",
        "asi",
        "bien",
        "mal",
    }
)


def _companies_for_technical(db: Session, question: str, page_company: Company | None) -> list[Company]:
    """Empresas de la pregunta: la resolución compartida + ticker en minúscula.

    La compartida (misma regla que la ruta en vivo) exige ticker en
    mayúsculas o nombre exacto; los usuarios escriben «asts» a secas, así
    que cada palabra no común se prueba contra el catálogo con
    ``resolve_company``. Nunca se adivina: solo cuenta lo que el catálogo
    reconoce, y dos empresas distintas devuelven la pregunta (None arriba).
    """
    companies = _companies_in_question(db, question, page_company)
    if companies:
        return companies
    tokens = [
        token
        for token in re.findall(r"(?i)\b[a-z][a-z0-9.-]{1,14}\b", question)
        if token.lower() not in _CI_STOPWORDS
    ]
    found: dict[int, Company] = {}
    for token in tokens:
        company = resolve_company(db, token)
        if company is not None:
            found[company.id] = company
    return list(found.values())


def answer_technical_question(
    db: Session, question: str, page_company: Company | None = None
) -> ChatResponse | None:
    """Lectura técnica de UNA compañía, o None si la pregunta no es de eso.

    ``None`` = esta herramienta no se hace cargo: la pregunta no pide
    lectura técnica, es una pregunta de concepto, no nombra una compañía
    del catálogo (ni hay una en la página) o nombra varias. La ruta normal
    responde después; nunca se adivina la empresa.
    """
    text = (question or "").strip()
    if not text or not _is_technical_ask(text) or _CONCEPT_RE.search(text):
        return None
    companies = _companies_for_technical(db, text, page_company)
    if len(companies) != 1:
        return None
    company = companies[0]
    english = _english()
    rows = _series(db, company)
    if not rows:
        if english:
            answer = (
                f"**{company.ticker} · {company.name}**: I have no stored daily price history "
                "for this ticker yet (the official closes feed writes it day by day and the "
                "year-deep backfill may still be pending), so I cannot read its chart. "
                "I won't invent one."
            )
        else:
            answer = (
                f"**{company.ticker} · {company.name}**: todavía no tengo historial diario de "
                "precios guardado de este valor (la fuente de cierres oficiales lo escribe día "
                "a día y puede que el backfill de un año siga pendiente), así que no puedo leer "
                "su gráfico. No voy a inventarlo."
            )
        return ChatResponse(
            answer=answer,
            sources=[],
            model="deterministic",
            prompt_version="brain-technical-v1",
            confidence=0.85,
            insufficient_data=True,
            llm_trace={"path": "technical", "provider_calls": 0, "generated": False},
        )
    points = [
        PricePoint(
            day=row.date,
            close=float(row.close),
            adj_close=float(row.adj_close) if row.adj_close is not None else None,
            volume=row.volume,
        )
        for row in rows
    ]
    snapshot = build_snapshot(points)
    if snapshot is None:
        # Hay filas guardadas pero no son válidas en bloque (escalas mezcladas,
        # ajustados a cero o no finitos): se declara en vez de caer en silencio.
        if english:
            answer = (
                f"**{company.ticker} · {company.name}**: I have stored daily prices for this "
                "ticker, but the saved closes are not consistent (out-of-scale or incomplete "
                "adjusted values), so I cannot give a reliable chart reading. "
                "I won't invent one."
            )
        else:
            answer = (
                f"**{company.ticker} · {company.name}**: tengo precios diarios guardados de "
                "este valor, pero los cierres guardados no son consistentes (valores fuera de "
                "escala o ajustados incompletos), así que no puedo dar una lectura fiable de "
                "su gráfico. No voy a inventarla."
            )
        return ChatResponse(
            answer=answer,
            sources=[],
            model="deterministic",
            prompt_version="brain-technical-v1",
            confidence=0.85,
            insufficient_data=True,
            llm_trace={"path": "technical", "provider_calls": 0, "generated": False},
        )
    date_label = _date_en(snapshot.last_date) if english else _fecha_es(snapshot.last_date)
    if english:
        header = (
            f"**{company.ticker} · {company.name}** — technical reading at the close of "
            f"{date_label} ({snapshot.sessions} sessions stored, {_field_label(snapshot.price_field, english)} "
            "from yfinance)."
        )
    else:
        header = (
            f"**{company.ticker} · {company.name}** — lectura técnica al cierre del "
            f"{date_label} ({snapshot.sessions} sesiones guardadas, {_field_label(snapshot.price_field, english)} "
            "de yfinance)."
        )
    lines = [header, _verdict_line(snapshot, english)]
    gaps: list[str] = []
    sma_lines, sma_gaps = _sma_lines(snapshot, company.currency, english)
    lines.extend(sma_lines)
    gaps.extend(sma_gaps)
    momentum_lines, momentum_gaps = _momentum_lines(snapshot, english)
    lines.extend(momentum_lines)
    gaps.extend(momentum_gaps)
    range_line = _range_line(snapshot, company.currency, english)
    if range_line is not None:
        lines.append(range_line)
    returns_line = _returns_line(snapshot, english)
    if returns_line is not None:
        lines.append(returns_line)
    volume_line, volume_gap = _volume_line(snapshot, english)
    if volume_line is not None:
        lines.append(volume_line)
    if volume_gap is not None:
        gaps.append(volume_gap)
    gap_line = _gap_line(gaps, english)
    if gap_line is not None:
        lines.append(gap_line)
    lines.append(
        "The results grade and the investment-at-current-price grade don't come from "
        "the chart: they need earnings and valuation data, which this reading doesn't "
        "measure. Ask me for them separately."
        if english
        else "La nota de resultados y la nota de inversión a precio actual no salen del "
        "gráfico: piden resultados y valoración, que esta lectura no mide. "
        "Pídemelas aparte."
    )
    last = rows[-1]
    sources = [
        _source(
            "market_price",
            last.id,
            (
                f"Daily closes {company.ticker} up to {snapshot.last_date} (yfinance)"
                if english
                else f"Cierres diarios {company.ticker} hasta {snapshot.last_date} (yfinance)"
            ),
            _link(company),
        )
    ]
    return ChatResponse(
        answer="\n\n".join(lines),
        sources=sources,
        model="deterministic",
        prompt_version="brain-technical-v1",
        confidence=0.85,
        llm_trace={"path": "technical", "provider_calls": 0, "generated": False},
    )
