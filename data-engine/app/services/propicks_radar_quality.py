"""Overlay de calidad del radar ProPicks+DCA (datos de tenant, en tiempo de lectura).

NUNCA se persiste en los snapshots públicos de precio: el embudo ProPicks y
los fundamentales son datos del tenant. Se calcula por petición para las
empresas listadas y alimenta el filtro ``quality=clear`` y la marca por fila.

Regla quality-v1 (propicks_dca_radar.quality_checks): un input ausente nunca
pasa. Liquidez = mediana de close*volume de las últimas 20 sesiones con datos;
``market_cap`` solo cuenta en USD (la política exige cap>=1B USD: otra divisa
se declara ausente antes que convertir con un tipo de cambio no verificado).
"""

from __future__ import annotations

import logging
from datetime import date
from statistics import median

from sqlalchemy import func, select
from sqlalchemy import text as sa_text
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import (
    CalculatedMetric,
    Company,
    FinancialFact,
    MarketPrice,
    ProPickCandidate,
    ProPickRun,
)
from app.services.propicks_dca_radar import quality_checks
from app.services.propicks_funnel_service import LEVERAGE_METRIC
from app.valuation.currency import (
    MINOR_UNITS,
    SUFFIX_QUOTE_UNIT,
    _ticker_suffix,
    normalize_currency,
)
from app.valuation.financial_snapshot import _period_type

logger = logging.getLogger(__name__)

FCF_METRIC = "free_cash_flow"
MARKET_CAP_METRIC = "market_cap"
LIQUIDITY_SESSIONS = 20


def _latest_run_id(db: Session) -> int | None:
    return db.scalar(
        select(ProPickRun.id)
        .where(ProPickRun.status == "completed", *tenant_filters(db, ProPickRun))
        .order_by(ProPickRun.as_of.desc())
        .limit(1)
    )


def _funnel_passed(db: Session, run_id: int | None) -> set[int]:
    if run_id is None:
        return set()
    return set(db.scalars(
        select(ProPickCandidate.company_id)
        .where(ProPickCandidate.run_id == run_id, ProPickCandidate.passed.is_(True))
    ).all())


def _latest_metric_values(db: Session, company_ids: list[int], metric: str) -> dict[int, float]:
    if not company_ids:
        return {}
    latest_period = (
        select(
            CalculatedMetric.company_id.label("company_id"),
            func.max(CalculatedMetric.period).label("max_period"),
        )
        .where(
            CalculatedMetric.company_id.in_(company_ids),
            CalculatedMetric.metric == metric,
            *tenant_filters(db, CalculatedMetric),
        )
        .group_by(CalculatedMetric.company_id)
        .subquery()
    )
    rows = db.execute(
        select(CalculatedMetric.company_id, CalculatedMetric.value).join(
            latest_period,
            (CalculatedMetric.company_id == latest_period.c.company_id)
            & (CalculatedMetric.period == latest_period.c.max_period),
        ).where(CalculatedMetric.metric == metric, *tenant_filters(db, CalculatedMetric))
    ).all()
    return {int(cid): float(value) for cid, value in rows if value is not None}


def _fcf_pairs(db: Session, company_ids: list[int]) -> dict[int, tuple[float, float, bool]]:
    """Dos últimos años fiscales con FCF; comparables = misma unidad y años seguidos."""
    if not company_ids:
        return {}
    # Proyeccion de columnas (fiabilidad r18): financial_facts FCF son
    # ~396.000 filas en produccion y la entidad completa se hidrataba para
    # 200 empresas en cada lectura de /propicks/unified; solo se usan estas
    # seis columnas (period/fiscal_quarter clasifican FY, unit/value comparan).
    rows = db.execute(
        select(
            FinancialFact.company_id,
            FinancialFact.fiscal_year,
            FinancialFact.period,
            FinancialFact.fiscal_quarter,
            FinancialFact.unit,
            FinancialFact.value,
        )
        .where(
            FinancialFact.company_id.in_(company_ids),
            FinancialFact.metric == FCF_METRIC,
            FinancialFact.fiscal_year.is_not(None),
            *tenant_filters(db, FinancialFact),
        )
        .order_by(FinancialFact.company_id, FinancialFact.fiscal_year.desc(), FinancialFact.id.desc())
    ).all()
    by_company: dict[int, list] = {}
    for fact in rows:
        # Solo ejercicios fiscales completos: un Q3 con fiscal_year relleno
        # NO es comparable con un FY (misma clasificacion que el snapshot:
        # acepta FY/ANNUAL y filas legadas sin trimestre con periodo anual).
        if _period_type(fact.period, fact.fiscal_quarter) != "FY":
            continue
        facts = by_company.setdefault(fact.company_id, [])
        if not any(f.fiscal_year == fact.fiscal_year for f in facts):
            facts.append(fact)
    out: dict[int, tuple[float, float, bool]] = {}
    for cid, facts in by_company.items():
        if len(facts) < 2:
            continue
        current, previous = facts[0], facts[1]
        comparable = (current.unit == previous.unit
                      and current.fiscal_year == (previous.fiscal_year or 0) + 1)
        out[cid] = (float(current.value), float(previous.value), comparable)
    return out


