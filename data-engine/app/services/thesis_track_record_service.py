"""«Nuestro acierto»: puntúa los valores razonables de GerarAI contra el precio real.

Cada ``ThesisVersion`` congela un valor razonable (``base_value``; si falta,
``expected_value``) en la fecha en que se creó. Este servicio mira qué hizo
después el precio a 6 y 12 meses y lo guarda en ``thesis_realized_returns``
(una fila por tenant y versión):

- precio al emitir: primer cierre en o después del día de la versión (como
  mucho ``ENTRY_WINDOW_DAYS`` días después);
- precio al horizonte: primer cierre en o después de la fecha de vencimiento
  (como mucho ``HORIZON_WINDOW_DAYS`` días después);
- error con signo ``(valor razonable - precio real) / precio real`` (positivo
  = fuimos optimistas) y su valor absoluto;
- acierto de dirección: el valor razonable decía «sube» (o «baja») respecto
  al precio al emitir y el precio hizo eso;
- «tocó»: el precio alcanzó el valor razonable en algún cierre (o máximo /
  mínimo del día) dentro de la ventana.

SIN LOOKAHEAD: un horizonte solo se evalúa cuando su fecha ya pasó y con
precios hasta el cierre del horizonte; nada posterior entra en el cálculo
(``score_version`` recorta la serie y los tests lo comprueban). El valor
razonable es el congelado en la versión: recalcularlo hoy metería datos
posteriores en la foto del pasado.

Idempotente: si el resultado no cambia no se escribe; si cambia (llegó un
precio que faltaba) se guarda la revisión anterior en ``revisions``.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import math
import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, load_only

from app.core.errors import redact_secrets
from app.core.tenancy import session_tenant_id, tenant_filters
from app.models import Company, MarketPrice, ThesisVersion
from app.models.thesis_realized_return import ThesisRealizedReturn

# El 3M va el ultimo a proposito: las filas ya guardadas tienen 6M y 12M en los
# indices 0 y 1 y el codigo que las lee no cambia. El orden de lectura (por
# meses) lo da ``HORIZON_LABELS``; el veredicto usa el horizonte VENCIDO mas
# largo, no el ultimo de la lista; el 3M nunca se mezcla con los demas.
HORIZONS: tuple[tuple[str, int], ...] = (("6M", 6), ("12M", 12), ("3M", 3))
HORIZON_LABELS: tuple[str, ...] = tuple(label for label, _ in sorted(HORIZONS, key=lambda h: h[1]))
JUDGEMENT_DEFAULT_HORIZON = "6M"
MAX_HORIZON_MONTHS = max(months for _, months in HORIZONS)
MIN_HORIZON_MONTHS = min(months for _, months in HORIZONS)
ENTRY_WINDOW_DAYS = 5
HORIZON_WINDOW_DAYS = 7
# Si el precio guardado en la versión y el cierre del mismo día difieren más
# que esto, las unidades no casan (GBp frente a GBP, ADR, split): no se puntúa.
UNIT_MISMATCH_TOLERANCE = 0.25
# Mínimo de muestras vencidas por horizonte para elegir el «mejor horizonte».
MIN_SAMPLES_BEST_HORIZON = 3
OUTCOME_DEFINITION_VERSION = "fv_v1"
EXCLUDED_STATUSES = frozenset({"insufficient_data", "draft_failed_audit"})
MAX_REVISIONS = 10


@dataclass(frozen=True)
class PriceRow:
    day: date
    close: float
    high: float | None = None
    low: float | None = None
    adj_close: float | None = None


def add_months(day: date, months: int) -> date:
    month_index = day.month - 1 + months
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last))


def _f(value: Any) -> float | None:
    if value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    # inf > 0 es True: sin isfinite un precio/valor infinito entraba en
    # el acierto y la mediana salía infinita (extremo, no resultado).
    return out if math.isfinite(out) and out > 0 else None


def _round(value: float | None, digits: int = 6) -> float | None:
    return None if value is None else round(value, digits)


def _consensus_mean(value: Any) -> float | None:
    """Media positiva y finita del consenso; acepta ``{"mean": x}`` o ``x``."""
    if isinstance(value, dict):
        value = value.get("mean")
    out = _f(value)
    return out if out is not None and math.isfinite(out) else None


def _consensus_from_version(version: Any) -> Any:
    """``consensus_check`` congelado en la versión (dict con ``mean`` o número)."""
    basis = getattr(version, "valuation_basis", None)
    if not isinstance(basis, dict):
        return None
    return basis.get("consensus_check")


def fair_value_of(version: Any) -> tuple[float | None, str]:
    base = _f(getattr(version, "base_value", None))
    if base is not None:
        return base, "base_value"
    expected = _f(getattr(version, "expected_value", None))
    if expected is not None:
        return expected, "expected_value"
    return None, "absent"


def issue_day(version: Any) -> date:
    created = version.created_at
    if isinstance(created, datetime):
        if created.tzinfo is None:
            created = created.replace(tzinfo=UTC)
        return created.astimezone(UTC).date()
    return created


def first_maturity(issue: date) -> date:
    return add_months(issue, MIN_HORIZON_MONTHS)


def _first_on_or_after(prices: list[PriceRow], day: date, window_days: int) -> PriceRow | None:
    limit = day + timedelta(days=window_days)
    for row in prices:
        if row.day < day:
            continue
        return row if row.day <= limit else None
    return None


def score_version(
    *,
    issue: date,
    fair_value: float | None,
    stored_price: float | None,
    prices: list[PriceRow],
    today: date,
    consensus_at_issue: dict | float | None = None,
) -> dict[str, Any]:
    """Puntúa una versión. Función pura: no lee nada fuera de sus argumentos.

    ``prices`` puede traer cierres posteriores a cualquier horizonte; cada
    horizonte solo mira los cierres hasta su propio cierre de vencimiento.
    ``consensus_at_issue`` es el consenso congelado al emitir (dict con
    ``mean`` o un número): nunca se consulta en vivo para una versión pasada.
    """
    # Función pura también ante extremos: inf/NaN no son precios ni un
    # valor razonable; se leen ausentes, nunca como retorno infinito.
    fair_value = _f(fair_value)
    stored_price = _f(stored_price)
    prices = sorted(
        (
            PriceRow(day=p.day, close=p.close, high=_f(p.high), low=_f(p.low), adj_close=_f(p.adj_close))
            for p in prices
            if _f(p.close) is not None and p.day <= today
        ),
        key=lambda p: p.day,
    )
    consensus = _consensus_mean(consensus_at_issue)
    result: dict[str, Any] = {
        "entry_date": None,
        "entry_price": None,
        "entry_status": "missing",
        "price_basis": "close",
        "horizons": [],
    }
    entry = _first_on_or_after(prices, issue, ENTRY_WINDOW_DAYS)
    horizons_out: list[dict[str, Any]] = []
    for label, months in HORIZONS:
        target = add_months(issue, months)
        horizons_out.append({"horizon": label, "months": months, "target_date": target.isoformat(),
                             "status": "pending"})
    result["horizons"] = horizons_out
    if fair_value is None:
        result["entry_status"] = "no_fair_value"
        for h in horizons_out:
            h["status"] = "no_fair_value"
        return result
    if entry is None:
        # Sin cierre al emitir no hay foto de partida (nunca se usa uno posterior
        # a la ventana: eso sería mirar el futuro).
        status = "pending" if today <= issue + timedelta(days=ENTRY_WINDOW_DAYS) else "no_entry_price"
        result["entry_status"] = status
        for h in horizons_out:
            h["status"] = status
        return result
    if stored_price is not None and abs(stored_price / entry.close - 1) > UNIT_MISMATCH_TOLERANCE:
        result.update(entry_date=entry.day.isoformat(), entry_price=_round(entry.close),
                      entry_status="unit_mismatch")
        for h in horizons_out:
            h["status"] = "unit_mismatch"
        return result

    result.update(entry_date=entry.day.isoformat(), entry_price=_round(entry.close), entry_status="ok")
    for h, (label, months) in zip(horizons_out, HORIZONS, strict=True):
        target = add_months(issue, months)
        if today < target:
            h["status"] = "pending"
            continue
        end = _first_on_or_after(prices, target, HORIZON_WINDOW_DAYS)
        if end is None:
            h["status"] = "pending" if today <= target + timedelta(days=HORIZON_WINDOW_DAYS) else "no_price"
            continue
        window = [p for p in prices if entry.day <= p.day <= end.day]
        # Base ajustada (splits/dividendos) solo si los dos extremos la tienen;
        # el valor razonable se escala con el mismo factor del día de emisión.
        adjusted = entry.adj_close is not None and end.adj_close is not None
        if adjusted:
            factor = entry.adj_close / entry.close  # type: ignore[operator]
            p0, p1, fv = entry.adj_close, end.adj_close, fair_value * factor
        else:
            p0, p1, fv = entry.close, end.close, fair_value
        # El consenso congelado se expresa en la base del precio de emisión:
        # si la serie está ajustada por split/dividendo, se escala igual que el
        # valor razonable. Sin esto un split de 10:1 parece un error del 900 %.
        consensus_scored = consensus * factor if (adjusted and consensus is not None) else consensus
        assert p0 is not None and p1 is not None
        touched = False
        predicted_up = fv > p0
        for p in window:
            if p.day == entry.day:
                continue
            scale = (p.adj_close / p.close) if adjusted and p.adj_close else 1.0
            hi = (p.high if p.high else p.close) * scale
            lo = (p.low if p.low else p.close) * scale
            if (predicted_up and hi >= fv) or (not predicted_up and lo <= fv):
                touched = True
                break
        direction_hit: bool | None
        if fv == p0:
            direction_hit = None
        else:
            direction_hit = (p1 > p0) == predicted_up
        signed = (fv - p1) / p1
        h.update(
            status="matured",
            price_basis="adj_close" if adjusted else "close",
            price_date=end.day.isoformat(),
            price=_round(p1),
            fair_value=_round(fv),
            entry_price=_round(p0),
            expected_return=_round(fv / p0 - 1),
            realized_return=_round(p1 / p0 - 1),
            signed_error=_round(signed),
            abs_error=_round(abs(signed)),
            direction_hit=direction_hit,
            touched=touched,
        )
        if consensus_scored is not None:
            consensus_signed = (fv - consensus_scored) / consensus_scored
            consensus_vs_realized = (consensus_scored - p1) / p1
            closer = abs(fv - p1) < abs(consensus_scored - p1)
            h.update(
                consensus_at_issue=_round(consensus_scored),
                consensus_signed_error=_round(consensus_signed),
                consensus_abs_error=_round(abs(consensus_signed)),
                consensus_error_vs_realized=_round(consensus_vs_realized),
                consensus_abs_error_vs_realized=_round(abs(consensus_vs_realized)),
                closer_than_consensus=closer,
                beat_consensus=closer,
            )
    return result


def _fingerprint(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, default=str).encode()
    return hashlib.sha256(raw).hexdigest()


def _judgement(horizons: list[dict[str, Any]]) -> tuple[str, str, str, bool, str]:
    """(judgement_status, judgement_horizon, outcome, counts, reason)."""
    matured = [h for h in horizons if h.get("status") == "matured"]
    pending = any(h.get("status") == "pending" for h in horizons)
    if not matured:
        if pending:
            return "pending", JUDGEMENT_DEFAULT_HORIZON, "too_early", False, "horizonte sin vencer"
        blocked = sorted({str(h.get("status")) for h in horizons})
        return "excluded", JUDGEMENT_DEFAULT_HORIZON, "inconclusive", False, ",".join(blocked)
    last = max(matured, key=lambda h: h.get("months") or 0)
    status = "partial" if pending else "complete"
    hit = last.get("direction_hit")
    if hit is None:
        return status, last["horizon"], "inconclusive", False, "valor razonable igual al precio"
    return status, last["horizon"], "hit" if hit else "miss", True, "dirección" + (" acertada" if hit else " fallada")


def _load_prices(db: Session, company_id: int, start: date, end: date) -> list[PriceRow]:
    rows = db.execute(
        select(MarketPrice.date, MarketPrice.close, MarketPrice.high, MarketPrice.low, MarketPrice.adj_close)
        .where(MarketPrice.company_id == company_id, MarketPrice.date >= start, MarketPrice.date <= end)
        .order_by(MarketPrice.date)
    ).all()
    out: list[PriceRow] = []
    for day, close, high, low, adj in rows:
        c = _f(close)
        if c is None:
            continue
        out.append(PriceRow(day=day, close=c, high=_f(high), low=_f(low), adj_close=_f(adj)))
    return out


# Columnas que este servicio lee de una version. Sin load_only, cada
# select(ThesisVersion) hidrata thesis_markdown/executive_summary (decenas
# de KB por fila): en produccion la lectura de «Nuestro acierto» tardaba
# 6,7 s y la query de versiones 1,38 s (2026-12-13). Nadie aqui lee el
# texto de la tesis; si un llamador nuevo necesita otra columna, se anade
# aqui (un lazy-load por fila seria peor que la columna).
_VERSION_LOAD = load_only(
    ThesisVersion.id,
    ThesisVersion.tenant_id,
    ThesisVersion.company_id,
    ThesisVersion.version,
    ThesisVersion.status,
    ThesisVersion.current_price,
    ThesisVersion.base_value,
    ThesisVersion.expected_value,
    ThesisVersion.valuation_basis,
    ThesisVersion.created_at,
    ThesisVersion.updated_at,
)


def ineligibility_reason(version: ThesisVersion) -> str | None:
    """Motivo por el que una version NO entra en «Nuestro acierto», o None si entra.

    Misma regla que usa ``_eligible_versions``; el diagnostico del backfill la
    reutiliza para no contar como "faltante" lo que se excluye a proposito.
    """
    if version.status in EXCLUDED_STATUSES:
        return "status_excluido"
    if fair_value_of(version)[0] is None:
        return "sin_valor_razonable"
    basis = version.valuation_basis if isinstance(version.valuation_basis, dict) else {}
    # Una valoración NO publicable es una orientación, no una llamada:
    # no entra en el acierto sea borrador o haya llegado a otro estado
    # (published/final/archived) con el flag en False. Las versiones
    # antiguas sin el flag conservan el comportamiento anterior.
    if basis.get("valuation_publishable") is False:
        return "borrador_no_publicable" if version.status == "draft" else "no_publicable"
    return None


def _eligible_versions(db: Session) -> list[ThesisVersion]:
    stmt = (
        select(ThesisVersion)
        .options(_VERSION_LOAD)
        .where(ThesisVersion.status.not_in(EXCLUDED_STATUSES), *tenant_filters(db, ThesisVersion))
        .order_by(ThesisVersion.company_id, ThesisVersion.created_at, ThesisVersion.id)
    )
    return [v for v in db.scalars(stmt).all() if ineligibility_reason(v) is None]


def missing_rows_report(db: Session, *, status: str = "published") -> dict[str, Any]:
    """Solo lectura: versiones con ``status`` sin fila en thesis_realized_returns, por motivo.

    Motivos: los de ``ineligibility_reason`` (exclusion legitima: backfillear no
    crea fila), ``empresa_sin_precios`` (elegible pero sin ningun precio: la fila
    nacera con entrada ausente) y ``elegible_pendiente`` (deberia haberla creado el
    job diario: el unico caso que un backfill arregla).
    """
    have = set(
        db.scalars(select(ThesisRealizedReturn.thesis_version_id).where(*tenant_filters(db, ThesisRealizedReturn))).all()
    )
    versions = db.scalars(
        select(ThesisVersion).options(_VERSION_LOAD)
        .where(ThesisVersion.status == status, *tenant_filters(db, ThesisVersion))
        .order_by(ThesisVersion.id)
    ).all()
    missing = [v for v in versions if v.id not in have]
    with_prices = set(
        db.scalars(
            select(MarketPrice.company_id).where(MarketPrice.company_id.in_({v.company_id for v in missing}))
            .distinct()
        ).all()
    ) if missing else set()
    reasons: dict[str, int] = {}
    pending_ids: list[int] = []
    for v in missing:
        reason = ineligibility_reason(v)
        if reason is None:
            reason = "elegible_pendiente" if v.company_id in with_prices else "empresa_sin_precios"
            pending_ids.append(v.id)
        reasons[reason] = reasons.get(reason, 0) + 1
    return {
        "status": status,
        "versiones": len(versions),
        "con_fila": len(versions) - len(missing),
        "sin_fila": len(missing),
        "por_motivo": dict(sorted(reasons.items())),
        "ids_elegibles_sin_fila": pending_ids[:50],
    }


def _score_company(
    db: Session,
    company_id: int,
    items: list[ThesisVersion],
    *,
    existing: dict[Any, ThesisRealizedReturn],
    tickers: dict[int, str],
    today: date,
    now: datetime,
    tenant_id: int | None,
) -> tuple[int, int, int]:
    """Puntua las versiones de UNA empresa. Devuelve (creadas, actualizadas, sin cambios)."""
    created = updated = unchanged = 0
    start = min(issue_day(v) for v in items)
    end = max(add_months(issue_day(v), MAX_HORIZON_MONTHS) for v in items) + timedelta(days=HORIZON_WINDOW_DAYS)
    prices = _load_prices(db, company_id, start, min(end, today))
    for v in items:
        fv, fv_source = fair_value_of(v)
        issue = issue_day(v)
        consensus_check = _consensus_from_version(v)
        scored = score_version(issue=issue, fair_value=fv, stored_price=_f(v.current_price),
                               prices=prices, today=today, consensus_at_issue=consensus_check)
        horizons = scored["horizons"]
        judgement, j_horizon, outcome, counts, reason = _judgement(horizons)
        payload = {"entry": [scored["entry_date"], scored["entry_price"], scored["entry_status"]],
                   "horizons": horizons, "outcome": outcome}
        if _consensus_mean(consensus_check) is not None:
            payload["consensus_at_issue"] = consensus_check
        fp = _fingerprint(payload)
        row = existing.get(v.id)
        if row is not None and row.price_fingerprint == fp:
            unchanged += 1
            continue
        entry_price = scored["entry_price"]
        values = dict(
            company_id=company_id,
            ticker=(tickers.get(company_id) or "")[:20],
            thesis_version=v.version,
            thesis_published_at=v.created_at,
            thesis_status=v.status,
            entry_date=date.fromisoformat(scored["entry_date"]) if scored["entry_date"] else None,
            entry_price=Decimal(str(entry_price)) if entry_price is not None else None,
            entry_price_status=scored["entry_status"],
            entry_price_rule=f"primer cierre en o tras el día de la tesis (≤{ENTRY_WINDOW_DAYS} d)",
            fair_value_at_entry=Decimal(str(round(fv, 6))) if fv is not None else None,
            fair_value_source=fv_source,
            upside_at_entry=(Decimal(str(round(fv / entry_price - 1, 6)))
                             if fv is not None and entry_price else None),
            holding_horizon_days=(add_months(issue, MAX_HORIZON_MONTHS) - issue).days,
            holding_horizon_source="fv_6m_12m",
            judgement_horizon=j_horizon,
            judgement_status=judgement,
            horizons=horizons,
            outcome=outcome,
            outcome_definition_version=OUTCOME_DEFINITION_VERSION,
            verdict_reason=reason,
            counts_toward_hit_rate=counts,
            price_fingerprint=fp,
            computed_at=now,
        )
        if row is None:
            row = ThesisRealizedReturn(thesis_version_id=v.id, tenant_id=tenant_id, revisions=[],
                                       metadata_={}, revision=1, **values)
            db.add(row)
            existing[v.id] = row
            created += 1
        else:
            previous = {"revision": row.revision, "horizons": row.horizons, "outcome": row.outcome,
                        "computed_at": row.computed_at.isoformat() if row.computed_at else None}
            row.revisions = ([*(row.revisions or []), previous])[-MAX_REVISIONS:]
            row.revision = (row.revision or 1) + 1
            for key, value in values.items():
                setattr(row, key, value)
            updated += 1
    return created, updated, unchanged


def simulate_missing_scoring(db: Session, *, today: date | None = None) -> dict[str, Any]:
    """Puntua en un SAVEPOINT que SIEMPRE se revierte las versiones elegibles sin fila.

    Mismo codigo que el job (``_score_company``), sin persistir nada: devuelve
    cuantas filas nacerian y los errores por empresa. Escribe y revierte, asi que
    solo se usa sobre una copia (el script lo exige).
    """
    today = today or datetime.now(UTC).date()
    have = set(db.scalars(select(ThesisRealizedReturn.thesis_version_id).where(*tenant_filters(db, ThesisRealizedReturn))).all())
    by_company: dict[int, list[ThesisVersion]] = defaultdict(list)
    for v in _eligible_versions(db):
        if v.id not in have:
            by_company[v.company_id].append(v)
    tickers = dict(db.execute(select(Company.id, Company.ticker).where(Company.id.in_(list(by_company)))).all()) if by_company else {}
    would_create = 0
    errors: list[dict[str, Any]] = []
    tenant_id = session_tenant_id(db)
    for company_id, items in by_company.items():
        nested = db.begin_nested()
        try:
            c, _u, _n = _score_company(db, company_id, items, existing={}, tickers=tickers, today=today,
                                       now=datetime.now(UTC), tenant_id=tenant_id)
            would_create += c
        except Exception as exc:  # noqa: BLE001 - aislar la empresa, igual que el job
            errors.append({"company_id": company_id, "ticker": tickers.get(company_id),
                           "versions": len(items), "error": f"{type(exc).__name__}: {redact_secrets(str(exc))[:200]}"})
        finally:
            nested.rollback()
    return {"empresas": len(by_company), "versiones": sum(len(i) for i in by_company.values()),
            "se_crearian": would_create, "empresas_con_error": len(errors), "errores": errors[:20]}


def refresh_track_record(db: Session, *, today: date | None = None) -> dict[str, Any]:
    """Rellena/actualiza las filas del tenant de la sesión. Idempotente."""
    today = today or datetime.now(UTC).date()
    versions = _eligible_versions(db)
    existing = {
        row.thesis_version_id: row
        for row in db.scalars(
            select(ThesisRealizedReturn).where(*tenant_filters(db, ThesisRealizedReturn))
        ).all()
    }
    by_company: dict[int, list[ThesisVersion]] = defaultdict(list)
    for v in versions:
        row = existing.get(v.id)
        if row is not None and row.judgement_status in {"complete", "excluded"}:
            # Cerrada: ningún horizonte puede cambiar ya.
            continue
        by_company[v.company_id].append(v)
    tickers = dict(db.execute(select(Company.id, Company.ticker).where(Company.id.in_(list(by_company)))).all()) if by_company else {}
    created = updated = unchanged = 0
    now = datetime.now(UTC)
    tenant_id = session_tenant_id(db)
    errors: list[dict[str, Any]] = []
    for company_id, items in by_company.items():
        # Cada empresa en su SAVEPOINT y su commit: un precio o una versión raros
        # de una empresa ya no hacen rollback de todo el lote (antes un solo
        # commit al final: una excepcion dejaba sin fila a todas las published).
        try:
            with db.begin_nested():
                c, u, n = _score_company(db, company_id, items, existing=existing, tickers=tickers,
                                         today=today, now=now, tenant_id=tenant_id)
        except Exception as exc:  # noqa: BLE001 - aislar la empresa y seguir con el resto
            errors.append({"company_id": company_id, "error": f"{type(exc).__name__}: {redact_secrets(str(exc))[:200]}"})
            for v in items:
                row = existing.get(v.id)
                if row is not None and row not in db:
                    existing.pop(v.id, None)
            continue
        created += c
        updated += u
        unchanged += n
        db.commit()
    db.commit()
    return {"status": "partial" if errors else "ok", "versions": len(versions), "created": created,
            "updated": updated, "unchanged": unchanged, "errors": errors[:20], "errors_count": len(errors),
            "today": today.isoformat()}


# --------------------------------------------------------------------------- lectura


def _finite(value: Any) -> float | None:
    """Número finito de una muestra guardada; bool/texto/inf/NaN no cuentan."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    out = float(value)
    return out if math.isfinite(out) else None


