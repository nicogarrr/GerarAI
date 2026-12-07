"""Bounded add-only analysis using the existing durable thesis outbox."""
import logging
import os
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session, aliased

from app.models import Company, FinancialFact, Position, ThesisVersion, WatchItem, WorkflowRun
from app.models.entities import InstrumentReference
from app.services.thesis_job_service import (
    WORKFLOW_NAME,
    _lock_generation,
    enqueue_generation,
    latest_generation,
)

logger = logging.getLogger(__name__)

DAILY_LIMIT = 20

# Barrido nocturno del universo: empresas SIN ninguna version de tesis para el
# tenant. Medido en prod 3-dic-2026: 1.548 de 2.139 sin version, cola thesis
# vacia, 0 corridas fallidas en 14 d, p50 10,5 s. El unico camino automatico
# era la watchlist con DAILY_LIMIT. Tope por noche y tenant, configurable con
# THESIS_UNIVERSE_SWEEP_LIMIT (0 lo desactiva). Solo tesis generadas por LLM,
# mismas puertas de calidad y publicacion que cualquier otra.
UNIVERSE_SWEEP_LIMIT = 200
# Tenants que barren (decision 3-dic-2026: solo la cuenta real, tenant 2, para no
# multiplicar el gasto de cuota free sobre las mismas empresas).
# THESIS_UNIVERSE_SWEEP_TENANTS: ids separados por comas, o «all».
UNIVERSE_SWEEP_TENANTS_DEFAULT = frozenset({2})

# Las primeras empresas que sigue un tenant son su experiencia de entrada
# (valor de cliente aprobado 1-dic-2026: «tesis de SUS valores al entrar»):
# su tesis se encola al momento, sin esperar al tope diario ni al barrido
# nocturno. Acotado: como mucho N generaciones extra por tenant.
ONBOARDING_PRIORITY_LIMIT = 20

ACTIVE_RUN_STATUSES = {"queued", "running", "retrying", "dispatch_failed"}


def enqueue_tracked_analysis(db: Session, ticker: str) -> None:
    tenant = db.info.get('tenant_id')
    if tenant is None or not db.info.get('user_id'):
        return
    # Explicit tenant predicate: direct callers and periodic backfill share
    # this guard. Never interpret a different tenant's paused row as ours.
    paused = db.scalar(select(WatchItem.id).where(
        WatchItem.tenant_id == tenant, WatchItem.symbol == ticker.strip().upper(),
        WatchItem.auto_analysis_enabled.is_(False),
    ))
    if paused is not None:
        return
    now = datetime.now(UTC)
    # Serialize quota and enqueue across workers, including different tickers.
    _lock_generation(db, tenant, 'tracked-daily-quota', False)
    latest = latest_generation(db, ticker)
    if latest is not None:
        created = latest.created_at
        created = created.replace(tzinfo=UTC) if created.tzinfo is None else created.astimezone(UTC)
        if latest.status in ACTIVE_RUN_STATUSES or created.date() == now.date():
            return
    count = db.scalar(select(func.count()).select_from(WorkflowRun).where(
        WorkflowRun.workflow_name == WORKFLOW_NAME,
        WorkflowRun.tenant_id == tenant,
        WorkflowRun.input_payload['tracked'].as_boolean().is_(True),
        WorkflowRun.created_at >= now.replace(hour=0, minute=0, second=0, microsecond=0),
    )) or 0
    if count >= DAILY_LIMIT and ticker.strip().upper() not in _onboarding_priority_symbols(db, tenant):
        return
    enqueue_generation(db, ticker, request_id=f'tracked:{now.date()}', tracked=True)


