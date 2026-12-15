"""Validación histórica de la recomendación compuesta (P0).

Hasta ahora la señal que ve el usuario (veredicto estudiar/vigilar/
no_prioritaria/sin_base + score + confianza) se evaporaba: el motor no
persiste nada y el GET es solo lectura, así que era imposible responder
«cuando GerarAI dijo *estudiar*, ¿qué pasó después?».

Este servicio cierra el hueco reutilizando el patrón de «Nuestro acierto»
(``thesis_track_record_service``) y de ProPicks (foto congelada):

- :func:`record_daily_snapshots` toma UNA foto diaria por empresa del
  universo que muestra la UI (cartera + watchlist del tenant). Nunca se
  persiste en el GET. Re-ejecutar el mismo día no duplica ni reescribe la
  señal; ``sin_base`` también se guarda (sin los negativos no hay
  denominador honesto).
- :func:`score_snapshots` rellena el resultado a 3M/6M/12M cuando vence
  cada horizonte, sin lookahead: entrada = primer cierre en/tras el día de
  la foto (≤5 d), horizonte = primer cierre en/tras el vencimiento (≤7 d),
  base ``adj_close`` si ambos extremos la tienen y guarda de unidades del
  25 % contra el precio congelado en la foto. Exceso vs SPY desde
  ``benchmark_prices`` con la misma ventana; sin benchmark fechado el
  exceso es ``None`` y queda fuera de toda afirmación vs SPY.
- :func:`recommendation_history` agrega por veredicto y por cubo de score
  con la n siempre visible; no promete acierto hasta que venzan horizontes
  (estado ``pending`` con fecha, como «Nuestro acierto»).

La señal congelada nunca se reescribe: si el motor cambia de pesos nace
otra foto otro día (y otra ``engine_version``).
"""

from __future__ import annotations

import hashlib
import json
import math
import statistics
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import redact_secrets
from app.core.tenancy import session_tenant_id, tenant_filters
from app.models.benchmark_price import BenchmarkPrice
from app.models.recommendation_snapshot import RecommendationSnapshot
from app.services.earnings_dates_service import followed_companies
from app.services.recommendation_engine import VERDICTS, recommend_for_companies
from app.services.thesis_track_record_service import (
    ENTRY_WINDOW_DAYS,
    HORIZON_LABELS,
    HORIZON_WINDOW_DAYS,
    HORIZONS,
    MAX_HORIZON_MONTHS,
    MIN_HORIZON_MONTHS,
    MIN_SAMPLES_BEST_HORIZON,
    UNIT_MISMATCH_TOLERANCE,
    PriceRow,
    _first_on_or_after,
    _load_prices,
    add_months,
)

BENCHMARK_SYMBOL = "SPY"
MAX_REVISIONS = 10
#: Cubos de score para la calibración (límite inferior incluido).
SCORE_BUCKETS: tuple[tuple[str, int | None, int | None], ...] = (
    ("<40", None, 40),
    ("40-59", 40, 60),
    ("60-79", 60, 80),
    ("80+", 80, None),
)
_TERMINAL = frozenset({"matured", "no_price", "unit_mismatch", "no_entry_price"})


def _dec(value: Any, *, positive: bool = True) -> Decimal | None:
    if value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(out) or (positive and out <= 0):
        return None
    return Decimal(str(round(out, 6)))