def _summary(samples: list[dict[str, Any]]) -> dict[str, Any]:
    # Solo booleanos reales: un "false" de texto en el JSON guardado es
    # truthy y contaba como acierto; inf/NaN envenenaban la mediana.
    hits = [s for s in samples if isinstance(s.get("direction_hit"), bool)]
    n_hits = sum(1 for s in hits if s["direction_hit"])
    abs_errors = [v for s in samples if (v := _finite(s.get("abs_error"))) is not None and v >= 0]
    signed = [v for s in samples if (v := _finite(s.get("signed_error"))) is not None and v >= -1]
    consensus_abs = [v for s in samples
                     if (v := _finite(s.get("consensus_abs_error"))) is not None and v >= 0]
    consensus_vs_realized = [v for s in samples
                             if (v := _finite(s.get("consensus_abs_error_vs_realized"))) is not None and v >= 0]
    consensus_signed = [v for s in samples
                        if (v := _finite(s.get("consensus_signed_error"))) is not None and v >= -1]
    closer = [s for s in samples if isinstance(s.get("closer_than_consensus"), bool)]
    return {
        "samples": len(samples),
        "hits": n_hits,
        # Denominador exacto de la tasa de acierto: solo observaciones con
        # direccion evaluable (bool real). Distinto de ``samples`` (todas las
        # maduras) para que la UI no imprima un "x de N" inventado.
        "direction_samples": len(hits),
        "hit_rate": round(n_hits / len(hits), 4) if hits else None,
        "median_abs_error": round(statistics.median(abs_errors), 4) if abs_errors else None,
        "median_signed_error": round(statistics.median(signed), 4) if signed else None,
        "touched_rate": (round(sum(1 for s in samples if s.get("touched") is True) / len(samples), 4)
                         if samples else None),
        "consensus_samples": len(consensus_abs),
        "beat_consensus_rate": (round(sum(1 for s in closer if s["closer_than_consensus"]) / len(closer), 4)
                                if closer else None),
        "median_abs_error_vs_consensus": (round(statistics.median(consensus_abs), 4)
                                          if consensus_abs else None),
        "median_consensus_abs_error_vs_realized": (round(statistics.median(consensus_vs_realized), 4)
                                                    if consensus_vs_realized else None),
        "median_signed_error_vs_consensus": (round(statistics.median(consensus_signed), 4)
                                             if consensus_signed else None),
    }


