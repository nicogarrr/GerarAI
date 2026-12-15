"""ProPicks funnel v1 (big-data stage): deterministic ranking of the whole
research universe from persisted metrics and facts.

Design (2026-09-25):
- Universe: every company in the tenant (US SEC + EUR ESEF).
- Hard gates: metric coverage, earnings consistency, leverage (when the
  metric exists), and a sector-aware quality gate (financials use ROE vs
  cost-of-equity proxy because ROIC is not meaningful for banks/insurers —
  same reason Greenblatt excludes them from the Magic Formula).
- Ranking: percentile-ranked composite of quality/growth components with
  declared weights; missing components are excluded and weights renormalized
  (declared in the per-company coverage map, never imputed). This is THE
  missing-data criterion across GerarAI scores: a category/component without
  data never counts as a neutral 50 (or 0); it leaves the weighted sum, the
  remaining weights renormalize, coverage is declared, and below the minimum
  score coverage (MIN_SCORE_COVERAGE_RATIO of the applicable weight) the
  company does not rank.
- Declared bias: the ranking weights quality/growth only. Valuation (yield)
  and momentum carry NO weight, so an expensive quality company can lead:
  a high rank does not mean cheap or trending. Valuation enters only as an
  exact-tie breaker (see below); momentum stays observational. Adding either
  as a weighted component would change the ranking without PIT/OOS
  validation, so it is deliberately not done here.
- One entry per issuer: when several share classes of the same company pass
  the gates (GOOG/GOOGL), only the class with the highest average volume in
  market_prices (last 90 days) is ranked; the others fail with the gate
  ``clase_duplicada:<canonical ticker>`` (explicit class map plus a
  conservative name/exchange/ticker-root fallback).
- Valuation and momentum are NOT weighted in v1: they need price series /
  yield facts with universe coverage (phase F2). The observational value
  factor (factors-v0) only breaks EXACT score ties, and only when both
  tied companies have it (absence never wins or loses a tie: no imputation,
  no presence bias). Everything here is reproducible from the DB.

Methodology is documented in the frontend /metodologia page.
"""

from __future__ import annotations

import math
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import cmp_to_key
from threading import Lock
from typing import Any

from sqlalchemy import func, select, text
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
from app.valuation.irr_pit_backtest import LookAheadError


class ProPickRunBusy(RuntimeError):
    """Ya hay un embudo ProPicks en curso (UI, otra pestaña o el worker)."""


# A16 flujos (F-4 de A15): el embudo recorre todo el universo (~43 s
# medidos en A11) y no tenía candado: reintentar tras el timeout del
# cliente apilaba un segundo embudo completo concurrente con el primero
# — el amplificador A11 en la capa UI — y el run diario del worker podía
# coincidir con el manual. Candado global (el universo es público, no por
# tenant: N tenants no deben multiplicar el trabajo) con el mismo patrón
# de lease advisory de IBKR; en sqlite (tests) un Lock local equivalente.
_RUN_LOCK_NAMESPACE = 0x50524F50  # "PROP"
_LOCAL_RUN_LOCK = Lock()


@contextmanager
def _run_lease(db: Session):
    engine = db.get_bind()
    if engine.dialect.name == "sqlite":
        if not _LOCAL_RUN_LOCK.acquire(blocking=False):
            raise ProPickRunBusy("Ya hay una selección ProPicks en curso.")
        try:
            yield
        finally:
            _LOCAL_RUN_LOCK.release()
        return
    if engine.dialect.name != "postgresql":
        yield
        return
    with engine.connect() as lease:
        acquired = lease.scalar(
            text("SELECT pg_try_advisory_lock(:ns, 0)"), {"ns": _RUN_LOCK_NAMESPACE}
        )
        lease.commit()
        if not acquired:
            raise ProPickRunBusy("Ya hay una selección ProPicks en curso.")
        try:
            yield
        finally:
            try:
                lease.execute(
                    text("SELECT pg_advisory_unlock(:ns, 0)"),
                    {"ns": _RUN_LOCK_NAMESPACE},
                )
                lease.commit()
            except BaseException:
                # Nunca devolver al pool una conexión con el lock de sesión.
                lease.invalidate()
                raise


# Nombre publico para las rutas que corren el embudo fuera de execute_run
# (joyas y revision IA, A17): mismo candado global, misma semantica 409.
funnel_lease = _run_lease


# --- Funnel constants (declared; tune only with an explicit decision) -------

# Quality metrics whose presence counts towards coverage (wacc excluded: it
# is the hurdle, not a quality signal).
COVERAGE_METRICS = (
    "roic",
    "cfroi_approx",
    "fcf_margin_5y",
    "owner_earnings_5y",
    "net_margin_5y",
    "roe_5y",
    "roa_5y",
    "capex_to_da_5y",
    "quality_moat_score_v2",
)
MIN_COVERAGE = 6  # of 9 coverage metrics

CONSISTENCY_YEARS = 5          # last N fiscal years with net_income facts
CONSISTENCY_MIN_POSITIVE = 4   # of those N years (Graham/Buffett stability)
CONSISTENCY_MIN_YEARS_DATA = 4  # fewer years -> not enough evidence

LEVERAGE_METRIC = "net_debt_to_ebitda"  # US coverage today; EUR declared missing
LEVERAGE_MAX = 3.0

MIN_GROWTH_YEARS = 3  # revenue CAGR needs at least this span of fiscal years

# Ventana fija del CAGR de ingresos: los 5 ejercicios mas recientes
# (REVENUE_CAGR_YEARS ejercicios, REVENUE_CAGR_YEARS - 1 anos de span cuando
# los ejercicios son consecutivos). Antes el CAGR abarcaba TODOS los
# ejercicios disponibles y dos empresas con historias distintas salian con
# ventanas distintas bajo la misma etiqueta (p. ej. el mismo 16,9 % para
# AAPL y ABNB con spans diferentes): no comparable. Con menos de 5
# ejercicios pero al menos MIN_GROWTH_YEARS se usa la ventana disponible
# y se etiqueta con su rango real (ver _revenue_cagr_with_window).
REVENUE_CAGR_YEARS = 5