def _onboarding_priority_symbols(db: Session, tenant) -> set[str]:
    """Los primeros N simbolos seguidos por el tenant (watchlist o cartera)."""
    candidates: list[tuple[str, object]] = []
    for symbol, created in db.execute(
        select(WatchItem.symbol, WatchItem.created_at).where(WatchItem.tenant_id == tenant)
    ):
        candidates.append((symbol.strip().upper(), created))
    for ticker, created in db.execute(
        select(Company.ticker, Position.created_at)
        .join(Company, Company.id == Position.company_id)
        .where(Position.tenant_id == tenant, Position.quantity != 0)
    ):
        candidates.append((ticker.strip().upper(), created))
    candidates.sort(key=lambda item: (item[1] is None, item[1], item[0]))
    ordered: list[str] = []
    for symbol, _created in candidates:
        if symbol not in ordered:
            ordered.append(symbol)
    return set(ordered[:ONBOARDING_PRIORITY_LIMIT])


def _latest_thesis_states(db: Session, tenant, company_ids: list[int]) -> dict[int, tuple]:
    """(status, created_at) de la ultima version de tesis de cada empresa."""
    if not company_ids:
        return {}
    ranked = select(
        ThesisVersion.company_id,
        ThesisVersion.status,
        ThesisVersion.created_at,
        func.row_number().over(
            partition_by=ThesisVersion.company_id, order_by=desc(ThesisVersion.version)
        ).label("rank_"),
    ).where(
        ThesisVersion.tenant_id == tenant,
        ThesisVersion.company_id.in_(company_ids),
    ).subquery()
    return {
        row.company_id: (row.status, row.created_at)
        for row in db.execute(select(ranked).where(ranked.c.rank_ == 1)).all()
    }


def thesis_coverage(db: Session) -> dict:
    """Cobertura de tesis de los valores seguidos por el tenant, agregada y visible.

    covered: la ultima version de tesis existe y no es «datos insuficientes»
    (cualquier otro estado cuenta, igual que en el backfill nocturno).
    generating: sin tesis cubierta pero con una corrida activa. El resto,
    pending. Las filas pausadas no cuentan en el denominador: el usuario
    decidio pausar su analisis.
    """
    empty = {
        "followed": 0, "paused": 0, "evaluated": 0, "covered": 0,
        "generating": 0, "insufficient_data": 0, "pending": 0, "coverage_pct": 0.0,
    }
    tenant = db.info.get("tenant_id")
    if tenant is None:
        return empty
    items = list(db.scalars(select(WatchItem).where(WatchItem.tenant_id == tenant)).all())
    if not items:
        return empty
    paused_symbols = {item.symbol for item in items if not item.auto_analysis_enabled}
    symbols = [item.symbol for item in items if item.symbol not in paused_symbols]
    companies = {
        c.ticker: c.id
        for c in db.scalars(select(Company).where(Company.ticker.in_(symbols or [-1]))).all()
    }
    latest_thesis = _latest_thesis_states(db, tenant, list(companies.values()))
    ticker_expr = WorkflowRun.input_payload['ticker'].as_string()
    ranked_runs = select(
        ticker_expr.label("ticker"),
        WorkflowRun.status,
        func.row_number().over(partition_by=ticker_expr, order_by=desc(WorkflowRun.id)).label("rank_"),
    ).where(
        WorkflowRun.tenant_id == tenant,
        WorkflowRun.workflow_name == WORKFLOW_NAME,
        ticker_expr.in_(symbols or ['__none__']),
    ).subquery()
    active_tickers = {
        row.ticker
        for row in db.execute(select(ranked_runs).where(ranked_runs.c.rank_ == 1)).all()
        if row.status in ACTIVE_RUN_STATUSES
    }
    covered = generating = insufficient = pending = 0
    for symbol in symbols:
        state = latest_thesis.get(companies.get(symbol))
        has_thesis = state is not None and state[0] != "insufficient_data"
        if has_thesis:
            covered += 1
        elif symbol in active_tickers:
            generating += 1
        elif state is not None:
            insufficient += 1
        else:
            pending += 1
    evaluated = len(symbols)
    return {
        "followed": len(items),
        "paused": len(paused_symbols),
        "evaluated": evaluated,
        "covered": covered,
        "generating": generating,
        "insufficient_data": insufficient,
        "pending": pending,
        "coverage_pct": round(100.0 * covered / evaluated, 1) if evaluated else 0.0,
    }