#: Cubos por potencial declarado al emitir (valor razonable / precio - 1).
CALIBRATION_BUCKETS: tuple[tuple[str, float | None, float | None], ...] = (
    ("bajista", None, 0.0),
    ("0-10%", 0.0, 0.10),
    ("10-30%", 0.10, 0.30),
    (">30%", 0.30, None),
)


def calibration_buckets(samples: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Retorno REAL por cubo de potencial declarado, de un mismo horizonte.

    Solo lee muestras vencidas ya puntuadas (nada se extrapola). Un cubo vacio
    se devuelve con ``samples`` 0 y sin cifras; con menos de
    ``MIN_SAMPLES_BEST_HORIZON`` se marca ``few_samples`` para que la UI avise
    en vez de presentar un ranking. Las muestras sin potencial o retorno se
    cuentan en ``unscored`` fuera de los cubos, no se descartan en silencio.
    """
    out: list[dict[str, Any]] = []
    # NaN/inf no caen en ningún cubo: sin este filtro la muestra
    # desaparecía de cubos y de unscored y los conteos no sumaban.
    scored = [
        s for s in samples
        if _finite(s.get("expected_return")) is not None
        and (realized := _finite(s.get("realized_return"))) is not None
        and realized >= -1
    ]
    for label, low, high in CALIBRATION_BUCKETS:
        rows = [s for s in scored
                if (low is None or s["expected_return"] >= low) and (high is None or s["expected_return"] < high)]
        hits = [s for s in rows if isinstance(s.get("direction_hit"), bool)]
        out.append({
            "bucket": label,
            "samples": len(rows),
            "few_samples": len(rows) < MIN_SAMPLES_BEST_HORIZON,
            "median_expected_return": (round(statistics.median(s["expected_return"] for s in rows), 4)
                                       if rows else None),
            "median_realized_return": (round(statistics.median(s["realized_return"] for s in rows), 4)
                                       if rows else None),
            "hit_rate": (round(sum(1 for s in hits if s["direction_hit"]) / len(hits), 4) if hits else None),
        })
    out.append({"bucket": "unscored", "samples": len(samples) - len(scored)})
    return out


def best_horizon(summaries: dict[str, dict[str, Any]]) -> tuple[str | None, str]:
    ranked = [
        (label, s) for label, s in summaries.items()
        if s["direction_samples"] >= MIN_SAMPLES_BEST_HORIZON and s["hit_rate"] is not None
    ]
    if not ranked:
        return None, "insufficient_samples"
    ranked.sort(key=lambda item: (-item[1]["hit_rate"],
                                  item[1]["median_abs_error"] if item[1]["median_abs_error"] is not None else 9e9))
    return ranked[0][0], "hit_rate"


def _daily_samples(rows: list[ThesisRealizedReturn]) -> dict[str, list[dict[str, Any]]]:
    """Una muestra por empresa y día (la última versión del día): regenerar la
    tesis cinco veces el mismo día no cuenta como cinco aciertos."""
    latest: dict[tuple[str, date], ThesisRealizedReturn] = {}
    for row in rows:
        published = row.thesis_published_at
        if published.tzinfo is None:
            published = published.replace(tzinfo=UTC)
        # La misma empresa duplicada con otro company_id («asts»/«ASTS»
        # en dos filas) es una llamada al día, no dos: la clave es el
        # ticker normalizado y solo sin ticker se cae al company_id.
        ticker = (row.ticker or "").strip().upper()
        key = (ticker or f"company:{row.company_id}", published.astimezone(UTC).date())
        current = latest.get(key)
        current_published = current.thesis_published_at if current is not None else None
        if current_published is not None and current_published.tzinfo is None:
            current_published = current_published.replace(tzinfo=UTC)
        if current is None or (published, row.thesis_version_id) > (
            current_published, current.thesis_version_id
        ):
            latest[key] = row
    out: dict[str, list[dict[str, Any]]] = {label: [] for label, _ in HORIZONS}
    for row in latest.values():
        seen_horizons: set[str] = set()
        for h in row.horizons or []:
            # Un horizonte repetido dentro de la misma fila (JSON
            # duplicado) cuenta una vez, no dos muestras.
            if (
                isinstance(h, dict)
                and h.get("status") == "matured"
                and h.get("horizon") in out
                and h["horizon"] not in seen_horizons
            ):
                seen_horizons.add(h["horizon"])
                out[h["horizon"]].append(h)
    return out


def _first_maturity_date(
    db: Session, company_id: int | None = None, *, include_all_published: bool = False
) -> date | None:
    # fair_value_of exige base/expected > 0: se filtra en SQL para no
    # recorrer en Python todas las versiones del tenant en cada lectura.
    # El bucle conserva la semantica exacta (p. ej. NaN) sobre las pocas
    # candidatas que quedan.
    has_fair_value = or_(ThesisVersion.base_value > 0, ThesisVersion.expected_value > 0)
    if include_all_published:
        stmt = (
            select(ThesisVersion)
            .options(_VERSION_LOAD)
            .where(ThesisVersion.status == "published", has_fair_value)
            .execution_options(include_all_tenants=True)
        )
    else:
        stmt = (
            select(ThesisVersion)
            .options(_VERSION_LOAD)
            .where(
                ThesisVersion.status.not_in(EXCLUDED_STATUSES),
                has_fair_value,
                *tenant_filters(db, ThesisVersion),
            )
        )
    if company_id is not None:
        stmt = stmt.where(ThesisVersion.company_id == company_id)
    first: date | None = None
    for v in db.scalars(stmt.order_by(ThesisVersion.created_at)).all():
        if fair_value_of(v)[0] is not None:
            first = first_maturity(issue_day(v))
            break
    return first


def _payload(
    summaries: dict[str, dict[str, Any]],
    first: date | None,
    has_versions: bool,
    *,
    scope: str = "tenant",
) -> dict[str, Any]:
    matured = sum(s["samples"] for s in summaries.values())
    best, reason = best_horizon(summaries)
    if matured:
        status = "ready"
    elif has_versions:
        status = "pending"
    else:
        status = "no_data"
    return {
        "status": status,
        "first_maturity_date": first.isoformat() if first else None,
        "horizons": summaries,
        "best_horizon": best,
        "best_horizon_reason": reason,
        "min_samples_best_horizon": MIN_SAMPLES_BEST_HORIZON,
        "scope": scope,
    }


def _build_company_track_record(
    db: Session,
    company: Company,
    rows: list[ThesisRealizedReturn],
    *,
    include_all_published: bool,
    scope: str,
) -> dict[str, Any]:
    samples = _daily_samples(rows)
    summaries = {label: _summary(samples[label]) for label in HORIZON_LABELS}
    first = _first_maturity_date(db, company.id, include_all_published=include_all_published)
    payload = _payload(summaries, first, has_versions=first is not None, scope=scope)
    payload["calibration"] = {label: calibration_buckets(samples[label]) for label in HORIZON_LABELS}
    payload["ticker"] = company.ticker
    payload["versions_tracked"] = len(rows)
    payload["last_computed_at"] = max((r.computed_at for r in rows), default=None)
    return payload


def _build_tenant_track_record(
    db: Session,
    rows: list[ThesisRealizedReturn],
    *,
    include_all_published: bool,
    scope: str,
) -> dict[str, Any]:
    samples = _daily_samples(rows)
    summaries = {label: _summary(samples[label]) for label in HORIZON_LABELS}
    first = _first_maturity_date(db, include_all_published=include_all_published)
    payload = _payload(summaries, first, has_versions=first is not None, scope=scope)
    payload["calibration"] = {label: calibration_buckets(samples[label]) for label in HORIZON_LABELS}
    per_company: dict[int, list[ThesisRealizedReturn]] = defaultdict(list)
    for row in rows:
        per_company[row.company_id].append(row)
    tickers = []
    for company_rows in per_company.values():
        s = _daily_samples(company_rows)
        sums = {label: _summary(s[label]) for label in HORIZON_LABELS}
        # La UI deriva la «muestra pendiente» de esta lista (horizonte 6M/12M
        # sin muestras): excluir a las empresas totalmente pendientes hacia
        # que el conteo de pendientes no cuadrara con el detalle y que, si
        # todas estaban pendientes, la seccion desapareciera pese a
        # status="pending". Se incluyen tambien las pendientes de madurar
        # (samples=0 se pinta N/D, nunca acierto); las excluidas sin ningun
        # horizonte pendiente ni muestra siguen fuera.
        has_pending_horizon = any(
            isinstance(h, dict)
            and h.get("status") == "pending"
            and h.get("horizon") in ("6M", "12M")
            for row in company_rows
            for h in (row.horizons or [])
        )
        if not any(v["samples"] for v in sums.values()) and not has_pending_horizon:
            continue
        best, reason = best_horizon(sums)
        tickers.append({"ticker": company_rows[0].ticker, "horizons": sums, "best_horizon": best,
                        "best_horizon_reason": reason})
    tickers.sort(key=lambda t: t["ticker"])
    payload["tickers"] = tickers
    payload["versions_tracked"] = len(rows)
    payload["last_computed_at"] = max((r.computed_at for r in rows), default=None)
    return payload


def company_track_record(db: Session, company: Company) -> dict[str, Any]:
    rows = list(db.scalars(
        select(ThesisRealizedReturn).where(
            ThesisRealizedReturn.company_id == company.id, *tenant_filters(db, ThesisRealizedReturn)
        )
    ).all())
    payload = _build_company_track_record(db, company, rows, include_all_published=False, scope="tenant")
    if payload["status"] != "ready" and session_tenant_id(db) is not None:
        shared_rows = list(
            db.scalars(
                select(ThesisRealizedReturn)
                .where(
                    ThesisRealizedReturn.company_id == company.id,
                    ThesisRealizedReturn.thesis_status == "published",
                )
                .execution_options(include_all_tenants=True)
            ).all()
        )
        shared_payload = _build_company_track_record(
            db, company, shared_rows, include_all_published=True, scope="shared"
        )
        if shared_payload["status"] == "ready" or (payload["status"] == "no_data" and shared_rows):
            return shared_payload
    return payload


def tenant_track_record(db: Session) -> dict[str, Any]:
    rows = list(db.scalars(select(ThesisRealizedReturn).where(*tenant_filters(db, ThesisRealizedReturn))).all())
    payload = _build_tenant_track_record(db, rows, include_all_published=False, scope="tenant")
    if payload["status"] != "ready" and session_tenant_id(db) is not None:
        shared_rows = list(
            db.scalars(
                select(ThesisRealizedReturn)
                .where(ThesisRealizedReturn.thesis_status == "published")
                .execution_options(include_all_tenants=True)
            ).all()
        )
        shared_payload = _build_tenant_track_record(
            db, shared_rows, include_all_published=True, scope="shared"
        )
        if shared_payload["status"] == "ready" or (payload["status"] == "no_data" and shared_rows):
            return shared_payload
    return payload