def _text(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text[:limit] if text else None


def _initial_horizons(snapshot_day: date) -> list[dict[str, Any]]:
    return [
        {
            "horizon": label,
            "months": months,
            "target_date": add_months(snapshot_day, months).isoformat(),
            "status": "pending",
        }
        for label, months in HORIZONS
    ]


# ------------------------------------------------------------------- foto


def record_daily_snapshots(db: Session, *, today: date | None = None) -> dict[str, Any]:
    """Foto de hoy de cartera+watchlist del tenant. Idempotente por día.

    Las empresas ya fotografiadas hoy se saltan sin recalcular (la señal
    del día es la primera, no la última visita). Commit por empresa con
    SAVEPOINT: un fallo no tira el lote ni deja estado a medias.
    """
    today = today or datetime.now(UTC).date()
    tenant_id = session_tenant_id(db)
    if tenant_id is None:
        # Sin tenant la unicidad diaria no protege (NULL no deduplica) y la
        # foto quedaría huérfana: mejor error estructurado del actor.
        raise ValueError("recommendation_history: sesión sin tenant")
    followed = followed_companies(db)
    existing = set(
        db.scalars(
            select(RecommendationSnapshot.company_id).where(
                RecommendationSnapshot.snapshot_date == today,
                *tenant_filters(db, RecommendationSnapshot),
            )
        ).all()
    )
    seen_companies: set[int] = set()
    pending = []
    for ticker, info in sorted(followed.items()):
        company_id = int(info["company"].id)
        # La misma empresa bajo dos tickers es una foto diaria, no dos.
        if company_id in existing or company_id in seen_companies:
            continue
        seen_companies.add(company_id)
        pending.append((ticker, info))
    # Materializar antes de los commits por empresa (expiran los objetos).
    plan: list[tuple[int, str, str, Any, str | None]] = []
    recommendations: dict[str, Any] = {}
    if pending:
        recommendations = recommend_for_companies(
            db, [info["company"] for _ticker, info in pending]
        )
        for ticker, info in pending:
            rec = recommendations.get(ticker)
            if rec is not None:
                plan.append((int(info["company"].id), ticker, str(info["origin"]), rec, info["company"].currency))
    created = 0
    # Sin recomendación devuelta no es «saltada por existente»: es un
    # hueco del lote y los conteos deben sumar el universo.
    errors: list[dict[str, Any]] = [
        {"company_id": int(info["company"].id), "ticker": ticker, "error": "sin_recomendacion"}
        for ticker, info in pending
        if recommendations.get(ticker) is None
    ] if pending else []
    for company_id, ticker, origin, rec, currency in plan:
        fair = rec.fair_value or {}
        try:
            with db.begin_nested():
                db.add(
                    RecommendationSnapshot(
                        tenant_id=tenant_id,
                        company_id=company_id,
                        ticker=ticker[:20],
                        snapshot_date=today,
                        origin=origin,
                        verdict=rec.verdict,
                        score=rec.score,
                        confidence=float(rec.confidence),
                        score_components=dict(rec.score_components),
                        confidence_blocks_present=list(rec.confidence_blocks_present),
                        confidence_cap=rec.confidence_cap,
                        confidence_cap_reason=rec.confidence_cap_reason,
                        engine_version=rec.engine_version,
                        thesis_version=rec.thesis_version,
                        thesis_status=_text(rec.thesis_status, 40),
                        thesis_as_of=_text(rec.thesis_as_of, 40),
                        fair_value=_dec(fair.get("value")),
                        fair_value_currency=_text(fair.get("currency"), 10),
                        fair_value_source=_text(fair.get("source"), 80),
                        fair_value_as_of=_text(fair.get("as_of"), 40),
                        # Solo booleanos reales: bool("false") es True y
                        # convertiría un no-publicable en publicable.
                        fair_value_stale=(
                            fair["stale"] if isinstance(fair.get("stale"), bool) else None
                        ),
                        fair_value_publishable=(
                            fair["publishable"]
                            if isinstance(fair.get("publishable"), bool)
                            else None
                        ),
                        price_at_snapshot=_dec(rec.price),
                        price_as_of=_text(rec.price_as_of, 40),
                        upside_pct=_dec(rec.upside_pct, positive=False),
                        horizons=[dict(h, quote_currency=currency) for h in _initial_horizons(today)],
                        outcome="too_early",
                        counts_toward_hit_rate=False,
                        revision=1,
                        revisions=[],
                        price_fingerprint="",
                        computed_at=None,
                    )
                )
                db.flush()
        except Exception as exc:  # noqa: BLE001 - aislar la empresa y seguir
            errors.append(
                {
                    "company_id": company_id,
                    "ticker": ticker,
                    "error": f"{type(exc).__name__}: {redact_secrets(str(exc))[:200]}",
                }
            )
            continue
        created += 1
        db.commit()
    return {
        "status": "partial" if errors else "ok",
        "today": today.isoformat(),
        "universe": len(followed),
        "created": created,
        "skipped_existing": max(0, len(followed) - len(pending)),
        "errors": errors[:20],
        "errors_count": len(errors),
    }


# --------------------------------------------------------------- resultado


def score_snapshot(
    *,
    snapshot_day: date,
    price_at_snapshot: float | None,
    prices: list[PriceRow],
    benchmark_prices: list[PriceRow],
    quote_currency: str | None = None,
    today: date,
) -> dict[str, Any]:
    """Puntúa una foto. Función pura: nada posterior al horizonte entra."""
    # Extremos fuera: inf/NaN no son cierres (inf > 0 pasaba) ni un
    # precio congelado válido para la guarda de unidades.
    def _pos(value: float | None) -> bool:
        return value is not None and math.isfinite(value) and value > 0

    if price_at_snapshot is not None and not _pos(price_at_snapshot):
        price_at_snapshot = None
    prices = sorted(
        (
            PriceRow(day=p.day, close=p.close, adj_close=p.adj_close if _pos(p.adj_close) else None)
            for p in prices
            if _pos(p.close) and p.day <= today
        ),
        key=lambda p: p.day,
    )
    benchmark = {
        p.day: PriceRow(day=p.day, close=p.close, adj_close=p.adj_close if _pos(p.adj_close) else None)
        for p in benchmark_prices
        if _pos(p.close) and p.day <= today
    }
    horizons = _initial_horizons(snapshot_day)
    for h in horizons:
        h["quote_currency"] = quote_currency
    entry = _first_on_or_after(prices, snapshot_day, ENTRY_WINDOW_DAYS)
    if entry is None:
        status = (
            "pending"
            if today <= snapshot_day + timedelta(days=ENTRY_WINDOW_DAYS)
            else "no_entry_price"
        )
        for h in horizons:
            h["status"] = status
        return {"entry_status": status, "horizons": horizons}
    if (
        price_at_snapshot is not None
        and abs(price_at_snapshot / entry.close - 1) > UNIT_MISMATCH_TOLERANCE
    ):
        for h in horizons:
            h.update(status="unit_mismatch", entry_date=entry.day.isoformat())
        return {"entry_status": "unit_mismatch", "horizons": horizons}
    for h, (_label, months) in zip(horizons, HORIZONS, strict=True):
        target = add_months(snapshot_day, months)
        if today < target:
            h["status"] = "pending"
            continue
        end = _first_on_or_after(prices, target, HORIZON_WINDOW_DAYS)
        if end is None:
            h["status"] = (
                "pending" if today <= target + timedelta(days=HORIZON_WINDOW_DAYS) else "no_price"
            )
            continue
        adjusted = entry.adj_close is not None and end.adj_close is not None
        p0 = entry.adj_close if adjusted else entry.close
        p1 = end.adj_close if adjusted else end.close
        assert p0 is not None and p1 is not None
        realized = p1 / p0 - 1
        # No desplazar festivos ni mezclar rentabilidad total y de precio.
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
        h.update(
            status="matured",
            price_basis="adj_close" if adjusted else "close",
            entry_date=entry.day.isoformat(),
            entry_price=round(p0, 6),
            price_date=end.day.isoformat(),
            price=round(p1, 6),
            realized_return=round(realized, 6),
            benchmark_ticker=BENCHMARK_SYMBOL,
            benchmark_status="ok" if bench is not None else reason,
            benchmark_entry_date=entry.day.isoformat() if bench is not None else None,
            benchmark_return=round(bench, 6) if bench is not None else None,
            benchmark_price_basis=("adj_close" if adjusted else "close") if bench is not None else None,
            benchmark_price_date=end.day.isoformat() if bench is not None else None,
            excess_return=round(realized - bench, 6) if bench is not None else None,
        )
    return {"entry_status": "ok", "horizons": horizons}


def _snapshot_key(row: RecommendationSnapshot) -> tuple[str, Any]:
    """Identidad de una foto: empresa (ticker) y día, como al grabarla."""
    ticker_key = (row.ticker or "").strip().upper() or f"company:{row.company_id}"
    return (ticker_key, row.snapshot_date)


def _outcome(horizons: list[dict[str, Any]]) -> tuple[str, bool]:
    if any(h.get("status") == "matured" for h in horizons):
        return "measured", True
    if any(h.get("status") == "pending" for h in horizons):
        return "too_early", False
    return "inconclusive", False


def _fingerprint(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, default=str).encode()
    return hashlib.sha256(raw).hexdigest()


def _load_benchmark(db: Session, start: date, end: date) -> list[PriceRow]:
    rows = db.execute(
        select(BenchmarkPrice.date, BenchmarkPrice.close, BenchmarkPrice.adj_close)
        .where(
            BenchmarkPrice.symbol == BENCHMARK_SYMBOL,
            BenchmarkPrice.date >= start,
            BenchmarkPrice.date <= end,
        )
        .order_by(BenchmarkPrice.date)
    ).all()
    out: list[PriceRow] = []
    for day, close, adj in rows:
        c = _dec(close)
        if c is None:
            continue
        a = _dec(adj)
        out.append(PriceRow(day=day, close=float(c), adj_close=float(a) if a else None))
    return out


def score_snapshots(db: Session, *, today: date | None = None) -> dict[str, Any]:
    """Rellena horizontes vencidos del tenant. Idempotente, por empresa."""
    today = today or datetime.now(UTC).date()
    rows = list(
        db.scalars(
            select(RecommendationSnapshot).where(
                *tenant_filters(db, RecommendationSnapshot)
            )
        ).all()
    )
    # El rollback de un SAVEPOINT expira las filas modificadas. Contarlas
    # ahora evita tener que recargarlas al construir la respuesta parcial.
    snapshots = len({_snapshot_key(r) for r in rows})
    open_rows = [
        r
        for r in rows
        if not (
            r.horizons
            and all(
                isinstance(h, dict) and h.get("status") in _TERMINAL for h in r.horizons
            )
        )
    ]
    by_company: dict[int, list[RecommendationSnapshot]] = defaultdict(list)
    for row in open_rows:
        by_company[row.company_id].append(row)
    benchmark: list[PriceRow] = []
    if open_rows:
        start = min(r.snapshot_date for r in open_rows)
        end = max(add_months(r.snapshot_date, MAX_HORIZON_MONTHS) for r in open_rows)
        benchmark = _load_benchmark(
            db, start, min(end + timedelta(days=HORIZON_WINDOW_DAYS), today)
        )
    updated = unchanged = 0
    errors: list[dict[str, Any]] = []
    now = datetime.now(UTC)
    for company_id, items in by_company.items():
        company_updated = company_unchanged = 0
        try:
            with db.begin_nested():
                start = min(r.snapshot_date for r in items)
                end = max(add_months(r.snapshot_date, MAX_HORIZON_MONTHS) for r in items)
                prices = _load_prices(
                    db, company_id, start, min(end + timedelta(days=HORIZON_WINDOW_DAYS), today)
                )
                for row in items:
                    scored = score_snapshot(
                        snapshot_day=row.snapshot_date,
                        quote_currency=(row.horizons or [{}])[0].get("quote_currency"),
                        price_at_snapshot=(
                            float(row.price_at_snapshot)
                            if row.price_at_snapshot is not None
                            else None
                        ),
                        prices=prices,
                        benchmark_prices=benchmark,
                        today=today,
                    )
                    horizons = scored["horizons"]
                    outcome, counts = _outcome(horizons)
                    fp = _fingerprint({"horizons": horizons, "outcome": outcome})
                    if row.price_fingerprint == fp:
                        company_unchanged += 1
                        continue
                    if row.price_fingerprint:
                        previous = {
                            "revision": row.revision,
                            "horizons": row.horizons,
                            "outcome": row.outcome,
                            "computed_at": (
                                row.computed_at.isoformat() if row.computed_at else None
                            ),
                        }
                        row.revisions = ([*(row.revisions or []), previous])[-MAX_REVISIONS:]
                        row.revision = (row.revision or 1) + 1
                    # Solo el resultado: la señal congelada no se toca.
                    row.horizons = horizons
                    row.outcome = outcome
                    row.counts_toward_hit_rate = counts
                    row.price_fingerprint = fp
                    row.computed_at = now
                    company_updated += 1
        except Exception as exc:  # noqa: BLE001 - aislar la empresa y seguir
            errors.append(
                {
                    "company_id": company_id,
                    "error": f"{type(exc).__name__}: {redact_secrets(str(exc))[:200]}",
                }
            )
            continue
        db.commit()
        # Si falló el cálculo o el flush, se descartó la empresa completa.
        updated += company_updated
        unchanged += company_unchanged
    return {
        "status": "partial" if errors else "ok",
        "today": today.isoformat(),
        "snapshots": snapshots,
        "open": len(open_rows),
        "updated": updated,
        "unchanged": unchanged,
        "errors": errors[:20],
        "errors_count": len(errors),
    }


def refresh_recommendation_history(
    db: Session, *, today: date | None = None
) -> dict[str, Any]:
    """Trabajo diario del actor: foto de hoy + relleno de vencidos."""
    recorded = record_daily_snapshots(db, today=today)
    scored = score_snapshots(db, today=today)
    partial = recorded["errors_count"] or scored["errors_count"]
    return {
        "status": "partial" if partial else "ok",
        "recorded": recorded,
        "scored": scored,
    }


# ------------------------------------------------------------------ lectura


def _wilson_ci95(successes: int, n: int) -> list[float] | None:
    """Intervalo de Wilson al 95 % para una proporción; None sin muestras.

    Una tasa sin incertidumbre invita a leer «superó a SPY el 100 %» con
    n=1 como acierto probado. Wilson se comporta bien con n pequeña y
    proporciones extremas, a diferencia de la aproximación normal.
    """
    if n <= 0:
        return None
    z = 1.959963984540054
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return [round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)]


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    out = float(value)
    return out if math.isfinite(out) else None