def tracked_statuses(db: Session, tickers: list[str]) -> dict[str, dict]:
    if not tickers or db.info.get('tenant_id') is None:
        return {}
    # Solo importa la ÚLTIMA corrida de cada ticker, pero antes se hidrataban
    # TODAS las corridas históricas de esos tickers (con result_payload entero)
    # y se descartaban en Python. Ventana row_number (portable sqlite/PG, mismo
    # patrón que company_snapshot_service): la BD devuelve una fila por ticker.
    # Medido en lab con 178k corridas y 12 tickers (índice 0123 aplicado):
    # 5,4 ms -> 1,9 ms; sin índice la consulta anterior costaba 40,4 ms.
    ticker_expr = WorkflowRun.input_payload['ticker'].as_string()
    ranked = select(
        WorkflowRun,
        func.row_number().over(partition_by=ticker_expr, order_by=desc(WorkflowRun.id)).label("rank_"),
    ).where(
        WorkflowRun.tenant_id == db.info['tenant_id'],
        WorkflowRun.workflow_name == WORKFLOW_NAME,
        ticker_expr.in_(tickers),
    ).subquery()
    aliased_run = aliased(WorkflowRun, ranked)
    rows = db.scalars(select(aliased_run).where(ranked.c.rank_ == 1)).all()
    out = {}
    for run in rows:
        ticker = run.input_payload['ticker']
        if ticker not in out:
            out[ticker] = {
                'status': run.status,
                'as_of': (run.finished_at or run.started_at or run.created_at).isoformat(),
                'thesis_status': (run.result_payload or {}).get('status'),
            }
    # Motivo del «faltan datos»: los inputs pendientes del último modelo
    # fundamental persistido (QA Tester 6, 19-oct-2026: la watchlist decía
    # «Análisis: faltan datos» sin explicar qué falta).
    insufficient = [t for t, state in out.items()
                    if state.get('thesis_status') == 'insufficient_data']
    if insufficient:
        from app.models import Company, FundamentalModelVersion
        from app.services.thesis_service import missing_inputs_from_model
        company_ids = {
            c.ticker: c.id
            for c in db.scalars(
                select(Company).where(Company.ticker.in_(insufficient))).all()
        }
        ranked_models = select(
            FundamentalModelVersion,
            func.row_number().over(
                partition_by=FundamentalModelVersion.company_id,
                order_by=desc(FundamentalModelVersion.version),
            ).label("model_rank"),
        ).where(
            FundamentalModelVersion.company_id.in_(list(company_ids.values())),
            FundamentalModelVersion.tenant_id == db.info['tenant_id'],
        ).subquery()
        latest_model = aliased(FundamentalModelVersion, ranked_models)
        models = {
            model.company_id: model for model in db.scalars(
                select(latest_model).where(ranked_models.c.model_rank == 1)
            ).all()
        }
        for ticker in insufficient:
            company_id = company_ids.get(ticker)
            if company_id is not None:
                model = models.get(company_id)
                out[ticker]['missing_inputs'] = (
                    missing_inputs_from_model(model) if model is not None else None
                )
    return out


# Una empresa de la watchlist cuya ultima tesis quedo en «datos insuficientes»
# se reintenta como mucho una vez cada este numero de dias: los huecos se
# cierran con ingestas nuevas (fundamentales, Yahoo en modo huecos), no por
# reintentar cada hora.
RETRY_INSUFFICIENT_DAYS = 3


