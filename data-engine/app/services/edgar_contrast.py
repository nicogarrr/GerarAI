"""Contraste EDGAR (oficial) vs Yahoo (no oficial) en fundamentales clave.

Hueco que tapa (informe APIs gratuitas 2026-12-12, riesgo nº1 Yahoo):
la ingesta Yahoo descarta los pares (metrica, ejercicio) que ya tienen
hecho oficial («complemento, nunca sustituto»), asi que para un emisor
SEC el segundo testigo nunca se guardaba y el cruce de fuentes del
snapshot solo podia comparar deuda/caja/acciones/FCF cuando Yahoo habia
llegado antes que EDGAR. Ingresos y beneficio jamas se contrastaban.

Diseno: el testigo Yahoo se guarda en el ``metadata_`` de su documento
(``contrast_witness``), NUNCA como ``FinancialFact``: asi ninguna lectura
(ficha, valoracion, screener) puede elegirlo por error y la cifra que
manda sigue siendo la de EDGAR companyfacts. Este modulo compara, por
metrica y MISMO cierre de periodo, la cifra oficial con el testigo:

- coinciden dentro de tolerancia -> ``confirmado`` (dos fuentes);
- discrepan -> ``en_revision``: se muestra la oficial, se marca la
  discrepancia con ambas cifras y su procedencia/vintage, y NO se
  promedia en silencio ni se sustituye la oficial;
- sin testigo del mismo periodo/divisa -> ``sin_contraste`` /
  ``no_comparable`` (nunca se compara un FY con otro ni USD con EUR);
- testigo sin oficial -> ``una_sola_fuente_no_oficial``.

La grabacion del testigo es ingesta nueva y va tras el flag
``EDGAR_YAHOO_CONTRAST_ENABLED`` (encendido por defecto desde 2026-12-15); el contraste de
pares ya guardados (hechos Yahoo/FMP preexistentes) es lectura pura.

Una sola via de contraste (ronda 13): la comparacion en si la hace
``app.services.source_contrast.compare`` (la pieza generica de #8317,
la misma que usa el puente de valoracion); este modulo solo aporta el
testigo Yahoo, las tolerancias estrictas por metrica de este par
(EDGAR/Yahoo miran el mismo 10-K) y el mapeo a su vocabulario.
"""

from __future__ import annotations

import math
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company, Document, FinancialFact
from app.services import source_contrast as sc

# Metrica -> tolerancia relativa de acuerdo. Mas estricta que el 10 % del
# puente de valoracion (bridge_sources): ingresos/acciones de dos fuentes
# que miran el mismo 10-K deben coincidir casi al euro; beneficio/deuda
# admiten diferencias de definicion (minoritarios, deuda con/sin
# arrendamientos) y por eso llevan mas margen antes de marcar revision.
KEY_METRICS: dict[str, float] = {
    "revenue": 0.02,
    "operating_income": 0.05,
    "net_income": 0.05,
    "total_debt": 0.05,
    "shares_diluted": 0.02,
}

OFFICIAL_SOURCE = "SEC EDGAR companyfacts (oficial)"
WITNESS_SOURCE = "Yahoo Finance (no oficial)"


def contrast_enabled() -> bool:
    from app.core.config import get_settings

    return bool(get_settings().edgar_yahoo_contrast_enabled)


