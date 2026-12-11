"""Informe de posiciones propias sin tesis publicada (auditoria 3, hueco P1 n. 9).

La cobertura propia (docs/value/README.md, seccion 3.1) responde que parte de
lo que el usuario ya tiene (cartera + watchlist) muestra una tesis publicada
en SU tenant al entrar. El 2026-12-03 estaba en 15/48: sin tesis ni valor
justo, el veredicto del motor es `sin_base` con confianza 0.

Este script es la lista exacta que faltaba para cerrar el hueco: para cada
empresa en cartera o watchlist del tenant, dice si tiene tesis publicada y,
si no la tiene, cual es su ultima version y por que no esta publicada. No
genera ni cambia tesis: solo lee y escribe el informe.

Los conteos salen de `app.services.value_metrics.tenant_coverage` (la misma
funcion que alimenta el metrics JSON). Titular y lista se leen dentro de la
misma transaccion (REPEATABLE READ en PostgreSQL) para que no diverjan entre
consultas; si no, una publicacion concurrente podria dejar el titular y la
lista en cortes distintos. La causa de cada borrador sale de
`scripts.blocked_theses_report.classify` (lo que el motor declara en
`valuation_basis`); una empresa sin ninguna version se declara como tal y no
se le supone una causa.

No inventa: un ticker sin tesis no recibe valor justo, veredicto ni tesis
borrador de este script. Generar la tesis es otro paso (ver
docs/value/tesis-cobertura-runbook.md) y exige datos reales de produccion.

Uso (dry-run: solo lee y escribe el informe):

    python scripts/missing_theses_report.py --tenant 2
    python scripts/missing_theses_report.py --tenant 2 --tickers AAPL,MSFT
    python scripts/missing_theses_report.py --tenant 2 --output /tmp/missing.json

Salida: JSON con la cobertura, el total sin tesis, causas agrupadas, la lista
de posiciones sin tesis (con su ultima version y accion recomendada) y la
lista de tickers cubiertos para contrastar los conteos.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models.entities import Company, Position, ThesisVersion, WatchItem  # noqa: E402
from app.services.value_metrics import tenant_coverage  # noqa: E402
from scripts.blocked_theses_report import classify  # noqa: E402

# Tenant del propietario (el mismo valor por defecto que
# scripts/blocked_theses_report.py).
OWNER_TENANT_ID = 2


def _held_companies(db, *, tenant_id: int) -> list[tuple[Company, str]]:
    """Empresas en cartera o watchlist del tenant, con su origen.

    Misma definicion que `value_metrics._held_company_ids`: posicion abierta
    (`quantity <> 0`, admite cortos) o `watch_items` por ticker (upper a ambos
    lados). Una empresa en ambas cuenta una sola vez, con origen
    ``cartera+watchlist``. Un simbolo de watchlist sin fila en `companies` no
    es una empresa y no puede tener tesis: se ignora, igual que en la
    cobertura.
    """
    portfolio_ids = {
        int(company_id)
        for company_id in db.execute(
            select(Position.company_id).where(
                Position.tenant_id == tenant_id,
                Position.quantity != 0,
            )
        ).scalars()
    }
    watchlist_ids = {
        int(company_id)
        for company_id in db.execute(
            select(Company.id)
            .join(
                WatchItem,
                func.upper(Company.ticker) == func.upper(WatchItem.symbol),
            )
            .where(WatchItem.tenant_id == tenant_id)
        ).scalars()
    }
    held_ids = sorted(portfolio_ids | watchlist_ids)
    if not held_ids:
        return []
    companies = (
        db.execute(select(Company).where(Company.id.in_(held_ids))).scalars().all()
    )
    out: list[tuple[Company, str]] = []
    for company in companies:
        in_portfolio = int(company.id) in portfolio_ids
        in_watchlist = int(company.id) in watchlist_ids
        source = (
            "cartera+watchlist"
            if in_portfolio and in_watchlist
            else ("cartera" if in_portfolio else "watchlist")
        )
        out.append((company, source))
    out.sort(key=lambda pair: str(pair[0].ticker or "").upper())
    return out


def _latest_theses(db, *, tenant_id: int, company_ids: list[int]) -> dict[int, ThesisVersion]:
    """Ultima version por empresa (por `version` desc), sin filtrar estado.

    Filtrar antes dejaria ver una v1 draft de una empresa ya publicada en v2;
    la ultima version es la que manda para la causa, igual que en
    `blocked_theses_report`.
    """
    if not company_ids:
        return {}
    rows = (
        db.execute(
            select(ThesisVersion)
            .where(
                ThesisVersion.tenant_id == tenant_id,
                ThesisVersion.company_id.in_(company_ids),
            )
            .order_by(ThesisVersion.company_id, ThesisVersion.version.desc())
        )
        .scalars()
        .all()
    )
    latest: dict[int, ThesisVersion] = {}
    for thesis in rows:
        latest.setdefault(int(thesis.company_id), thesis)
    return latest


def _latest_published(db, *, tenant_id: int, company_ids: list[int]) -> dict[int, ThesisVersion]:
    """Ultima version PUBLICADA por empresa.

    La cobertura propia (README 3.1) cuenta «existe una published en el
    tenant», no «la ultima version es published»: una v1 publicada con una v2
    en draft sigue cubierta, porque lo publicado es lo que ve el usuario. Esta
    es la misma regla que `tenant_coverage`, asi que el titular y la lista no
    pueden divergir.
    """
    if not company_ids:
        return {}
    rows = (
        db.execute(
            select(ThesisVersion)
            .where(
                ThesisVersion.tenant_id == tenant_id,
                ThesisVersion.company_id.in_(company_ids),
                ThesisVersion.status == "published",
            )
            .order_by(ThesisVersion.company_id, ThesisVersion.version.desc())
        )
        .scalars()
        .all()
    )
    published: dict[int, ThesisVersion] = {}
    for thesis in rows:
        published.setdefault(int(thesis.company_id), thesis)
    return published


def build_report(
    db,
    *,
    tenant_id: int,
    tickers: set[str] | None = None,
    limit: int | None = None,
) -> dict:
    coverage = tenant_coverage(db, tenant_id)
    held = _held_companies(db, tenant_id=tenant_id)
    latest = _latest_theses(
        db, tenant_id=tenant_id, company_ids=[int(c.id) for c, _ in held]
    )
    published = _latest_published(
        db, tenant_id=tenant_id, company_ids=[int(c.id) for c, _ in held]
    )

    missing: list[dict] = []
    covered_tickers: list[str] = []
    for company, source in held:
        ticker = str(company.ticker or "").upper()
        thesis = latest.get(int(company.id))
        if int(company.id) in published:
            # Cubierta aunque la ultima version sea un draft en curso: lo
            # publicado es lo que ve el usuario (misma regla que
            # tenant_coverage).
            covered_tickers.append(ticker)
            continue
        if thesis is None:
            details: dict = {
                "causes": ["sin tesis generada (sin versiones en el tenant)"],
                "actions": [
                    "generar la tesis con el flujo propio "
                    "(POST /api/thesis/generate o /generate-async) y aprobarla "
                    "con POST /api/thesis/{ticker}/approve; sin tesis ni valor "
                    "justo el veredicto es sin_base con confianza 0"
                ],
            }
            item = {
                "ticker": ticker,
                "company": company.name,
                "source": source,
                "thesis_id": None,
                "version": None,
                "status": None,
                "rating": None,
                **details,
            }
        else:
            if thesis.status == "final":
                # Una tesis final ya es valuation_publishable: el paso es
                # revisarla y aprobarla a mano, NO regenerarla ni revisar
                # el trace. La aprobacion no es automatica: el endpoint
                # tambien exige insumos inferidos y version vigente.
                details = {
                    "causes": ["tesis final pendiente de revisión y aprobación manual"],
                    "actions": [
                        "revisar la tesis final y, si es correcta, aprobarla con "
                        "POST /api/thesis/{ticker}/approve (la aprobación es "
                        "manual y también exige insumos inferidos y versión "
                        "vigente); no regenerar: ya superó la evaluación "
                        "(valuation_publishable)"
                    ],
                    "missing_inputs": [],
                }
            else:
                details = classify(thesis)
            item = {
                "ticker": ticker,
                "company": company.name,
                "source": source,
                "thesis_id": int(thesis.id),
                "version": int(thesis.version),
                "status": thesis.status,
                "rating": thesis.rating,
                "missing_inputs": details.get("missing_inputs", []),
                "causes": details.get("causes", []),
                "actions": details.get("actions", []),
            }
            if "drivers_advisory" in details:
                item["drivers_advisory"] = details["drivers_advisory"]
        missing.append(item)
    # total_missing es el hueco global del tenant; el filtro por tickers y
    # el limite solo acotan lo mostrado, nunca el total.
    total_missing = len(missing)
    if tickers:
        missing = [item for item in missing if item["ticker"] in tickers]
    filtered_missing = len(missing)
    by_status: Counter[str] = Counter(
        str(item["status"] or "sin_tesis") for item in missing
    )
    by_cause: Counter[str] = Counter()
    for item in missing:
        by_cause.update(item["causes"])
    shown = missing[: max(limit, 0)] if limit is not None else missing

    total = coverage.holdings_total
    with_published = coverage.holdings_with_published_thesis
    return {
        "tenant_id": tenant_id,
        "generated_at": datetime.now(UTC).isoformat(),
        "coverage": {
            "holdings_total": total,
            "holdings_with_published_thesis": with_published,
            "holdings_with_decision_fields": coverage.holdings_with_decision_fields,
            # Sin valores no hay cobertura: se informa null, nunca 0 %.
            "coverage_pct": (
                round(100 * with_published / total, 1) if total > 0 else None
            ),
        },
        "total_missing": total_missing,
        "filtered_missing": filtered_missing,
        "by_status": dict(by_status),
        "by_cause": dict(by_cause.most_common()),
        "covered_tickers": sorted(covered_tickers),
        "items": shown,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", type=int, default=OWNER_TENANT_ID)
    parser.add_argument("--tickers", default="", help="Lista separada por comas; vacío = todas")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--output", default="", help="Ruta para guardar el JSON (opcional)")
    args = parser.parse_args()

    tickers = {item.strip().upper() for item in args.tickers.split(",") if item.strip()} or None

    # En PostgreSQL toda la lectura va en una sola instantanea (REPEATABLE
    # READ) para que el titular (tenant_coverage) y la lista lean el mismo
    # corte. Debe fijarse al hacer checkout de la conexion, ANTES de abrir
    # la transaccion: cambiarlo despues lanza InvalidRequestError.
    engine = SessionLocal.kw.get("bind")
    if engine is not None and engine.dialect.name == "postgresql":
        db = SessionLocal(
            bind=engine.execution_options(isolation_level="REPEATABLE READ")
        )
    else:
        db = SessionLocal()
    db.info["tenant_id"] = args.tenant
    try:
        report = build_report(
            db,
            tenant_id=args.tenant,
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
