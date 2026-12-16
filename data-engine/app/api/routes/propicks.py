"""ProPicks funnel (big-data stage): deterministic runs over the whole
research universe, persisted and diffable. LLM selection lands in F3."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.database import get_db
from app.models import Company, MarketPrice, ProPickCandidate, ProPickRun
from app.schemas.propicks_unified import UnifiedResult
from app.services.propicks_funnel_service import (
    ProPickRunBusy,
    execute_run,
    funnel_lease,
    load_latest_passed_results,
    run_funnel,
)
from app.services.propicks_gems_service import find_gems

router = APIRouter()


class ProPickRunOut(BaseModel):
    id: int
    as_of: datetime
    status: str
    funnel_version: str
    universe_size: int
    passed_count: int
    top_n: int
    duration_ms: int
    params: dict
    # Selección publicada por otro tenant, servida en solo lectura. El embudo
    # es público (métricas de empresas); la cartera/watchlist no se comparte.
    shared: bool = False

    class Config:
        from_attributes = True


class ProPickCandidateOut(BaseModel):
    company_id: int
    ticker: str
    name: str
    sector: str
    currency: str
    passed: bool
    rank: int | None
    score: float | None
    failed_gates: list[str]
    metrics: dict
    coverage: dict
    current_price: float | None = None
    price_as_of: date | None = None


class ProPickRunDetailOut(ProPickRunOut):
    candidates: list[ProPickCandidateOut]


def _run_out(run: ProPickRun, *, shared: bool = False) -> ProPickRunOut:
    out = ProPickRunOut.model_validate(run)
    out.shared = shared
    return out


@router.post("/prices/refresh", status_code=202)
def refresh_prices(db: Session = Depends(get_db)) -> dict:
    """Encola el job F2 (precios yfinance + momentum del top-40 del ultimo run).

    Ops/sync manual; el scheduler lo corre a diario tras el cierre US."""
    from app.workers.dramatiq_app import refresh_propicks_prices

    message = refresh_propicks_prices.send(
        tenant_id=db.info.get("tenant_id"),
        user_id=db.info.get("user_id"),
    )
    return {"status": "queued", "broker_message_id": str(message.message_id)}


@router.post("/runs", response_model=ProPickRunOut, status_code=201)
def create_run(
    top_n: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> ProPickRunOut:
    """Execute the funnel now and persist the result (idempotent per call:
    every call is a new run row; history is the point).

    Si ya hay un embudo en curso (otra pestaña, reintento tras timeout o el
    run diario) responde 409 honesto en vez de apilar un segundo recorrido
    completo del universo (A16, F-4 de A15)."""
    try:
        return _run_out(execute_run(db, top_n=top_n))
    except ProPickRunBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/runs", response_model=list[ProPickRunOut])
def list_runs(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[ProPickRunOut]:
    rows = list(
        db.scalars(select(ProPickRun).order_by(ProPickRun.as_of.desc()).limit(limit)).all()
    )
    shared = False
    # Un run completado con 0 aptos no es una selección útil: un usuario nuevo
    # no debe ver «sin selección» mientras otro workspace ya ejecutó el embudo
    # público. Se sirve en solo lectura, con aviso en la UI.
    usable = any(r.status == "completed" and r.passed_count > 0 for r in rows)
    if not rows or not usable:
        shared_rows = list(
            db.scalars(
                # nosemgrep: gerarai-tenant-include-all-in-api -- fallback de solo lectura a la seleccion publica ya ejecutada por otro workspace.
                select(ProPickRun)
                .order_by(ProPickRun.as_of.desc())
                .limit(limit)
                .execution_options(include_all_tenants=True)
            ).all()
        )
        usable_shared = [
            r for r in shared_rows if r.status == "completed" and r.passed_count > 0
        ]
        if usable_shared:
            # No devolver el run vacío del propio tenant como «el más
            # reciente»: la página elegiría ese y volvería a salir vacía.
            rows = usable_shared
            shared = True
    return [_run_out(r, shared=shared) for r in rows]


@router.get("/runs/{run_id}", response_model=ProPickRunDetailOut)
def get_run(
    run_id: int,
    only_passed: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> ProPickRunDetailOut:
    run = db.scalar(select(ProPickRun).where(ProPickRun.id == run_id))
    shared = False
    if run is None:
        run = db.scalar(
            # nosemgrep: gerarai-tenant-include-all-in-api -- lectura de solo lectura de un run compartido ya existente (sin escritura).
            select(ProPickRun)
            .where(ProPickRun.id == run_id)
            .execution_options(include_all_tenants=True)
        )
        # Misma regla que list_runs: el fallback shared solo sirve selecciones
        # utiles (completed con aptos). Sin ella, un id secuencial enumeraba
        # metadatos (as_of, passed_count, error) de runs vacios o fallidos de
        # otros workspaces.
        if run is not None and run.status == "completed" and run.passed_count > 0:
            shared = True
        else:
            run = None
    if run is None:
        raise HTTPException(status_code=404, detail="propick run not found")
    stmt = select(ProPickCandidate, Company).join(
        Company, Company.id == ProPickCandidate.company_id
    )
    stmt = stmt.where(ProPickCandidate.run_id == run_id)
    if only_passed:
        stmt = stmt.where(ProPickCandidate.passed.is_(True))
    if shared:
        # nosemgrep: gerarai-tenant-include-all-in-api -- solo aplica cuando el run ya se identifico como compartido publico de solo lectura.
        stmt = stmt.execution_options(include_all_tenants=True)
    # Orden declarado en los dos motores (Postgres pone NULL primero en DESC y
    # SQLite al final): sin nulls_last() los descartados por el embudo
    # (score NULL) se colaban por ENCIMA de los aptos fuera del top_n en
    # Postgres. Desempate por ticker: con rank y score NULL el orden era el
    # que devolviera el motor, inestable entre llamadas.
    stmt = stmt.order_by(
        ProPickCandidate.rank.asc().nulls_last(),
        ProPickCandidate.score.desc().nulls_last(),
        Company.ticker,
    )
    rows = db.execute(stmt).all()
    # Ultimo precio persistido por empresa (F2/yfinance); None honesto si aun no hay.
    # CROSS JOIN LATERAL en Postgres usa el indice unico (company_id, date) sin
    # escanear/ordenar toda la historia (~7.5 s -> ~175 ms en prod con run_id=552);
    # ORM row_number() queda como respaldo en SQLite/tests.
    # nosemgrep: gerarai-tenant-raw-sql -- market_prices es global (sin tenant); ids ligados como array tipado.
    _RUN_DETAIL_PRICE_LATERAL_PG = """
        SELECT m.company_id, m.close, m.date
        FROM unnest(CAST(:ids AS integer[])) AS v(cid)
        CROSS JOIN LATERAL (
          SELECT company_id, close, date FROM market_prices
          WHERE company_id = v.cid
          ORDER BY date DESC LIMIT 1
        ) m
    """
    latest_prices: dict[int, Any] = {}
    company_ids = [c.company_id for c, _ in rows]
    if company_ids:
        if db.get_bind().dialect.name == "postgresql":
            for price_row in db.execute(
                sa.text(_RUN_DETAIL_PRICE_LATERAL_PG), {"ids": company_ids}
            ).all():
                latest_prices.setdefault(price_row.company_id, price_row)
        else:
            numbered = (
                select(
                    MarketPrice.id.label("id"),
                    func.row_number()
                    .over(
                        partition_by=MarketPrice.company_id,
                        order_by=(MarketPrice.date.desc().nullslast(), desc(MarketPrice.id)),
                    )
                    .label("rn"),
                )
                .where(MarketPrice.company_id.in_(company_ids))
                .subquery("latest_market_price")
            )
            for price in db.scalars(
                select(MarketPrice).join(numbered, numbered.c.id == MarketPrice.id).where(numbered.c.rn == 1)
            ).all():
                latest_prices.setdefault(price.company_id, price)
    out = ProPickRunDetailOut(**ProPickRunOut.model_validate(run).model_dump(), candidates=[])
    out.shared = shared
    # Matiz de la lectura compartida: el embudo es determinista sobre datos
    # de mercado, pero sus rankings pueden verse influidos por hechos
    # manuales o sembrados por el tenant origen (sus entradas privadas
    # alimentan el funnel). Es solo lectura informativa: nada escribe en el
    # tenant que consulta.
    out.candidates = [
        ProPickCandidateOut(
            company_id=c.company_id,
            ticker=co.ticker,
            name=co.name,
            sector=co.sector,
            currency=co.currency,
            passed=c.passed,
            rank=c.rank,
            score=c.score,
            failed_gates=c.failed_gates,
            metrics=c.metrics,
            coverage=c.coverage,
            current_price=(
                float(latest_prices[c.company_id].close)
                if c.company_id in latest_prices and latest_prices[c.company_id].close is not None
                else None
            ),
            price_as_of=(
                latest_prices[c.company_id].date if c.company_id in latest_prices else None
            ),
        )
        for c, co in rows
    ]
    return out


class GemOut(BaseModel):
    ticker: str
    name: str
    score: float
    market_cap: float
    reasons: list[dict]


def _funnel_gems(db: Session, *, limit: int):
    """Embudo + joyas bajo el lease global del embudo (A17).

    Joyas y revision corrian run_funnel sin candado: cada carga apilaba
    un recorrido completo del universo (~43 s en A11) encima del que ya
    estuviera en curso (corrida manual, worker diario u otra pestana).
    Con el lease, el segundo recibe ProPickRunBusy -> 409 honesto.

    A18/A19: si hay un run completado util reciente (<=96 h; el actor
    diario corre 21:30 UTC, asi que de dia la seleccion vigente es el
    run de anoche), sus aptos persistidos alimentan find_gems sin
    re-recorrer el universo (prod 2026-12-12: 22,5 s -> ~1,3 s de
    find_gems, que sigue leyendo precios/insiders/FCF en vivo). Solo
    sin run util reciente se ejecuta el embudo, bajo el lease de A17.
    """
    reused = load_latest_passed_results(db)
    if reused is not None:
        return find_gems(db, reused, limit=limit)
    with funnel_lease(db):
        results, _ = run_funnel(db, top_n=limit)
        return find_gems(db, results, limit=limit)


@router.get("/gems", response_model=list[GemOut])
def list_gems(
    limit: int = Query(default=20, ge=1, le=50),
    db: Session = Depends(get_db),
) -> list[GemOut]:
    """Joyas ocultas: calidad (embudo) + valor + insiders + 13F, con fuente y fecha por dato."""
    try:
        gems = _funnel_gems(db, limit=limit)
    except ProPickRunBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return [
        GemOut(ticker=g.ticker, name=g.name, score=g.score, market_cap=g.market_cap, reasons=g.reasons)
        for g in gems
    ]


@router.post("/snapshots", status_code=201)
def freeze_snapshot(db: Session = Depends(get_db)) -> dict:
    """Congela el snapshot del mes (idempotente: el primero del mes gana)."""
    from app.services.propicks_snapshot_service import freeze_monthly_snapshot

    row = freeze_monthly_snapshot(db)
    if row is None:
        raise HTTPException(status_code=409, detail="ninguna empresa pasa el embudo: no se congela un mes vacío")
    return {"month": row.month, "as_of": row.as_of, "passed_count": row.passed_count}


@router.get("/track-record")
def track_record(db: Session = Depends(get_db)) -> dict:
    """Selecciones anteriores: track record vivo desde los snapshots mensuales.

    Incluye todas las selecciones del embudo, no solo las ganadoras. Cada
    cifra lleva su fecha; sin agregados anuales ni compuestos mientras
    el historial sea corto."""
    from app.services.propicks_track_record_service import build_track_record_cached

    # Caché fechada de 15 min (generated_at en el payload): la carga fría
    # no reconstruye las 855 selecciones en cada visita.
    return build_track_record_cached(db)


@router.get("/track-record/summary")
def track_record_summary(db: Session = Depends(get_db)) -> dict:
    """Resumen ligero del historial para junto a la recomendacion.

    Sin las filas: medidos/maduros a 90 dias, conteos que cuadran y el
    primer vencimiento, para declarar «sin historial vencido todavia»
    al lado de la seleccion de hoy sin cargar el track record entero.
    """
    from app.services.propicks_track_record_service import (
        build_track_record_cached,
    )
    from app.services.propicks_track_record_service import (
        track_record_summary as _summary,
    )

    return _summary(build_track_record_cached(db))


@router.get("/snapshots")
def list_snapshots(db: Session = Depends(get_db)) -> list[dict]:
    from app.models.propick_snapshot import PropickSnapshot

    rows = db.scalars(select(PropickSnapshot).order_by(PropickSnapshot.month.desc())).all()
    return [
        {"month": r.month, "as_of": r.as_of, "passed_count": r.passed_count, "picks": len(r.payload.get("picks", []))}
        for r in rows
    ]


@router.post("/review")
async def review_gems(
    limit: int = Query(default=20, ge=1, le=40),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Revision del LLM sobre la shortlist de joyas. Si el LLM falla o no es
    gratuito, cada pick vuelve marcado sin_revision_ia con su score determinista."""
    from datetime import UTC

    from app.llm.chat_provider import create_background_llm_provider
    from app.services.budget import BudgetController
    from app.services.llm_proposal_runner import paid_model_risk
    from app.services.propicks_review_service import (
        NO_REVIEW,
        ReviewCandidate,
        log_reviews,
        review_shortlist,
    )

    # A17: el embudo es sincrono y dura decenas de segundos; en el handler
    # async bloqueaba el event loop del unico proceso uvicorn (health y
    # readiness incluidos) durante todo el recorrido. Al threadpool, bajo
    # el mismo lease que la corrida: 409 honesto si ya hay un embudo.
    try:
        gems = await run_in_threadpool(_funnel_gems, db, limit=limit)
    except ProPickRunBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    cands = [
        ReviewCandidate(
            g.ticker, g.name, g.score,
            [{"key": r["key"], "value": r["value"], "source": r["source"]} for r in g.reasons],
            g.price, g.price_date,
        )
        for g in gems
    ]
    provider = create_background_llm_provider()
    usable = provider.name != "disabled" and paid_model_risk(provider) is None
    budget = BudgetController()
    models: list[str] = []

    bind = db.get_bind()
    tenant_id = db.info.get("tenant_id")

    def _record(resp) -> None:
        models.append(resp.model)
        with Session(bind=bind, info={"tenant_id": tenant_id}) as usage_db:
            cost = budget.estimate_cost_eur(resp.model, resp.usage.input_tokens, resp.usage.output_tokens)
            budget.record(usage_db, resp.model, "propicks_review", cost, resp.usage.total_tokens)

    if usable and cands and budget.can_spend(db, 0.05):
        db.commit()
        reviews = await review_shortlist(provider, cands, on_response=_record)
    else:
        from app.services.propicks_review_service import Review

        reviews = [Review(c.ticker, NO_REVIEW, reject_reason="llm_no_disponible") for c in cands]
    log_reviews(db, cands, reviews, model=models[-1] if models else None, now=datetime.now(UTC))
    by_t = {r.ticker: r for r in reviews}
    return [
        {
            "ticker": g.ticker, "name": g.name, "score": g.score, "reasons": g.reasons,
            "review_status": by_t[g.ticker].status,
            "decision": by_t[g.ticker].decision,
            "thesis": by_t[g.ticker].thesis,
            "risks": by_t[g.ticker].risks,
            "invalidation": by_t[g.ticker].invalidation,
            "confidence": by_t[g.ticker].confidence,
            "veto_reason": by_t[g.ticker].veto_reason,
        }
        for g in gems
    ]