def _summary(samples: list[dict[str, Any]]) -> dict[str, Any]:
    # Retorno de una posición larga: finito y >= -100 %. Un inf/NaN o un
    # -250 % guardados no son un resultado extremo, son dato roto y no
    # entran en mediana ni tasas (samples sigue siendo el denominador
    # de observaciones vencidas que declara la fila).
    realized = [
        v for s in samples
        if (v := _finite(s.get("realized_return"))) is not None and v >= -1
    ]
    excess = [v for s in samples if (v := _finite(s.get("excess_return"))) is not None]
    # Las fotos son diarias: 100 observaciones solapadas de 2 empresas no
    # son 100 muestras independientes. La n honesta para juzgar si hay
    # muestra es el número de empresas distintas; la de observaciones se
    # sigue mostrando tal cual.
    def _company_key(sample: dict[str, Any]) -> str | None:
        # Misma empresa con dos company_id y el mismo ticker cuenta una.
        ticker = str(sample.get("ticker") or "").strip().upper()
        if ticker:
            return ticker
        company_id = sample.get("company_id")
        return f"company:{company_id}" if company_id is not None else None

    distinct = len({k for s in samples if (k := _company_key(s)) is not None})
    excess_distinct = len(
        {
            k
            for s in samples
            if _finite(s.get("excess_return")) is not None and (k := _company_key(s)) is not None
        }
    )
    beats = sum(1 for e in excess if e > 0)
    negatives = sum(1 for r in realized if r < 0)
    return {
        "samples": len(samples),
        "distinct_companies": distinct,
        "few_samples": distinct < MIN_SAMPLES_BEST_HORIZON,
        "median_realized_return": (
            round(statistics.median(realized), 4) if realized else None
        ),
        "excess_samples": len(excess),
        "excess_distinct_companies": excess_distinct,
        "median_excess_return": round(statistics.median(excess), 4) if excess else None,
        "beat_benchmark_rate": (round(beats / len(excess), 4) if excess else None),
        "beat_benchmark_rate_ci95": _wilson_ci95(beats, len(excess)),
        "negative_rate": (round(negatives / len(realized), 4) if realized else None),
        "negative_rate_ci95": _wilson_ci95(negatives, len(realized)),
    }