# Composite score weights (renormalized when a component is missing).
# Spreads dominate: long-run return tracks return on invested capital
# (Munger/Fundsmith) minus the cost of that capital.
# NOTE the declared bias: every component is quality/growth; valuation and
# momentum weight 0 here (see module docstring). Do not add them as weights
# without PIT/OOS validation of the new ranking.
SCORE_WEIGHTS: dict[str, float] = {
    "spread_roic_wacc": 0.25,
    "spread_cfroi_wacc": 0.15,
    "quality_moat_score_v2": 0.20,
    "roe_5y": 0.10,
    "fcf_margin_5y": 0.10,
    "owner_earnings_5y": 0.05,
    "revenue_cagr": 0.10,
    "fcf_conversion": 0.05,
}
# Components that do not apply to financials (ROIC/CFROI meaningless there).
FINANCIALS_EXCLUDED_COMPONENTS = ("spread_roic_wacc", "spread_cfroi_wacc")

# Minimum share of the APPLICABLE score weight that must be present for the
# renormalized score to rank (financials: applicable = total minus the two
# spreads). Same 0.6 threshold as the frontend category score
# (MIN_SCORE_COVERAGE_RATIO in lib/utils/propicksValidation.ts). Below it the
# renormalized score would rest on too little evidence to be comparable, so
# the company fails with gate ``score_coverage:<ratio>`` instead of ranking
# on a renormalized fragment.
MIN_SCORE_COVERAGE_RATIO = 0.6

FUNNEL_VERSION = "propicks-funnel-v1"

# Factores observacionales (contrato factors-v0): se calculan y se muestran,
# pero NO entran en SCORE_WEIGHTS. Solo value desempata empates exactos de
# score (ambas con dato); ponderarlo exige validación PIT/OOS previa.
# Definición fiel de cada uno:
#   quality  = percentil empírico del universo de quality_moat_score_v2.
#   momentum = percentil empírico del universo de momentum_12_1.
#   value    = no financieras: percentil de earnings yield / FCF yield;
#              financieras: 0,5·(1−percentil P/B) + 0,5·percentil ROE.
FACTOR_CONTRACT_VERSION = "factors-v0-observational"
# Inputs de valoración del factor value: earnings yield / FCF yield como
# FinancialFact (hoy no existen persistidos: value=null, cobertura 0, sin
# imputar). Financieras: P/B + ROE, nunca EBIT/EV.
VALUE_FACT_METRICS = ("earnings_yield", "fcf_yield")

# One entry per company: several share classes of the same issuer (GOOG and
# GOOGL) must not take several slots of the ranking. Explicit map first; for
# anything not listed, classes are linked only when name AND exchange are
# identical and the tickers share a root of 3+ characters (so "FWONA"/"LLYVA",
# which carry the same name in the data, are never merged by accident).
SHARE_CLASS_GROUPS: tuple[frozenset[str], ...] = tuple(
    frozenset(group)
    for group in (
        ("GOOG", "GOOGL"),
        ("BRK.A", "BRK.B", "BRK-A", "BRK-B"),
        ("FOX", "FOXA"),
        ("NWS", "NWSA"),
        ("LEN", "LEN.B"),
        ("BF.A", "BF.B", "BF-A", "BF-B"),
        ("HEI", "HEI.A"),
        ("LBRDA", "LBRDK"),
        ("LBTYA", "LBTYB", "LBTYK"),
        ("FWONA", "FWONK"),
        ("LLYVA", "LLYVK"),
        ("Z", "ZG"),
        ("UA", "UAA"),
        ("DISCA", "DISCK"),
        ("CMCSA", "CMCSK"),
        ("MOG.A", "MOG.B"),
        ("RDS.A", "RDS.B"),
        ("PARA", "PARAA"),
        ("LSXMA", "LSXMK"),
        ("QRTEA", "QRTEB"),
    )
)
VOLUME_LOOKBACK_DAYS = 90


@dataclass
class FunnelResult:
    company_id: int
    passed: bool
    score: float | None
    failed_gates: list[str] = field(default_factory=list)
    metrics: dict[str, float | None] = field(default_factory=dict)
    coverage: dict[str, str] = field(default_factory=dict)  # ok | missing | approx
    components: dict[str, float | None] = field(default_factory=dict)


