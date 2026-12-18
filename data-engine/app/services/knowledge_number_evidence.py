"""Conservative numeric evidence for a paraphrase of one literal Library quote.

This is not an entailment model. Compare stated dates and recognizable local
metric/direction cues without requiring identical wording. Conversions are
only exact decimal scales or basis points/percentage points, never an exchange rate.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal

_DIGITS = re.compile(r"\d+(?:[.,]\d+)*")
_SCOPE_BREAK = re.compile(r"[;!?]|\.(?!\d)(?=\s|$)")
_LINK = re.compile(r"\b(?:and|y|e|while|mientras que|whereas|pero|but)\b")
_METRICS = {
    "operating_margin": r"margen operativo|operating margin",
    "gross_margin": r"margen bruto|gross(?: profit)? margin",
    "net_margin": r"margen neto|net(?: profit)? margin",
    "safety_buffer": r"margen de seguridad|margin of safety",
    "margin": r"margen|margin",
    "net_income": r"beneficio neto|resultado neto|net income|net profit|perdidas? netas?|net loss(?:es)?",
    "operating_income": r"beneficio operativo|resultado operativo|operating (?:income|profit)",
    "revenue": r"ingresos|ventas(?: netas)?|net sales|sales|revenues?",
    "free_cash_flow": r"flujo de caja libre|free cash flow|fcf",
}
_CHAT_METRICS = {
    **_METRICS,
    "revenue": _METRICS["revenue"] + "|ingreso",
    "total_debt": r"deuda total|total debt",
    "profit": r"beneficios?|profits?|earnings",
    "market_price": r"cotizacion|precio(?: de mercado)?|market price|share price|stock price|cotiza",
    "portfolio_weight": r"peso (?:en (?:la|tu) cartera|de cartera)|pesan?|portfolio weight|(?:de (?:la|tu)|of your) (?:cartera|portfolio)",
    "risk_threshold": r"(?:aviso|alerta|umbral|threshold|alert)(?: abierto| abierta)?[^.;]{0,24}(?:mas del?|del?)|pesa mas del?",
    "shares_held": r"(?:tienes|posees|compraste|holds?|own)\b",
    "average_cost": r"coste medio|costo medio|average cost",
    "portfolio_value": r"valor (?:de (?:tu |la )?cartera|de la posicion)|portfolio value|position value",
}


def _metric_pattern(metrics: dict[str, str]) -> re.Pattern[str]:
    return re.compile(r"\b(?:" + "|".join(f"(?P<{k}>{v})" for k, v in metrics.items()) + r")\b")


_METRIC = _metric_pattern(_METRICS)
_CHAT_METRIC = _metric_pattern(_CHAT_METRICS)
_MOTION = re.compile(
    r"\b(?:(?P<up>subi(?:o|eron)|creci(?:o|eron)|aument(?:o|aron)|ascendi(?:o|eron)|mejor(?:o|aron)"
    r"|grew|increased|rose|climbed|improved|crecimiento|subida|aumento)"
    r"|(?P<down>cay(?:o|eron)|baj(?:o|aron)|se reduj(?:o|eron)|disminuy(?:o|eron)|retrocedi(?:o|eron)"
    r"|fell|declined|decreased|dropped|caida|reduccion|bajada))\b"
)
_NEGATION = re.compile(r"\b(?:no|not|never|nunca)\s*(?:(?:ha|se|has|did)\s*)?$")
_TO_LEVEL = re.compile(r"\b(?:to|a|al|hasta)(?:\s+(?:el|un))?\s*$")
_FROM_LEVEL = re.compile(r"\b(?:from|de|del|desde)(?:\s+(?:el|un))?\s*$")
_IS_LEVEL = re.compile(
    r"(?:\b(?:estaba|se situo|alcanzo|fue(?: de)?|fueron(?: de)?|era|was|were|stood at|came in at)"
    r"(?:\s+(?:el|de|del|en|at)){0,2}\s*|:\s*)$"
)
_LOSS = re.compile(r"\b(?:perdidas? netas?|net loss(?:es)?)\b")
_ORDINAL = {
    "primer": "Q1", "first": "Q1", "segundo": "Q2", "second": "Q2",
    "tercer": "Q3", "third": "Q3", "cuarto": "Q4", "fourth": "Q4",
}
_PERIOD = re.compile(
    r"(?<![\w$€£.,−+-])(?:(?P<quarter>q[1-4]|[1-4]t)\s*"
    r"|(?P<ordinal>primer|segundo|tercer|cuarto)\s+trimestre\s+de\s+"
    r"|(?P<english_ord>first|second|third|fourth)\s+quarter\s+of\s+"
    r"|(?P<basis>fy|cy|ejercicio fiscal(?: de)?|ano fiscal(?: de)?|fiscal year|calendar year)\s*)?"
    r"(?P<year>(?:19|20)\d{2})(?:(?P<day>-\d{2}-\d{2})|(?P<tail>\s*(?:q[1-4]|[1-4]t)))?(?!\w|[.,]\d)"
)
_SCALES = {
    "miles de millones": Decimal(10**9), "mil millones": Decimal(10**9), "billion": Decimal(10**9),
    "billions": Decimal(10**9), "billones": Decimal(10**12), "billon": Decimal(10**12),
    "millones": Decimal(10**6), "millon": Decimal(10**6), "million": Decimal(10**6),
    "millions": Decimal(10**6), "mil": Decimal(10**3), "thousand": Decimal(10**3),
    "thousands": Decimal(10**3),
}
_SCALE = r"\b(?:" + "|".join(word.replace(" ", r"\s+") for word in _SCALES) + r")\b"
_UNIT = {
    "us$": "usd", "ca$": "cad", "au$": "aud", "hk$": "hkd", "mx$": "mxn", "$": "$",
    "dolar estadounidense": "usd", "dolares estadounidenses": "usd",
    "dolar canadiense": "cad", "dolares canadienses": "cad", "canadian dollars": "cad",
    "dolar": "$", "dolares": "$", "dollar": "$", "dollars": "$",
    "eur": "eur", "€": "eur", "euro": "eur", "euros": "eur",
    "gbp": "gbp", "£": "gbp", "libra": "gbp", "libras": "gbp",
    "usd": "usd", "cad": "cad", "aud": "aud", "hkd": "hkd", "mxn": "mxn",
    "chf": "chf", "jpy": "jpy", "cny": "cny", "nok": "nok", "sek": "sek", "dkk": "dkk",
    "%": "percent", "por ciento": "percent", "percent": "percent",
    "bps": "bps", "basis point": "bps", "basis points": "bps",
    "punto basico": "bps", "puntos basicos": "bps",
    "pp": "pp", "punto porcentual": "pp", "puntos porcentuales": "pp",
    "percentage point": "pp", "percentage points": "pp",
    "acciones": "shares", "shares": "shares",
    "x": "multiple", "times": "multiple", "veces": "multiple",
}
_UNITS = "|".join(
    re.escape(name).replace(r"\ ", r"\s+") + (r"\b" if name[-1].isalnum() else "")
    for name in sorted(_UNIT, key=len, reverse=True)
)
_DOLLARS = {"usd", "cad", "aud", "hkd", "mxn", "$"}
_SIGN = r"[-−+]|\bminus\b|\bmenos\b"
_FIGURE = re.compile(
    rf"(?<![\w.,])(?P<opening>\(\s*)?(?:(?P<sign>{_SIGN})\s*)?"
    rf"(?:(?P<prefix>{_UNITS})\s*(?:(?P<post>{_SIGN})\s*)?)?"
    rf"(?P<digits>\d+(?:[.,]\d+)*)(?![.,]\d)"
    rf"(?:\s*(?P<scale>{_SCALE}))?(?:\s*(?:de\s+)?(?P<unit>{_UNITS}))?"
    r"(?P<close>\s*\))?(?!\w)"
)
_MONEY_BEFORE = re.compile(r"(?:" + "|".join(sorted(_DOLLARS - {"$"} | {"eur", "gbp", "chf", "jpy", "cny"})) + r")\s*$")
_AMOUNT_AFTER = re.compile(rf"\s*(?:{_UNITS}|{_SCALE})")
_Period = tuple[str, str]


@dataclass(frozen=True)
class _Amount:
    value: frozenset[Decimal]
    displayed: frozenset[Decimal]
    unit: str
    metric: str
    periods: frozenset[_Period]
    direction: str
    role: str


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def _periods(clause: str) -> tuple[str, list[tuple[int, _Period]]]:
    periods: list[tuple[int, _Period]] = []

    def store(match: re.Match[str]) -> str:
        quarter = match["quarter"] or match["tail"] or ""
        ordinal = match["ordinal"] or match["english_ord"] or ""
        basis = match["basis"] or ""
        if match["day"]:
            tag = match["day"]
        elif quarter:
            tag = "Q" + quarter.strip().removeprefix("q").removesuffix("t")
        elif ordinal:
            tag = _ORDINAL[ordinal]
        elif basis:
            tag = "CY" if basis in {"cy", "calendar year"} else "FY"
        elif (_AMOUNT_AFTER.match(clause[match.end():]) or _MONEY_BEFORE.search(clause[:match.start()])):
            return match[0]  # 2025 EUR is an amount, not the year
        else:
            tag = ""
        periods.append((match.start(), (match["year"], tag)))
        return " " * len(match[0])

    return _PERIOD.sub(store, clause), periods


def _readings(digits: str) -> set[Decimal]:
    if sum(c.isdigit() for c in digits) > 24:
        return set()  # do not round a long ID with Decimal's arithmetic context
    if digits.isdigit():
        return {Decimal(digits)}
    values: set[Decimal] = set()
    for thousands, decimal in ((",", "."), (".", ",")):
        th, dec = re.escape(thousands), re.escape(decimal)
        if re.fullmatch(rf"(?:\d{{1,3}}(?:{th}\d{{3}})+|\d+)(?:{dec}\d+)?", digits):
            values.add(Decimal(digits.replace(thousands, "").replace(decimal, ".")))
    return values


def _frame(clause: str, pos: int, end: int, left: int, right: int) -> tuple[int, int]:
    before = list(_LINK.finditer(clause, left, pos))
    after = _LINK.search(clause, end, right)
    return (before[-1].end() if before else left), (after.start() if after else right)


def _facts(text: str, *, for_chat: bool = False) -> tuple[set[_Period], list[_Amount], set[str]]:
    periods_all: set[_Period] = set()
    unmatched: set[str] = set()
    amounts: list[_Amount] = []
    metric_pattern = _CHAT_METRIC if for_chat else _METRIC
    for clause in _SCOPE_BREAK.split(_fold(text)):
        if for_chat:
            clause = re.sub(r"\bpesa\s+mas\s+del?\b", "umbral del", clause)
        prose, periods = _periods(clause)
        periods_all.update(p for _, p in periods)
        figures = list(_FIGURE.finditer(prose))
        unmatched.update(_DIGITS.findall(_FIGURE.sub(" ", prose)))
        for index, m in enumerate(figures):
            left, right = _frame(prose, m.start(), m.end(), figures[index - 1].end() if index else 0,
                                  figures[index + 1].start() if index + 1 < len(figures) else len(prose))
            before = prose[left:m.start()]
            previous_metrics = list(metric_pattern.finditer(before))
            logical_metric = previous_metrics[-1] if previous_metrics else metric_pattern.search(prose, m.end(), right)
            metric = logical_metric.lastgroup if logical_metric else ""
            motions = list(_MOTION.finditer(before))
            direction, role = "", ""
            if motions and not _IS_LEVEL.search(before[motions[-1].end():]):
                motion = motions[-1]
                direction = motion.lastgroup or ""
                if _NEGATION.search(before[:motion.start()]):
                    direction = "not_" + direction
                tail = before[motion.end():]
                role = "initial" if _FROM_LEVEL.search(tail) else "level" if _TO_LEVEL.search(tail) else "change"
            elif index and amounts[-1].role == "initial" and _TO_LEVEL.search(before) and not previous_metrics:
                # The second value of "from 12% to 9%" belongs to the same metric,
                # not to a neighbouring claim. The first is not a 12% change.
                role, direction, metric = "level", amounts[-1].direction, amounts[-1].metric
            elif _IS_LEVEL.search(before):
                role = "level"
            neg = (m["sign"] or m["post"] or "").strip() in {"-", "−", "minus", "menos"}
            neg |= bool(m["opening"] and m["close"]) or bool(_LOSS.search(before))
            unit_claims = {_UNIT[" ".join(item.split())] for item in (m["prefix"], m["unit"]) if item}
            if "$" in unit_claims and unit_claims <= _DOLLARS and len(unit_claims) == 2:
                unit_claims.discard("$")
            unit = next(iter(unit_claims), "")
            multiplier = _SCALES.get(" ".join((m["scale"] or "").split()), Decimal(1))
            displayed = frozenset(n * multiplier * (-1 if neg else 1) for n in _readings(m["digits"]))
            value = displayed
            if len(unit_claims) > 1:
                value = displayed = frozenset()  # contradictory units on the same number
            elif unit in {"percent", "bps", "pp"}:
                factor = Decimal(10_000 if unit == "bps" else 100)
                value = frozenset(n / factor for n in displayed)
                unit = "percentage_points" if unit in {"pp", "bps"} else "ratio"
            if for_chat and unit == "shares" and (not previous_metrics or metric == "shares_held"):
                metric = "shares_held"
            local = frozenset(period for at, period in periods if left <= at < right)
            amounts.append(_Amount(value, displayed, unit, metric or "", local, direction, role))
    return periods_all, amounts, unmatched


def _compatible_period(written: _Period, offered: _Period) -> bool:
    return written[0] == offered[0] and (not written[1] or written[1] == offered[1])


def _matches(written: _Amount, offered: _Amount,
             written_periods: set[_Period], offered_periods: set[_Period], *, strict: bool = False) -> bool:
    if strict and (
        written.metric != offered.metric or written.direction != offered.direction
        or (written.role and offered.role and written.role != offered.role)
        or (written.unit != offered.unit and not (written.unit == "$" and offered.unit in _DOLLARS))
    ):
        return False
    if written.unit and written.unit != offered.unit:
        if written.unit != "$" or offered.unit not in _DOLLARS:
            return False  # a generic $ can repeat a dated USD amount, not prove USD from a bare $
    candidate_values = offered.value if written.unit else offered.displayed
    if (not written.value & candidate_values or (max(len(written.value), len(candidate_values)) > 1
                                                and written.value != candidate_values)):
        return False
    wr = written.periods or (written_periods if len(written_periods) == 1 else ())
    src = offered.periods or (offered_periods if len(offered_periods) == 1 else ())
    if wr and (not src or any(not any(_compatible_period(w, p) for p in src) for w in wr)):
        return False
    if written.metric and offered.metric and written.metric != offered.metric:
        pair = {written.metric, offered.metric}
        if "margin" not in pair or not any(m.endswith("_margin") for m in pair):
            return False
    return (not written.direction or not offered.direction or written.direction == offered.direction) and (
        not written.role or not offered.role or written.role == offered.role
    )


def quoted_figures_supported(text: str, quote: str) -> bool:
    """Check that recognizable numbers are supported by this quote, not nearby passages."""
    written_periods, written, unmatched = _facts(text)
    # Keep the older digit check for alphanumeric labels (e.g. 10-K, S&P500).
    if not unmatched <= set(_DIGITS.findall(quote)):
        return False
    if not written_periods and not written:
        return True
    offered_periods, offered, _ = _facts(quote)
    return all(any(_compatible_period(w, s) for s in offered_periods) for w in written_periods) and all(
        any(_matches(w, s, written_periods, offered_periods) for s in offered) for w in written
    )


def cited_financial_figures_supported(text: str, evidence: list[str]) -> bool:
    """Cerebro: each written amount must match a metric, unit and value in ONE
    cited passage. No cross-source slot filling or numeric support from questions.
    """
    if any(" ".join(text.split()) == " ".join(source.split()) for source in evidence):
        return True  # copying a whole cited quotation does not reassign its numbers
    periods, written, unmatched = _facts(text, for_chat=True)
    if not periods and not written and not unmatched:
        return True
    offers = [_facts(source, for_chat=True) for source in evidence]
    # Identifiers such as 10-K may only be copied whole; their digits do not
    # count as evidence for a financial amount.
    if unmatched:
        tokens = {token for source in evidence for token in re.findall(r"[\w-]*\d[\w-]*", source.casefold())}
        written_tokens = re.findall(r"[\w-]*\d[\w-]*", text.casefold())
        if any(not any(ch.isalpha() for ch in token) or token not in tokens
               for token in written_tokens if set(_DIGITS.findall(token)) & unmatched):
            return False
    return all(any(_compatible_period(w, s) for dates, _, _ in offers for s in dates) for w in periods) and all(
        bool(w.metric) and any(_matches(w, s, periods, dates, strict=True)
                               for dates, offered, _ in offers for s in offered)
        for w in written
    )