def _group_summaries(
    grouped: dict[str, dict[str, list[dict[str, Any]]]], keys: list[str]
) -> dict[str, dict[str, dict[str, Any]]]:
    return {
        key: {label: _summary(grouped[key][label]) for label in HORIZON_LABELS}
        for key in keys
    }


def recommendation_history(db: Session) -> dict[str, Any]:
    """Agregados por veredicto y cubo de score, con la n siempre visible."""
    rows = list(
        db.scalars(
            select(RecommendationSnapshot)
            .where(*tenant_filters(db, RecommendationSnapshot))
            .order_by(RecommendationSnapshot.snapshot_date, RecommendationSnapshot.id)
        ).all()
    )
    by_verdict: dict[str, dict[str, list[dict[str, Any]]]] = {
        v: {label: [] for label in HORIZON_LABELS} for v in VERDICTS
    }
    by_bucket: dict[str, dict[str, list[dict[str, Any]]]] = {
        label: {h: [] for h in HORIZON_LABELS} for label, _lo, _hi in SCORE_BUCKETS
    }
    matured_total = 0
    seen_snapshots: set[tuple[str, Any]] = set()
    for row in rows:
        # Una foto por empresa y día también al leer: una fila duplicada
        # (mismo ticker con otro company_id, o reintento) no duplica la
        # muestra; gana la primera señal del día, como al grabar.
        snapshot_key = _snapshot_key(row)
        if snapshot_key in seen_snapshots:
            continue
        seen_snapshots.add(snapshot_key)
        # Score imposible (9999, negativo, NaN) no es cubo 80+ ni <40:
        # es una foto rota y no sostiene un «ready» sin filas válidas.
        score = _finite(row.score)
        bucket = next(
            (
                label
                for label, low, high in SCORE_BUCKETS
                if score is not None
                and 0 <= score <= 100
                and (low is None or score >= low)
                and (high is None or score < high)
            ),
            None,
        )
        seen_horizons: set[str] = set()
        for h in row.horizons or []:
            if not isinstance(h, dict) or h.get("status") != "matured":
                continue
            label = h.get("horizon")
            if label not in HORIZON_LABELS or label in seen_horizons:
                continue
            seen_horizons.add(label)
            # Fotos anteriores al contrato de comparabilidad conservan su
            # rendimiento absoluto, sin atribuirles un exceso no verificable.
            if not (
                h.get("benchmark_status") == "ok"
                and (h.get("quote_currency") or "").strip().upper() == "USD"
                and h.get("entry_date") and h["entry_date"] == h.get("benchmark_entry_date")
                and h.get("price_date") and h["price_date"] == h.get("benchmark_price_date")
                and h.get("price_basis") in ("close", "adj_close")
                and h["price_basis"] == h.get("benchmark_price_basis")
            ):
                h = dict(h, excess_return=None)
            # La empresa viaja con la muestra para contar empresas distintas
            # (las observaciones diarias de una misma empresa se solapan).
            h = dict(h, company_id=row.company_id, ticker=row.ticker)
            if row.verdict in by_verdict:
                by_verdict[row.verdict][label].append(h)
                # «ready» solo si alguna fila publicable venció: un
                # veredicto desconocido no dejaba el panel en ready sin
                # ninguna fila que cuadrara.
                matured_total += 1
            if bucket is not None and row.verdict in by_verdict:
                by_bucket[bucket][label].append(h)
    if matured_total:
        status = "ready"
    elif rows:
        status = "pending"
    else:
        status = "no_data"
    first_day = min((r.snapshot_date for r in rows), default=None)
    return {
        "status": status,
        # Una foto por empresa y día: el duplicado no infla el conteo.
        "snapshots": len(seen_snapshots),
        "first_snapshot_date": first_day.isoformat() if first_day else None,
        "last_snapshot_date": (
            max(r.snapshot_date for r in rows).isoformat() if rows else None
        ),
        "first_maturity_date": (
            add_months(first_day, MIN_HORIZON_MONTHS).isoformat() if first_day else None
        ),
        "benchmark_ticker": BENCHMARK_SYMBOL,
        "engine_versions": sorted({r.engine_version for r in rows if r.engine_version}),
        "min_samples": MIN_SAMPLES_BEST_HORIZON,
        "by_verdict": _group_summaries(by_verdict, list(VERDICTS)),
        "by_score_bucket": _group_summaries(
            by_bucket, [label for label, _lo, _hi in SCORE_BUCKETS]
        ),
        "note": (
            "Investigación, no asesoramiento financiero. Una muestra por "
            "empresa y d\u00eda. Solo se compara con SPY en USD, con las mismas "
            "fechas y base de precios. Las observaciones diarias pueden solaparse."
        ),
    }