def _latest_metrics(db: Session, as_of: date | None = None) -> dict[tuple[int, str], float]:
    """Latest stored value per (company, metric) across the metrics we read.

    ProPicks runs per tenant: CalculatedMetric/FinancialFact are
    TenantOwnedMixin and every tenant has its own ingested copy. There is no
    global market-data table to read here, so the old include_all_tenants
    bypass (which mixed other tenants' rows into the funnel) is gone;
    MarketPrice/Company remain global and need no tenant predicate.

    PIT: con ``as_of`` solo entran métricas persistidas ANTES del corte
    (``created_at < as_of + 1 día``: el ``period`` es texto ("FY2025") y el
    único "cuándo la conocíamos" fechado es created_at), tanto al elegir el
    periodo más reciente como al traer sus filas. De las revisiones de un
    mismo periodo gana la más reciente DISPONIBLE en el corte. Una métrica
    calculada después del corte no existe para esa corrida: sale missing,
    nunca se usa a futuro.
    """
    wanted = (
        set(COVERAGE_METRICS)
        | {"wacc", LEVERAGE_METRIC, "fcf_conversion", "momentum_12m", "momentum_12_1", "price_to_book"}
    )
    cutoff = (
        [CalculatedMetric.created_at < as_of + timedelta(days=1)]
        if as_of is not None
        else []
    )
    latest_period = (
        select(
            CalculatedMetric.company_id.label("company_id"),
            CalculatedMetric.metric.label("metric"),
            func.max(CalculatedMetric.period).label("max_period"),
        )
        .where(
            CalculatedMetric.metric.in_(wanted),
            *cutoff,
            *tenant_filters(db, CalculatedMetric),
        )
        .group_by(CalculatedMetric.company_id, CalculatedMetric.metric)
        .subquery()
    )
    rows = db.execute(
        select(
            CalculatedMetric.company_id,
            CalculatedMetric.metric,
            CalculatedMetric.value,
            CalculatedMetric.calculation_trace,
        )
        .join(
            latest_period,
            (CalculatedMetric.company_id == latest_period.c.company_id)
            & (CalculatedMetric.metric == latest_period.c.metric)
            & (CalculatedMetric.period == latest_period.c.max_period),
        )
        # El cutoff tambien aqui: un (company, metric, period) puede tener
        # varias revisiones (definition_version distinta); sin este filtro el
        # JOIN exterior traeria revisiones creadas DESPUES del corte.
        .where(
            *cutoff,
            *tenant_filters(db, CalculatedMetric),
        )
        # Revision determinista: la mas reciente DISPONIBLE en el corte
        # (created_at desc, id desc como desempate estable). La primera fila
        # por (company, metric) gana.
        .order_by(
            CalculatedMetric.created_at.desc().nulls_last(),
            CalculatedMetric.id.desc(),
        )
    ).all()
    latest: dict[tuple[int, str], float] = {}
    quality_seen: set[int] = set()
    for cid, metric, value, trace in rows:
        if metric == "quality_moat_score_v2":
            # Exclude stored pre-fix diagnostics too, without falling back to
            # an older revision once the newest is not rankable.
            if cid in quality_seen:
                continue
            quality_seen.add(cid)
            if not isinstance(trace, dict) or trace.get("score_comparable") is not True or trace.get("profile") != "mature":
                continue
            if value is None or not math.isfinite(float(value)):
                continue
        if value is not None:
            latest.setdefault((cid, metric), float(value))
    return latest


def _value_fact_inputs(
    db: Session, company_ids: list[int], *, as_of: date
) -> dict[int, float]:
    """Earnings yield / FCF yield por empresa (FinancialFact), solo filed <= as_of.

    PIT estricto: un hecho presentado DESPUÉS de as_of no puede alimentar el
    factor; si aparece en la consulta es un error de entrada y se rechaza con
    LookAheadError (misma política que irr_pit_backtest). Un hecho con filed
    NULL se descarta por no fechado. Hoy ninguna de las dos métricas existe
    persistida: el factor value queda null con cobertura 0, sin imputar.
    v0: si una empresa tiene ambas, se toma la revisión más reciente de
    cualquiera de las dos (observacional, sin mezclar escalas).
    """
    rows = db.execute(
        select(
            FinancialFact.company_id,
            FinancialFact.metric,
            FinancialFact.value,
            FinancialFact.filed,
        )
        .where(
            FinancialFact.metric.in_(VALUE_FACT_METRICS),
            FinancialFact.company_id.in_(company_ids),
            *tenant_filters(db, FinancialFact),
        )
        .order_by(FinancialFact.company_id, FinancialFact.created_at.desc())
    ).all()
    out: dict[int, float] = {}
    for cid, metric, value, filed in rows:
        if filed is not None and filed > as_of:
            raise LookAheadError(
                f"{metric} de company {cid} presentado {filed} > as_of {as_of}: entrada con look-ahead"
            )
        if cid in out or filed is None or value is None:
            continue
        out[cid] = float(value)
    return out


def _annual_fact_rows(db: Session, metric: str, *, recent: int | None = None):
    """Latest revision per fiscal year, then only years consumed by the funnel.

    Preserve created_at precedence and FY/empty-quarter policy. With
    ``recent`` only the N newest fiscal years are returned: the revenue
    CAGR caps its window at REVENUE_CAGR_YEARS instead of spanning the
    oldest and newest available FY.
    """
    revisions = select(
        FinancialFact.company_id.label("cid"), FinancialFact.fiscal_year.label("fy"),
        FinancialFact.value.label("value"),
        func.row_number().over(
            partition_by=(FinancialFact.company_id, FinancialFact.fiscal_year),
            order_by=FinancialFact.created_at.desc(),
        ).label("revision"),
    ).where(
        FinancialFact.metric == metric,
        FinancialFact.fiscal_quarter.in_(["FY", ""]),
        FinancialFact.fiscal_year.isnot(None),
        *tenant_filters(db, FinancialFact),
    ).subquery()
    years = select(
        revisions.c.cid, revisions.c.fy, revisions.c.value,
        func.row_number().over(partition_by=revisions.c.cid, order_by=revisions.c.fy.desc()).label("newest"),
        func.row_number().over(partition_by=revisions.c.cid, order_by=revisions.c.fy.asc()).label("oldest"),
        func.count().over(partition_by=revisions.c.cid).label("n_years"),
    ).where(revisions.c.revision == 1).subquery()
    query = select(years.c.cid, years.c.fy, years.c.value, years.c.n_years)
    if recent is not None:
        query = query.where(years.c.newest <= recent)
    else:
        query = query.where((years.c.newest == 1) | (years.c.oldest == 1))
    return db.execute(query.order_by(years.c.cid, years.c.fy)).all()


def _earnings_consistency(db: Session) -> dict[int, tuple[int, int]]:
    by_company: dict[int, list[float]] = {}
    for cid, _fy, value, _count in _annual_fact_rows(db, "net_income", recent=CONSISTENCY_YEARS):
        by_company.setdefault(cid, []).append(float(value))
    return {cid: (sum(v > 0 for v in values), len(values)) for cid, values in by_company.items()}