def backfill_watchlist_theses(db: Session, *, limit: int = DAILY_LIMIT) -> dict:
    """Tesis en segundo plano para la watchlist del tenant activo (owner 3-nov-2026:
    «toda empresa que entre en watchlist se genere la tesis en segundo plano»).

    El alta ya encola la tesis; esto cubre lo que el alta no garantiza: empresas
    añadidas antes de existir esa generación, corridas fallidas y tesis que
    salieron «datos insuficientes» cuando faltaba un dato que ya puede estar.
    Reutiliza ``enqueue_tracked_analysis`` (dedupe por día, tope diario por
    tenant, nunca dos generaciones activas del mismo ticker).
    Una fila pausada (auto_analysis_enabled=False) queda fuera de esta pasada;
    no cancela trabajos ya encolados o en ejecucion.
    """
    if db.info.get("tenant_id") is None:
        return {"status": "skipped", "reason": "sin tenant"}
    tenant = db.info["tenant_id"]
    items = list(db.scalars(
        select(WatchItem).where(WatchItem.tenant_id == tenant).order_by(WatchItem.id)
    ).all())
    symbols = [item.symbol for item in items]
    paused = {item.symbol for item in items if not item.auto_analysis_enabled}
    if not symbols:
        return {"status": "ok", "enqueued": [], "skipped": {}}
    now = datetime.now(UTC)
    companies = {
        c.ticker: c.id for c in db.scalars(select(Company).where(Company.ticker.in_(symbols))).all()
    }
    latest = _latest_thesis_states(db, tenant, list(companies.values()))
    enqueued: list[str] = []
    skipped: dict[str, str] = {}
    for symbol in symbols:
        if symbol in paused:
            skipped[symbol] = "analisis_pausado"
            continue
        if len(enqueued) >= limit:
            skipped[symbol] = "tope_diario"
            continue
        company_id = companies.get(symbol)
        state = latest.get(company_id) if company_id is not None else None
        if state is not None:
            status, created = state
            created = created.replace(tzinfo=UTC) if created.tzinfo is None else created.astimezone(UTC)
            if status != "insufficient_data":
                skipped[symbol] = f"tesis_{status}"
                continue
            if (now - created).days < RETRY_INSUFFICIENT_DAYS:
                skipped[symbol] = "insuficiente_reciente"
                continue
        run = latest_generation(db, symbol, active_only=True)
        if run is not None:
            skipped[symbol] = "en_curso"
            continue
        before = latest_generation(db, symbol)
        enqueue_tracked_analysis(db, symbol)
        after = latest_generation(db, symbol)
        if after is not None and (before is None or after.id != before.id or after.status in {"queued"}):
            enqueued.append(symbol)
        else:
            skipped[symbol] = "deduplicado"
    return {"status": "ok", "enqueued": enqueued, "skipped": skipped}


def _sweep_limit() -> int:
    raw = os.environ.get("THESIS_UNIVERSE_SWEEP_LIMIT")
    if raw is None or not raw.strip():
        return UNIVERSE_SWEEP_LIMIT
    try:
        return max(0, int(raw))
    except ValueError:
        return UNIVERSE_SWEEP_LIMIT


def _sweep_tenants() -> frozenset[int] | None:
    """Tenants autorizados a barrer; None = todos. Valor invalido -> defecto."""
    raw = os.environ.get("THESIS_UNIVERSE_SWEEP_TENANTS")
    if raw is None or not raw.strip():
        return UNIVERSE_SWEEP_TENANTS_DEFAULT
    if raw.strip().lower() == "all":
        return None
    try:
        return frozenset(int(part) for part in raw.split(",") if part.strip())
    except ValueError:
        return UNIVERSE_SWEEP_TENANTS_DEFAULT


