"""Deriva `net_debt` (deuda total − caja) cuando falta y ambos lados existen.

El DCF genérico necesita deuda neta del mismo ejercicio. Muchas empresas
reportan deuda total y caja pero no el neto; el motor se queda en
`insufficient_data` por `net_debt`. Este script lo calcula con hechos
reportados del mismo periodo y lo guarda como DERIVADO, nunca como si lo
publicara la empresa.

No toca bancos: su deuda no es la del puente EV→equity de un DCF industrial.
No pisa un `net_debt` reportado.

    python scripts/derive_net_debt_facts.py --tenant 2
    python scripts/derive_net_debt_facts.py --tenant 2 --confirm
    python scripts/derive_net_debt_facts.py --tenant 2 --tickers ABNB,ADP --confirm
"""
from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models import Company, FinancialFact  # noqa: E402
from app.valuation.fact_reference import fact_confidence, usable_fact  # noqa: E402

SOURCE_TYPE = "DERIVED:net_debt=debt-cash"
DEBT_METRICS = ("total_debt",)
CASH_METRICS = ("cash_and_equivalents", "cash_and_cash_equivalents", "cash")
NET_DEBT_METRICS = ("net_debt",)


def _latest(db: Session, company_id: int, metrics: tuple[str, ...]) -> FinancialFact | None:
    rows = db.scalars(
        select(FinancialFact)
        .where(
            FinancialFact.company_id == company_id,
            FinancialFact.metric.in_(sorted(metrics)),
        )
        .order_by(
            FinancialFact.fiscal_year.desc().nullslast(),
            FinancialFact.filed.desc().nullslast(),
            FinancialFact.id.desc(),
        )
        .limit(30)
    ).all()
    return next((row for row in rows if usable_fact(row)), None)


def _same_period(left: FinancialFact, right: FinancialFact) -> bool:
    if left.fiscal_year is not None and right.fiscal_year is not None and left.fiscal_year != right.fiscal_year:
        return False
    if (left.fiscal_quarter or "").upper() != (right.fiscal_quarter or "").upper():
        return False
    return (left.period or "").upper() == (right.period or "").upper()


def _upsert(db: Session, company: Company, tenant_id: int, debt: FinancialFact, cash: FinancialFact, value: float) -> str:
    existing = db.scalar(
        select(FinancialFact).where(
            FinancialFact.company_id == company.id,
            FinancialFact.tenant_id == tenant_id,
            FinancialFact.metric == "net_debt",
            FinancialFact.period == debt.period,
            FinancialFact.source_type == SOURCE_TYPE,
        )
    )
    if existing is not None:
        existing.value = Decimal(str(round(value, 6)))
        existing.filed = debt.filed
        return "updated"
    reported = db.scalar(
        select(FinancialFact).where(
            FinancialFact.company_id == company.id,
            FinancialFact.tenant_id == tenant_id,
            FinancialFact.metric == "net_debt",
            FinancialFact.period == debt.period,
            FinancialFact.is_reported.is_(True),
        )
    )
    if reported is not None:
        return "reported_exists"
    db.add(
        FinancialFact(
            company_id=company.id,
            tenant_id=tenant_id,
            metric="net_debt",
            value=Decimal(str(round(value, 6))),
            unit=debt.unit or "USD",
            period=debt.period,
            fiscal_year=debt.fiscal_year,
            fiscal_quarter=debt.fiscal_quarter,
            source_type=SOURCE_TYPE,
            is_reported=False,
            is_adjusted=True,
            confidence=Decimal(str(round(min(fact_confidence(debt), fact_confidence(cash)), 4))),
            filed=debt.filed,
        )
    )
    return "inserted"


def derive_company(db: Session, company: Company, tenant_id: int) -> dict:
    if "bank" in (company.industry or "").lower():
        return {"ticker": company.ticker, "status": "skipped", "reason": "banco: net_debt no es el puente de un DCF industrial"}
    if _latest(db, company.id, NET_DEBT_METRICS) is not None:
        return {"ticker": company.ticker, "status": "skipped", "reason": "ya tiene net_debt"}
    debt = _latest(db, company.id, DEBT_METRICS)
    cash = _latest(db, company.id, CASH_METRICS)
    if debt is None:
        return {"ticker": company.ticker, "status": "skipped", "reason": "sin deuda total"}
    if cash is None:
        return {"ticker": company.ticker, "status": "skipped", "reason": "sin caja"}
    if not _same_period(debt, cash):
        return {
            "ticker": company.ticker,
            "status": "skipped",
            "reason": f"deuda y caja de periodos distintos ({debt.period} vs {cash.period})",
        }
    value = float(debt.value) - float(cash.value)
    outcome = _upsert(db, company, tenant_id, debt, cash, value)
    return {
        "ticker": company.ticker,
        "status": "derived" if outcome in {"inserted", "updated"} else "skipped",
        "reason": None if outcome in {"inserted", "updated"} else outcome,
        "period": debt.period,
        "net_debt": value,
        "action": outcome,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", type=int, default=2)
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument("--tickers", default="", help="Lista separada por comas; vacío = todas")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()

    tickers = {item.strip().upper() for item in args.tickers.split(",") if item.strip()} or None
    db = SessionLocal()
    db.info["tenant_id"] = args.tenant
    try:
        stmt = select(Company).order_by(Company.ticker)
        if tickers:
            stmt = stmt.where(Company.ticker.in_(sorted(tickers)))
        if args.limit is not None:
            stmt = stmt.limit(max(args.limit, 0))
        companies = list(db.scalars(stmt).all())
        results = []
        for company in companies:
            try:
                row = derive_company(db, company, args.tenant)
                if args.confirm and row["status"] == "derived":
                    db.commit()
                else:
                    db.rollback()
                results.append(row)
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                results.append({"ticker": company.ticker, "status": "error", "reason": f"{type(exc).__name__}: {exc}"[:300]})
        print(
            json.dumps(
                {
                    "dry_run": not args.confirm,
                    "companies": len(companies),
                    "derived": sum(1 for row in results if row["status"] == "derived"),
                    "skipped": sum(1 for row in results if row["status"] == "skipped"),
                    "errors": sum(1 for row in results if row["status"] == "error"),
                    "items": results,
                },
                ensure_ascii=False,
                indent=1,
            )
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
