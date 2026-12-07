"""Retribucion del CEO y media de los demas NEOs, leida de las etiquetas XBRL ``ecd:`` del DEF 14A.

Servicio PURO: recibe el HTML (iXBRL) del DEF 14A y devuelve hechos literales,
sin red ni base de datos. La tabla "Pay versus Performance" es obligatoria y va
etiquetada (taxonomia ``ecd``), asi que no se interpreta texto libre.

Contrato (todo declarado, nada inventado):
- Solo se leen ``ecd:PeoTotalCompAmt`` (total CEO/PEO) y
  ``ecd:NonPeoNeoAvgTotalCompAmt`` (media del resto de NEOs).
- El periodo sale del contexto XBRL (``startDate``/``endDate``), NUNCA del id del
  contexto (los ids no son semanticos). Un hecho sin periodo de ~1 año
  (``MIN_DAYS``..``MAX_DAYS``) o sin contexto se descarta con motivo.
- Un contexto con una dimension distinta de ``ecd:IndividualAxis`` se descarta:
  no sabemos que significa. Con ``IndividualAxis`` el hecho es de esa persona
  (varios CEO en un mismo año), y se conserva su miembro tal cual.
- Moneda explicita: se resuelve la unidad en ``xbrli:unit`` (``iso4217:XXX``);
  sin unidad resoluble el hecho se descarta. Nunca se mezclan monedas.
- Escala (``scale``) y signo (``sign="-"``) se aplican; valor no numerico se descarta.
- Hechos repetidos con el mismo valor se unifican; con valores distintos para la
  misma clave se descartan los dos (``valor_contradictorio``): no se elige uno.
- Un hecho sin persona identico al de una persona (mismo valor y periodo) se
  fusiona con este; si difiere, se conservan ambos.
- Sin hechos validos: ``gap`` con el motivo (``sin_etiquetas_ecd``,
  ``sin_hechos_validos``). Nunca se calcula un ratio entre emisores.
- ``peo_names`` son los textos literales de ``ecd:PeoName``, SIN asignar a un año.
"""

from __future__ import annotations

import html as _html
import re
from dataclasses import dataclass, field
from datetime import date

MIN_DAYS = 330
MAX_DAYS = 400

TAG_PEO = "ecd:PeoTotalCompAmt"
TAG_NEO = "ecd:NonPeoNeoAvgTotalCompAmt"
_TAGS = {TAG_PEO: "ceo_total", TAG_NEO: "neo_avg_total"}

_CONTEXT = re.compile(r"<xbrli:context\b[^>]*\bid=\"([^\"]+)\"[^>]*>(.*?)</xbrli:context>", re.S)
_UNIT = re.compile(r"<xbrli:unit\b[^>]*\bid=\"([^\"]+)\"[^>]*>(.*?)</xbrli:unit>", re.S)
_MEASURE = re.compile(r"<xbrli:measure>\s*([^<\s]+)\s*</xbrli:measure>")
_START = re.compile(r"<xbrli:startDate>\s*(\d{4}-\d{2}-\d{2})\s*</xbrli:startDate>")
_END = re.compile(r"<xbrli:endDate>\s*(\d{4}-\d{2}-\d{2})\s*</xbrli:endDate>")
_MEMBER = re.compile(r"<xbrldi:explicitMember\b[^>]*dimension=\"([^\"]+)\"[^>]*>\s*([^<\s]+)\s*<")
_TYPED = re.compile(r"<xbrldi:typedMember\b")
_FACT = re.compile(r"<ix:nonFraction\b([^>]*)>(.*?)</ix:nonFraction>", re.S)
_NAME_FACT = re.compile(r"<ix:nonNumeric\b([^>]*)>(.*?)</ix:nonNumeric>", re.S)
_TAGS_RE = re.compile(r"<[^>]+>")
_ATTR = re.compile(r"([\w:.-]+)=\"([^\"]*)\"")

INDIVIDUAL_AXIS = "ecd:IndividualAxis"


@dataclass(frozen=True)
class PayFact:
    metric: str  # ceo_total | neo_avg_total
    period_start: date
    period_end: date
    value: float
    currency: str  # codigo ISO 4217 leido de la unidad
    person_member: str | None  # miembro de IndividualAxis, literal; None si no hay


@dataclass
class ProxyPayResult:
    facts: list[PayFact] = field(default_factory=list)
    peo_names: list[str] = field(default_factory=list)
    discarded: dict[str, int] = field(default_factory=dict)
    gap: str | None = None
    source_url: str | None = None