def _revenue_cagr_with_window(db: Session) -> dict[int, tuple[float, int, int, int]]:
    """CAGR de ingresos con su ventana real: company_id -> (cagr, primer FY,
    ultimo FY, nº de ejercicios usados).

    Ventana fija de REVENUE_CAGR_YEARS ejercicios (los mas recientes): el
    CAGR nunca abarca mas historia que esa, asi que dos empresas son
    comparables. Si la empresa tiene menos ejercicios pero al menos
    MIN_GROWTH_YEARS, se usa la ventana disponible y se devuelve su rango
    real para etiquetarla honestamente; con menos, no hay CAGR (sin_datos).
    """
    by_company: dict[int, list[tuple[int, float]]] = {}
    for cid, fy, value, _count in _annual_fact_rows(db, "revenue", recent=REVENUE_CAGR_YEARS):
        by_company.setdefault(cid, []).append((fy, float(value)))
    out: dict[int, tuple[float, int, int, int]] = {}
    for cid, years in by_company.items():
        if len(years) < MIN_GROWTH_YEARS:
            continue
        first_fy, first_val = years[0]
        last_fy, last_val = years[-1]
        span = int(last_fy) - int(first_fy)
        if span < 1 or first_val <= 0 or last_val <= 0:
            continue
        # Un revenue Infinity/NaN persistido (fuente corrupta) no es dato: el
        # CAGR no se computa (sin_datos), nunca inf/NaN en el ranking.
        cagr = (last_val / first_val) ** (1.0 / span) - 1.0
        if math.isfinite(cagr):
            out[cid] = (cagr, int(first_fy), int(last_fy), len(years))
    return out


def _revenue_cagr(db: Session) -> dict[int, float]:
    return {cid: cagr for cid, (cagr, _first, _last, _n) in _revenue_cagr_with_window(db).items()}


def _percentile_ranks(values: dict[int, float]) -> dict[int, float]:
    """Rank-based percentiles in [0, 1]; robust to outliers and skew."""
    if not values:
        return {}
    ordered = sorted(values.items(), key=lambda kv: kv[1])
    n = len(ordered)
    ranks: dict[int, float] = {}
    i = 0
    while i < n:
        j = i
        while j + 1 < n and ordered[j + 1][1] == ordered[i][1]:
            j += 1
        mid = (i + j) / 2.0
        pct = mid / (n - 1) if n > 1 else 0.5
        for k in range(i, j + 1):
            ranks[ordered[k][0]] = pct
        i = j + 1
    return ranks


def _is_financial(company: Company) -> bool:
    return (company.sector or "").strip().lower() == "financials"


def _common_root(a: str, b: str) -> int:
    root = 0
    while root < min(len(a), len(b)) and a[root] == b[root]:
        root += 1
    return root


def _group_share_classes(companies: list[Company]) -> dict[int, str]:
    """company_id -> group key, only for companies that have a sibling class.

    Union-find over every link (explicit map and name fallback), so a chain
    like ABCDA-ABCDB-ABCDC is ONE component whatever the order of ``companies``.
    """
    parent: dict[int, int] = {c.id: c.id for c in companies}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x: int, y: int) -> None:
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[max(rx, ry)] = min(rx, ry)  # deterministic root: lowest id

    mapped: dict[int, list[int]] = {}
    by_name: dict[tuple[str, str], list[Company]] = {}
    for company in companies:
        index = next(
            (i for i, group in enumerate(SHARE_CLASS_GROUPS) if (company.ticker or "").upper() in group),
            None,
        )
        if index is not None:
            mapped.setdefault(index, []).append(company.id)
        name = (company.name or "").strip().lower()
        if name:
            by_name.setdefault((name, (company.exchange or "").strip().lower()), []).append(company)
    for ids in mapped.values():
        for other in ids[1:]:
            union(ids[0], other)
    for same in by_name.values():
        for i, first in enumerate(same):
            for other in same[i + 1 :]:
                if _common_root(first.ticker.upper(), other.ticker.upper()) >= 3:
                    union(first.id, other.id)
    components: dict[int, list[int]] = {}
    for company in companies:
        components.setdefault(find(company.id), []).append(company.id)
    return {
        cid: f"group:{root}"
        for root, ids in components.items()
        if len(ids) > 1
        for cid in ids
    }


def _average_volumes(db: Session, company_ids: list[int]) -> dict[int, float]:
    """Mean positive volume over the lookback window; missing volume is absent
    (N/D), never 0."""
    if not company_ids:
        return {}
    since = date.today() - timedelta(days=VOLUME_LOOKBACK_DAYS)
    rows = db.execute(
        select(MarketPrice.company_id, func.avg(MarketPrice.volume))
        .where(
            MarketPrice.company_id.in_(company_ids),
            MarketPrice.date >= since,
            MarketPrice.volume.is_not(None),
            MarketPrice.volume > 0,
        )
        .group_by(MarketPrice.company_id)
    ).all()
    return {int(cid): float(avg) for cid, avg in rows if avg is not None}


def apply_share_class_dedupe(
    db: Session, companies: list[Company], results: list[FunnelResult]
) -> dict[int, str]:
    """Keep ONE passing share class per issuer: the one with the highest average
    volume in market_prices (tie or no volume data: lowest company id).

    Only classes that passed every gate compete, so a class that fails its own
    gates never hides a sibling that qualifies. The others are marked
    passed=False with the gate ``clase_duplicada:<canonical ticker>``. Returns
    {dropped company_id: canonical ticker}.
    """
    groups = _group_share_classes(companies)
    if not groups:
        return {}
    by_id = {r.company_id: r for r in results}
    ticker_of = {c.id: c.ticker for c in companies}
    members: dict[str, list[int]] = {}
    for company_id, key in groups.items():
        result = by_id.get(company_id)
        if result is not None and result.passed:
            members.setdefault(key, []).append(company_id)
    volumes = _average_volumes(db, [cid for ids in members.values() for cid in ids])
    dropped: dict[int, str] = {}
    for ids in members.values():
        if len(ids) < 2:
            continue
        canonical = min(ids, key=lambda cid: (-volumes.get(cid, 0.0), cid))
        for company_id in ids:
            if company_id == canonical:
                continue
            result = by_id[company_id]
            result.passed = False
            result.failed_gates.append(f"clase_duplicada:{ticker_of[canonical]}")
            dropped[company_id] = ticker_of[canonical]
    return dropped