@router.get("/review/brier")
def review_brier(db: Session = Depends(get_db)) -> dict:
    from app.services.propicks_review_service import brier_report, evaluate_outcomes

    evaluate_outcomes(db)
    return brier_report(db)
class DeepValueRowOut(BaseModel):
    ticker: str
    name: str
    exchange: str
    currency: str
    sector: str | None
    score: float | None
    price_to_book: float
    pb_price_date: str | None
    pb_fiscal_year: int | None
    dividend_yield: float | None
    yield_status: str | None
    desacuerdo_fuentes: bool
    yield_extremo_revisar: bool
    finnhub_yield_indicated: float | None
    fuentes: list[str]
    metric_as_of: str | None
    review_reasons: list[str] = []


class DeepValueResponse(BaseModel):
    estrategia: str
    rotulo: str
    resultados: list[DeepValueRowOut]
    pendientes_revision: list[DeepValueRowOut] = []


@router.get("/unified", response_model=UnifiedResult)
def unified(
    limit: int = Query(default=200, ge=1, le=500),
    db: Session = Depends(get_db),
) -> UnifiedResult:
    """Contrato único propicks-unified-v1 (calidad, valoración, DCA, seguimiento).

    Lectura por tenant; ausencia = null con estado, nunca 0. Identidad
    provisional (company:{id}, unverified) hasta que exista resolver."""
    from app.services.propicks_unified_adapter import load_unified

    return load_unified(db, as_of=date.today(), limit=limit)


