"""Libro de decisiones: qué dijimos (tesis/recomendación/experto) y qué pasó.

Las tres fuentes ya persistían su decisión por separado —versiones de tesis
(``thesis_versions``, con el veredicto de expertos dentro de
``valuation_basis.expert_team``) y la foto diaria de la recomendación
(``recommendation_snapshots``)— pero ninguna respondía en un solo sitio
«esto dijimos, con esta convicción y este disenso, y esto pasó a
30/90/365 días frente al benchmark». Este servicio:

- :func:`sync_decisions` copia cada decisión NUEVA al libro, congelada.
  Tesis: solo publicadas (un borrador no se «dijo»); expertos: su veredicto
  nace como borrador pendiente de aprobación y entra declarado como tal;
  recomendación: solo la primera foto y cada CAMBIO de veredicto por
  empresa (la foto diaria completa ya vive en su tabla; repetirla aquí
  inflaría la muestra con observaciones solapadas).
- :func:`evaluate_decision` es pura y determinista: entrada = primer cierre
  en/tras el día de la decisión (≤5 d), horizonte = primer cierre en/tras
  el vencimiento (≤7 d), base ``adj_close`` si ambos extremos la tienen,
  guarda de unidades del 25 % contra el precio congelado y exceso vs SPY
  solo en USD con las mismas fechas y base (mismas reglas que la
  validación histórica de recomendaciones). Nada posterior al horizonte
  entra en su cálculo.
- :func:`decision_ledger` lee el libro con agregados por tipo y horizonte
  y los sesgos declarados; el GET nunca escribe.

Sin modelo de lenguaje y sin dependencia nueva: la convicción solo se
registra si la fuente la declara numéricamente.
"""

from __future__ import annotations

import hashlib
import json
import math
import statistics
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, load_only

from app.core.errors import redact_secrets
from app.core.tenancy import session_tenant_id, tenant_filters
from app.models import Company, ThesisVersion
from app.models.benchmark_price import BenchmarkPrice
from app.models.decision_ledger import DecisionLedgerEntry
from app.models.recommendation_snapshot import RecommendationSnapshot
from app.services.recommendation_history_service import BENCHMARK_SYMBOL, _load_benchmark
from app.services.thesis_track_record_service import (
    ENTRY_WINDOW_DAYS,
    HORIZON_WINDOW_DAYS,
    UNIT_MISMATCH_TOLERANCE,
    PriceRow,
    _first_on_or_after,
    _load_prices,
    issue_day,
)

HORIZON_DAYS: tuple[int, ...] = (30, 90, 365)
DECISION_TYPES: tuple[str, ...] = ("thesis", "recommendation", "expert")
MAX_REVISIONS = 10
_TERMINAL = frozenset({"matured", "no_price", "unit_mismatch", "no_entry_price"})
# Dirección de cada postura conocida: +1 espera batir al benchmark, -1
# espera quedarse por debajo, 0 no afirma dirección (vigilar/neutral/sin
# base no entran en la tasa direccional).
_DIRECTION: dict[str, int] = {
    "attractive": 1,
    "estudiar": 1,
    "positive": 1,
    "bullish": 1,
    "buy": 1,
    "accumulate": 1,
    "expensive": -1,
    "no_prioritaria": -1,
    "negative": -1,
    "bearish": -1,
    "sell": -1,
    "avoid": -1,
    "reduce": -1,
}
#: Sesgos que la vista declara siempre (códigos; el texto vive en i18n).
BIASES: tuple[str, ...] = (
    "survivorship",
    "lookahead",
    "selection",
    "overlap",
    "benchmark_currency",
)


