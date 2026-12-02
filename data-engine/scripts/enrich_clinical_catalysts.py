"""Enriquece las tesis publicadas/finales de empresas sanitarias con catálisis clínicas futuras.

Fuentes gratuitas (sin proveedores de pago, sin modelo):

- **ClinicalTrials.gov API v2**: ensayos activos cuyo fin primario es futuro y
  cuyo patrocinador principal coincide EXACTAMENTE con la empresa (nombre
  normalizado; no vale un colaborador ni un nombre parecido). Solo estos
  entran en ``ThesisVersion.catalysts``.
- **openFDA Drugs@FDA**: aprobaciones recientes por nombre de compañía. Son
  eventos pasados y se muestran en el informe como evidencia fechada; NO se
  escriben como catalizadores futuros.
- **SEC EDGAR submissions**: items 1.01/2.01/2.02/5.02 de 8-K recientes. Son
  eventos pasados y también quedan solo como evidencia fechada en el informe.

Alcance: SOLO tesis ``published``/``final`` del tenant indicado (por defecto 2)
de empresas con sector/industria sanitarios. No lee ni escribe posiciones,
cartera ni watchlist. Deduplica por ``source:external_id`` y, si la consulta a
ClinicalTrials.gov falla, conserva los catalizadores clínicos que ya hubiera:
un fallo de red nunca borra datos.

Uso (dry-run por defecto; no toca la base sin ``--confirm``):

    python scripts/enrich_clinical_catalysts.py --tenant 2 --limit 5
    python scripts/enrich_clinical_catalysts.py --tenant 2 --tickers PFE,LLY --confirm

El volumen de red es una consulta a ClinicalTrials.gov + una a openFDA + una a
SEC por empresa. Para una prueba pequeña use ``--limit 5``; no ejecutar contra
producción entera sin revisar antes el dry-run.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import desc, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models import Company, ThesisVersion  # noqa: E402
from app.services.clinical_catalysts_service import (  # noqa: E402
    DEFAULT_RECENT_DAYS,
    SOURCE_CLINICALTRIALS,
    collect_company_catalysts,
    is_healthcare,
    merge_clinical_trial_catalysts,
)

DEFAULT_TENANT = 2
DEFAULT_LIMIT = 20
DEFAULT_MAX_TRIALS = 3


def latest_healthcare_theses(
    db: Session,
    tenant_id: int,
    tickers: set[str] | None = None,
) -> list[tuple[Company, list[ThesisVersion]]]:
    """Última ``published`` y última ``final`` por empresa sanitaria del tenant.

    Igual que el resto del repo, se toma la versión máxima de cada estado por
    empresa: una ``final`` puede ser más nueva que la ``published`` visible.
    """
    stmt = (
        select(ThesisVersion, Company)
        .join(Company, Company.id == ThesisVersion.company_id)
        .where(
            ThesisVersion.tenant_id == tenant_id,
            ThesisVersion.status.in_(("published", "final")),
        )
        .order_by(ThesisVersion.company_id, desc(ThesisVersion.version))
    )
    if tickers:
        stmt = stmt.where(Company.ticker.in_(sorted(tickers)))

    latest: dict[tuple[int, str], tuple[ThesisVersion, Company]] = {}
    for thesis, company in db.execute(stmt).all():
        if not is_healthcare(company.sector, company.industry):
            continue
        latest.setdefault((int(company.id), str(thesis.status)), (thesis, company))

    grouped: dict[int, tuple[Company, list[ThesisVersion]]] = {}
    for thesis, company in latest.values():
        entry = grouped.setdefault(int(company.id), (company, []))
        entry[1].append(thesis)
    return sorted(
        (
            (company, sorted(theses, key=lambda item: str(item.status)))
            for company, theses in grouped.values()
        ),
        key=lambda item: str(item[0].ticker),
    )


def run(
    db: Session,
    *,
    tenant_id: int = DEFAULT_TENANT,
    confirm: bool = False,
    tickers: set[str] | None = None,
    limit: int = DEFAULT_LIMIT,
    today: date | None = None,
    recent_days: int = DEFAULT_RECENT_DAYS,
    max_trials: int = DEFAULT_MAX_TRIALS,
    collector: Callable[..., dict[str, Any]] = collect_company_catalysts,
) -> dict[str, Any]:
    """Ejecuta el enriquecimiento; ``confirm=False`` no escribe nada."""
    today = today or date.today()
    groups = latest_healthcare_theses(db, tenant_id, tickers)
    if limit > 0:
        groups = groups[:limit]

    companies: list[dict[str, Any]] = []
    changed_any = False
    for company, theses in groups:
        try:
            collected = collector(
                str(company.name),
                cik=company.cik,
                today=today,
                recent_days=recent_days,
            )
        except Exception as exc:  # noqa: BLE001 - una empresa no aborta el barrido
            companies.append(
                {
                    "ticker": company.ticker,
                    "name": company.name,
                    "errors": [{"source": "collector", "error": str(exc)}],
                }
            )
            continue

        fresh = [item for item in (collected.get("future_catalysts") or []) if isinstance(item, dict)]
        past_events = [item for item in (collected.get("past_events") or []) if isinstance(item, dict)]
        sources = collected.get("sources") or {}
        clinical_ok = sources.get(SOURCE_CLINICALTRIALS) == "ok"

        thesis_rows: list[dict[str, Any]] = []
        for thesis in theses:
            before: Sequence[Any] = list(thesis.catalysts or [])
            if clinical_ok:
                after, added = merge_clinical_trial_catalysts(
                    before,
                    fresh,
                    today=today,
                    max_new=max_trials,
                )
            else:
                after, added = list(before), []
            changed = after != before
            if confirm and changed:
                thesis.catalysts = after
                changed_any = True
            thesis_rows.append(
                {
                    "thesis_id": thesis.id,
                    "status": thesis.status,
                    "version": thesis.version,
                    "catalysts_before": len(before),
                    "catalysts_after": len(after),
                    "trials_added": [str(item.get("external_id")) for item in added],
                    "changed": changed,
                }
            )

        companies.append(
            {
                "ticker": company.ticker,
                "name": company.name,
                "cik": company.cik,
                "future_catalysts": len(fresh),
                "past_events": len(past_events),
                "sources": sources,
                "errors": collected.get("errors") or [],
                "evidence_sample": past_events[:5],
                "theses": thesis_rows,
            }
        )

    if confirm and changed_any:
        db.commit()

    return {
        "tenant": tenant_id,
        "dry_run": not confirm,
        "as_of": today.isoformat(),
        "companies_processed": len(companies),
        "companies": companies,
    }


def _parse_tickers(raw: str) -> set[str] | None:
    tickers = {item.strip().upper() for item in raw.split(",") if item.strip()}
    return tickers or None


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Añade catálisis clínicas futuras a tesis publicadas/finales sanitarias."
    )
    parser.add_argument("--tenant", type=int, default=DEFAULT_TENANT, help="Tenant (por defecto 2)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Solo muestra el resultado (comportamiento por defecto)",
    )
    mode.add_argument(
        "--confirm",
        action="store_true",
        help="Escribe los cambios en las tesis; sin esto no se modifica la base",
    )
    parser.add_argument("--tickers", default="", help="Lista separada por comas; vacío = todas")
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_LIMIT,
        help=f"Máximo de empresas a procesar (por defecto {DEFAULT_LIMIT}; 0 = sin tope)",
    )
    parser.add_argument(
        "--recent-days",
        type=int,
        default=DEFAULT_RECENT_DAYS,
        help="Ventana de evidencia openFDA/SEC en días",
    )
    parser.add_argument(
        "--max-trials",
        type=int,
        default=DEFAULT_MAX_TRIALS,
        help="Máximo de ensayos clínicos nuevos por tesis",
    )
    args = parser.parse_args()

    db = SessionLocal()
    db.info["tenant_id"] = args.tenant
    try:
        result = run(
            db,
            tenant_id=args.tenant,
            confirm=args.confirm,
            tickers=_parse_tickers(args.tickers),
            limit=args.limit,
            recent_days=args.recent_days,
            max_trials=args.max_trials,
        )
        print(json.dumps(result, ensure_ascii=False, indent=1))
    finally:
        db.close()


if __name__ == "__main__":
    main()
