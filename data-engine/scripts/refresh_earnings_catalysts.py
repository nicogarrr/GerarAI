"""Convierte catálisis de resultados inferidos en fechas reales del calendario.

Las tesis publicadas suelen llevar "Próximo informe periódico (estimado)" por
cadencia SEC porque el generador no tenía una fecha confirmada. Este script
refresca el calendario (Yahoo/NASDAQ) para TODAS las empresas con tesis
publicada/final y sustituye SOLO ese catalizador inferido por la fecha real
cuando existe. No toca contratos, clínicos, dividendos ni catalizadores
oficiales.

Uso (dry-run por defecto):

    python scripts/refresh_earnings_catalysts.py --tenant 2
    python scripts/refresh_earnings_catalysts.py --tenant 2 --confirm
    python scripts/refresh_earnings_catalysts.py --tenant 2 --tickers AAPL,MSFT --confirm

Salida: JSON con empresas, tesis actualizadas, fechas encontradas y motivos.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models import Company, EarningsDate, ThesisVersion  # noqa: E402
from app.services.earnings_dates_service import refresh_earnings_dates  # noqa: E402

INFERRED_SOURCES = {"sec_filing_cadence", "earnings_cadence", "financial_facts_filing_cadence"}
INFERRED_LABEL_PREFIXES = ("Próximo informe periódico", "Próximos resultados (estimado)")


def _is_inferred(catalyst: dict) -> bool:
    source = str(catalyst.get("source") or "")
    label = str(catalyst.get("label") or "")
    return source in INFERRED_SOURCES or label.startswith(INFERRED_LABEL_PREFIXES)


def _latest_versions(db, tenant_id: int, company_ids: set[int]) -> list[ThesisVersion]:
    rows = db.scalars(
        select(ThesisVersion)
        .where(
            ThesisVersion.tenant_id == tenant_id,
            ThesisVersion.company_id.in_(sorted(company_ids)),
            ThesisVersion.status.in_(("published", "final")),
        )
        .order_by(ThesisVersion.company_id, ThesisVersion.version.desc())
    ).all()
    latest: dict[tuple[int, str], ThesisVersion] = {}
    for thesis in rows:
        latest.setdefault((int(thesis.company_id), str(thesis.status)), thesis)
    return list(latest.values())


def _future_earnings(db, ticker: str, today: date) -> EarningsDate | None:
    return db.scalar(
        select(EarningsDate)
        .where(
            EarningsDate.ticker == ticker.upper(),
            EarningsDate.event_date >= today,
        )
        .order_by(EarningsDate.event_date, EarningsDate.id)
        .limit(1)
    )


def _real_catalyst(row: EarningsDate) -> dict:
    # Sin fecha confirmada (False o None) la etiqueta no puede afirmar un
    # "Próximos resultados" firme: se marca "(estimado)".
    label = "Próximos resultados" if row.confirmed is True else "Próximos resultados (estimado)"
    item: dict = {
        "label": label,
        "date": row.event_date.isoformat(),
        "source": "earnings_calendar",
        "source_label": row.source_label or row.source,
    }
    if row.session:
        item["time"] = row.session
    if row.fiscal_label:
        item["fiscal_label"] = row.fiscal_label
    if row.confirmed is not None:
        item["confirmed"] = bool(row.confirmed)
    if row.confirmed is not True:
        # Una fecha sin confirmar no se cuenta como catalizador real: el
        # panel y el scorecard leen `estimated`, no solo la etiqueta.
        item["estimated"] = True
    return item


def update_catalysts(
    db,
    *,
    tenant_id: int,
    companies: list[Company],
    today: date,
) -> list[dict]:
    """Sustituye el inferido por el real. Devuelve una fila por tesis cambiada."""
    if not companies:
        return []
    by_id = {int(company.id): company for company in companies}
    updated: list[dict] = []
    for thesis in _latest_versions(db, tenant_id, set(by_id)):
        company = by_id[int(thesis.company_id)]
        row = _future_earnings(db, str(company.ticker), today)
        if row is None:
            continue
        existing = list(thesis.catalysts or [])
        kept = [item for item in existing if not _is_inferred(item)]
        # La fecha real sustituye también un earnings_calendar viejo de la
        # misma tesis: el calendario refrescado es la fuente vigente.
        kept = [
            item
            for item in kept
            if not (
                str(item.get("source") or "") == "earnings_calendar"
                and str(item.get("label") or "") == "Próximos resultados"
            )
        ]
        kept.append(_real_catalyst(row))
        if kept == existing:
            continue
        thesis.catalysts = kept
        updated.append(
            {
                "ticker": company.ticker,
                "thesis_id": thesis.id,
                "status": thesis.status,
                "version": thesis.version,
                "date": row.event_date.isoformat(),
                "source": row.source,
                "confirmed": row.confirmed,
            }
        )
    return updated


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", type=int, default=2)
    parser.add_argument("--confirm", action="store_true", help="Refresca el calendario y escribe las tesis")
    parser.add_argument("--tickers", default="", help="Lista separada por comas; vacío = todas")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()

    tickers = {item.strip().upper() for item in args.tickers.split(",") if item.strip()} or None
    today = datetime.now(UTC).date()
    db = SessionLocal()
    db.info["tenant_id"] = args.tenant
    try:
        decision_companies = (
            select(ThesisVersion.company_id)
            .where(
                ThesisVersion.tenant_id == args.tenant,
                ThesisVersion.status.in_(("published", "final")),
            )
            .distinct()
            .scalar_subquery()
        )
        stmt = select(Company).where(Company.id.in_(decision_companies)).order_by(Company.ticker)
        if tickers:
            stmt = stmt.where(Company.ticker.in_(sorted(tickers)))
        if args.limit is not None:
            stmt = stmt.limit(max(args.limit, 0))
        companies = list(db.scalars(stmt).all())

        if not args.confirm:
            preview = []
            for company in companies:
                row = _future_earnings(db, str(company.ticker), today)
                preview.append(
                    {
                        "ticker": company.ticker,
                        "future_earnings": row.event_date.isoformat() if row else None,
                        "source": row.source if row else None,
                    }
                )
            print(
                json.dumps(
                    {
                        "dry_run": True,
                        "companies": len(companies),
                        "with_future_earnings": sum(1 for item in preview if item["future_earnings"]),
                        "items": preview,
                    },
                    ensure_ascii=False,
                    indent=1,
                )
            )
            return

        result = refresh_earnings_dates(db, today=today, companies=companies)
        updated = update_catalysts(db, tenant_id=args.tenant, companies=companies, today=today)
        if updated:
            db.commit()
        print(
            json.dumps(
                {
                    "dry_run": False,
                    "companies": len(companies),
                    "calendar": result,
                    "theses_updated": len(updated),
                    "items": updated,
                },
                ensure_ascii=False,
                indent=1,
            )
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
