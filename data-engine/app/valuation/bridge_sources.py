"""Resolutor multi-fuente de las piezas criticas del puente de valoracion.

Regla del propietario (Nico, 3-nov-2026): «asegurate bien antes de decir que
tienen 0 deuda y cosas asi, busca en mas fuentes». Para deuda total, deuda
neta, caja y acciones diluidas:

- Nunca se acepta un 0 (ni una ausencia) de UNA sola fuente: un cero solo
  vale si dos fuentes independientes coinciden en ~0.
- Con dos o mas fuentes que coinciden (tolerancia por metrica de
  ``app.services.source_contrast``) el dato queda ``confirmado`` y cita ambas.
- Si discrepan, manda la presentacion OFICIAL mas reciente (SEC/ESEF/CNMV) y
  la discrepancia queda en la traza; sin oficial, la mas reciente y marcada.
  La cifra elegida no se toca ni se promedia: queda ``en_revision`` en el
  bloque ``contraste`` (con observacion, vintage y procedencia de cada
  fuente y payload de alerta) aunque otro testigo coincida.
- Con una sola fuente no oficial se usa, marcada «una sola fuente, no oficial».

Es un modulo puro: recibe hechos ya filtrados (cuarentena, corte filed) y
devuelve la eleccion con su procedencia; el snapshot decide cuando usarla.
La comparacion en si vive en ``app.services.source_contrast`` (pieza
generica reutilizable: FX, spot, macro); aqui solo se elige la primaria.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from app.models import FinancialFact
from app.services import source_contrast as sc

CRITICAL_INPUTS: tuple[str, ...] = ("total_debt", "net_debt", "cash_and_equivalents", "shares_diluted")
PRIMARY_SOURCES: frozenset[str] = frozenset({"SEC", "ESEF", "CNMV"})
# Tolerancia historica de acuerdo; la vigente por metrica vive en
# source_contrast.TOLERANCES (mismo 10 % para fundamentales).
AGREEMENT_TOLERANCE = 0.10
# Ventana del modo relajado: un balance de hasta ~15 meses antes del ancla
# (p. ej. cierre anual frente a un ancla trimestral posterior).
MAX_STALENESS_DAYS = 460

_SOURCE_LABELS = {
    "SEC": "SEC (10-K/10-Q)",
    "ESEF": "cuentas anuales ESEF",
    "CNMV": "CNMV",
    "FMP": "Financial Modeling Prep (no oficial)",
    "YAHOO_FUNDAMENTALS": "Yahoo Finance (no oficial)",
}
_PERIOD_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


def source_label(source_type: str | None) -> str:
    key = (source_type or "").strip()
    return _SOURCE_LABELS.get(key, key or "fuente desconocida")


def _source_key(fact: FinancialFact) -> str:
    raw = (getattr(fact, "source_type", None) or "").strip()
    upper = raw.upper()
    if upper.startswith("SEC"):
        return "SEC"
    if upper.startswith("FMP"):
        return "FMP"
    return upper or "DESCONOCIDA"


def _period_end(fact: FinancialFact) -> date | None:
    match = _PERIOD_DATE.match(str(getattr(fact, "period", "") or ""))
    if match:
        try:
            return date.fromisoformat(match.group(1))
        except ValueError:
            return None
    year = getattr(fact, "fiscal_year", None)
    return date(int(year), 12, 31) if year else None


def _finite(fact: FinancialFact) -> float | None:
    try:
        value = float(fact.value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def values_agree(a: float, b: float, *, scale: float | None = None) -> bool:
    """Coinciden si la diferencia cabe en la tolerancia relativa historica.

    ``scale`` (p. ej. la deuda bruta) evita que una deuda neta cercana a cero
    convierta diferencias pequenas en discrepancias del 300 %. La comparacion
    con tolerancia por metrica la hace ``source_contrast.compare`` en
    ``resolve``; esto queda como atajo compatible.
    """
    reference = max(abs(a), abs(b), abs(scale or 0.0))
    if reference == 0:
        return True
    return abs(a - b) <= AGREEMENT_TOLERANCE * reference


@dataclass
class Candidate:
    source: str
    value: float
    period: str | None
    period_end: date | None
    fact: Any
    # Registro de observacion para el contraste: se rellena del hecho en
    # __post_init__ si el caller no lo pasa (vintage = filed del filing o,
    # en su defecto, cuando se guardo la fila; procedencia = accession).
    unit: str | None = None
    vintage: str | None = None
    procedencia: str = ""
    entity: str = ""

    def __post_init__(self) -> None:
        fact = self.fact
        if self.unit is None:
            self.unit = getattr(fact, "unit", None)
        if self.vintage is None:
            filed = getattr(fact, "filed", None)
            created = getattr(fact, "created_at", None)
            stamp = filed or created
            self.vintage = stamp.isoformat() if hasattr(stamp, "isoformat") else None
        if not self.procedencia:
            accession = getattr(fact, "accession_number", None)
            self.procedencia = (
                f"{source_label(self.source)}, accession {accession}"
                if accession
                else source_label(self.source)
            )
        if not self.entity:
            company_id = getattr(fact, "company_id", None)
            self.entity = str(company_id) if company_id is not None else ""

    def observation(self, metric: str) -> sc.Observation:
        return sc.Observation(
            metric=metric,
            source=self.source,
            value=Decimal(str(self.value)),
            entity=self.entity,
            unit=self.unit,
            fecha_dato=self.period_end,
            vintage=self.vintage,
            procedencia=self.procedencia,
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "source_label": source_label(self.source),
            "value": self.value,
            "period": self.period,
            "fact_id": getattr(self.fact, "id", None),
            "unit": self.unit,
            "vintage": self.vintage,
            "procedencia": self.procedencia,
        }


@dataclass
class ResolvedInput:
    metric: str
    chosen: Candidate
    status: str  # confirmed | single_source | discrepancy | primary_only
    candidates: list[Candidate] = field(default_factory=list)
    note: str = ""
    # Bloque de contraste generico (source_contrast): estado en_revision /
    # confirmado, observacion de cada fuente y payload de alerta si discrepan.
    contraste: dict[str, Any] | None = None

    @property
    def official(self) -> bool:
        return self.chosen.source in PRIMARY_SOURCES

    @property
    def en_revision(self) -> bool:
        return bool(self.contraste and self.contraste.get("en_revision"))

    def as_dict(self) -> dict[str, Any]:
        return {
            "metric": self.metric,
            "value": self.chosen.value,
            "period": self.chosen.period,
            "source": self.chosen.source,
            "source_label": source_label(self.chosen.source),
            "official": self.official,
            "status": self.status,
            "en_revision": self.en_revision,
            "note": self.note,
            "sources": [c.as_dict() for c in self.candidates],
            **({"contraste": self.contraste} if self.contraste else {}),
        }


def newest_per_source(
    facts: list[FinancialFact], *, not_after: date | None = None, not_before: date | None = None
) -> list[Candidate]:
    """El hecho mas reciente de cada fuente (dentro de la ventana, si la hay)."""
    best: dict[str, Candidate] = {}
    for fact in facts:
        value = _finite(fact)
        if value is None:
            continue
        end = _period_end(fact)
        if not_after is not None and end is not None and end > not_after:
            continue
        if not_before is not None and (end is None or end < not_before):
            continue
        source = _source_key(fact)
        current = best.get(source)
        if current is None or (end or date.min) > (current.period_end or date.min):
            best[source] = Candidate(source, value, getattr(fact, "period", None), end, fact)
    return sorted(best.values(), key=lambda c: (c.period_end or date.min), reverse=True)


def resolve(
    metric: str, candidates: list[Candidate], *, scale: float | None = None
) -> ResolvedInput | None:
    """Aplica la regla de fuentes; None si no hay nada aceptable."""
    if not candidates:
        return None
    primaries = [c for c in candidates if c.source in PRIMARY_SOURCES]
    chosen = (primaries or candidates)[0]  # ya vienen del mas reciente al mas antiguo
    others = [c for c in candidates if c is not chosen]
    # Contraste generico: la elegida es la primaria y no se toca; los demas
    # son testigos con su observacion (valor, fecha, vintage, procedencia).
    # La ventana de fechas es la del puente: cierres cercanos comparan.
    contraste = sc.compare(
        chosen.observation(metric),
        [c.observation(metric) for c in others],
        escala=scale,
        tolerancia_fecha_dias=MAX_STALENESS_DAYS,
    )
    bloque = contraste.as_dict() if others else None
    is_zero = abs(chosen.value) < 1e-9
    if is_zero and not contraste.acordes:
        # Un cero de una sola fuente no es un dato: puede ser un hueco de mapeo.
        return None
    if contraste.en_revision:
        # Aunque otro testigo coincida, la discrepancia no se tapa: se
        # muestra la primaria marcada en revision, con su alerta.
        detail = "; ".join(
            f"{source_label(t.observacion.source)} {float(t.observacion.value):,.0f} "
            f"({t.observacion.fecha_dato})"
            for t in contraste.discrepantes
        )
        rule = "manda la presentación oficial más reciente" if primaries else "se usa la más reciente"
        return ResolvedInput(
            metric,
            chosen,
            "discrepancy",
            candidates,
            f"discrepancia entre fuentes, en revisión ({rule}): "
            f"{source_label(chosen.source)} {chosen.value:,.0f} ({chosen.period}) "
            f"frente a {detail}",
            bloque,
        )
    if contraste.acordes:
        acordes = {t.observacion.source for t in contraste.acordes}
        names = ", ".join(
            source_label(c.source)
            for c in [chosen, *[o for o in others if o.source in acordes]]
        )
        return ResolvedInput(
            metric, chosen, "confirmed", candidates, f"confirmado por {names}", bloque
        )
    if others:
        # Hay testigos pero ninguno comparable (otra unidad, fecha fuera de
        # ventana): no confirman ni discrepan; se dice, no se finge contraste.
        motivos = "; ".join(sorted({t.motivo for t in contraste.testigos if t.motivo}))
        estado = "primary_only" if chosen.source in PRIMARY_SOURCES else "single_source"
        return ResolvedInput(
            metric,
            chosen,
            estado,
            candidates,
            f"sin contraste comparable ({motivos}): se usa {source_label(chosen.source)}",
            bloque,
        )
    if chosen.source in PRIMARY_SOURCES:
        return ResolvedInput(metric, chosen, "primary_only", candidates, f"fuente oficial: {source_label(chosen.source)}")
    return ResolvedInput(
        metric, chosen, "single_source", candidates,
        f"una sola fuente, no oficial ({source_label(chosen.source)})",
    )
