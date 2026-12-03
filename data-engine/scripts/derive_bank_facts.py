"""Deriva book/tangible book, crecimiento y ROE para bancos, con aviso.

El motor bancario (`BankValuationEngine`) exige `tangible_book_value`,
`book_value_growth` y `roe` del mismo ejercicio que el balance. Muchos bancos
US no reportan esos tres conceptos como tags XBRL, así que la tesis cae en
`partial` y no se publica. Este script los calcula a partir de hechos ya
ingeridos y los guarda como hechos DERIVADOS (`is_reported=False`), nunca como
si los publicara la empresa.

Fórmulas (todas con el mismo periodo que el ancla de balance):
- `tangible_book_value` = patrimonio − goodwill − intangibles. Si los
  intangibles no están en el mismo periodo, se restan solo goodwill y se deja
  la fórmula en `source_type` (el motor lo enseña como input derivado).
- `book_value_growth` = tangible book actual / tangible book del ejercicio
  anterior − 1.
- `roe` = beneficio / tangible book medio. Si el beneficio es trimestral, se
  anualiza ×4 y se declara en la fórmula.

Uso (dry-run por defecto):

    python scripts/derive_bank_facts.py --tenant 2
    python scripts/derive_bank_facts.py --tenant 2 --confirm
    python scripts/derive_bank_facts.py --tenant 2 --tickers BAC,WFC --confirm

Salida: JSON con derivados, omitidos y motivos. Idempotente: actualiza el
hecho derivado existente del mismo periodo, no duplica.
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

SOURCE_TYPE = "DERIVED_BANK"
EQUITY_METRICS = ("total_equity", "stockholders_equity")
GOODWILL_METRICS = ("goodwill",)
INTANGIBLE_METRICS = ("intangible_assets",)
INCOME_METRICS = ("net_income", "net_income_total")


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
        .limit(20)
    ).all()
    return next((row for row in rows if usable_fact(row)), None)


def _same_period(left: FinancialFact | None, right: FinancialFact | None) -> bool:
    if left is None or right is None:
        return False
    if left.fiscal_year is not None and right.fiscal_year is not None:
        if left.fiscal_year != right.fiscal_year:
            return False
    if (left.fiscal_quarter or "").upper() != (right.fiscal_quarter or "").upper():
        return False
    return (left.period or "").upper() == (right.period or "").upper()


def _year(fact: FinancialFact | None) -> int | None:
    """Año del hecho: ``fiscal_year`` o los cuatro primeros dígitos del periodo."""
    if fact is None:
        return None
    if fact.fiscal_year is not None:
        return int(fact.fiscal_year)
    text = (fact.period or "").strip()
    return int(text[:4]) if len(text) >= 4 and text[:4].isdigit() else None


def _prior_year(db: Session, company_id: int, anchor: FinancialFact, metrics: tuple[str, ...]) -> FinancialFact | None:
    anchor_year = _year(anchor)
    if anchor_year is None:
        return None
    rows = db.scalars(
        select(FinancialFact)
        .where(
            FinancialFact.company_id == company_id,
            FinancialFact.metric.in_(sorted(metrics)),
        )
        .order_by(FinancialFact.filed.desc().nullslast(), FinancialFact.id.desc())
        .limit(80)
    ).all()
    quarter = (anchor.fiscal_quarter or "").upper()
    return next(
        (
            row
            for row in rows
            if usable_fact(row)
            and _year(row) == anchor_year - 1
            and (row.fiscal_quarter or "").upper() == quarter
        ),
        None,
    )


def _dec(value: float) -> Decimal:
    return Decimal(str(round(value, 6)))


def _upsert(
    db: Session,
    *,
    company_id: int,
    tenant_id: int,
    metric: str,
    value: float,
    unit: str,
    anchor: FinancialFact,
    source_type: str,
    confidence: float,
) -> str:
    reported = db.scalar(
        select(FinancialFact).where(
            FinancialFact.company_id == company_id,
            FinancialFact.tenant_id == tenant_id,
            FinancialFact.metric == metric,
            FinancialFact.period == anchor.period,
            FinancialFact.is_reported.is_(True),
        )
    )
    if reported is not None:
        return "reported_exists"
    existing = db.scalar(
        select(FinancialFact).where(
            FinancialFact.company_id == company_id,
            FinancialFact.tenant_id == tenant_id,
            FinancialFact.metric == metric,
            FinancialFact.period == anchor.period,
            FinancialFact.source_type == source_type,
        )
    )
    if existing is not None:
        existing.value = _dec(value)
        existing.confidence = Decimal(str(round(confidence, 4)))
        existing.filed = anchor.filed
        existing.is_reported = False
        existing.is_adjusted = True
        return "updated"
    db.add(
        FinancialFact(
            company_id=company_id,
            tenant_id=tenant_id,
            metric=metric,
            value=_dec(value),
            unit=unit,
            period=anchor.period,
            fiscal_year=anchor.fiscal_year,
            fiscal_quarter=anchor.fiscal_quarter,
            source_type=source_type,
            is_reported=False,
            is_adjusted=True,
            confidence=Decimal(str(round(confidence, 4))),
            filed=anchor.filed,
        )
    )
    return "inserted"


def derive_company(db: Session, company: Company, tenant_id: int) -> dict:
    equity = _latest(db, company.id, EQUITY_METRICS)
    goodwill = _latest(db, company.id, GOODWILL_METRICS)
    intangibles = _latest(db, company.id, INTANGIBLE_METRICS)
    income = _latest(db, company.id, INCOME_METRICS)
    if equity is None:
        return {"ticker": company.ticker, "status": "skipped", "reason": "sin patrimonio"}
    if goodwill is not None and not _same_period(equity, goodwill):
        return {"ticker": company.ticker, "status": "skipped", "reason": "goodwill de otro periodo"}
    if goodwill is None:
        return {"ticker": company.ticker, "status": "skipped", "reason": "sin goodwill del periodo"}

    intangibles_same = intangibles if _same_period(equity, intangibles) else None
    tangible = float(equity.value) - float(goodwill.value)
    formula = "eq-gw"
    if intangibles_same is not None:
        tangible -= float(intangibles_same.value)
        formula = "eq-gw-intang"
    if tangible <= 0:
        return {"ticker": company.ticker, "status": "skipped", "reason": "tangible book no positivo"}

    confidence = min(
        fact_confidence(equity),
        fact_confidence(goodwill),
        fact_confidence(intangibles_same) if intangibles_same is not None else 0.9,
    )
    result: dict = {"ticker": company.ticker, "status": "derived", "period": equity.period, "derived": {}}
    result["derived"]["tangible_book_value"] = _upsert(
        db,
        company_id=company.id,
        tenant_id=tenant_id,
        metric="tangible_book_value",
        value=tangible,
        unit=equity.unit or "USD",
        anchor=equity,
        source_type=f"{SOURCE_TYPE}:tangible={formula}",
        confidence=confidence,
    )
    if intangibles_same is None and intangibles is not None:
        result["warning_intangibles_period"] = intangibles.period

    prior_equity = _prior_year(db, company.id, equity, EQUITY_METRICS)
    prior_goodwill = _prior_year(db, company.id, equity, GOODWILL_METRICS) if prior_equity else None
    prior_intangibles = _prior_year(db, company.id, equity, INTANGIBLE_METRICS) if prior_equity else None
    prior_tangible: float | None = None
    if prior_equity is not None and prior_goodwill is not None:
        prior_tangible = float(prior_equity.value) - float(prior_goodwill.value)
        if prior_intangibles is not None:
            prior_tangible -= float(prior_intangibles.value)
    if prior_tangible is not None and prior_tangible > 0:
        growth = tangible / prior_tangible - 1
        result["derived"]["book_value_growth"] = _upsert(
            db,
            company_id=company.id,
            tenant_id=tenant_id,
            metric="book_value_growth",
            value=growth,
            unit="fraction",
            anchor=equity,
            source_type=f"{SOURCE_TYPE}:growth=tb/tb_prev-1",
            confidence=min(confidence, fact_confidence(prior_equity) if prior_equity else confidence),
        )
    else:
        result["skipped_book_value_growth"] = "sin tangible book del ejercicio anterior"

    if income is not None and _same_period(equity, income):
        annualized = float(income.value)
        factor = 1.0
        if (income.fiscal_quarter or "").upper() in {"Q1", "Q2", "Q3", "Q4"}:
            annualized *= 4
            factor = 4.0
        average = (tangible + prior_tangible) / 2 if prior_tangible and prior_tangible > 0 else tangible
        if average > 0:
            roe = annualized / average
            result["derived"]["roe"] = _upsert(
                db,
                company_id=company.id,
                tenant_id=tenant_id,
                metric="roe",
                value=roe,
                unit="fraction",
                anchor=equity,
                source_type=f"{SOURCE_TYPE}:roe=ni_x{factor:g}/avg_tb",
                confidence=min(confidence, fact_confidence(income)),
            )
    else:
        result["skipped_roe"] = "sin beneficio del mismo periodo"
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", type=int, default=2)
    parser.add_argument("--confirm", action="store_true", help="Escribe los hechos derivados")
    parser.add_argument("--tickers", default="", help="Lista separada por comas; vacío = bancos")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()

    tickers = {item.strip().upper() for item in args.tickers.split(",") if item.strip()} or None
    db = SessionLocal()
    db.info["tenant_id"] = args.tenant
    try:
        stmt = select(Company).where(Company.industry.ilike("%bank%"))
        if tickers:
            stmt = stmt.where(Company.ticker.in_(sorted(tickers)))
        stmt = stmt.order_by(Company.ticker)
        if args.limit is not None:
            stmt = stmt.limit(max(args.limit, 0))
        companies = db.scalars(stmt).all()
        results = []
        for company in companies:
            try:
                row = derive_company(db, company, args.tenant)
                if args.confirm and row["status"] == "derived":
                    db.commit()
                else:
                    db.rollback()
                results.append(row)
            except Exception as exc:  # noqa: BLE001 - una empresa rota no frena el lote
                db.rollback()
                results.append(
                    {"ticker": company.ticker, "status": "error", "reason": f"{type(exc).__name__}: {exc}"[:300]}
                )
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