@router.get("/deep-value", response_model=DeepValueResponse)
def deep_value(
    pb_max: Decimal = Query(default=Decimal("1.0"), gt=0, le=5),
    yield_min: Decimal = Query(default=Decimal("0"), ge=0, le=1),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
) -> DeepValueResponse:
    """Cribado deep value (P/B + yield) sobre las metricas valuation-v1.

    Estrategia separada del embudo de calidad, con su rotulo: cada fila lleva
    fuente y fecha por cifra y el desacuerdo Yahoo/Finnhub visible."""
    from app.services.deep_value_service import (
        STRATEGY_ID,
        STRATEGY_LABEL,
        find_deep_value,
    )

    rows = find_deep_value(db, pb_max=pb_max, yield_min=yield_min, limit=limit)
    mapped = [
        DeepValueRowOut(
            ticker=r.ticker,
            name=r.name,
            exchange=r.exchange,
            currency=r.currency,
            sector=r.sector,
            score=r.score,
            price_to_book=float(r.price_to_book),
            pb_price_date=r.pb_price_date,
            pb_fiscal_year=r.pb_fiscal_year,
            dividend_yield=float(r.dividend_yield) if r.dividend_yield is not None else None,
            yield_status=r.yield_status,
            desacuerdo_fuentes=r.desacuerdo_fuentes,
            yield_extremo_revisar=r.yield_extremo_revisar,
            finnhub_yield_indicated=(
                float(r.finnhub_yield_indicated)
                if r.finnhub_yield_indicated is not None
                else None
            ),
            fuentes=r.fuentes,
            metric_as_of=r.metric_as_of,
            review_reasons=r.review_reasons,
        )
        for r in rows
    ]
    return DeepValueResponse(
        estrategia=STRATEGY_ID,
        rotulo=STRATEGY_LABEL,
        resultados=[row for row in mapped if not row.review_reasons],
        pendientes_revision=[row for row in mapped if row.review_reasons],
    )