def _fundamentals_age_days(db: Session, company_ids: list[int], *, as_of: date) -> dict[int, int]:
    if not company_ids:
        return {}
    rows = db.execute(
        select(FinancialFact.company_id, func.max(FinancialFact.filed))
        .where(FinancialFact.company_id.in_(company_ids), *tenant_filters(db, FinancialFact))
        .group_by(FinancialFact.company_id)
    ).all()
    return {int(cid): (as_of - filed).days for cid, filed in rows if filed is not None}


# nosemgrep: gerarai-tenant-raw-sql -- market_prices es global (sin tenant); ids ligados como arrays tipados.
# Plan en prod (EXPLAIN del piloto, 3 dic): el filtro upper(trim(coalesce(quote_currency))) se estima
# mal (rows=37, real 4.551) y PG elige Index Scan por ix_market_prices_company_id + Sort. Lo corrige la
# migracion 0149 (CREATE STATISTICS sobre esa expresion), no esta consulta: reordenar el ORDER BY (#6675)
# no cambio el plan.
_LIQUIDITY_LATERAL_PG = """
    SELECT m.id
    FROM unnest(CAST(:ids AS integer[])) AS v(cid)
    CROSS JOIN LATERAL (
      SELECT id FROM market_prices
      WHERE company_id = v.cid AND close IS NOT NULL AND close > 0
        AND volume IS NOT NULL AND volume > 0
        AND (upper(trim(coalesce(quote_currency, ''))) = 'USD'
             OR (upper(trim(coalesce(quote_currency, ''))) = ''
                 AND v.cid = ANY(CAST(:verified AS integer[]))))
      ORDER BY date DESC LIMIT :sessions
    ) m
"""


def _liquidity_row_ids(db: Session, company_ids: list[int], verified_legacy: list[int]) -> list[int]:
    """Ids de las ultimas LIQUIDITY_SESSIONS sesiones validas por empresa.

    (company_id, date) es unico, asi que una fila = una sesion. La verificacion
    de unidad USD (incluidas filas legacy sin unidad, por empresa) se aplica
    aqui, de modo que una sesion descartada no consume cupo de las 20.
    """
    if db.get_bind().dialect.name == "postgresql":
        try:
            with db.begin_nested():
                return list(db.scalars(sa_text(_LIQUIDITY_LATERAL_PG), {
                    "ids": company_ids, "verified": verified_legacy, "sessions": LIQUIDITY_SESSIONS,
                }).all())
        except Exception:  # noqa: BLE001 - la ruta generica da el mismo resultado
            logger.warning("liquidez: LATERAL no disponible, ventana generica", exc_info=True)
    unit = func.upper(func.trim(func.coalesce(MarketPrice.quote_currency, "")))
    unit_ok = (unit == "USD") | ((unit == "") & MarketPrice.company_id.in_(verified_legacy or [-1]))
    ranked = (
        select(
            MarketPrice.id.label("id"),
            func.row_number()
            .over(partition_by=MarketPrice.company_id, order_by=MarketPrice.date.desc())
            .label("session_rank"),
        )
        .where(
            MarketPrice.company_id.in_(company_ids),
            MarketPrice.close.is_not(None),
            MarketPrice.close > 0,
            MarketPrice.volume.is_not(None),
            MarketPrice.volume > 0,
            unit_ok,
        )
        .subquery("liquidity_ranked")
    )
    return list(db.scalars(select(ranked.c.id).where(ranked.c.session_rank <= LIQUIDITY_SESSIONS)).all())


