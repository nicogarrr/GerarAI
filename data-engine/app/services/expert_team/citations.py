"""Validador de citas: una cifra solo vale si está en la evidencia que cita.

Reglas (además de la comprobación básica: cita existente, de ESTA corrida, de
ESTE experto y de una herramienta de su lista blanca):

- Cada número de ``claim.numbers`` y cada cifra escrita en ``claim.text`` debe
  aparecer en los datos (o la fecha de la fuente) de alguna evidencia citada.
- El periodo declarado debe coincidir con una fuente citada. Un identificador
  no acredita un importe. En tablas se comprueban las columnas por separado.
- Para un importe reconocible de estados financieros se cotejan juntos su
  métrica, periodo, escala, unidad y signo con una sola observación citada.
  No se verifica prosa libre ni se calculan variaciones implícitas.
- Tolerancia de redondeo relativa (0,5 % por defecto) y cambios de escala
  habituales al escribir (0,11 ↔ 11 %, 245 ↔ 245.000 millones…); las fechas
  de la fuente solo valen tal cual.
- Se aceptan formatos ES y EN («1.234,5», «1,234.5»). Los enteros de 0 a 10
  sin decimales («3 lentes», «2 escenarios») no se tratan como cifras.

Modo ``drop`` (defecto): la afirmación se descarta con el motivo. Modo
``mark``: se conserva marcada como «sin fuente» (motivo con prefijo ``mark:``).
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from typing import Any, Literal

from app.services.expert_team.experts import ExpertSpec, Validator, basic_citation_check
from app.services.expert_team.ledger import EvidenceLedger
from app.services.expert_team.models import Claim

MARK_PREFIX = "mark:"
_NUMBER = re.compile(r"(?<![\w.,])-?\d+(?:[.,]\d+)*")
_EVIDENCE_ID = re.compile(r"\bev-\d+\b")


def _readings(token: str) -> set[float]:
    """Todas las lecturas razonables de un número escrito (ES o EN)."""
    token = token.strip()
    out: set[float] = set()
    candidates = {token.replace(",", ""), token.replace(".", "").replace(",", ".")}
    if token.count(",") == 1 and "." not in token:
        candidates.add(token.replace(",", "."))
    if token.count(".") == 1 and "," not in token:
        candidates.add(token)
    for cand in candidates:
        try:
            out.add(float(cand))
        except ValueError:
            continue
    return out


def _numbers_in(value: Any) -> Iterable[float]:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, int | float):
        if math.isfinite(value):
            yield float(value)
    elif isinstance(value, str):
        for token in _NUMBER.findall(value):
            yield from _readings(token)
    elif isinstance(value, dict):
        for key, item in value.items():
            if str(key).lower() in {"id", "ids", "url", "filing", "accession_number", "date", "period", "ticker"} or (
                str(key).lower().endswith(("_id", "_ids", "_url"))
            ):
                continue
            yield from _numbers_in(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _numbers_in(item)


def _close(a: float, b: float, rel_tol: float) -> bool:
    """``a`` (escrito) frente a ``b`` (dato). El signo se escribe con palabras
    («cae un 5 %»): se compara en valor absoluto. Escalas: ratio↔% solo para
    ratios (|dato| ≤ 1,5 o |escrito| ≤ 1,5) y miles/millones/miles de millones."""
    a, b = abs(a), abs(b)
    if math.isclose(a, b, rel_tol=rel_tol, abs_tol=1e-9):
        return True
    if b <= 1.5 and math.isclose(a, b * 100, rel_tol=rel_tol):
        return True
    if a <= 1.5 and math.isclose(a * 100, b, rel_tol=rel_tol):
        return True
    return any(math.isclose(a, b * s, rel_tol=rel_tol) for s in (1e3, 1e6, 1e9, 1e-3, 1e-6, 1e-9))


def _is_trivial(token: str) -> bool:
    return token.isdigit() and int(token) <= 10


# El redondeo de importes no vale para fechas (2024 se parece a 2025 al 0,5 %)
# ni para IDs. El periodo contable y su año son una unidad, no dos bolsas de cifras.
_PERIOD = re.compile(
    r"(?<![\w$€])(?:(?P<q>Q[1-4]|[1-4]T)\s*)?"
    r"(?:(?P<basis>FY|CY|fiscal(?: year)?|ejercicio(?: fiscal)?|año fiscal|calendar year|año natural)\s*)?"
    r"(?P<year>(?:19|20)\d{2})(?:(?P<day>-\d{2}-\d{2})|\s*(?P<tail>Q[1-4]|[1-4]T))?(?!\w)",
    re.I,
)
_MONTHS = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)
_SPANISH_DATE = re.compile(r"\b(\d{1,2}) de (" + "|".join(_MONTHS) + r") de ((?:19|20)\d{2})\b", re.I)
_THIS_YEAR = re.compile(r"\b(?:este año|este ejercicio|año actual|this year|current year)\b", re.I)
_QUARTER = re.compile(r"\b(Q[1-4]|[1-4]T)\b", re.I)
_Q_RANGE = re.compile(r"\bQ([1-4])\s*[-–—/]\s*Q([1-4])\s+((?:19|20)\d{2})\b", re.I)
_RANGE = re.compile(r"\b(FY|CY)?((?:19|20)\d{2})\s*[-–—/]\s*(?:\1)?((?:19|20)?\d{2})\b(?!-\d)", re.I)


def _periods(text: str) -> tuple[set[str], str]:
    """Claves temporales explícitas y texto restante (solo este admite redondeos)."""
    keys: set[str] = set()

    def period(match: re.Match[str]) -> str:
        year = match["year"]
        quarter = match["q"] or match["tail"]
        basis = (match["basis"] or "").lower()
        if quarter:
            q = quarter.upper().removeprefix("Q").removesuffix("T")
            keys.add(f"Q{q}:{year}")
        elif match["day"]:
            keys.add(year + match["day"])
        elif basis:
            keys.add(("CY" if basis in {"cy", "calendar year", "año natural"} else "FY") + year)
        elif re.match(r"\s*(?:USD|EUR|millones|million|%|[$€])|[.,]\d", match.string[match.end():], re.I):
            return year  # importe, no año
        else:
            keys.add(year)
        return " "

    def span(match: re.Match[str]) -> str:
        basis, first, last = match.groups()
        if not basis and len(last) == 2 and int(last) <= 12 and "-" in match[0]:
            keys.add(f"{first}-{last}")
            return " "
        end = int(last if len(last) == 4 else first[:2] + last)
        start = int(first)
        keys.update((basis or "").upper() + str(y) for y in range(min(start, end), max(start, end) + 1))
        return " "

    def quarter_span(match: re.Match[str]) -> str:
        a, b = int(match[1]), int(match[2])
        keys.update(f"Q{q}:{match[3]}" for q in range(min(a, b), max(a, b) + 1))
        return " "

    text = _SPANISH_DATE.sub(
        lambda m: f"{m[3]}-{_MONTHS.index(m[2].lower()) + 1:02}-{int(m[1]):02}", text,
    )
    if _THIS_YEAR.search(text):
        from app.core.local_date import local_today

        keys.add(str(local_today().year))
        text = _THIS_YEAR.sub(" ", text)
    text = _PERIOD.sub(period, _RANGE.sub(span, _Q_RANGE.sub(quarter_span, text)))
    for q in _QUARTER.findall(text):
        keys.add("Q" + q.upper().removeprefix("Q").removesuffix("T"))
    return keys, _QUARTER.sub(" ", text)


def _available(text: str) -> set[str]:
    keys, _ = _periods(text)
    available = keys.copy()
    for key in keys:
        available.update(re.findall(r"(?:19|20)\d{2}|Q[1-4]", key))
    return available


def _source_periods(source: dict[str, Any]) -> set[str]:
    period = str(source.get("period") or "").strip()
    date = str(source.get("date") or "").strip()
    # financial_facts entrega tanto FY2025 como {period: FY, date: 2025}.
    # La fecha de publicación de un filing no sustituye al ejercicio informado.
    if re.fullmatch(r"FY|CY|Q[1-4]|[1-4]T", period, re.I) and re.fullmatch(r"\d{4}", date):
        period += " " + date
    return _available(period or date)


def _columns_supported(text: str, rows: list[tuple[set[str], list[float]]], tol: float) -> bool:
    """En tablas, una cifra de la columna anterior no acredita la siguiente."""
    columns: dict[int, list[float]] = {}
    for line in text.splitlines():
        if "|" not in line:
            columns.clear()
            continue
        cells = line.strip().strip("|").split("|")
        if not columns:
            for index, cell in enumerate(cells):
                keys, _ = _periods(cell)
                if keys:
                    columns[index] = [n for periods, values in rows if keys <= periods for n in values]
        else:
            for index, values in columns.items():
                if index >= len(cells):
                    return False
                for token in _NUMBER.findall(cells[index]):
                    if not any(_close(r, n, tol) for r in _readings(token) for n in values):
                        return False
    return True


# Only assertions that can be read as a single known reported observation.
# Do not infer metrics, currencies, computed growth or anonymous table headings.
_FINANCIAL_ALIASES = {
    "revenue": r"(?:net sales|sales|revenues?|ingresos|ventas(?: netas)?)",
    "net_income": r"(?:net income|net profits?|net loss(?:es)?|beneficios? netos?|resultados? netos?|pérdidas? netas?)",
    "operating_income": r"(?:operating (?:income|profit)|beneficios? operativos?|resultados? de explotación|ebit)",
    "free_cash_flow": r"(?:free cash flow|flujo de caja libre|fcf)",
    "gross_margin": r"(?:gross(?: profit)? margin|margen bruto)",
    "operating_margin": r"(?:operating margin|margen operativo)",
    "net_margin": r"(?:net(?: profit)? margin|margen neto)",
    "net_debt": r"(?:net debt|deuda neta)",
    "eps_diluted": r"(?:diluted (?:eps|earnings per share)|eps diluido|bpa diluido|beneficio diluido por acción)",
    "ebitda": r"(?:ebitda)",
}
_FINANCIAL_METRIC = re.compile(
    r"\b(?:" + "|".join(f"(?P<{metric}>{alias})" for metric, alias in _FINANCIAL_ALIASES.items()) + r")\b", re.I,
)
_LOSS = re.compile(r"(?:net loss(?:es)?|pérdidas? netas?)", re.I)
_CLAUSE_BREAK = re.compile(r"[;!?]|\.(?!\d)(?=\s|$)|,\s+|\s+(?:and|y|e|versus|vs\.?|frente a)\s+", re.I)
_CURRENCY = (
    r"USD\b|EUR\b|GBP\b|CAD\b|AUD\b|CHF\b|JPY\b|HKD\b|CNY\b|MXN\b|SEK\b|NOK\b|DKK\b"
    r"|US\$|CA\$|AU\$|HK\$|MX\$|[$€£]"
)
_CURRENCY_WORD = r"d[oó]lares?\b|dollars?\b|euros?\b|libra(?:s)?\b|pounds?\b|(?:shares|acciones)\b"
_PERCENT = r"%|percent\b|por ciento\b"
_CHANGE = re.compile(
    r"\b(?:increased|rose|grew|climbed|improved|decreased|fell|declined|dropped|contracted"
    r"|creció|aumentó|subió|mejoró|bajó|cayó|disminuyó|descendió|se redujo)\b", re.I,
)
_LEVEL = re.compile(r"\b(?:to|a|al|hasta)(?:\s+(?:el|un))?\s*$", re.I)
_SCALES = {
    "millardos": 1e9, "millardo": 1e9, "mil millones": 1e9, "miles de millones": 1e9,
    "billion": 1e9, "billions": 1e9, "billón": 1e12, "billones": 1e12,
    "millón": 1e6, "millones": 1e6, "million": 1e6, "millions": 1e6,
    "mil": 1e3, "thousand": 1e3, "thousands": 1e3,
}
_SCALE = r"\b(?:" + "|".join(k.replace(" ", r"\s+") for k in _SCALES) + r")\b"
_AMOUNT = re.compile(
    rf"(?<![\w.,])(?P<opening>\(\s*)?(?P<sign>(?:[-−+]|minus\b|menos\b)\s*)?"
    rf"(?:(?P<prefix>{_CURRENCY})\s*(?P<post_sign>[-−+]\s*)?)?"
    rf"(?P<number>\d+(?:[.,]\d+)*)(?!\w|[.,]\d)"
    rf"(?:\s*(?P<scale>{_SCALE}))?"
    rf"(?:\s*(?:de\s+)?(?P<unit>{_PERCENT}|{_CURRENCY}|{_CURRENCY_WORD}))?"
    r"(?:\s*(?P<per_share>/\s*(?:share|acción)\b|per share\b|por acción\b))?"
    r"(?P<closing>\s*\))?",
    re.I,
)
_UNIT_ALIASES = {
    "US$": "USD", "CA$": "CAD", "AU$": "AUD", "HK$": "HKD", "MX$": "MXN",
    "€": "EUR", "EURO": "EUR", "EUROS": "EUR", "£": "GBP", "LIBRA": "GBP",
    "LIBRAS": "GBP", "POUND": "GBP", "POUNDS": "GBP",
    "DÓLAR": "$", "DÓLARES": "$", "DOLLAR": "$", "DOLLARS": "$",
    "PERCENT": "%", "POR CIENTO": "%", "ACCIONES": "SHARES",
}
_DOLLAR_UNITS = {"USD", "CAD", "AUD", "HKD", "MXN", "NZD", "SGD"}


def _financial_readings(token: str) -> set[float]:
    """Accept unambiguous ES/EN and both readings of one 3-digit group."""
    if token.isdigit():
        return {float(token)}
    out: set[float] = set()
    for thousands, decimal in ((",", "."), (".", ",")):
        th, dec = re.escape(thousands), re.escape(decimal)
        if re.fullmatch(rf"(?:\d{{1,3}}(?:{th}\d{{3}})+|\d+)(?:{dec}\d+)?", token):
            out.add(float(token.replace(thousands, "").replace(decimal, ".")))
    return out


def _amount_supported(
    amount: re.Match[str], metric_label: str, unit: str, value: float, tolerance: float,
) -> bool:
    symbols = [s for s in (amount["prefix"], amount["unit"]) if s]
    units = {_UNIT_ALIASES.get(s.upper(), s.upper()) for s in symbols}
    if "$" in units and len(units) == 2 and units & _DOLLAR_UNITS:
        units.discard("$")
    if len(units) > 1:
        return False
    written_unit = next(iter(units), "")
    source_unit, _, basis = unit.upper().partition("/")
    if amount["per_share"] and basis != "SHARE":
        return False
    scale = _SCALES.get(" ".join((amount["scale"] or "").lower().split()), 1)
    if written_unit == "%":
        if source_unit in {"DECIMAL", "RATIO"}:
            scale /= 100
        elif source_unit not in {"%", "PERCENT"}:
            return False
    elif written_unit == "$":
        if source_unit not in _DOLLAR_UNITS:
            return False
    elif written_unit and written_unit != source_unit:
        return False
    sign = (amount["sign"] or amount["post_sign"] or "").strip().lower()
    negative = sign in {"-", "−", "minus", "menos"} or bool(amount["opening"] and amount["closing"])
    if _LOSS.fullmatch(metric_label):
        if sign == "+":
            return False
        negative = True
    multiplier = -scale if negative else scale
    return any(math.isclose(reading * multiplier, value, rel_tol=tolerance, abs_tol=1e-9)
               for reading in _financial_readings(amount["number"]))


def _financial_observations_supported(
    text: str, declared_metric: str | None, rows: list[tuple[set[str], dict[str, Any]]], tol: float,
) -> bool:
    """Bind recognizable reported figures to one row; no cross-row/lane substitution."""
    if not rows:
        return True
    hint = (declared_metric or "").strip().lower().replace(" ", "_")

    def supports(part: str, label: re.Match[str] | None = None, extra_periods: set[str] | None = None) -> bool:
        periods, figures = _periods(part)
        found = list(_FINANCIAL_METRIC.finditer(figures))
        if len(found) > 1:
            return True  # ambiguous prose, still checked by the existing numeric rule
        label = (found[0] if found else None) or label
        metric = label.lastgroup if label else hint
        amounts = list(_AMOUNT.finditer(figures))
        if not metric or metric not in _FINANCIAL_ALIASES or len(amounts) != 1:
            return True
        amount = amounts[0]
        if found and amount["unit"] and re.fullmatch(_PERCENT, amount["unit"], re.I):
            between = figures[found[0].end():amount.start()]
            if _CHANGE.search(between) and not _LEVEL.search(between):
                # "fell by 25%" is a variation, not evidence that the level was 25%.
                return False
        periods |= extra_periods or set()
        annual = bool(periods) and all(re.fullmatch(r"(?:19|20)\d{2}", p) for p in periods)
        for row_periods, row in rows:
            if not periods <= row_periods or (annual and any(re.match(r"Q[1-4]|\d{4}-", p) for p in row_periods)):
                continue
            value = row["values"].get(metric)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and _amount_supported(
                amount, label[0] if label else "", str(row["units"].get(metric) or ""), value, tol,
            ):
                return True
        return False

    columns: dict[int, set[str]] = {}
    for line in text.splitlines():
        if "|" in line:
            cells = line.strip().strip("|").split("|")
            if not columns:
                columns = {index: periods for index, cell in enumerate(cells)
                           if index and (periods := _periods(cell)[0])}
            elif label := _FINANCIAL_METRIC.search(cells[0]):
                for index, periods in columns.items():
                    if index < len(cells) and not supports(cells[index], label, periods):
                        return False
            continue
        columns.clear()
        label = None
        for part in _CLAUSE_BREAK.split(line):
            found = list(_FINANCIAL_METRIC.finditer(part))
            # «Ingresos de 100 en FY2024 y 130 en FY2025»: the period-only
            # second clause still refers to the same metric. Don't carry it
            # into another unrelated clause.
            if not supports(part, label if _periods(part)[0] else None):
                return False
            label = found[0] if len(found) == 1 else label if not found else None
    return True


def figures_supported(text: str, source: Any, rel_tol: float = 0.005) -> bool:
    """Cada cifra escrita en ``text`` (salvo enteros 0–10 e ids ev-N) aparece en
    ``source`` (texto o datos), con la misma tolerancia y escalas que una afirmación."""
    keys, figures = _periods(_EVIDENCE_ID.sub(" ", text))
    if keys and not keys <= _available(str(source)):
        return False
    known = list(_numbers_in(_periods(source)[1] if isinstance(source, str) else source))
    for token in _NUMBER.findall(figures):
        if _is_trivial(token):
            continue
        if not any(_close(r, k, rel_tol) for r in _readings(token) for k in known):
            return False
    return True


def citation_validator(*, mode: Literal["drop", "mark"] = "drop", rel_tol: float = 0.005) -> Validator:
    def validate(claim: Claim, ledger: EvidenceLedger, spec: ExpertSpec) -> str:
        reason = basic_citation_check(claim, ledger, spec)
        if not reason and any(cid not in claim.citations for cid in _EVIDENCE_ID.findall(claim.text)):
            reason = "unknown_citation"
        if not reason:
            keys, figures = _periods(_EVIDENCE_ID.sub(" ", claim.text))
            rows: list[tuple[set[str], list[float]]] = []
            financial: list[tuple[set[str], dict[str, Any]]] = []
            for cid in claim.citations:
                evidence = ledger.get(cid)
                if evidence is not None:
                    periods = _source_periods(dict(evidence.source))
                    rows.append((periods, list(_numbers_in(evidence.data))))
                    if (evidence.source.get("table") == "financial_facts" and isinstance(evidence.data, dict)
                            and isinstance(evidence.data.get("values"), dict)
                            and isinstance(evidence.data.get("units"), dict)):
                        financial.append((periods, evidence.data))
            if not keys <= set().union(*(periods for periods, _ in rows)) or (
                "|" in claim.text and keys and not _columns_supported(claim.text, rows, rel_tol)
            ):
                reason = "period_not_in_evidence"
            # Una referencia única liga además el importe a ese periodo, incluso si se citaron varios.
            data_numbers = [n for periods, values in rows if len(keys) != 1 or keys <= periods for n in values]
            # La lista estructurada puede incluir las fechas que ya se comprobaron.
            # En el texto restante, en cambio, una fecha no puede respaldar un importe.
            calendar = {float(part) for key in keys for part in re.findall(r"\d+", key)}
            wanted: list[set[float]] = [{n} for n in claim.numbers if n not in calendar]
            wanted += [_readings(t) for t in _NUMBER.findall(figures) if not _is_trivial(t)]
            for readings in wanted:
                if not any(_close(r, k, rel_tol) for r in readings for k in data_numbers):
                    reason = "number_not_in_evidence"
                    break
            if not reason and not _financial_observations_supported(
                _EVIDENCE_ID.sub(" ", claim.text), claim.metric, financial, rel_tol,
            ):
                reason = "financial_observation_mismatch"
        if reason and mode == "mark":
            return MARK_PREFIX + reason
        return reason

    return validate