def _insufficient_with_new_data(db: Session, tenant) -> list[str]:
    """Tickers cuya ultima version es «datos insuficientes» y que tienen algun
    hecho financiero actualizado despues de esa version, ordenados por id."""
    rows = db.execute(
        select(ThesisVersion.company_id, ThesisVersion.status, ThesisVersion.created_at, ThesisVersion.version)
        .where(ThesisVersion.tenant_id == tenant)
        .order_by(ThesisVersion.company_id, desc(ThesisVersion.version))
    ).all()
    latest: dict[int, object] = {}
    for company_id, status, created, _version in rows:
        if company_id not in latest:
            # quema_de_caja tambien se recalcula cuando llegan facts nuevos
            # (la empresa puede haber dejado de quemar caja).
            latest[company_id] = created if status in ("insufficient_data", "quema_de_caja") else None
    pending = {cid: created for cid, created in latest.items() if created is not None}
    if not pending:
        return []
    newest = dict(db.execute(
        select(FinancialFact.company_id, func.max(FinancialFact.updated_at))
        .where(FinancialFact.company_id.in_(list(pending)))
        .group_by(FinancialFact.company_id)
    ).all())
    out: list[int] = []
    for cid, created in pending.items():
        updated = newest.get(cid)
        if updated is None:
            continue
        a = created.replace(tzinfo=UTC) if created.tzinfo is None else created.astimezone(UTC)
        b = updated.replace(tzinfo=UTC) if updated.tzinfo is None else updated.astimezone(UTC)
        if b > a:
            out.append(cid)
    if not out:
        return []
    tickers = dict(db.execute(select(Company.id, Company.ticker).where(
        Company.id.in_(out), Company.delisted_at.is_(None))).all())
    return [tickers[cid] for cid in sorted(tickers)]



_PREFERRED_TICKER_RE = re.compile(r"-P[A-Z]{1,2}$")
_FUND_NAME_RE = re.compile(r"\b(fund|etf|currencyshares)\b", re.IGNORECASE)


def capital_markets_nd_reason(ref_industry: str | None, ticker: str) -> str | None:
    """N/D declarado para «Capital Markets» sin clasificar (decisión 7-dic-2026).

    La referencia no distingue gestora de broker (APO y JEF llevan la misma
    etiqueta): un modelo dudoso es peor que «sin tesis». Solo los tickers con
    motor propio (PENDING_GENERAL_RULE: KKR/BN/CGEO.L/HASI) se salvan.
    """
    from app.valuation.engines.registry import PENDING_GENERAL_RULE

    if (ref_industry or "").lower() != "capital markets":
        return None
    if (ticker or "").strip().upper() in PENDING_GENERAL_RULE:
        return None
    return (
        "mercados de capital sin clasificar (broker o gestora): N/D declarado, "
        "un modelo dudoso es peor que sin tesis"
    )


def non_thesis_instrument_reason(ticker: str, name: str | None, ordinary_exists) -> str | None:
    """Motivo por el que un instrumento NO genera tesis propia, o None.

    Preferentes (sufijo ``-P<x>``, p. ej. AHL-PD) y fondos/ETFs (nombre con
    FUND/ETF/CURRENCYSHARES) no son una empresa con caja libre: una tesis DCF
    sobre ellos sería inventada (decisión 7-dic-2026: heredar de la ordinaria
    si la hay —el motivo la nombra y su tesis la cubre— y si no, excluir del
    universo de tesis con motivo visible). «Trust» a secas NO marca: MSB
    (Mesabi Trust) es una empresa real.
    """
    symbol = (ticker or "").strip().upper()
    match = _PREFERRED_TICKER_RE.search(symbol)
    if match:
        ordinary = symbol[: match.start()]
        if ordinary_exists(ordinary):
            return f"preferente de {ordinary}: la tesis la lleva la ordinaria"
        return "instrumento preferente sin ordinaria en el universo"
    if _FUND_NAME_RE.search(name or ""):
        return "fondo/ETF, no una empresa con caja libre"
    return None