def _finite(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _period_end(period: Any) -> str | None:
    text = str(period or "")[:10]
    return text if len(text) == 10 and text[4] == "-" and text[7] == "-" else None


def _scale_hint(official: float, witness: float) -> str | None:
    """Ratio ~10^n: sospecha de error de escala (miles/millones), no de dato."""
    if official == 0 or witness == 0 or (official < 0) != (witness < 0):
        return None
    ratio = abs(official / witness)
    for factor in (10, 100, 1000, 1_000_000):
        if abs(ratio - factor) <= 0.02 * factor or abs(ratio - 1 / factor) <= 0.02 / factor:
            return f"ratio ~x{factor}: posible error de escala en una de las fuentes"
    return None


def compare_metric(
    metric: str,
    official: dict[str, Any] | None,
    witness: dict[str, Any] | None,
) -> dict[str, Any]:
    """Veredicto de una metrica. ``official``/``witness``: dicts con
    value, unit, period y procedencia (filed/accession o retrieved_at)."""
    tolerance = KEY_METRICS[metric]
    base: dict[str, Any] = {"metric": metric, "tolerance": tolerance}
    if official is None and witness is None:
        return {**base, "status": "sin_datos"}
    if official is None:
        return {
            **base,
            "status": "una_sola_fuente_no_oficial",
            "chosen": None,
            "witness": witness,
            "note": "sin cifra oficial EDGAR: el testigo Yahoo no se publica como oficial",
        }
    if witness is None:
        return {
            **base,
            "status": "sin_contraste",
            "chosen": official,
            "note": "una sola fuente (oficial EDGAR); sin testigo Yahoo del mismo periodo",
        }
    # Una sola via: source_contrast.compare decide acuerdo/discrepancia/
    # no-comparable (misma fecha exigida: tolerancia_fecha_dias=0).
    def _obs(row: dict[str, Any], source: str) -> sc.Observation:
        end = _period_end(row.get("period"))
        value = _finite(row.get("value"))
        return sc.Observation(
            metric=metric,
            source=source,
            value=Decimal(str(value)) if value is not None else Decimal("NaN"),
            unit=(row.get("unit") or "sin_unidad"),  # sin unidad no casa con una divisa
            fecha_dato=date.fromisoformat(end) if end else None,
            vintage=str(row.get("filed") or row.get("retrieved_at") or "") or None,
            procedencia=str(row.get("accession_number") or row.get("source_url") or ""),
        )

    resultado = sc.compare(
        _obs(official, OFFICIAL_SOURCE),
        [_obs(witness, WITNESS_SOURCE)],
        tolerancia=sc.Tolerance(Decimal(str(tolerance))),
    )
    testigo = resultado.testigos[0]
    if resultado.estado == sc.ESTADO_NO_COMPARABLE:
        if testigo.motivo.startswith("fecha distinta"):
            return {
                **base,
                "status": "sin_contraste",
                "chosen": official,
                "witness": witness,
                "note": "periodos distintos: no se comparan ejercicios diferentes",
            }
        if testigo.motivo.startswith("unidad distinta"):
            return {
                **base,
                "status": "no_comparable",
                "chosen": official,
                "witness": witness,
                "note": "divisas/unidades distintas: no se compara sin convertir",
            }
        return {**base, "status": "no_comparable", "chosen": official, "witness": witness,
                "note": "valor no finito en una de las fuentes"}
    off = _finite(official.get("value")) or 0.0
    wit = _finite(witness.get("value")) or 0.0
    diff_pct = float(testigo.diferencia_rel) if testigo.diferencia_rel is not None else 0.0
    out = {
        **base,
        "chosen": official,  # manda EDGAR; nunca el promedio
        "witness": witness,
        "diff_pct": round(diff_pct, 6),
        "contraste": resultado.as_dict(),
    }
    if resultado.en_revision:
        note = (
            "en revisión: EDGAR y Yahoo discrepan; se muestra la cifra oficial "
            "de EDGAR sin promediar ni sustituirla"
        )
        hint = _scale_hint(off, wit)
        if (off < 0) != (wit < 0) and off != 0 and wit != 0:
            note += "; signo distinto"
        if hint:
            note += f"; {hint}"
        return {**out, "status": "en_revision", "note": note}
    return {
        **out,
        "status": "confirmado",
        "note": "confirmado por EDGAR (oficial) y Yahoo (no oficial) dentro de tolerancia",
    }


def contrast(
    official: list[dict[str, Any]],
    witness: list[dict[str, Any]],
) -> dict[str, Any]:
    """Contraste completo: por metrica, el cierre oficial mas reciente y el
    testigo de ese mismo cierre (si existe)."""
    def latest(rows: list[dict[str, Any]], metric: str) -> dict[str, Any] | None:
        mine = [r for r in rows if r.get("metric") == metric and _period_end(r.get("period"))]
        return max(mine, key=lambda r: _period_end(r["period"]) or "") if mine else None

    def same_close(rows: list[dict[str, Any]], metric: str, period: Any) -> dict[str, Any] | None:
        end = _period_end(period)
        mine = [r for r in rows if r.get("metric") == metric and _period_end(r.get("period")) == end]
        return mine[0] if mine else None

    metrics: dict[str, dict[str, Any]] = {}
    for metric in KEY_METRICS:
        off = latest(official, metric)
        wit = same_close(witness, metric, off.get("period")) if off else latest(witness, metric)
        metrics[metric] = compare_metric(metric, off, wit)
    en_revision = [m for m, v in metrics.items() if v["status"] == "en_revision"]
    return {
        "source_official": OFFICIAL_SOURCE,
        "source_witness": WITNESS_SOURCE,
        "status": "en_revision" if en_revision else "ok",
        "en_revision": en_revision,
        "metrics": metrics,
    }


def _official_rows(db: Session, company: Company) -> list[dict[str, Any]]:
    facts = db.scalars(
        select(FinancialFact).where(
            FinancialFact.company_id == company.id,
            FinancialFact.source_type == "SEC",
            FinancialFact.metric.in_(tuple(KEY_METRICS)),
            FinancialFact.fiscal_quarter == "FY",
            *tenant_filters(db, FinancialFact),
        )
    ).all()
    return [
        {
            "metric": f.metric,
            "value": _finite(f.value),
            "unit": f.unit,
            "period": f.period,
            "source": OFFICIAL_SOURCE,
            # Vintage: cuando lo supo el mercado (filed) + cita permanente.
            "filed": f.filed.isoformat() if f.filed else None,
            "accession_number": f.accession_number,
            "fact_id": f.id,
        }
        for f in facts
    ]


def _witness_rows(db: Session, company: Company) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    # Testigo grabado en metadata (flag encendido): no es un hecho, no se lee
    # en ninguna superficie de cifras; solo contrasta.
    docs = db.scalars(
        select(Document).where(
            Document.company_id == company.id,
            Document.source_type == "YAHOO_FUNDAMENTALS",
        )
    ).all()
    for doc in docs:
        for row in (doc.metadata_ or {}).get("contrast_witness") or []:
            if isinstance(row, dict) and row.get("metric") in KEY_METRICS:
                rows.append({**row, "source": WITNESS_SOURCE, "source_url": doc.source_url})
    # Pares Yahoo ya guardados como hechos (llegaron antes que EDGAR o sin
    # oficial en su dia): tambien sirven de testigo, sin ingesta nueva.
    facts = db.scalars(
        select(FinancialFact).where(
            FinancialFact.company_id == company.id,
            FinancialFact.source_type == "YAHOO_FUNDAMENTALS",
            FinancialFact.metric.in_(tuple(KEY_METRICS)),
            FinancialFact.fiscal_quarter == "FY",
            *tenant_filters(db, FinancialFact),
        )
    ).all()
    rows.extend(
        {
            "metric": f.metric,
            "value": _finite(f.value),
            "unit": f.unit,
            "period": f.period,
            "source": WITNESS_SOURCE,
            "retrieved_at": f.created_at.isoformat() if f.created_at else None,
            "fact_id": f.id,
        }
        for f in facts
    )
    return rows


def contrast_for_company(db: Session, company: Company) -> dict[str, Any]:
    """Contraste EDGAR vs Yahoo de lo ya guardado (lectura pura, sin red)."""
    return contrast(_official_rows(db, company), _witness_rows(db, company))