def _liquidity(
    db: Session, company_ids: list[int], companies: dict[int, object] | None = None
) -> dict[int, tuple[float | None, int]]:
    """Mediana de close*volume y nº de sesiones, sobre las últimas 20 con datos.

    La BD solo devuelve las 20 sesiones (fechas distintas) mas recientes por
    empresa que ya cumplen el filtro de unidad; antes traia TODO el historico
    de precios de cada empresa (~2.500 filas x 200 empresas) para quedarse con
    20. Mismo resultado: la verificacion USD de filas legacy es por empresa y
    se aplica en SQL, de modo que ninguna fecha "gastada" desplaza a otra.
    """
    if not company_ids:
        return {}
    if companies is None:
        companies = {
            row.id: row
            for row in db.execute(
                select(Company.id, Company.ticker, Company.currency).where(
                    Company.id.in_(company_ids)
                )
            ).all()
        }
    verified_legacy = [
        cid for cid, company in companies.items()
        if _legacy_unit_is_verified_usd(company.ticker, company.currency)  # type: ignore[attr-defined]
    ]
    session_ids = _liquidity_row_ids(db, company_ids, verified_legacy)
    rows = db.execute(
        select(MarketPrice.company_id, MarketPrice.date, MarketPrice.close, MarketPrice.volume,
               MarketPrice.quote_currency)
        .where(MarketPrice.id.in_(session_ids))
        .order_by(MarketPrice.company_id, MarketPrice.date.desc(), MarketPrice.id.desc())
    ).all() if session_ids else []
    by_company: dict[int, list[float]] = {}
    seen_dates: dict[int, set] = {}
    for cid, day, close, volume, _quote_currency in rows:
        cid = int(cid)
        # La unidad (USD declarada o legacy verificable por empresa) ya la
        # filtro la BD en _liquidity_row_ids; aqui solo queda el dedupe.
        if day in seen_dates.setdefault(cid, set()):
            continue
        seen_dates[cid].add(day)
        dollars = by_company.setdefault(cid, [])
        if len(dollars) < LIQUIDITY_SESSIONS:
            dollars.append(float(close) * float(volume))
    return {cid: (median(dollars), len(dollars)) for cid, dollars in by_company.items()}


def _legacy_unit_is_verified_usd(ticker: str | None, company_currency: str | None) -> bool:
    """Unidad legacy compatible con USD SOLO con evidencia explicita.

    Misma precedencia que ``listing_quote_unit`` (subunidad declarada >
    sufijo del ticker > divisa declarada), pero SIN su fallback USD por
    omision: ``listing_currency("Q", "")`` devuelve USD sin saber nada de
    la unidad real, y ``Q.L`` con ficha "USD" (el default del
    enriquecimiento) cotiza en peniques. Sin evidencia positiva de USD la
    fila legacy no cuenta.
    """
    declared = (company_currency or "").strip()
    if declared and (declared in MINOR_UNITS or declared.upper() in MINOR_UNITS):
        return False  # subunidad declarada (GBX...): nunca USD
    suffix = _ticker_suffix(ticker or "")
    if suffix and suffix in SUFFIX_QUOTE_UNIT:
        suffix_major, _ = normalize_currency(SUFFIX_QUOTE_UNIT[suffix])
        return suffix_major == "USD"  # hoy ningun sufijo conocido es USD
    declared_major, _ = normalize_currency(company_currency)
    return declared_major == "USD"


def quality_for_companies(db: Session, company_ids: list[int], *, as_of: date) -> dict[int, dict]:
    """Veredicto quality-v1 por empresa; inputs ausentes nunca pasan."""
    if not company_ids:
        return {}
    # Solo id/ticker/currency/sector: la ficha completa no se lee aqui.
    companies = {
        row.id: row
        for row in db.execute(
            select(Company.id, Company.ticker, Company.currency, Company.sector).where(
                Company.id.in_(company_ids)
            )
        ).all()
    }
    passed = _funnel_passed(db, _latest_run_id(db))
    leverage = _latest_metric_values(db, company_ids, LEVERAGE_METRIC)
    market_caps = _latest_metric_values(db, company_ids, MARKET_CAP_METRIC)
    fcf = _fcf_pairs(db, company_ids)
    ages = _fundamentals_age_days(db, company_ids, as_of=as_of)
    liquidity = _liquidity(db, company_ids, companies)

    out: dict[int, dict] = {}
    for cid in company_ids:
        company = companies.get(cid)
        if company is None:
            continue
        pair = fcf.get(cid)
        dollar_median, sessions = liquidity.get(cid, (None, 0))
        # La política exige cap>=1B USD: otra divisa se declara ausente antes
        # que convertir con un tipo de cambio no verificado.
        market_cap = market_caps.get(cid) if (company.currency or "").upper() == "USD" else None
        verdict = quality_checks(
            sector=company.sector or "",
            funnel_passed=cid in passed,
            leverage=leverage.get(cid),
            fcf_current=pair[0] if pair else None,
            fcf_previous=pair[1] if pair else None,
            periods_comparable=pair[2] if pair else False,
            fundamentals_age_days=ages.get(cid),
            median_dollar_volume=dollar_median,
            volume_sessions=sessions,
            market_cap_usd=market_cap,
        )
        verdict["market_cap_usd"] = market_cap
        out[cid] = verdict
    return out