def _compare_ranked(a: FunnelResult, b: FunnelResult) -> int:
    """Ranking order: score desc; valuation only breaks EXACT ties.

    The observational value factor (``factor_value_pct``, factors-v0) is the
    declared soft valuation component: it never changes a score or a weight
    and only orders companies whose scores are exactly equal, and only when
    BOTH have the factor (a missing factor neither wins nor loses: no
    imputation and no bias towards the branch that happens to have P/B
    coverage today). Remaining ties fall back to company_id (stable).
    """
    score_a = a.score or 0.0
    score_b = b.score or 0.0
    if score_a != score_b:
        return -1 if score_a > score_b else 1
    value_a = a.metrics.get("factor_value_pct")
    value_b = b.metrics.get("factor_value_pct")
    if value_a is not None and value_b is not None and value_a != value_b:
        return -1 if value_a > value_b else 1
    return (a.company_id > b.company_id) - (a.company_id < b.company_id)


def run_funnel(
    db: Session, *, top_n: int = 20, as_of: date | None = None
) -> tuple[list[FunnelResult], dict[str, Any]]:
    """Evaluate every company; return ranked results (best first) + run stats.

    `as_of` es la fecha de corte PIT de los factores observacionales (hoy:
    la corrida). El score NO depende de ella: score, gates y ranking leen el
    mapa de métricas sin corte (idéntico a v1); solo los factores leen el
    mapa con cutoff (created_at < as_of+1d, revisión más reciente disponible)."""
    as_of = as_of or date.today()
    started = time.monotonic()
    companies = list(db.scalars(select(Company).order_by(Company.id)).all())
    # Dos mapas: el score, las gates y el ranking leen SIEMPRE el mapa sin
    # corte (idéntico a v1: el score no depende de as_of); solo los factores
    # observacionales leen el mapa con cutoff PIT.
    metrics = _latest_metrics(db)
    factor_metrics = _latest_metrics(db, as_of)
    consistency = _earnings_consistency(db)
    growth_windows = _revenue_cagr_with_window(db)
    growth = {cid: cagr for cid, (cagr, _f, _l, _n) in growth_windows.items()}

    # Raw component values per company (None when not applicable/missing).
    raw: dict[int, dict[str, float | None]] = {}
    results: list[FunnelResult] = []
    for company in companies:
        cid = company.id
        get = lambda m: metrics.get((cid, m))  # noqa: E731
        financial = _is_financial(company)

        coverage: dict[str, str] = {}
        for m in COVERAGE_METRICS:
            coverage[m] = "ok" if get(m) is not None else "missing"
        coverage["wacc"] = "ok" if get("wacc") is not None else "missing"
        coverage[LEVERAGE_METRIC] = (
            "ok" if get(LEVERAGE_METRIC) is not None else "missing"
        )
        coverage["fcf_conversion"] = (
            "ok" if get("fcf_conversion") is not None else "missing"
        )

        present = sum(1 for m in COVERAGE_METRICS if coverage[m] == "ok")
        failed: list[str] = []
        if present < MIN_COVERAGE:
            failed.append(f"coverage:{present}/{len(COVERAGE_METRICS)}")

        positive, years_data = consistency.get(cid, (0, 0))
        if years_data < CONSISTENCY_MIN_YEARS_DATA:
            failed.append(f"consistency_data:{years_data}y")
            coverage["earnings_consistency"] = "missing"
        else:
            coverage["earnings_consistency"] = "ok"
            if positive < CONSISTENCY_MIN_POSITIVE:
                failed.append(f"consistency:{positive}/{years_data}")

        leverage = get(LEVERAGE_METRIC)
        if leverage is not None and leverage >= LEVERAGE_MAX:
            failed.append(f"leverage:{leverage:.2f}")

        wacc = get("wacc")
        roic = get("roic")
        cfroi = get("cfroi_approx")
        roe = get("roe_5y")
        if financial:
            # ROIC/CFROI are not meaningful for banks/insurers (Greenblatt
            # excludes financials for the same reason). Declared approximation:
            # the stored wacc doubles as cost-of-equity proxy for the gate.
            coverage["quality_gate"] = "approx:financials_roe_vs_coe_proxy"
            if roe is None or wacc is None:
                failed.append("quality_gate:missing")
            elif roe <= wacc:
                failed.append(f"quality_gate:roe {roe:.3f}<=coe {wacc:.3f}")
        else:
            coverage["quality_gate"] = "ok"
            if roic is None or cfroi is None or wacc is None:
                failed.append("quality_gate:missing")
            else:
                if roic <= wacc:
                    failed.append(f"roic:{roic:.3f}<=wacc:{wacc:.3f}")
                if cfroi <= wacc:
                    failed.append(f"cfroi:{cfroi:.3f}<=wacc:{wacc:.3f}")

        cagr = growth.get(cid)
        coverage["revenue_cagr"] = "ok" if cagr is not None else "missing"
        # Ventana real del CAGR, para etiquetarla honestamente en la UI: la
        # fija de 5 ejercicios, o la disponible si la empresa tiene menos
        # historia (nunca se presenta como "5 años" sin serlo).
        window = growth_windows.get(cid)
        if window is not None:
            _c, first_fy, last_fy, n_years = window
            coverage["revenue_cagr_window"] = (
                f"{first_fy}-{last_fy} ({n_years} "
                f"{'ejercicio' if n_years == 1 else 'ejercicios'})"
            )

        spread_roic = (roic - wacc) if (roic is not None and wacc is not None) else None
        spread_cfroi = (cfroi - wacc) if (cfroi is not None and wacc is not None) else None
        components: dict[str, float | None] = {
            "spread_roic_wacc": None if financial else spread_roic,
            "spread_cfroi_wacc": None if financial else spread_cfroi,
            "quality_moat_score_v2": get("quality_moat_score_v2"),
            "roe_5y": roe,
            "fcf_margin_5y": get("fcf_margin_5y"),
            "momentum_12m": get("momentum_12m"),
            # Observacional (factors-v0): se guarda y se muestra, NO puntúa.
            "momentum_12_1": get("momentum_12_1"),
            "owner_earnings_5y": get("owner_earnings_5y"),
            "revenue_cagr": cagr,
            "fcf_conversion": get("fcf_conversion"),
        }
        raw[cid] = components
        results.append(
            FunnelResult(
                company_id=cid,
                passed=not failed,
                score=None,
                failed_gates=failed,
                metrics={
                    "roic": roic,
                    "cfroi_approx": cfroi,
                    "wacc": wacc,
                    "roe_5y": roe,
                    "net_debt_to_ebitda": leverage,
                    "revenue_cagr": cagr,
                    "fcf_margin_5y": get("fcf_margin_5y"),
                    "quality_moat_score_v2": get("quality_moat_score_v2"),
                    # F2: lo escribe propicks_price_service; el front lo lee de
                    # aqui (sin esto la tarjeta siempre salia n/d). No pesa en
                    # SCORE_WEIGHTS: solo se muestra y puntua en el front.
                    "momentum_12m": get("momentum_12m"),
                    "momentum_12_1": get("momentum_12_1"),
                },
                coverage=coverage,
                components=components,
            )
        )

    # One entry per issuer (GOOG/GOOGL): dropped classes leave the ranking AND
    # the percentile universe, so they do not weigh twice.
    for dropped_id in apply_share_class_dedupe(db, companies, results):
        raw.pop(dropped_id, None)

    # Percentile-rank each component across the universe, then weighted sum
    # with renormalization over available components per company.
    pct: dict[str, dict[int, float]] = {
        name: _percentile_ranks(
            {cid: v for cid, comp in raw.items() if (v := comp.get(name)) is not None}
        )
        for name in SCORE_WEIGHTS
    }
    company_by_id = {c.id: c for c in companies}
    for result in results:
        if not result.passed:
            continue
        total_w = 0.0
        acc = 0.0
        for name, weight in SCORE_WEIGHTS.items():
            value = raw[result.company_id].get(name)
            if value is None:
                continue
            acc += weight * pct[name][result.company_id]
            total_w += weight
        # Cobertura del score declarada: peso cubierto sobre peso APLICABLE
        # (en financieras los spreads no aplican y no cuentan como hueco).
        excluded_w = (
            sum(SCORE_WEIGHTS[name] for name in FINANCIALS_EXCLUDED_COMPONENTS)
            if _is_financial(company_by_id[result.company_id])
            else 0.0
        )
        applicable_w = sum(SCORE_WEIGHTS.values()) - excluded_w
        coverage_ratio = total_w / applicable_w if applicable_w > 0 else 0.0
        result.metrics["score_covered_weight"] = round(total_w, 4)
        result.metrics["score_coverage_ratio"] = round(coverage_ratio, 4)
        result.coverage["score_coverage"] = (
            "ok" if coverage_ratio >= MIN_SCORE_COVERAGE_RATIO else "insufficient"
        )
        if coverage_ratio < MIN_SCORE_COVERAGE_RATIO:
            # Renormalizar sobre un fragmento no es comparable: no rankea.
            result.passed = False
            result.failed_gates.append(f"score_coverage:{coverage_ratio:.2f}")
            result.score = None
            continue
        result.score = round(100.0 * acc / total_w, 4) if total_w > 0 else None

    # --- Factores observacionales (factors-v0) ---------------------------
    # Percentiles sobre el universo DEDUPLICADO (raw). Se publican en
    # metrics y en stats["factors"]; NO entran en SCORE_WEIGHTS ni cambian
    # el score. Unica excepcion declarada: factor_value_pct desempata
    # empates EXACTOS de score cuando ambas empresas lo tienen
    # (_compare_ranked); momentum/calidad siguen solo observacionales.
    # Pendientes de validación PIT/OOS para ponderar.
    pct_momentum = _percentile_ranks(
        {
            cid: v
            for cid in raw
            if (v := factor_metrics.get((cid, "momentum_12_1"))) is not None
        }
    )
    pct_quality = _percentile_ranks(
        {
            cid: v
            for cid in raw
            if (v := factor_metrics.get((cid, "quality_moat_score_v2"))) is not None
        }
    )
    fin_ids = {c.id for c in companies if _is_financial(c)}
    value_inputs = _value_fact_inputs(db, [c.id for c in companies], as_of=as_of)
    pct_value_nf = _percentile_ranks(
        {cid: v for cid, v in value_inputs.items() if cid in raw and cid not in fin_ids}
    )
    pb_values = {
        cid: v
        for cid in raw
        if cid in fin_ids and (v := factor_metrics.get((cid, "price_to_book"))) is not None and v > 0
    }
    pct_pb = _percentile_ranks(pb_values)
    pct_roe_factor = _percentile_ranks(
        {cid: v for cid in raw if (v := factor_metrics.get((cid, "roe_5y"))) is not None}
    )
    factor_value_count = 0
    for result in results:
        cid = result.company_id
        if cid not in raw:
            continue  # clase deduplicada: fuera del universo de factores
        if cid in fin_ids:
            # Financieras: P/B (invertido) + ROE, nunca EBIT/EV.
            p = pct_pb.get(cid)
            ro = pct_roe_factor.get(cid)
            value_pct = (0.5 * (1.0 - p) + 0.5 * ro) if (p is not None and ro is not None) else None
        else:
            value_pct = pct_value_nf.get(cid)  # null si no hay EY/FCFY: sin imputar
        if value_pct is not None:
            factor_value_count += 1
        # Percentil empírico del universo de la métrica de calidad (moat):
        # no es el score normalizado ni lo usa; el score no se toca.
        result.metrics["factor_quality_pct"] = pct_quality.get(cid)
        result.metrics["factor_momentum_pct"] = pct_momentum.get(cid)
        result.metrics["factor_value_pct"] = value_pct

    ranked = sorted(
        (r for r in results if r.passed and r.score is not None),
        key=cmp_to_key(_compare_ranked),
    )
    for idx, r in enumerate(ranked[:top_n], start=1):
        r.metrics["rank"] = float(idx)

    universe_n = len(raw)
    stats = {
        "version": FUNNEL_VERSION,
        "universe_size": len(companies),
        "passed_count": len(ranked),
        "duration_ms": int((time.monotonic() - started) * 1000),
        "params": {
            "top_n": top_n,
            "min_coverage": MIN_COVERAGE,
            "consistency": f"{CONSISTENCY_MIN_POSITIVE}/{CONSISTENCY_YEARS}",
            "leverage_max": LEVERAGE_MAX,
            "weights": SCORE_WEIGHTS,
            "min_score_coverage_ratio": MIN_SCORE_COVERAGE_RATIO,
            "missing_data_criterion": "renormalize_with_declared_coverage",
            "ranking_bias": "quality_growth_no_valuation_momentum_weight",
            "value_tiebreak": "exact_score_ties_only_both_present",
        },
        "factors": {
            "version": FACTOR_CONTRACT_VERSION,
            "factors": ["quality", "momentum", "value"],
            "coverage": {
                "quality": (
                    sum(1 for r in results if r.metrics.get("factor_quality_pct") is not None)
                    / universe_n
                    if universe_n
                    else 0.0
                ),
                "momentum": len(pct_momentum) / universe_n if universe_n else 0.0,
                "value": factor_value_count / universe_n if universe_n else 0.0,
            },
            "as_of": as_of.isoformat(),
        },
    }
    return results, stats


