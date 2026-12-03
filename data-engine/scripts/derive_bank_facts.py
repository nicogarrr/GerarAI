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
  anterior − 1. SOLO con la misma base en ambos años (auditor 1: si un año
  resta intangibles y el otro no, el growth mezcla bases y sale cualquier
  cosa); con bases mezcladas se salta y queda el motivo en la salida.
- `return_on_tangible_equity` (alias `roe` para el motor) = beneficio /
  tangible book medio; la media solo usa el año anterior si las bases
  coinciden, si no, el tangible actual declarado en la fórmula.

Beneficio trimestral: Q1 es trimestre suelto por definición. En Q2-Q4 se
verifica si la serie del ejercicio acumula (YTD) comparando con los
trimestres anteriores del mismo año: firma YTD = valores positivos,
estrictamente crecientes y acumulado >= Q1 × (1 + 0,5 por trimestre extra);
si acumula, el trimestre suelto es la diferencia contra el YTD anterior y se
anualiza ×4. Si no hay trimestres anteriores para verificar, se anualiza ×4
declarándolo en la fórmula (`ni_x4_sin_verificar_ytd`).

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
ROTE_METRIC = "return_on_tangible_equity"
QUARTER_ORDER = {"Q1": 1, "Q2": 2, "Q3": 3, "Q4": 4}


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


def _prior_quarter_facts(
    db: Session, company_id: int, metric: str, year: int, upto: int
) -> dict[str, FinancialFact]:
    """Hechos del mismo año para Q1..Q(upto-1), la versión usable más reciente."""
    rows = db.scalars(
        select(FinancialFact)
        .where(FinancialFact.company_id == company_id, FinancialFact.metric == metric)
        .order_by(FinancialFact.filed.desc().nullslast(), FinancialFact.id.desc())
        .limit(200)
    ).all()
    out: dict[str, FinancialFact] = {}
    for row in rows:
        quarter = (row.fiscal_quarter or "").upper()
        if (
            usable_fact(row)
            and _year(row) == year
            and QUARTER_ORDER.get(quarter, 99) < upto
            and quarter not in out
        ):
            out[quarter] = row
    return out


def _annualized_income(db: Session, company_id: int, income: FinancialFact) -> tuple[float, str]:
    """Beneficio anualizado y su fórmula, verificando YTD vs trimestre suelto.

    Q1 es trimestre suelto por definición (YTD Q1 == Q1). En Q2-Q4 la firma
    YTD es una serie positiva y estrictamente creciente con el acumulado >=
    Q1 × (1 + 0,5 por trimestre extra): un acumulado de n trimestres vale al
    menos eso si ningún trimestre es menor que la mitad del primero. Confirma-
    da la acumulación, el trimestre suelto es la diferencia contra el YTD
    anterior. Sin trimestres anteriores no se puede verificar: se anualiza ×4
    y queda declarado en la fórmula.
    """
    value = float(income.value)
    quarter = (income.fiscal_quarter or "").upper()
    if quarter not in QUARTER_ORDER:
        return value, "ni"
    if quarter == "Q1":
        return value * 4, "ni_x4"
    n = QUARTER_ORDER[quarter]
    year = _year(income)
    priors = (
        _prior_quarter_facts(db, company_id, income.metric, year, n) if year is not None else {}
    )
    if len(priors) < n - 1:
        return value * 4, "ni_x4_sin_verificar_ytd"
    series = [float(priors[f"Q{i}"].value) for i in range(1, n)] + [value]
    if (
        all(item > 0 for item in series)
        and all(series[i] > series[i - 1] for i in range(1, n))
        and series[-1] >= series[0] * (1 + 0.5 * (n - 1))
    ):
        standalone = series[-1] - series[-2]
        return standalone * 4, f"ni_q=(ytd{quarter[1]}-ytd{n - 1})x4"
    return value * 4, "ni_x4"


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
    prior_formula: str | None = None
    if prior_equity is not None and prior_goodwill is not None:
        prior_tangible = float(prior_equity.value) - float(prior_goodwill.value)
        prior_formula = "eq-gw"
        if prior_intangibles is not None:
            prior_tangible -= float(prior_intangibles.value)
            prior_formula = "eq-gw-intang"
    # Auditor 1 (#6699): growth y ROTE solo con la MISMA base en ambos años;
    # si un año resta intangibles y el otro no, la razón mezcla magnitudes.
    same_base = prior_formula is not None and prior_formula == formula
    if prior_tangible is not None and prior_tangible > 0 and same_base:
        growth = tangible / prior_tangible - 1
        result["derived"]["book_value_growth"] = _upsert(
            db,
            company_id=company.id,
            tenant_id=tenant_id,
            metric="book_value_growth",
            value=growth,
            unit="fraction",
            anchor=equity,
            source_type=f"{SOURCE_TYPE}:growth=tb({formula})/tb_prev({prior_formula})-1",
            confidence=min(confidence, fact_confidence(prior_equity) if prior_equity else confidence),
        )
    elif prior_tangible is not None and prior_tangible > 0:
        result["skipped_book_value_growth"] = (
            f"bases mezcladas: actual {formula} vs anterior {prior_formula}"
        )
    else:
        result["skipped_book_value_growth"] = "sin tangible book del ejercicio anterior"

    if income is not None and _same_period(equity, income):
        annualized, income_formula = _annualized_income(db, company.id, income)
        average = (
            (tangible + prior_tangible) / 2
            if prior_tangible is not None and prior_tangible > 0 and same_base
            else tangible
        )
        average_formula = "avg_tb" if (prior_tangible is not None and prior_tangible > 0 and same_base) else "tb"
        if average > 0:
            rote = annualized / average
            result["derived"][ROTE_METRIC] = _upsert(
                db,
                company_id=company.id,
                tenant_id=tenant_id,
                metric=ROTE_METRIC,
                value=rote,
                unit="fraction",
                anchor=equity,
                source_type=f"{SOURCE_TYPE}:rote={income_formula}/{average_formula}",
                confidence=min(confidence, fact_confidence(income)),
            )
    else:
        result[f"skipped_{ROTE_METRIC}"] = "sin beneficio del mismo periodo"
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
