"""Contraste genérico entre fuentes: misma métrica, varios testigos.

Diseño (orden de Nicolás 2026-12-12, plan de APIs gratuitas): cuantas más
fuentes mejor para contrastar y detectar errores. Reglas:

- Cada fuente aporta una ``Observation`` con valor, fecha del dato, vintage
  (cuándo se publicó/leyó esa versión) y procedencia propias. Nada se
  promedia en silencio: la cifra primaria se muestra tal cual y este módulo
  nunca la toca ni elige otra.
- Si un testigo independiente y comparable se aleja de la primaria más que
  la tolerancia de la métrica, el estado es ``en_revision`` y se genera el
  payload de alerta (fingerprint determinista, listo para persistir con
  ``persistir_alerta`` tras flag apagado por defecto).
- Un espejo no es un testigo: si la segunda fuente republica a la primera
  (p. ej. BdE republicando el fixing del BCE), se declara ``espejo_de`` y el
  resultado es ``sin_contraste_independiente``, nunca ``confirmado``.
- Testigo con otra unidad, fecha fuera de la ventana permitida o valor no
  finito: ``no_comparable`` con motivo; no cuenta como acuerdo ni como
  discrepancia.

Es un módulo puro (sin red ni BD en ``compare``): quien consume el dato
decide dónde se ve el estado. Primer consumidor:
``app.valuation.bridge_sources`` (fundamentales SEC/ESEF/CNMV frente a
Yahoo/FMP). Antes de esto el contraste vivía ad-hoc en cada sitio
(valoración, cripto Kraken/Coinbase, fechas Yahoo/NASDAQ, coste IBKR) sin
registro de observación, sin tolerancia por métrica y sin estado común.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

# Persistir alertas de discrepancia es comportamiento nuevo: apagado por
# defecto. Sin el flag, la discrepancia se ve donde se consume el dato
# (estado en_revision + payload de alerta en la respuesta), pero no se crea
# ninguna fila ResearchAlert ni se toca la red.
ALERTS_ENV = "GERARAI_SOURCE_CONTRAST_ALERTS"

ESTADO_CONFIRMADO = "confirmado"
ESTADO_EN_REVISION = "en_revision"
ESTADO_SIN_CONTRASTE = "sin_contraste"
ESTADO_SIN_CONTRASTE_INDEPENDIENTE = "sin_contraste_independiente"
ESTADO_NO_COMPARABLE = "no_comparable"


@dataclass(frozen=True)
class Tolerance:
    """Tolerancia de acuerdo: ``|a-b| <= abs_floor + rel * max(|a|, |b|, escala)``."""

    rel: Decimal
    abs_floor: Decimal = Decimal("0")


# Tolerancia por métrica. Las de fundamentales conservan el 10 % que ya
# aplicaba bridge_sources (AGREEMENT_TOLERANCE): cambiar el listón es otra
# decisión, con datos. FX oficial y spot son fixings/precios del mismo
# instante: un 0,1 % / 1 % ya es discrepancia real, no redondeo.
TOLERANCES: dict[str, Tolerance] = {
    "total_debt": Tolerance(Decimal("0.10")),
    "cash_and_equivalents": Tolerance(Decimal("0.10")),
    "net_debt": Tolerance(Decimal("0.10")),
    "free_cash_flow": Tolerance(Decimal("0.10")),
    "shares_diluted": Tolerance(Decimal("0.10")),
    "fx_rate": Tolerance(Decimal("0.001")),
    "precio_spot": Tolerance(Decimal("0.01")),
}
DEFAULT_TOLERANCE = Tolerance(Decimal("0.02"))


def tolerance_for(metric: str) -> Tolerance:
    return TOLERANCES.get(metric, DEFAULT_TOLERANCE)


@dataclass(frozen=True)
class Observation:
    """Lo que una fuente dice de una métrica, con su procedencia y vintage."""

    metric: str
    source: str
    value: Decimal
    entity: str = ""  # ticker, company_id, par de divisas... lo que identifique el dato
    unit: str | None = None
    fecha_dato: date | None = None  # fecha a la que se refiere el valor (cierre, fixing)
    vintage: str | None = None  # ISO: cuándo se publicó/leyó esta versión (filed, lectura)
    procedencia: str = ""  # etiqueta auditable: accession, URL, documento
    espejo_de: str | None = None  # fuente a la que republica, si no es independiente

    def as_dict(self) -> dict[str, Any]:
        return {
            "metric": self.metric,
            "entity": self.entity,
            "source": self.source,
            "value": str(self.value),
            "unit": self.unit,
            "fecha_dato": self.fecha_dato.isoformat() if self.fecha_dato else None,
            "vintage": self.vintage,
            "procedencia": self.procedencia,
            "espejo_de": self.espejo_de,
        }


@dataclass(frozen=True)
class WitnessCheck:
    """Resultado de contrastar un testigo contra la primaria."""

    observacion: Observation
    comparable: bool
    dentro_de_tolerancia: bool | None  # None si no comparable
    diferencia_rel: Decimal | None
    motivo: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            **self.observacion.as_dict(),
            "comparable": self.comparable,
            "dentro_de_tolerancia": self.dentro_de_tolerancia,
            "diferencia_rel": str(self.diferencia_rel) if self.diferencia_rel is not None else None,
            "motivo": self.motivo,
        }


@dataclass(frozen=True)
class ContrastResult:
    estado: str
    primaria: Observation
    testigos: list[WitnessCheck] = field(default_factory=list)
    tolerancia: Tolerance = DEFAULT_TOLERANCE

    @property
    def en_revision(self) -> bool:
        return self.estado == ESTADO_EN_REVISION

    @property
    def discrepantes(self) -> list[WitnessCheck]:
        return [t for t in self.testigos if t.comparable and t.dentro_de_tolerancia is False]

    @property
    def acordes(self) -> list[WitnessCheck]:
        return [t for t in self.testigos if t.comparable and t.dentro_de_tolerancia]

    def alerta(self) -> dict[str, Any] | None:
        """Payload de alerta si hay discrepancia; None en cualquier otro estado.

        Fingerprint determinista por métrica/entidad/valores/fecha: la misma
        discrepancia vista en cada valoración es UNA alerta (dedup de
        ``insert_alert_once``), y si un valor cambia nace otra.
        """
        if not self.en_revision:
            return None
        p = self.primaria
        detalle = "; ".join(
            f"{t.observacion.source} {t.observacion.value} "
            f"(diferencia {t.diferencia_rel:.2%} frente a {p.source})"
            for t in self.discrepantes
            if t.diferencia_rel is not None
        )
        semilla = "|".join(
            [
                p.metric,
                p.entity,
                p.source,
                str(p.value),
                p.fecha_dato.isoformat() if p.fecha_dato else "",
                *(
                    f"{t.observacion.source}={t.observacion.value}"
                    for t in sorted(self.discrepantes, key=lambda t: t.observacion.source)
                ),
            ]
        )
        fingerprint = "contraste:" + hashlib.sha256(semilla.encode()).hexdigest()[:40]
        return {
            "fingerprint": fingerprint,
            "alert_type": "contraste_fuentes",
            "severity": "warning",
            "title": f"Discrepancia entre fuentes en {p.metric}"[:300],
            "message": (
                f"{p.metric} en revisión: se muestra {p.source} {p.value}"
                f"{' ' + p.unit if p.unit else ''} y discrepa {detalle}. "
                "No se ha promediado ni sustituido la cifra primaria."
            ),
            "metadata": {"contraste": self.as_dict(include_alerta=False)},
        }

    def as_dict(self, *, include_alerta: bool = True) -> dict[str, Any]:
        return {
            "estado": self.estado,
            "en_revision": self.en_revision,
            "primaria": self.primaria.as_dict(),
            "testigos": [t.as_dict() for t in self.testigos],
            "tolerancia": {
                "rel": str(self.tolerancia.rel),
                "abs_floor": str(self.tolerancia.abs_floor),
            },
            "alerta": self.alerta() if include_alerta else None,
        }


def _decimal(value: object) -> Decimal | None:
    try:
        out = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return out if out.is_finite() else None


def compare(
    primaria: Observation,
    testigos: list[Observation],
    *,
    tolerancia: Tolerance | None = None,
    escala: Decimal | float | None = None,
    tolerancia_fecha_dias: int = 0,
) -> ContrastResult:
    """Contrasta la primaria con sus testigos sin tocar ninguna cifra.

    ``escala`` (p. ej. la deuda bruta para la deuda neta) evita que un valor
    cercano a cero convierta diferencias pequeñas en discrepancias enormes.
    ``tolerancia_fecha_dias`` permite testigos de cierres cercanos (el puente
    de valoración cruza balances de hasta ~15 meses); por defecto, misma
    fecha o no comparable.
    """
    tol = tolerancia or tolerance_for(primaria.metric)
    escala_dec = _decimal(escala) if escala is not None else None
    checks: list[WitnessCheck] = []
    for testigo in testigos:
        if testigo.source == primaria.source or testigo.espejo_de == primaria.source:
            checks.append(
                WitnessCheck(
                    testigo, False, None, None,
                    "espejo o misma fuente que la primaria: no es un testigo independiente",
                )
            )
            continue
        if (
            primaria.unit
            and testigo.unit
            and primaria.unit.strip().upper() != testigo.unit.strip().upper()
        ):
            checks.append(
                WitnessCheck(
                    testigo, False, None, None,
                    f"unidad distinta ({testigo.unit} frente a {primaria.unit})",
                )
            )
            continue
        if (
            primaria.fecha_dato
            and testigo.fecha_dato
            and abs((testigo.fecha_dato - primaria.fecha_dato).days) > tolerancia_fecha_dias
        ):
            checks.append(
                WitnessCheck(
                    testigo, False, None, None,
                    f"fecha distinta ({testigo.fecha_dato} frente a {primaria.fecha_dato})",
                )
            )
            continue
        valor = _decimal(testigo.value)
        base = _decimal(primaria.value)
        if valor is None or base is None:
            checks.append(WitnessCheck(testigo, False, None, None, "valor no finito"))
            continue
        denominador = max(abs(base), abs(valor), abs(escala_dec or Decimal("0")))
        diferencia = abs(valor - base)
        diferencia_rel = diferencia / denominador if denominador else Decimal("0")
        dentro = diferencia <= tol.abs_floor + tol.rel * denominador
        checks.append(WitnessCheck(testigo, True, dentro, diferencia_rel))

    resultado = ContrastResult(ESTADO_SIN_CONTRASTE, primaria, checks, tol)
    if resultado.discrepantes:
        # Aunque otro testigo coincida: una discrepancia sobre tolerancia no
        # se tapa con un acuerdo. Se muestra la primaria, en revisión.
        estado = ESTADO_EN_REVISION
    elif resultado.acordes:
        estado = ESTADO_CONFIRMADO
    elif not testigos:
        estado = ESTADO_SIN_CONTRASTE
    elif all(t.motivo.startswith("espejo") for t in checks):
        estado = ESTADO_SIN_CONTRASTE_INDEPENDIENTE
    else:
        estado = ESTADO_NO_COMPARABLE
    return ContrastResult(estado, primaria, checks, tol)


def alertas_activadas() -> bool:
    """Flag de persistencia de alertas de contraste (apagado por defecto)."""
    return os.getenv(ALERTS_ENV, "").strip() == "1"


def persistir_alerta(
    db: Any,
    *,
    tenant_id: Any,
    company_id: int | None,
    resultado: ContrastResult,
) -> bool:
    """Graba la alerta de discrepancia una sola vez, si el flag está activo.

    Sin flag (defecto) o sin discrepancia: no toca la BD y devuelve False.
    No commitea: el caller decide la transacción (nunca commitear en el
    camino de lectura de una valoración).
    """
    alerta = resultado.alerta()
    if alerta is None or not alertas_activadas() or tenant_id is None:
        return False
    from app.models import ResearchAlert
    from app.services.in_app_alerts import insert_alert_once

    return insert_alert_once(
        db,
        ResearchAlert(
            tenant_id=tenant_id,
            company_id=company_id,
            severity=alerta["severity"],
            status="open",
            alert_type=alerta["alert_type"],
            title=alerta["title"],
            message=alerta["message"],
            fingerprint=alerta["fingerprint"],
            channels=["in_app"],
            metadata_=alerta["metadata"],
        ),
    )


__all__ = [
    "ALERTS_ENV",
    "DEFAULT_TOLERANCE",
    "ESTADO_CONFIRMADO",
    "ESTADO_EN_REVISION",
    "ESTADO_NO_COMPARABLE",
    "ESTADO_SIN_CONTRASTE",
    "ESTADO_SIN_CONTRASTE_INDEPENDIENTE",
    "TOLERANCES",
    "ContrastResult",
    "Observation",
    "Tolerance",
    "WitnessCheck",
    "alertas_activadas",
    "compare",
    "persistir_alerta",
    "tolerance_for",
]