# --- Persistence ------------------------------------------------------------

# Retencion de runs: cada run persiste el universo entero (pasadas y
# falladas) y propick_candidates llego a ~1,05 M filas / 1,4 GB sin
# techo (auditoria VM 2026-12-12 A3; 606.619 filas borradas el 11-dic y
# de vuelta >1 M en ~21 h). Todos los lectores usan el ultimo run
# completado (rutas, Cerebro, precios, radar, data-health) y el
# snapshot mensual congela su propia copia: conservar los ultimos 30
# runs por tenant (~un mes de runs diarios, de sobra para diffs y
# auditoria) acota la tabla a 30 x universo por tenant.
RETENTION_KEEP_RUNS = 30


def prune_old_runs(
    db: Session,
    *,
    tenant_id: int | None,
    keep: int = RETENTION_KEEP_RUNS,
    batch_size: int = 5000,
    apply: bool = True,
) -> dict[str, int]:
    """Borra runs viejos de un tenant y sus candidatos, por lotes.

    Conserva los ``keep`` runs mas recientes y siempre el ultimo
    completado (aunque ``keep`` sea menor). Commit por lote de
    candidatos para no bloquear la app con un DELETE de ~1 M filas.
    Con ``apply=False`` solo cuenta (dry-run del script de limpieza).
    """
    from sqlalchemy import delete, func

    keep = max(1, keep)
    tenant_pred = (
        ProPickRun.tenant_id.is_(None) if tenant_id is None
        else ProPickRun.tenant_id == tenant_id
    )
    ordered_ids = list(db.scalars(
        select(ProPickRun.id).where(tenant_pred)
        .order_by(ProPickRun.as_of.desc(), ProPickRun.id.desc())
        .execution_options(include_all_tenants=True)
    ))
    keep_ids = set(ordered_ids[:keep])
    latest_completed = db.scalar(
        select(ProPickRun.id)
        .where(tenant_pred, ProPickRun.status == "completed")
        .order_by(ProPickRun.as_of.desc(), ProPickRun.id.desc())
        .limit(1)
        .execution_options(include_all_tenants=True)
    )
    if latest_completed is not None:
        keep_ids.add(latest_completed)
    old_ids = [run_id for run_id in ordered_ids if run_id not in keep_ids]
    if not old_ids:
        return {"runs": 0, "candidates": 0}
    candidates = int(db.scalar(
        select(func.count()).select_from(ProPickCandidate)
        .where(ProPickCandidate.run_id.in_(old_ids))
        .execution_options(include_all_tenants=True)
    ) or 0)
    if not apply:
        db.rollback()
        return {"runs": len(old_ids), "candidates": candidates}
    while True:
        batch = list(db.scalars(
            select(ProPickCandidate.id)
            .where(ProPickCandidate.run_id.in_(old_ids))
            .limit(batch_size)
            .execution_options(include_all_tenants=True)
        ))
        if not batch:
            break
        db.execute(
            delete(ProPickCandidate)
            .where(ProPickCandidate.id.in_(batch))
            .execution_options(include_all_tenants=True)
        )
        db.commit()
    db.execute(
        delete(ProPickRun)
        .where(ProPickRun.id.in_(old_ids))
        .execution_options(include_all_tenants=True)
    )
    db.commit()
    return {"runs": len(old_ids), "candidates": candidates}


