"""Herramienta de régimen del Cerebro: el snapshot guardado del mercado.

Responde «¿en qué régimen estamos?», «¿risk-on o risk-off?», «¿cómo está el
mercado en general?» con el último ``MarketRegimeSnapshot`` persistido: las
métricas oficiales de FRED (tipos a 10 y 2 años, curva 10-2, inflación
implícita, diferencial high yield, VIX, hipoteca 30 años), el modelo de
estados HMM filtrado y la concentración top-10 del S&P 500. Es la misma
lectura que pinta la página /mercados, llevada al chat.

Veracidad:

- Composición determinista (sin LLM ni llamadas a proveedores): cada cifra
  sale del snapshot con su fecha y su fuente, y la fecha y la cobertura del
  snapshot se declaran siempre («completa», «parcial», «obsoleta»).
- Cada hueco se declara: una métrica sin observación reciente dice «sin
  datos recientes»; el HMM y la concentración declaran su motivo; y si no
  hay snapshot la respuesta dice que no hay y qué lo alimentará. Nada de
  ceros ni de valores de relleno.
- Fail-closed: si la pregunta no es de régimen/mercado en general, es de
  concepto («¿qué es un régimen?»), es fiscal («mi régimen fiscal»,
  «régimen de retenciones», «tax regime for dividends» — «régimen» a
  secas nunca basta: exige contexto de mercado), es de otro mercado
  (inmobiliario, laboral, cripto, bonos, europeo, oro, petróleo,
  sectores...), nombra una
  compañía del catálogo o trae un token tipo ticker en la ruta ambigua
  («mercado de ASTS cómo va»), devuelve ``None`` y la pregunta sigue su
  ruta normal.
"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.core.i18n import current_language_is_english as _english
from app.schemas import ChatResponse
from app.services.brain_data_tools import _date_en, _number, _source
from app.services.brain_technical_tools import _companies_for_technical
from app.services.display_es import fecha_es as _fecha_es
from app.services.market_snapshot_service import latest_snapshot

# «Régimen» a secas NO basta: «mi régimen fiscal», «régimen de
# retenciones» o «tax regime for dividends» son preguntas fiscales. La
# palabra régimen/regime solo enruta aquí con contexto de mercado.
_REGIME_WORD_RE = re.compile(r"(?i)\b(?:r[eé]gimen(?:es)?|regimes?)\b")
_REGIME_MARKET_CONTEXT_RE = re.compile(r"(?i)\b(?:de[l]?\s+mercado|mercado|markets?|bolsa|burs[aá]til)\b")
# Apetito/aversión al riesgo y risk-on/off son inequívocos de mercado.
_RISK_RE = re.compile(
    r"(?i)\b(?:risk[-\s]?on|risk[-\s]?off|"
    r"apetito por (?:el )?riesgo|aversi[oó]n (?:al|a la) riesgo|"
    r"risk\s+appetite|risk\s+aversion)\b"
)
# «¿Cómo está el mercado?» sin compañía: la foto del conjunto del mercado
# que tenemos guardada es este snapshot (tipos, curva, VIX, high yield,
# estados). Requiere la palabra mercado/bolsa Y una de estado/panorama.
_MARKET_WORD_RE = re.compile(r"(?i)\b(?:mercado|bolsa|markets?)\b")
_STATE_WORD_RE = re.compile(
    r"(?i)\b(?:estado|situaci[oó]n|salud|panorama|en\s+general|"
    r"c[oó]mo\s+(?:est[aá]|va|anda)|"
    r"health|state|overall|doing|going|how\s+(?:is|are))\b"
)
# Fiscal no es régimen de mercado, por mucho que la frase diga «régimen» o
# «mercado»: la exclusión manda sobre cualquier otra regla de enrutado.
_FISCAL_RE = re.compile(
    r"(?i)\b(?:fiscal(?:es)?|impuestos?|irpf|retenci[oó]n(?:es)?|dividendos?|"
    r"ahorro|tax(?:es)?|withholding|hacienda)\b"
)
# Otros mercados con el mismo molde: el snapshot es el régimen macro de
# EE. UU. (FRED + S&P 500), no la foto del mercado inmobiliario, laboral,
# cripto, de bonos, europeo... El paro europeo lo cubre la herramienta
# macro, que corre antes en el despacho.
_OTHER_MARKET_RE = re.compile(
    r"(?i)\b(?:inmobiliari\w*|laboral|cripto\w*|crypt\w*|bonos?|bonds?|renta\s+fija|"
    r"europe[oa]s?|european|espa[ñn]ol\w*|spanish|emergente\w*|emerging|"
    r"forex|divisas?|materias\s+primas|commodit\w+|"
    r"oro|gold|petr[oó]leo|crudo|brent|wti|oil|sector(?:es)?|sectorial(?:es)?|"
    r"real\s+estate|housing|job\s+market|labor\s+market)\b"
)
# Un token tipo ticker en la ruta ambigua («mercado de ASTS cómo va») es
# pregunta de ese valor, aunque el ticker no esté en el catálogo y la
# guardia de compañías no lo resuelva. Siglas de zona no son tickers.
_TICKER_TOKEN_RE = re.compile(r"\b[A-Z][A-Z0-9.-]{1,14}\b")
_TICKER_STOPWORDS = {"US", "USA", "EU", "UK"}
# «¿Qué es un régimen de mercado?» es de concepto: la explica la ruta
# general, que es quien enseña; esta herramienta lee el snapshot guardado.
_CONCEPT_RE = re.compile(
    r"(?i)\b(?:qu[eé]\s+es|qu[eé]\s+significa|what\s+is|what's|"
    r"what\s+does\s+\w+\s+mean|significa|meaning\s+of|c[oó]mo\s+se\s+calcula)\b"
)

# Orden y etiquetas: las mismas que usa la página /mercados.
_METRICS_ORDER = [
    ("treasury_10y_us", "Bono EE. UU. 10 años", "US 10-year Treasury"),
    ("treasury_2y_us", "Bono EE. UU. 2 años", "US 2-year Treasury"),
    ("yield_curve_10y_2y_us", "Curva 10 años − 2 años", "10-year minus 2-year curve"),
    ("breakeven_10y_us", "Inflación implícita 10 años", "10-year breakeven inflation"),
    ("high_yield_spread_us", "Diferencial high yield", "High-yield spread"),
    ("vix_us", "VIX", "VIX"),
    ("mortgage_30y_us", "Hipoteca 30 años EE. UU.", "US 30-year mortgage"),
]

_COVERAGE_LABEL = {
    "ok": ("completa", "complete"),
    "partial": ("parcial", "partial"),
    "stale": ("obsoleta (más de 4 días desde el snapshot)", "stale (snapshot over 4 days old)"),
    "unavailable": ("sin datos", "no data"),
}


def _is_regime_ask(text: str) -> bool:
    if _FISCAL_RE.search(text):
        return False
    if _RISK_RE.search(text):
        return True
    if _REGIME_WORD_RE.search(text):
        return bool(_REGIME_MARKET_CONTEXT_RE.search(text))
    return bool(_MARKET_WORD_RE.search(text)) and bool(_STATE_WORD_RE.search(text))


def _fmt_value(value, unit: str | None, english: bool) -> str:
    num = f"{float(value):,.2f}" if english else _number(value)
    if unit == "porcentaje":
        return f"{num}%"
    if unit == "puntos porcentuales":
        return f"{num} pp"
    return num


def _fmt_ratio_pct(value: float, english: bool) -> str:
    """0.8333 → «83,3%» (ES) o «83.3%» (EN); -0.0 nunca llega con signo."""
    rendered = f"{float(value) * 100:.1f}"
    if rendered == "-0.0":
        rendered = "0.0"
    return f"{rendered if english else rendered.replace('.', ',')}%"


def _metric_lines(metrics: dict, english: bool) -> tuple[list[str], list[dict]]:
    lines: list[str] = []
    sources: list[dict] = []
    for key, label_es, label_en in _METRICS_ORDER:
        label = label_en if english else label_es
        point = metrics.get(key)
        if not point or "value" not in point:
            lines.append(
                f"- {label}: "
                + ("no recent data in the snapshot." if english else "sin datos recientes en el snapshot.")
            )
            continue
        value = _fmt_value(point["value"], point.get("unit"), english)
        day = point.get("date")
        day_label = _date_en(day) if english else _fecha_es(day)
        source = point.get("source") or "FRED"
        lines.append(
            f"- {label}: {value} ("
            + (
                f"data as of {day_label}, source {source})."
                if english
                else f"dato del {day_label}, fuente {source})."
            )
        )
        sources.append(
            _source(
                "market_observation",
                point.get("evidence_id") or point.get("input_evidence_ids"),
                f"{source} {key} {day}" if english else f"{source} {key} al {day}",
                point.get("source_url") or "",
            )
        )
    return lines, sources


def _hmm_line(metrics: dict, probabilities: dict, english: bool) -> str:
    hmm = metrics.get("hmm") or {}
    if hmm.get("status") == "disponible" and probabilities:
        states = ", ".join(
            (f"state {idx.split('_', 1)[1]} " if english else f"estado {idx.split('_', 1)[1]} ")
            + _fmt_ratio_pct(prob, english)
            for idx, prob in sorted(probabilities.items())
        )
        date_label = _date_en(hmm.get("date")) if english else _fecha_es(hmm.get("date"))
        trained = _date_en(hmm.get("trained_through")) if english else _fecha_es(hmm.get("trained_through"))
        sessions = hmm.get("training_sessions")
        if english:
            return (
                f"**State model (HMM)**: {states} (filter as of {date_label}; trained through {trained}; "
                f"{sessions} sessions). The states carry no economic label: the model groups VIX and the "
                "high-yield spread without saying which one is «good»."
            )
        return (
            f"**Modelo de estados (HMM)**: {states} (filtro al {date_label}; entrenado hasta {trained}; "
            f"{sessions} sesiones). Los estados no llevan etiqueta económica: el modelo agrupa VIX y el "
            "diferencial high yield sin decir cuál es «bueno»."
        )
    reason = hmm.get("reason") or "sin datos"
    return (
        f"**State model (HMM)**: no data ({reason})."
        if english
        else f"**Modelo de estados (HMM)**: sin datos ({reason})."
    )


def _concentration_lines(metrics: dict, english: bool) -> tuple[str, dict | None]:
    top = metrics.get("top_ten_sp500") or {}
    if top.get("status") == "disponible" and isinstance(top.get("weight_top_ten_pct"), (int, float)):
        rendered = f"{float(top['weight_top_ten_pct']):.1f}"
        weight = rendered if english else rendered.replace(".", ",")
        day = top.get("date") or top.get("snapshot_as_of")
        day_label = _date_en(day) if english else _fecha_es(day)
        line = (
            f"**S&P 500 top-10 concentration**: {weight}% in the ten largest constituents (factsheet as of {day_label})."
            if english
            else f"**Concentración top 10 del S&P 500**: {weight}% en las diez mayores (factsheet del {day_label})."
        )
        citation = None
        if top.get("source_url"):
            citation = _source(
                "sp500_factsheet",
                "top_ten",
                f"S&P 500 factsheet {day}" if english else f"Factsheet S&P 500 del {day}",
                top["source_url"],
            )
        return line, citation
    reason = top.get("detail") or top.get("reason") or "sin datos"
    return (
        f"**S&P 500 top-10 concentration**: no data ({reason})."
        if english
        else f"**Concentración top 10 del S&P 500**: sin datos ({reason})."
    ), None


def answer_regime_question(db: Session, question: str) -> ChatResponse | None:
    """Lectura del snapshot de régimen guardado, o None si no procede.

    ``None`` = esta herramienta no se hace cargo: la pregunta no es de
    régimen ni de mercado en general, es de concepto u otro mercado, o
    nombra una compañía concreta del catálogo. La ruta normal responde
    después; nunca se adivina el ámbito.
    """
    text = (question or "").strip()
    if not text or not _is_regime_ask(text) or _CONCEPT_RE.search(text) or _OTHER_MARKET_RE.search(text):
        return None
    # Misma resolución que la herramienta técnica: ticker en mayúsculas,
    # nombre exacto o ticker en minúscula («para asts»). Nunca se adivina.
    if _companies_for_technical(db, text, None):
        return None
    if not _RISK_RE.search(text) and not (
        _REGIME_WORD_RE.search(text) and _REGIME_MARKET_CONTEXT_RE.search(text)
    ):
        # Solo la ruta ambigua (mercado + estado): un token tipo ticker o
        # sigla no mapeada convierte la pregunta en «ese valor», no en la
        # foto del conjunto. Fail-closed: sigue la ruta normal.
        if any(token not in _TICKER_STOPWORDS for token in _TICKER_TOKEN_RE.findall(text)):
            return None
    payload = latest_snapshot(db)
    english = _english()
    coverage = payload.get("coverage", "unavailable")
    if coverage == "unavailable":
        if english:
            answer = (
                "**Market regime**: there is no regime snapshot stored yet. The system builds it from the "
                "official FRED series (10-year and 2-year yields, breakeven inflation, high-yield spread, "
                "VIX, 30-year mortgage), the HMM state model and the S&P 500 top-10 concentration; as soon "
                "as one exists, this question is answered with those dated figures. I won't invent a regime."
            )
        else:
            answer = (
                "**Régimen de mercado**: todavía no hay ningún snapshot de régimen guardado. El sistema lo "
                "genera con las series oficiales de FRED (tipos a 10 y 2 años, inflación implícita, "
                "diferencial high yield, VIX, hipoteca 30 años), el modelo de estados HMM y la "
                "concentración top-10 del S&P 500; en cuanto exista, esta pregunta se responde con esas "
                "cifras fechadas. No voy a inventar el régimen."
            )
        return ChatResponse(
            answer=answer,
            sources=[],
            model="deterministic",
            prompt_version="brain-regime-v1",
            confidence=0.85,
            insufficient_data=True,
            llm_trace={"path": "regime", "provider_calls": 0, "generated": False},
        )
    metrics = payload.get("metrics") or {}
    date_label = _date_en(payload.get("date")) if english else _fecha_es(payload.get("date"))
    coverage_es, coverage_en = _COVERAGE_LABEL.get(coverage, (coverage, coverage))
    coverage_label = coverage_en if english else coverage_es
    header = (
        f"**Market regime · snapshot as of {date_label}** — coverage: {coverage_label}."
        if english
        else f"**Régimen de mercado · snapshot del {date_label}** — cobertura {coverage_label}."
    )
    metric_lines, sources = _metric_lines(metrics, english)
    hmm_line = _hmm_line(metrics, payload.get("probabilities") or {}, english)
    concentration_line, concentration_source = _concentration_lines(metrics, english)
    if concentration_source is not None:
        sources.append(concentration_source)
    footer = (
        "These are the stored official figures of the regime snapshot (the same ones on the Markets page); "
        "it is not investment advice."
        if english
        else "Son las cifras oficiales guardadas del snapshot de régimen (las mismas de la página Mercados); "
        "no es una recomendación de inversión."
    )
    lines = [header, *metric_lines, hmm_line, concentration_line, footer]
    return ChatResponse(
        answer="\n\n".join(lines),
        sources=sources,
        model="deterministic",
        prompt_version="brain-regime-v1",
        confidence=0.85,
        llm_trace={"path": "regime", "provider_calls": 0, "generated": False},
    )