class RadarCandidateOut(BaseModel):
    symbol: str
    name: str | None
    exchange: str | None
    currency: str | None
    price_to_book: float | None
    dividend_yield: float | None
    yield_extremo_revisar: bool
    fuente: str
    en_universo_propio: bool
    via_cotejo: str | None


class RadarResponse(BaseModel):
    rotulo: str
    generado_en: str
    regiones: list[str]
    candidatos: list[RadarCandidateOut]


@router.get("/deep-value/radar", response_model=RadarResponse)
def deep_value_radar(
    pb_max: Decimal | None = Query(default=Decimal("1.0"), gt=0, le=5),
    yield_min: Decimal = Query(default=Decimal("0"), ge=0, le=1),
    regions: str = Query(default="", description="CSV de regiones Yahoo (us,es,hk,jp,...)"),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
) -> RadarResponse:
    """Radar global Yahoo (fuente no oficial): SOLO propone candidatos.

    No persiste nada y no presenta cifras como dato verificado; cada
    candidato lleva su fuente y la via de cotejo oficial cuando aplica
    (HKEXnews para HKEX). 503 honesto si Yahoo no responde."""
    from app.services.yahoo_radar_service import (
        RADAR_LABEL,
        YAHOO_LABEL,
        run_radar,
    )

    regs = [r.strip().lower() for r in regions.split(",") if r.strip()] or None
    try:
        candidates, generado_en, regs_used = run_radar(
            db, pb_max=pb_max, yield_min=yield_min, regions=regs, size=limit
        )
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Radar Yahoo no disponible ahora mismo; no se han generado candidatos.",
        ) from None
    return RadarResponse(
        rotulo=RADAR_LABEL,
        generado_en=generado_en,
        regiones=regs_used,
        candidatos=[
            RadarCandidateOut(
                symbol=c.symbol,
                name=c.name,
                exchange=c.exchange,
                currency=c.currency,
                price_to_book=float(c.price_to_book) if c.price_to_book is not None else None,
                dividend_yield=float(c.dividend_yield) if c.dividend_yield is not None else None,
                yield_extremo_revisar=c.yield_extremo_revisar,
                fuente=YAHOO_LABEL,
                en_universo_propio=c.en_universo_propio,
                via_cotejo=c.via_cotejo,
            )
            for c in candidates
        ],
    )