def sweep_universe_theses(db: Session, *, limit: int | None = None) -> dict:
    """Encola la tesis de empresas del universo sin ninguna version para el tenant.

    Solo tenants con algo seguido (watchlist o cartera). Orden estable por id.
    Excluye bajas, empresas con corrida en los ultimos RETRY_INSUFFICIENT_DAYS
    dias (evita reintentar a diario lo que falla) y las pausadas en watchlist.
    No usa el tope DAILY_LIMIT de la watchlist (tiene el suyo).
    """
    tenant = db.info.get("tenant_id")
    if tenant is None:
        return {"status": "skipped", "reason": "sin tenant"}
    allowed = _sweep_tenants()
    if allowed is not None and int(tenant) not in allowed:
        return {"status": "skipped", "reason": "tenant fuera del barrido"}
    cap = _sweep_limit() if limit is None else limit
    if cap <= 0:
        return {"status": "skipped", "reason": "desactivado"}
    has_follow = db.scalar(select(WatchItem.id).where(WatchItem.tenant_id == tenant).limit(1))
    if has_follow is None:
        has_follow = db.scalar(select(Position.id).where(Position.tenant_id == tenant).limit(1))
    if has_follow is None:
        return {"status": "skipped", "reason": "sin seguimiento"}
    now = datetime.now(UTC)
    since = now - timedelta(days=RETRY_INSUFFICIENT_DAYS)
    ticker_expr = WorkflowRun.input_payload["ticker"].as_string()
    recent = {
        t for t in db.scalars(select(ticker_expr).where(
            WorkflowRun.tenant_id == tenant,
            WorkflowRun.workflow_name == WORKFLOW_NAME,
            WorkflowRun.created_at >= since,
        )).all() if t
    }
    paused = {
        w.symbol.strip().upper() for w in db.scalars(select(WatchItem).where(
            WatchItem.tenant_id == tenant, WatchItem.auto_analysis_enabled.is_(False))).all()
    }
    with_version = select(ThesisVersion.company_id).where(ThesisVersion.tenant_id == tenant)
    candidates = db.scalars(
        select(Company.ticker).where(
            Company.delisted_at.is_(None),
            Company.id.not_in(with_version),
        ).order_by(Company.id)
    ).all()
    # Preferentes y fondos/ETFs no generan tesis propia (decisión 7-dic-2026):
    # se excluyen con motivo visible, nombrando a la ordinaria cuando existe.
    universe = dict(
        db.execute(
            select(Company.ticker, Company.name).where(Company.delisted_at.is_(None))
        ).all()
    )
    company_names = {t.strip().upper(): n for t, n in universe.items() if t}
    ref_industries = {
        t.strip().upper(): i
        for t, i in db.execute(
            select(InstrumentReference.ticker_normalized, InstrumentReference.industry)
        ).all()
        if t
    }
    enqueued: list[str] = []
    excluded: list[dict] = []
    # Primero las «datos insuficientes» con datos NUEVOS desde su ultima version:
    # son las que mas probablemente se convierten (el hueco pudo cerrarse) y no
    # entran por el reintento de reloj de la watchlist.
    ordered = _insufficient_with_new_data(db, tenant) + [t for t in candidates]
    for ticker in ordered:
        if len(enqueued) >= cap:
            break
        symbol = ticker.strip().upper()
        if symbol in recent or symbol in paused or symbol in enqueued:
            continue
        instrument_reason = non_thesis_instrument_reason(
            symbol, company_names.get(symbol), company_names.__contains__
        ) or capital_markets_nd_reason(ref_industries.get(symbol), symbol)
        if instrument_reason is not None:
            excluded.append({"ticker": symbol, "reason": instrument_reason})
            continue
        run, _created = enqueue_generation(
            db, symbol, request_id=f"universe:{now.date()}", universe_sweep=True
        )
        if run is not None:
            enqueued.append(symbol)
    logger.info("barrido universo tesis tenant=%s encoladas=%d tope=%d", tenant, len(enqueued), cap)
    return {"status": "ok", "enqueued": enqueued, "limit": cap, "excluded": excluded}