def _attrs(raw: str) -> dict[str, str]:
    return dict(_ATTR.findall(raw))


def _contexts(doc: str) -> dict[str, tuple[date, date, list[tuple[str, str]], bool] | None]:
    out: dict[str, tuple[date, date, list[tuple[str, str]], bool] | None] = {}
    for cid, body in _CONTEXT.findall(doc):
        s, e = _START.search(body), _END.search(body)
        if not s or not e:
            out[cid] = None
            continue
        try:
            start, end = date.fromisoformat(s.group(1)), date.fromisoformat(e.group(1))
        except ValueError:
            out[cid] = None
            continue
        out[cid] = (start, end, _MEMBER.findall(body), bool(_TYPED.search(body)))
    return out


def _units(doc: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for uid, body in _UNIT.findall(doc):
        measures = _MEASURE.findall(body)
        if len(measures) == 1 and measures[0].lower().startswith("iso4217:"):
            out[uid] = measures[0].split(":", 1)[1].upper()
    return out


def _number(text: str, attrs: dict[str, str]) -> float | None:
    clean = _html.unescape(_TAGS_RE.sub("", text)).strip().replace(",", "").replace("$", "")
    clean = clean.replace("\xa0", "").replace(" ", "")
    if not clean or not re.fullmatch(r"\d+(?:\.\d+)?", clean):
        return None
    value = float(clean)
    try:
        scale = int(attrs.get("scale", "0") or 0)
    except ValueError:
        return None
    value *= 10**scale
    return -value if attrs.get("sign") == "-" else value


def parse_proxy_pay(doc: str, *, source_url: str | None = None) -> ProxyPayResult:
    """Extrae los hechos de pago del DEF 14A. Ver el docstring del modulo."""
    res = ProxyPayResult(source_url=source_url)

    def drop(reason: str) -> None:
        res.discarded[reason] = res.discarded.get(reason, 0) + 1

    contexts, units = _contexts(doc), _units(doc)
    seen: dict[tuple, set[float]] = {}
    tagged = 0
    for raw_attrs, inner in _FACT.findall(doc):
        attrs = _attrs(raw_attrs)
        metric = _TAGS.get(attrs.get("name", ""))
        if metric is None:
            continue
        tagged += 1
        if attrs.get("xsi:nil") == "true":
            drop("nil")
            continue
        ctx = contexts.get(attrs.get("contextRef", ""))
        if ctx is None:
            drop("sin_contexto_o_periodo")
            continue
        start, end, members, typed = ctx
        days = (end - start).days
        if not MIN_DAYS <= days <= MAX_DAYS:
            drop("periodo_no_anual")
            continue
        person: str | None = None
        other_dim = typed
        for dim, member in members:
            if dim == INDIVIDUAL_AXIS and person is None:
                person = member
            else:
                other_dim = True
        if other_dim:
            drop("dimension_desconocida")
            continue
        currency = units.get(attrs.get("unitRef", ""))
        if currency is None:
            drop("sin_unidad_iso4217")
            continue
        value = _number(inner, attrs)
        if value is None:
            drop("valor_no_numerico")
            continue
        seen.setdefault((metric, start, end, currency, person), set()).add(value)

    for key in sorted(seen, key=lambda k: (k[0], k[2], k[4] or "")):
        values = seen[key]
        if len(values) > 1:
            drop("valor_contradictorio")
            continue
        metric, start, end, currency, person = key
        res.facts.append(PayFact(metric, start, end, next(iter(values)), currency, person))

    # Un hecho sin persona que repite exactamente el de una persona (mismo
    # metrico, periodo, moneda y valor) es el mismo dato: se queda el que dice
    # de quien es. Si difiere, los dos se conservan (no se elige uno).
    named = {
        (f.metric, f.period_start, f.period_end, f.currency, f.value)
        for f in res.facts
        if f.person_member is not None
    }
    res.facts = [
        f
        for f in res.facts
        if f.person_member is not None
        or (f.metric, f.period_start, f.period_end, f.currency, f.value) not in named
    ]

    names: list[str] = []
    for raw_attrs, inner in _NAME_FACT.findall(doc):
        if _attrs(raw_attrs).get("name") == "ecd:PeoName":
            text = re.sub(r"\s+", " ", _html.unescape(_TAGS_RE.sub("", inner))).strip()
            if text and text not in names:
                names.append(text)
    res.peo_names = names

    if tagged == 0:
        res.gap = "sin_etiquetas_ecd"
    elif not res.facts:
        res.gap = "sin_hechos_validos"
    return res