# A19: el actor diario corre a las 21:30 UTC (tras el cierre US), asi que
# "el run de hoy" solo existe de 21:30 a 24:00 UTC; el resto del dia la
# seleccion vigente es el run de anoche, que es el que ya sirve /runs.
# Joyas reutiliza el ultimo run completado si tiene como mucho 96 h
# (cubre fin de semana + festivo: viernes 21:30 -> martes 21:30); mas
# viejo que eso, el embudo en vivo bajo lease como hasta ahora, para que
# un scheduler caido no congele las joyas en una seleccion rancia.
GEMS_REUSE_MAX_AGE = timedelta(hours=96)


def _todays_completed_run(
    db: Session, *, top_n: int, since=None,
) -> ProPickRun | None:
    from datetime import UTC, datetime

    start = since or datetime.now(UTC).replace(
        hour=0, minute=0, second=0, microsecond=0)
    return db.scalar(
        select(ProPickRun)
        .where(
            *tenant_filters(db, ProPickRun),
            ProPickRun.status == "completed",
            ProPickRun.funnel_version == FUNNEL_VERSION,
            # Un run manual de hoy con top_n menor (defecto 20) no cubre al
            # actor diario (top_n=100: ranks para el refresco de precios):
            # reutilizarlo dejaria la banda 21-100 sin rank todo el dia.
            ProPickRun.top_n >= top_n,
            ProPickRun.as_of >= start,
        )
        .order_by(ProPickRun.as_of.desc(), ProPickRun.id.desc())
        .limit(1)
    )


