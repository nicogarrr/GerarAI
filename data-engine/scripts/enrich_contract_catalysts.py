"""Anade contratos publicos futuros como catalizadores de tesis publicadas/finales.

Uso (dry-run por defecto):

    python scripts/enrich_contract_catalysts.py --tenant 2
    python scripts/enrich_contract_catalysts.py --tenant 2 --confirm
    python scripts/enrich_contract_catalysts.py --tenant 2 --source contracts_finder --tickers PLTR,BA

Solo actualiza la ultima tesis ``published`` y la ultima ``final`` de cada
empresa del tenant. Cada evento debe venir de una fuente oficial, tener fecha
estrictamente futura y un nombre de receptor/adjudicatario que coincida de forma
clara con la empresa (ver ``app.services.public_contracts_service``). Los
catalizadores de otras fuentes se conservan y se deduplican por id de contrato.
La fuente ``ted`` esta apagada por defecto (``PUBLIC_CONTRACTS_TED_ENABLED=1``
la activa) porque sus avisos no traen de forma fiable una fecha de fin.

No modifica ``thesis_service.py``: la integracion es una pasada de datos.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import desc, select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models import Company, ThesisVersion  # noqa: E402
from app.services.public_contracts_service import (  # noqa: E402
    PUBLIC_CONTRACT_SOURCES,
    SOURCES,
    PublicContract,
    PublicContractsError,
    fetch_contracts,
    merge_contract_catalysts,
    ted_enabled,
)

Fetch = Callable[[str, str, date], list[PublicContract]]


def _default_fetch(source: str, company_name: str, today: date) -> list[PublicContract]:
    return fetch_contracts(source, company_name, today=today)


def _latest_by_company_status(
    db,
    tenant_id: int,
    tickers: set[str] | None,
) -> dict[tuple[int, str], tuple[ThesisVersion, Company]]:
    stmt = (
        select(ThesisVersion, Company)
        .join(Company, Company.id == ThesisVersion.company_id)
        .where(
            ThesisVersion.tenant_id == tenant_id,
            ThesisVersion.status.in_(("published", "final")),
        )
        .order_by(Company.ticker, ThesisVersion.company_id, ThesisVersion.status, desc(ThesisVersion.version))
    )
    if tickers:
        stmt = stmt.where(Company.ticker.in_(sorted(tickers)))
    latest: dict[tuple[int, str], tuple[ThesisVersion, Company]] = {}
    for thesis, company in db.execute(stmt).all():
        latest.setdefault((int(thesis.company_id), str(thesis.status)), (thesis, company))
    return latest


def _event_summary(contract: PublicContract) -> dict:
    return {
        "external_id": contract.external_id,
        "date": contract.event_date.isoformat(),
        "title": contract.title,
        "matched_name": contract.matched_name,
        "match_basis": contract.match_basis,
        "url": contract.url,
    }


def run(
    db,
    *,
    tenant_id: int,
    source: str,
    confirm: bool,
    tickers: set[str] | None = None,
    limit: int | None = None,
    today: date | None = None,
    fetcher: Fetch | None = None,
) -> dict:
    """Ejecuta la pasada. ``confirm=False`` no escribe ni hace commit."""
    if source not in SOURCES:
        raise ValueError(f"fuente de contratos publicos desconocida: {source}")
    if source == "ted" and not ted_enabled():
        return {
            "source": source,
            "dry_run": not confirm,
            "tenant_id": tenant_id,
            "companies": 0,
            "updated": [],
            "unchanged": [],
            "errors": [],
            "disabled": "ted apagado; define PUBLIC_CONTRACTS_TED_ENABLED=1 para activarlo",
            "managed_sources": sorted(PUBLIC_CONTRACT_SOURCES),
        }
    today = today or date.today()
    fetcher = fetcher or _default_fetch
    latest = _latest_by_company_status(db, tenant_id, tickers)
    companies: dict[int, Company] = {
        company_id: company
        for (company_id, _status), (_thesis, company) in latest.items()
    }
    ordered = sorted(companies.values(), key=lambda company: str(company.ticker or ""))
    if limit is not None:
        ordered = ordered[: max(limit, 0)]

    updated: list[dict] = []
    unchanged: list[dict] = []
    errors: list[dict] = []

    for company in ordered:
        ticker = str(company.ticker or "")
        try:
            contracts = fetcher(source, str(company.name or ""), today)
            for status in ("published", "final"):
                entry = latest.get((int(company.id), status))
                if entry is None:
                    continue
                thesis, _company = entry
                existing = list(thesis.catalysts or [])
                merged, added = merge_contract_catalysts(
                    existing,
                    contracts,
                    today=today,
                )
                row = {
                    "ticker": ticker,
                    "thesis_id": thesis.id,
                    "version": thesis.version,
                    "status": status,
                    "catalysts_before": len(existing),
                    "catalysts_after": len(merged),
                    "added": len(added),
                    "events": [_event_summary(item) for item in added],
                }
                if merged == existing:
                    unchanged.append(row)
                    continue
                updated.append(row)
                if confirm:
                    thesis.catalysts = merged
        except PublicContractsError as exc:
            db.rollback()
            errors.append({"ticker": ticker, "error": str(exc)})
            continue
        except Exception as exc:  # noqa: BLE001 - una empresa rota no frena el lote
            db.rollback()
            errors.append({"ticker": ticker, "error": f"{type(exc).__name__}: {exc}"[:300]})
            continue

        # Cada empresa cierra su transaccion: el barrido completo tarda mas que
        # idle_in_transaction_session_timeout y una sola transaccion abierta
        # durante horas mata la conexion a mitad (visto con 210 empresas).
        try:
            if confirm:
                db.commit()
            else:
                db.rollback()
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            errors.append({"ticker": ticker, "error": f"commit: {type(exc).__name__}: {exc}"[:300]})

    return {
        "source": source,
        "dry_run": not confirm,
        "tenant_id": tenant_id,
        "companies": len(ordered),
        "updated": updated,
        "unchanged": unchanged,
        "errors": errors,
        "managed_sources": sorted(PUBLIC_CONTRACT_SOURCES),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenant", type=int, default=2, help="Tenant cuyas tesis se enriquecen (por defecto 2)")
    parser.add_argument("--source", choices=SOURCES, default="usaspending", help="Fuente gratuita a consultar")
    parser.add_argument("--tickers", default="", help="Lista separada por comas; vacio = todas")
    parser.add_argument("--limit", type=int, default=None, help="Maximo de empresas a procesar")
    decision = parser.add_mutually_exclusive_group()
    decision.add_argument("--dry-run", action="store_true", help="Solo muestra lo que haria (predeterminado)")
    decision.add_argument("--confirm", action="store_true", help="Escribe los catalizadores en la base de datos")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit debe ser mayor que 0")

    tickers = {item.strip().upper() for item in args.tickers.split(",") if item.strip()} or None
    db = SessionLocal()
    db.info["tenant_id"] = args.tenant
    try:
        report = run(
            db,
            tenant_id=args.tenant,
            source=args.source,
            confirm=args.confirm,
            tickers=tickers,
            limit=args.limit,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        db.close()


if __name__ == "__main__":
    main()
