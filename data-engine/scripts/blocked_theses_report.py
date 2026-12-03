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

BLOCKED_STATUSES = ("draft", "draft_failed_audit", "insufficient_data")

# Acción recomendada por input ausente. La clave es el nombre canónico que
# escribe el motor en `insufficient_signature.missing_inputs` o en
# `value_drivers.blocker`.
INPUT_ACTIONS: dict[str, str] = {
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
    signature = basis.get("insufficient_signature")
    if isinstance(signature, dict):
        missing = signature.get("missing_inputs")
        if isinstance(missing, list):
            return [str(item) for item in missing if str(item).strip()]
    drivers = basis.get("value_drivers")
    if isinstance(drivers, dict):
        blocking = drivers.get("blocking")
        if isinstance(blocking, list):
            return [str(item) for item in blocking if str(item).strip()]
        blocker = _text(drivers.get("blocker"))
        if blocker:
            return [blocker]
    return []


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
    if basis.get("valuation_status") == "insufficient_data":
        causes.append("valoración: datos insuficientes")
    elif basis.get("valuation_status") == "partial":
        causes.append("valoración: parcial, no publicable")
    if basis.get("valuation_publishable") is False and "valoración" not in " ".join(causes):
        causes.append("valoración no publicable")

    for item in missing:
        causes.append(f"falta {item}")
        action = INPUT_ACTIONS.get(item)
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

    drivers = basis.get("value_drivers")
    if isinstance(drivers, dict):
        reason = _text(drivers.get("reason"))
        if drivers.get("block_publication") is True and reason:
            causes.append(f"drivers: {reason}")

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