def load_latest_passed_results(db: Session) -> list[FunnelResult] | None:
    """Aptos del ultimo run completado util (<=96 h), o None si no hay.

    Joyas/revision re-ejecutaban el embudo completo en cada carga
    (medido en prod 2026-12-12: embudo 21,2 s + find_gems 1,3 s) aunque
    el actor diario ya persiste el universo entero de candidatos y la
    pantalla de seleccion sirve ese mismo run. find_gems solo necesita
    los aptos y sus metricas (roic/wacc/net_debt_to_ebitda), todo
    persistido en ProPickCandidate; precios, insiders y FCF se siguen
    leyendo en vivo dentro de find_gems. La cadencia de gates/score
    pasa a ser la del run de hoy, la misma que ya sirve /runs.

    Un run con 0 aptos no es reutilizable (misma regla que list_runs:
    no es una seleccion util; el embudo en vivo puede pasar empresas
    que a primera hora no pasaban). Sin run util -> None y el llamante
    ejecuta el embudo bajo lease como hasta ahora.

    A19: la ventana de A18 era el dia UTC en curso, pero el actor
    diario corre 21:30 UTC: verificado en prod 2026-12-12 ~11:20 CET,
    cero runs de hoy y ultimo run 2026-12-11 21:43 UTC, asi que Joyas
    re-ejecutaba el embudo (~22,5 s) en cada carga diurna sin
    persistirlo. La seleccion vigente entre corridas diarias es ese
    run de anoche; reutilizarlo es la misma cadencia que /runs.
    """
    from datetime import UTC, datetime

    run = _todays_completed_run(
        db, top_n=0, since=datetime.now(UTC) - GEMS_REUSE_MAX_AGE)
    if run is None or run.passed_count <= 0:
        return None
    rows = db.execute(
        select(
            ProPickCandidate.company_id,
            ProPickCandidate.score,
            ProPickCandidate.metrics,
        ).where(
            *tenant_filters(db, ProPickCandidate),
            ProPickCandidate.run_id == run.id,
            ProPickCandidate.passed.is_(True),
        )
    ).all()
    if not rows:
        return None
    return [
        FunnelResult(
            company_id=row.company_id,
            passed=True,
            score=row.score,
            metrics=dict(row.metrics or {}),
        )
        for row in rows
    ]


# Nombre A18, conservado para no romper imports externos del servicio.
load_todays_passed_results = load_latest_passed_results


def execute_run(
    db: Session, *, top_n: int = 20, reuse_same_day: bool = False,
) -> ProPickRun:
    """Un solo embudo a la vez en todo el proceso/cluster: el segundo
    llamante recibe ProPickRunBusy en vez de apilar otro recorrido
    completo. La reutilización del run de hoy también va tras el lease:
    si el embudo en curso es el que va a crear ese run, el actor diario
    se difiere y al reintentar lo reutiliza sin re-ejecutar."""
    with _run_lease(db):
        return _execute_run_locked(db, top_n=top_n, reuse_same_day=reuse_same_day)


def _execute_run_locked(
    db: Session, *, top_n: int = 20, reuse_same_day: bool = False,
) -> ProPickRun:
    """Run the funnel over the whole universe and persist run + candidates.

    ``reuse_same_day`` (actor diario programado): si hoy ya hay un run
    completado de este tenant y version, se devuelve sin re-ejecutar el
    embudo ni persistir otro universo entero de candidatos. Cubre
    reintentos del actor tras el commit y re-encolados por reinicio del
    scheduler. El POST manual no lo usa: pedir un run crea un run.
    """
    from datetime import UTC, datetime

    if reuse_same_day:
        existing = _todays_completed_run(db, top_n=top_n)
        if existing is not None:
            return existing
    results, stats = run_funnel(db, top_n=top_n)
    run = ProPickRun(
        as_of=datetime.now(UTC),
        status="completed",
        funnel_version=stats["version"],
        universe_size=stats["universe_size"],
        passed_count=stats["passed_count"],
        top_n=top_n,
        duration_ms=stats["duration_ms"],
        params=stats["params"],
    )
    db.add(run)
    db.flush()
    ordered = sorted(
        (x for x in results if x.passed and x.score is not None),
        key=cmp_to_key(_compare_ranked),
    )
    rank_of = {x.company_id: i + 1 for i, x in enumerate(ordered[:top_n])}
    for r in results:
        db.add(
            ProPickCandidate(
                run_id=run.id,
                company_id=r.company_id,
                passed=r.passed,
                rank=rank_of.get(r.company_id),
                score=r.score,
                failed_gates=r.failed_gates,
                metrics={k: v for k, v in r.metrics.items() if k != "rank"},
                coverage=r.coverage,
            )
        )
    db.commit()
    db.refresh(run)
    # PR-I: resumen narrativo del run al RAG de conocimiento. El hook nunca
    # rompe el funnel: cualquier fallo de exportación queda en su log.
    from app.services.propicks_rag_export import export_hook

    export_hook(db, run)
    # Retencion: acota propick_candidates a RETENTION_KEEP_RUNS runs por
    # tenant. Best-effort como el export: un fallo de poda no invalida
    # el run recien persistido; la siguiente corrida lo reintenta.
    try:
        prune_old_runs(db, tenant_id=run.tenant_id)
    except Exception:  # noqa: BLE001 — la poda nunca rompe el embudo
        db.rollback()
    return run