def _dec(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(out) or out <= 0:
        return None
    return Decimal(str(round(out, 6)))


def _text(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _initial_evaluations(decision_day: date) -> list[dict[str, Any]]:
    return [
        {
            "horizon_days": days,
            "target_date": (decision_day + timedelta(days=days)).isoformat(),
            "status": "pending",
        }
        for days in HORIZON_DAYS
    ]


# --------------------------------------------------------------- evaluación


def evaluate_decision(
    *,
    decision_day: date,
    price_at_decision: float | None,
    prices: list[PriceRow],
    benchmark_prices: list[PriceRow],
    quote_currency: str | None = None,
    today: date,
) -> dict[str, Any]:
    """Evalúa una decisión a 30/90/365 días. Pura: sin lookahead."""
    prices = sorted(
        (p for p in prices if p.close and p.close > 0 and p.day <= today),
        key=lambda p: p.day,
    )
    benchmark = {p.day: p for p in benchmark_prices if p.close > 0 and p.day <= today}
    evaluations = _initial_evaluations(decision_day)
    entry = _first_on_or_after(prices, decision_day, ENTRY_WINDOW_DAYS)
    if entry is None:
        status = (
            "pending"
            if today <= decision_day + timedelta(days=ENTRY_WINDOW_DAYS)
            else "no_entry_price"
        )
        for ev in evaluations:
            ev["status"] = status
        return {"entry_status": status, "evaluations": evaluations}
    if (
        price_at_decision is not None
        and abs(price_at_decision / entry.close - 1) > UNIT_MISMATCH_TOLERANCE
    ):
        for ev in evaluations:
            ev.update(status="unit_mismatch", entry_date=entry.day.isoformat())
        return {"entry_status": "unit_mismatch", "evaluations": evaluations}
    for ev, days in zip(evaluations, HORIZON_DAYS, strict=True):
        target = decision_day + timedelta(days=days)
        if today < target:
            ev["status"] = "pending"
            continue
        end = _first_on_or_after(prices, target, HORIZON_WINDOW_DAYS)
        if end is None:
            ev["status"] = (
                "pending" if today <= target + timedelta(days=HORIZON_WINDOW_DAYS) else "no_price"
            )
            continue
        adjusted = entry.adj_close is not None and end.adj_close is not None
        p0 = entry.adj_close if adjusted else entry.close
        p1 = end.adj_close if adjusted else end.close
        assert p0 is not None and p1 is not None
        realized = p1 / p0 - 1
        first, last = benchmark.get(entry.day), benchmark.get(end.day)
        bench = None
        reason = "missing"
        if first and last:
            if (quote_currency or "").strip().upper() != "USD":
                reason = "currency_mismatch" if quote_currency else "unknown_currency"
            elif adjusted and first.adj_close and last.adj_close:
                bench = last.adj_close / first.adj_close - 1
            elif not adjusted:
                bench = last.close / first.close - 1
            else:
                reason = "missing_adjustment"
        ev.update(
            status="matured",
            price_basis="adj_close" if adjusted else "close",
            entry_date=entry.day.isoformat(),
            entry_price=round(p0, 6),
            price_date=end.day.isoformat(),
            price=round(p1, 6),
            realized_return=round(realized, 6),
            benchmark_ticker=BENCHMARK_SYMBOL,
            benchmark_status="ok" if bench is not None else reason,
            benchmark_entry_price=(
                round(first.adj_close if adjusted else first.close, 6)  # type: ignore[union-attr]
                if bench is not None and first is not None
                else None
            ),
            benchmark_return=round(bench, 6) if bench is not None else None,
            excess_return=round(realized - bench, 6) if bench is not None else None,
        )
    return {"entry_status": "ok", "evaluations": evaluations}


def _outcome(evaluations: list[dict[str, Any]]) -> str:
    if any(ev.get("status") == "matured" for ev in evaluations):
        return "measured"
    if any(ev.get("status") == "pending" for ev in evaluations):
        return "too_early"
    return "inconclusive"


def _fingerprint(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, default=str).encode()
    return hashlib.sha256(raw).hexdigest()


# ------------------------------------------------------------------- alta


def _benchmark_at(db: Session, day: date) -> Decimal | None:
    """Último cierre SPY en o antes del día (≤7 d): foto sin futuro."""
    row = db.execute(
        select(BenchmarkPrice.close)
        .where(
            BenchmarkPrice.symbol == BENCHMARK_SYMBOL,
            BenchmarkPrice.date <= day,
            BenchmarkPrice.date >= day - timedelta(days=HORIZON_WINDOW_DAYS),
        )
        .order_by(BenchmarkPrice.date.desc())
        .limit(1)
    ).first()
    return _dec(row[0]) if row else None


def _citations(raw: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for src in raw or []:
        if not isinstance(src, dict):
            continue
        url = _text(src.get("url"), 500)
        title = _text(src.get("title") or src.get("name") or src.get("tool"), 200)
        if not title and not url:
            continue
        out.append(
            {
                "title": title,
                "url": url if url.startswith(("https://", "http://")) else "",
                "source": _text(src.get("source") or src.get("expert"), 80),
                "date": _text(src.get("date") or src.get("as_of"), 40),
            }
        )
    return out[:20]


def _expert_dissent(meta: dict[str, Any]) -> str:
    parts: list[str] = []
    for conflict in meta.get("conflicts") or []:
        if not isinstance(conflict, dict):
            continue
        if conflict.get("type") == "stance":
            pos = ", ".join(str(e) for e in conflict.get("positive") or [])
            neg = ", ".join(str(e) for e in conflict.get("negative") or [])
            parts.append(f"{pos} a favor; {neg} en contra".strip("; "))
        elif conflict.get("metric"):
            parts.append(f"Cifras distintas en {conflict['metric']}")
    minority = [
        f"{e.get('name')}: {e.get('summary')}"
        for e in meta.get("experts") or []
        if isinstance(e, dict) and e.get("stance") == "negative" and e.get("summary")
    ]
    return _text(" ".join([*parts, *minority]), 2000)


def _thesis_entry(
    db: Session, version: ThesisVersion, ticker: str, currency: str | None
) -> DecisionLedgerEntry | None:
    basis = version.valuation_basis if isinstance(version.valuation_basis, dict) else {}
    meta = basis.get("expert_team") if isinstance(basis.get("expert_team"), dict) else None
    day = issue_day(version)
    decided_at = version.created_at
    if decided_at.tzinfo is None:
        decided_at = decided_at.replace(tzinfo=UTC)
    common = dict(
        company_id=version.company_id,
        ticker=ticker[:20],
        source_ref=f"thesis_version:{version.id}",
        source_status=_text(version.status, 40),
        decided_at=decided_at,
        decision_date=day,
        price_at_decision=_dec(version.current_price),
        price_currency=currency,
        price_as_of=day.isoformat() if version.current_price is not None else None,
        benchmark_ticker=BENCHMARK_SYMBOL,
        benchmark_price_at_decision=_benchmark_at(db, day),
        evaluations=_initial_evaluations(day),
        outcome="too_early",
        revision=1,
        revisions=[],
        price_fingerprint="",
    )
    if meta is not None:
        verdict = meta.get("verdict") if isinstance(meta.get("verdict"), dict) else {}
        rationale = _text(verdict.get("rationale"), 2000)
        return DecisionLedgerEntry(
            decision_type="expert",
            stance=_text(verdict.get("label") or "neutral", 40),
            conviction=None,
            conviction_basis="not_declared",
            declared_horizon_days=None,
            thesis_summary=rationale or _text(version.executive_summary, 2000),
            dissent=_expert_dissent(meta),
            invalidation=[
                _text(c, 500) for c in version.invalidation_criteria or [] if _text(c, 500)
            ],
            citations=_citations(meta.get("sources")),
            **common,
        )
    if version.status != "published":
        # Un borrador no se dijo: no entra hasta publicarse.
        return None
    score = version.data_confidence_score or 0
    return DecisionLedgerEntry(
        decision_type="thesis",
        stance=_text(version.rating, 40),
        conviction=round(score / 100, 4) if 0 < score <= 100 else None,
        conviction_basis="data_confidence_score" if 0 < score <= 100 else "not_declared",
        declared_horizon_days=None,
        thesis_summary=_text(version.hypothesis or version.executive_summary, 2000),
        dissent="",
        invalidation=[
            _text(c, 500) for c in version.invalidation_criteria or [] if _text(c, 500)
        ],
        citations=_citations(basis.get("sources")),
        **common,
    )


def _recommendation_entry(
    db: Session, snap: RecommendationSnapshot, currency: str | None
) -> DecisionLedgerEntry:
    quote = (snap.horizons or [{}])[0].get("quote_currency") or currency
    components = snap.score_components or {}
    _labels = {
        "valoracion": "Valoración", "tesis": "Tesis", "dca": "DCA",
        "cartera": "Cartera", "calidad": "Calidad", "riesgo": "Riesgo",
        "momentum": "Momento", "noticias": "Noticias",
    }
    summary = "; ".join(
        f"{_labels.get(k, k.replace('_', ' ').capitalize())}: {v}"
        for k, v in sorted(components.items())
    )
    return DecisionLedgerEntry(
        company_id=snap.company_id,
        ticker=snap.ticker[:20],
        source_ref=f"recommendation_snapshot:{snap.id}",
        decision_type="recommendation",
        source_status="snapshot",
        decided_at=datetime.combine(snap.snapshot_date, time.min, tzinfo=UTC),
        decision_date=snap.snapshot_date,
        stance=snap.verdict,
        conviction=round(float(snap.confidence), 4)
        if snap.confidence is not None
        else None,
        conviction_basis="engine_confidence",
        declared_horizon_days=None,
        thesis_summary=_text(
            f"Puntuación {snap.score}. {summary}" if snap.score is not None else summary, 2000
        ),
        dissent=_text(snap.confidence_cap_reason, 2000),
        invalidation=[],
        citations=[],
        price_at_decision=_dec(snap.price_at_snapshot),
        price_currency=_text(quote, 10) or None,
        price_as_of=_text(snap.price_as_of, 40) or None,
        benchmark_ticker=BENCHMARK_SYMBOL,
        benchmark_price_at_decision=_benchmark_at(db, snap.snapshot_date),
        evaluations=_initial_evaluations(snap.snapshot_date),
        outcome="too_early",
        revision=1,
        revisions=[],
        price_fingerprint="",
    )


def sync_decisions(db: Session) -> dict[str, Any]:
    """Copia al libro las decisiones nuevas de las tres fuentes. Idempotente."""
    tenant_id = session_tenant_id(db)
    if tenant_id is None:
        raise ValueError("decision_ledger: sesión sin tenant")
    existing = set(
        db.scalars(
            select(DecisionLedgerEntry.source_ref).where(
                *tenant_filters(db, DecisionLedgerEntry)
            )
        ).all()
    )
    created = {"thesis": 0, "recommendation": 0, "expert": 0}
    errors: list[dict[str, Any]] = []

    # Solo las columnas que el libro congela: sin load_only cada versión
    # hidrataría thesis_markdown (decenas de KB) en el trabajo diario.
    versions = db.scalars(
        select(ThesisVersion)
        .options(
            load_only(
                ThesisVersion.id,
                ThesisVersion.tenant_id,
                ThesisVersion.company_id,
                ThesisVersion.status,
                ThesisVersion.rating,
                ThesisVersion.current_price,
                ThesisVersion.data_confidence_score,
                ThesisVersion.hypothesis,
                ThesisVersion.executive_summary,
                ThesisVersion.invalidation_criteria,
                ThesisVersion.valuation_basis,
                ThesisVersion.created_at,
            )
        )
        .where(*tenant_filters(db, ThesisVersion))
        .order_by(ThesisVersion.created_at, ThesisVersion.id)
    ).all()
    companies = {
        c.id: c
        for c in db.scalars(
            select(Company).where(
                Company.id.in_({v.company_id for v in versions} or {-1})
            )
        ).all()
    }
    for version in versions:
        ref = f"thesis_version:{version.id}"
        if ref in existing:
            continue
        company = companies.get(version.company_id)
        if company is None:
            continue
        try:
            with db.begin_nested():
                entry = _thesis_entry(db, version, company.ticker, company.currency)
                if entry is None:
                    continue
                entry.tenant_id = tenant_id
                db.add(entry)
                db.flush()
        except Exception as exc:  # noqa: BLE001 - aislar la versión y seguir
            errors.append(
                {"source_ref": ref, "error": f"{type(exc).__name__}: {redact_secrets(str(exc))[:200]}"}
            )
            continue
        existing.add(ref)
        created[entry.decision_type] += 1
        db.commit()

    snaps = db.scalars(
        select(RecommendationSnapshot)
        .where(*tenant_filters(db, RecommendationSnapshot))
        .order_by(
            RecommendationSnapshot.company_id,
            RecommendationSnapshot.snapshot_date,
            RecommendationSnapshot.id,
        )
    ).all()
    missing = {snap.company_id for snap in snaps} - set(companies)
    if missing:
        companies.update(
            {
                c.id: c
                for c in db.scalars(
                    select(Company).where(Company.id.in_(missing))
                ).all()
            }
        )
    previous_verdict: dict[int, str] = {}
    for snap in snaps:
        changed = previous_verdict.get(snap.company_id) != snap.verdict
        previous_verdict[snap.company_id] = snap.verdict
        ref = f"recommendation_snapshot:{snap.id}"
        if not changed or ref in existing:
            continue
        company = companies.get(snap.company_id)
        try:
            with db.begin_nested():
                entry = _recommendation_entry(
                    db, snap, company.currency if company else None
                )
                entry.tenant_id = tenant_id
                db.add(entry)
                db.flush()
        except Exception as exc:  # noqa: BLE001
            errors.append(
                {"source_ref": ref, "error": f"{type(exc).__name__}: {redact_secrets(str(exc))[:200]}"}
            )
            continue
        existing.add(ref)
        created["recommendation"] += 1
        db.commit()
    return {
        "status": "partial" if errors else "ok",
        "created": created,
        "created_total": sum(created.values()),
        "errors": errors[:20],
        "errors_count": len(errors),
    }


# --------------------------------------------------------------- resultado


def score_decisions(db: Session, *, today: date | None = None) -> dict[str, Any]:
    """Rellena evaluaciones vencidas del tenant. Idempotente, por empresa."""
    today = today or datetime.now(UTC).date()
    rows = list(
        db.scalars(
            select(DecisionLedgerEntry).where(*tenant_filters(db, DecisionLedgerEntry))
        ).all()
    )
    open_rows = [
        r
        for r in rows
        if not (
            r.evaluations
            and all(
                isinstance(ev, dict) and ev.get("status") in _TERMINAL
                for ev in r.evaluations
            )
        )
    ]
    by_company: dict[int, list[DecisionLedgerEntry]] = defaultdict(list)
    for row in open_rows:
        by_company[row.company_id].append(row)
    benchmark: list[PriceRow] = []
    if open_rows:
        start = min(r.decision_date for r in open_rows)
        end = max(r.decision_date + timedelta(days=max(HORIZON_DAYS)) for r in open_rows)
        benchmark = _load_benchmark(
            db, start, min(end + timedelta(days=HORIZON_WINDOW_DAYS), today)
        )
    updated = unchanged = 0
    errors: list[dict[str, Any]] = []
    now = datetime.now(UTC)
    for company_id, items in by_company.items():
        try:
            with db.begin_nested():
                start = min(r.decision_date for r in items)
                end = max(
                    r.decision_date + timedelta(days=max(HORIZON_DAYS)) for r in items
                )
                prices = _load_prices(
                    db, company_id, start, min(end + timedelta(days=HORIZON_WINDOW_DAYS), today)
                )
                for row in items:
                    scored = evaluate_decision(
                        decision_day=row.decision_date,
                        price_at_decision=(
                            float(row.price_at_decision)
                            if row.price_at_decision is not None
                            else None
                        ),
                        prices=prices,
                        benchmark_prices=benchmark,
                        quote_currency=row.price_currency,
                        today=today,
                    )
                    evaluations = scored["evaluations"]
                    outcome = _outcome(evaluations)
                    fp = _fingerprint({"evaluations": evaluations, "outcome": outcome})
                    if row.price_fingerprint == fp:
                        unchanged += 1
                        continue
                    if row.price_fingerprint:
                        previous = {
                            "revision": row.revision,
                            "evaluations": row.evaluations,
                            "outcome": row.outcome,
                            "computed_at": (
                                row.computed_at.isoformat() if row.computed_at else None
                            ),
                        }
                        row.revisions = ([*(row.revisions or []), previous])[-MAX_REVISIONS:]
                        row.revision = (row.revision or 1) + 1
                    # Solo el resultado: lo que se dijo no se toca.
                    row.evaluations = evaluations
                    row.outcome = outcome
                    row.price_fingerprint = fp
                    row.computed_at = now
                    updated += 1
        except Exception as exc:  # noqa: BLE001 - aislar la empresa y seguir
            errors.append(
                {
                    "company_id": company_id,
                    "error": f"{type(exc).__name__}: {redact_secrets(str(exc))[:200]}",
                }
            )
            continue
        db.commit()
    return {
        "status": "partial" if errors else "ok",
        "today": today.isoformat(),
        "entries": len(rows),
        "open": len(open_rows),
        "updated": updated,
        "unchanged": unchanged,
        "errors": errors[:20],
        "errors_count": len(errors),
    }


def refresh_decision_ledger(db: Session, *, today: date | None = None) -> dict[str, Any]:
    """Trabajo diario del actor: alta de decisiones nuevas + evaluación."""
    synced = sync_decisions(db)
    scored = score_decisions(db, today=today)
    partial = synced["errors_count"] or scored["errors_count"]
    return {
        "status": "partial" if partial else "ok",
        "synced": synced,
        "scored": scored,
    }


# ------------------------------------------------------------------ lectura


def _summary(samples: list[dict[str, Any]]) -> dict[str, Any]:
    realized = [s["realized_return"] for s in samples if s.get("realized_return") is not None]
    excess = [s["excess_return"] for s in samples if s.get("excess_return") is not None]
    directional = [
        s
        for s in samples
        if s.get("excess_return") is not None and _DIRECTION.get(s.get("stance") or "", 0)
    ]
    hits = sum(
        1
        for s in directional
        if s["excess_return"] * _DIRECTION[s["stance"]] > 0
    )
    return {
        "samples": len(samples),
        "distinct_companies": len({s["company_id"] for s in samples}),
        "median_realized_return": (
            round(statistics.median(realized), 4) if realized else None
        ),
        "excess_samples": len(excess),
        "median_excess_return": round(statistics.median(excess), 4) if excess else None,
        "directional_samples": len(directional),
        "directional_hit_rate": (
            round(hits / len(directional), 4) if directional else None
        ),
    }


def _pending_recommendations(db: Session, registered_refs: set[str]) -> list[dict[str, Any]]:
    """Cambios de veredicto aún no copiados al libro (el actor corre a diario).

    Sin esto el libro se veía vacío pese a existir recomendaciones: la
    muestra pendiente se lista desde la foto, sin escribir en el GET y con
    la misma regla de alta (primera foto y cada cambio de veredicto).
    """
    snaps = db.execute(
        select(
            RecommendationSnapshot.id,
            RecommendationSnapshot.company_id,
            RecommendationSnapshot.ticker,
            RecommendationSnapshot.snapshot_date,
            RecommendationSnapshot.verdict,
        )
        .where(*tenant_filters(db, RecommendationSnapshot))
        .order_by(
            RecommendationSnapshot.company_id,
            RecommendationSnapshot.snapshot_date,
            RecommendationSnapshot.id,
        )
    ).all()
    pending: list[dict[str, Any]] = []
    previous: dict[int, str] = {}
    for snap_id, company_id, ticker, day, verdict in snaps:
        changed = previous.get(company_id) != verdict
        previous[company_id] = verdict
        if not changed or f"recommendation_snapshot:{snap_id}" in registered_refs:
            continue
        pending.append(
            {
                "ticker": ticker,
                "decision_type": "recommendation",
                "decision_date": day.isoformat(),
                "stance": verdict,
                "registered": False,
                "horizons": [
                    {
                        "days": days,
                        "target_date": (day + timedelta(days=days)).isoformat(),
                        "status": "pending",
                    }
                    for days in HORIZON_DAYS
                ],
            }
        )
    return pending


def decision_ledger(
    db: Session, *, limit: int = 50, decision_type: str | None = None
) -> dict[str, Any]:
    """Libro del tenant: entradas recientes, agregados y sesgos declarados."""
    rows = list(
        db.scalars(
            select(DecisionLedgerEntry)
            .where(*tenant_filters(db, DecisionLedgerEntry))
            .order_by(
                DecisionLedgerEntry.decision_date.desc(), DecisionLedgerEntry.id.desc()
            )
        ).all()
    )
    grouped: dict[str, dict[str, list[dict[str, Any]]]] = {
        kind: {str(days): [] for days in HORIZON_DAYS} for kind in DECISION_TYPES
    }
    # Conteos que cuadran por horizonte: total = verificadas + pendientes +
    # no verificables. Nunca un «30/30» junto a «2/30 verificadas»: el
    # denominador es el total de decisiones de ese horizonte.
    horizon_counts: dict[str, dict[str, int]] = {
        str(days): {"total": 0, "verified": 0, "pending": 0, "unverifiable": 0}
        for days in HORIZON_DAYS
    }
    matured_total = 0
    pending_sample: list[dict[str, Any]] = []
    for row in rows:
        by_days = {
            ev.get("horizon_days"): ev
            for ev in row.evaluations or []
            if isinstance(ev, dict)
        }
        pending_horizons = []
        for days in HORIZON_DAYS:
            ev = by_days.get(days) or {}
            status = ev.get("status")
            counts = horizon_counts[str(days)]
            counts["total"] += 1
            if status == "matured":
                counts["verified"] += 1
                matured_total += 1
                if row.decision_type in grouped:
                    grouped[row.decision_type][str(days)].append(
                        dict(ev, company_id=row.company_id, stance=row.stance)
                    )
            elif status in _TERMINAL:
                counts["unverifiable"] += 1
            else:  # pending o evaluación aún sin crear
                counts["pending"] += 1
                pending_horizons.append(
                    {
                        "days": days,
                        "target_date": ev.get("target_date")
                        or (row.decision_date + timedelta(days=days)).isoformat(),
                        "status": "pending",
                    }
                )
        if pending_horizons:
            pending_sample.append(
                {
                    "ticker": row.ticker,
                    "decision_type": row.decision_type,
                    "decision_date": row.decision_date.isoformat(),
                    "stance": row.stance,
                    "registered": True,
                    "horizons": pending_horizons,
                }
            )
    unsynced = _pending_recommendations(db, {r.source_ref for r in rows})
    for item in unsynced:
        for horizon in item["horizons"]:
            counts = horizon_counts[str(horizon["days"])]
            counts["total"] += 1
            counts["pending"] += 1
    pending_sample.extend(unsynced)
    pending_sample.sort(
        key=lambda item: min(h["target_date"] for h in item["horizons"])
    )
    visible = [
        r for r in rows if decision_type is None or r.decision_type == decision_type
    ][: max(1, min(limit, 200))]
    decision_days = [r.decision_date for r in rows] + [
        date.fromisoformat(item["decision_date"]) for item in unsynced
    ]
    first_day = min(decision_days, default=None)
    first_maturity = min(
        (h["target_date"] for item in pending_sample for h in item["horizons"]),
        default=None,
    )
    return {
        "status": "ready"
        if matured_total
        else ("pending" if rows or unsynced else "no_data"),
        "entries_total": len(rows),
        "pending_total": len(pending_sample),
        "pending_sample": pending_sample[:50],
        "horizon_counts": horizon_counts,
        "counts_by_type": {
            kind: sum(1 for r in rows if r.decision_type == kind)
            for kind in DECISION_TYPES
        },
        "benchmark_ticker": BENCHMARK_SYMBOL,
        "horizon_days": list(HORIZON_DAYS),
        "first_decision_date": first_day.isoformat() if first_day else None,
        "first_maturity_date": first_maturity
        or (
            (first_day + timedelta(days=min(HORIZON_DAYS))).isoformat()
            if first_day
            else None
        ),
        "summary": {
            kind: {days: _summary(grouped[kind][days]) for days in grouped[kind]}
            for kind in DECISION_TYPES
        },
        "biases": list(BIASES),
        "entries": [
            {
                "id": r.id,
                "ticker": r.ticker,
                "decision_type": r.decision_type,
                "source_status": r.source_status,
                "decision_date": r.decision_date.isoformat(),
                "stance": r.stance,
                "conviction": r.conviction,
                "conviction_basis": r.conviction_basis,
                "declared_horizon_days": r.declared_horizon_days,
                "thesis_summary": r.thesis_summary,
                "dissent": r.dissent,
                "invalidation": r.invalidation or [],
                "citations": r.citations or [],
                "price_at_decision": (
                    float(r.price_at_decision)
                    if r.price_at_decision is not None
                    else None
                ),
                "price_currency": r.price_currency,
                "price_as_of": r.price_as_of,
                "benchmark_ticker": r.benchmark_ticker,
                "benchmark_price_at_decision": (
                    float(r.benchmark_price_at_decision)
                    if r.benchmark_price_at_decision is not None
                    else None
                ),
                "evaluations": r.evaluations or [],
                "outcome": r.outcome,
            }
            for r in visible
        ],
    }
