"""Informe de tesis bloqueadas por dato, con causa exacta y acción recomendada.

La generación por lotes produce drafts e `insufficient_data` que no se
publican. Sin un informe, se vuelve a generar la misma empresa a ciegas. Este
script lee la última versión de cada empresa del tenant y clasifica el blocker
real: inputs de valoración que faltan, consenso fuera de rango, auditoría de
generación o valoración parcial.

No inventa: si el bloqueo no está declarado en `valuation_basis`, lo dice como
"sin causa declarada" y no supone un dato.

Uso (dry-run: solo lee y escribe el informe):

    python scripts/blocked_theses_report.py --tenant 2
    python scripts/blocked_theses_report.py --tenant 2 --status draft,insufficient_data
    python scripts/blocked_theses_report.py --tenant 2 --output /tmp/blocked.json

Salida: JSON con totales por estado, causas agrupadas, acciones y la lista de
empresas. Pensado para priorizar datos, no para publicar nada.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models import Company, ThesisVersion  # noqa: E402

# quema_de_caja entra en el informe (la tesis no esta publicada) pero se
# clasifica como veredicto propio del motor, no como hueco de datos.
BLOCKED_STATUSES = ("draft", "draft_failed_audit", "insufficient_data", "quema_de_caja")

# Acción recomendada por input ausente. La clave es el nombre canónico que
# escribe el motor en `insufficient_signature.missing_inputs` (vocabulario
# medido en prod 7-dic-2026). Los pares `fx_rate:<PAR>` y los segmentos
# `segment_<nombre>_*` tienen acción por prefijo/sufijo en classify().
INPUT_ACTIONS: dict[str, str] = {
    "non_negative_fcf_margin": "el margen FCF reportado es negativo (quema de caja): la orientación por convergencia exige un margen FCF objetivo inferido con base y fuentes https; sin él no hay rango por acción",
    "positive_midcycle_fcf_margin": "aportar un margen FCF de mitad de ciclo con fuente (el reportado en un valle de ciclo no es publicable)",
    "free_cash_flow_or_fcf_margin": "derivar FCF = OCF - capex del mismo periodo o aportar un margen FCF con fuente",
    "net_operating_income": "derivar NOI con ingresos de alquiler y gastos de la propiedad del mismo periodo",
    "positive_cap_rate_and_shares": "cap rate o acciones no positivos: revisar la fuente del cap rate de mercado y las acciones del REIT",
    "cost_of_equity_above_book_value_growth": "inputs inconsistentes para el P/B justificado (coste de equity <= crecimiento del book): revisar las fuentes de Ke y del crecimiento antes de publicar",
    "valid_shares_and_cost_of_equity_spread": "acciones no positivas o crecimiento del book no por debajo del coste de equity: inputs inconsistentes, revisar fuentes",
    "cost_of_equity_source": "el coste de equity no es trazable a hechos reportados: aportarlo como supuesto documentado (método + fecha + inputs)",
    "holding_company_discount": "aportar el descuento de holding con fuente (p. ej. Berger-Ofek)",
    "cash_cost_per_unit": "ingerir el coste caja por unidad del reporte de la minera",
    "commodity_earnings_multiple": "aportar el múltiplo de beneficios de referencia para la commodity con fuente",
    "effective_tax_rate": "derivar el tipo efectivo con provisión y beneficio antes de impuestos del mismo ejercicio",
    "production_volume_or_sales_volume": "ingerir el volumen de producción o ventas del periodo",
    "realized_or_spot_commodity_price": "ingerir el precio realizado o el spot de la commodity con fuente",
    "single_reporting_currency": "los hechos mezclan monedas: falta una moneda única de reporte para consolidar",
    "tangible_book_value": "derivar book/tangible book desde patrimonio, goodwill e intangibles del mismo periodo",
    "tangible_common_equity": "derivar tangible common equity desde patrimonio y goodwill",
    "normalized_fcf_or_fcf_margin": "revisar capex/OCF y el FCF normalizado del mismo ejercicio",
    "revenue": "ingerir ingresos reportados del periodo (SEC/ESEF)",
    "shares_diluted": "ingerir acciones diluidas del mismo periodo",
    "roe": "derivar ROE con beneficio y patrimonio medios del mismo ejercicio",
    "return_on_tangible_equity": "derivar ROTE con beneficio y tangible book medios",
    "book_value_growth": "derivar crecimiento del book con dos ejercicios",
    "tangible_book_growth": "derivar crecimiento del tangible book con dos ejercicios",
    "cost_of_equity": "calcular CAPM con beta, risk-free y prima de riesgo",
    "combined_ratio": "ingerir/derivar combined ratio de la aseguradora",
    "noi": "derivar NOI con ingresos de alquiler y gastos de la propiedad",
    "cap_rate": "ingerir cap rate de mercado para el REIT",
    "net_debt": "derivar deuda neta con deuda total y caja del mismo periodo",
    "adr_ratio": "aportar el ratio ordinarias/ADR revisado",
}


def _text(value: object) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def _missing_inputs(basis: dict) -> list[str]:
    """Solo `insufficient_signature.missing_inputs` (lo que el motor declara
    como dato ausente). Los value_drivers NO son missing inputs: su gate es
    advisory (thesis_service persiste block_publication=False siempre)."""
    signature = basis.get("insufficient_signature")
    if isinstance(signature, dict):
        missing = signature.get("missing_inputs")
        if isinstance(missing, list):
            return [str(item) for item in missing if str(item).strip()]
    return []


def _drivers_advisory(basis: dict) -> list[str]:
    """Impulsores materiales sin tratar (advisory, nunca bloquean).

    `blocking` lleva DICTS DriverBlock {driver_key, name, status, why}: se
    nombra por driver_key (o name), nunca str(dict).
    """
    drivers = basis.get("value_drivers")
    if not isinstance(drivers, dict):
        return []
    out: list[str] = []
    blocking = drivers.get("blocking")
    if isinstance(blocking, list):
        for item in blocking:
            if isinstance(item, dict):
                key = _text(item.get("driver_key")) or _text(item.get("name"))
            else:
                key = _text(item)
            if key and key not in out:
                out.append(key)
    blocker = _text(drivers.get("blocker"))
    if blocker and blocker not in out:
        out.append(blocker)
    return out


def _action_for(missing: str) -> str | None:
    action = INPUT_ACTIONS.get(missing)
    if action is not None:
        return action
    if missing.startswith("fx_rate:"):
        return "ingerir el tipo de cambio del par (llega con la ingesta FX/ECB)"
    if missing.startswith("segment_") and missing.endswith("_operating_metric"):
        return "ingerir la métrica operativa del segmento con fuente"
    if missing.startswith("segment_") and missing.endswith("_valuation_multiple"):
        return "aportar el múltiplo de valoración del segmento con fuente"
    return None


def classify(thesis: ThesisVersion) -> dict:
    basis = thesis.valuation_basis if isinstance(thesis.valuation_basis, dict) else {}
    causes: list[str] = []
    actions: list[str] = []
    missing = _missing_inputs(basis)
    status = str(thesis.status or "")
    rating = str(thesis.rating or "")

    if status == "draft_failed_audit":
        causes.append("auditoría de generación")
        actions.append("revisar narrativa/citas y repetir la generación")
    if rating == "blocked":
        causes.append("rating bloqueado por el motor")
    if status == "quema_de_caja" or basis.get("valuation_status") == "quema_de_caja":
        # Veredicto con dato: la empresa quema caja y el FCF esta REPORTADO.
        # No es un input ausente: no hay accion de datos que lo desbloquee y
        # regenerar a ciegas daria el mismo veredicto.
        causes.append("quema de caja: veredicto del motor con FCF reportado negativo")
        actions.append("sin acción de datos: veredicto con FCF reportado; solo cambia con facts nuevos")
        return {
            "missing_inputs": missing,
            "causes": list(dict.fromkeys(causes)),
            "actions": list(dict.fromkeys(actions)),
        }
    if basis.get("valuation_status") == "insufficient_data":
        causes.append("valoración: datos insuficientes")
    elif basis.get("valuation_status") == "partial":
        causes.append("valoración: parcial, no publicable")
    if basis.get("valuation_publishable") is False and "valoración" not in " ".join(causes):
        causes.append("valoración no publicable")

    for item in missing:
        causes.append(f"falta {item}")
        action = _action_for(item)
        if action and action not in actions:
            actions.append(action)

    consensus = basis.get("consensus_check")
    if isinstance(consensus, dict):
        gap = consensus.get("gap_pct")
        if consensus.get("status") == "revisar" or consensus.get("outside_target_range") is True:
            if isinstance(gap, (int, float)):
                causes.append(f"consenso fuera de rango ({gap:.1%})")
            else:
                causes.append("consenso fuera de rango")
            actions.append("revisar valoración frente a consenso antes de publicar")

    if not causes:
        # Un draft sin `valuation_basis` no es "sin causa": la generación no
        # llegó a persistir la valoración. Se declara para que la cola no
        # esconda el caso y la acción sea regenerar, no adivinar.
        if not basis:
            causes.append("sin valoración persistida (generación incompleta)")
            actions.append("regenerar la tesis y revisar el trace")
        else:
            causes.append("sin causa declarada en valuation_basis")
            actions.append("abrir la ficha y revisar el trace antes de regenerar")

    return {
        "missing_inputs": missing,
        "drivers_advisory": _drivers_advisory(basis),
        "causes": list(dict.fromkeys(causes)),
        "actions": list(dict.fromkeys(actions)),
    }


def build_report(
    db,
    *,
    tenant_id: int,
    statuses: tuple[str, ...] = BLOCKED_STATUSES,
    tickers: set[str] | None = None,
    limit: int | None = None,
) -> dict:
    # Primero la ultima version por empresa SIN filtrar estado; el estado se
    # filtra despues. Filtrar antes dejaba ver una v1 draft de una empresa ya
    # regenerada y publicada en v2 (causa vieja, bloqueo inexistente).
    stmt = (
        select(ThesisVersion, Company)
        .join(Company, Company.id == ThesisVersion.company_id)
        .where(ThesisVersion.tenant_id == tenant_id)
        .order_by(Company.ticker, ThesisVersion.version.desc())
    )
    if tickers:
        stmt = stmt.where(Company.ticker.in_(sorted(tickers)))
    rows = db.execute(stmt).all()

    latest: dict[int, tuple[ThesisVersion, Company]] = {}
    for thesis, company in rows:
        latest.setdefault(int(company.id), (thesis, company))
    latest = {key: pair for key, pair in latest.items() if pair[0].status in statuses}

    items: list[dict] = []
    for thesis, company in sorted(latest.values(), key=lambda pair: str(pair[1].ticker)):
        details = classify(thesis)
        items.append(
            {
                "ticker": str(company.ticker or "").upper(),
                "company": company.name,
                "thesis_id": int(thesis.id),
                "version": int(thesis.version),
                "status": thesis.status,
                "rating": thesis.rating,
                **details,
            }
        )
    if limit is not None:
        items = items[: max(limit, 0)]

    by_status = Counter(item["status"] for item in items)
    by_cause: Counter[str] = Counter()
    for item in items:
        by_cause.update(item["causes"])
    return {
        "tenant_id": tenant_id,
        "generated_at": datetime.now(UTC).isoformat(),
        "total": len(items),
        "by_status": dict(by_status),
        "by_cause": dict(by_cause.most_common()),
        "items": items,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", type=int, default=2)
    parser.add_argument(
        "--status",
        default=",".join(BLOCKED_STATUSES),
        help="Estados separados por comas (por defecto draft,draft_failed_audit,insufficient_data)",
    )
    parser.add_argument("--tickers", default="", help="Lista separada por comas; vacío = todas")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--output", default="", help="Ruta para guardar el JSON (opcional)")
    args = parser.parse_args()

    statuses = tuple(item.strip() for item in args.status.split(",") if item.strip())
    if not statuses:
        parser.error("--status no puede quedar vacío")
    tickers = {item.strip().upper() for item in args.tickers.split(",") if item.strip()} or None

    db = SessionLocal()
    db.info["tenant_id"] = args.tenant
    try:
        report = build_report(
            db,
            tenant_id=args.tenant,
            statuses=statuses,
            tickers=tickers,
            limit=args.limit,
        )
        text = json.dumps(report, ensure_ascii=False, indent=1)
        if args.output:
            Path(args.output).write_text(text + "\n", encoding="utf-8")
        print(text)
    finally:
        db.close()


if __name__ == "__main__":
    main()
