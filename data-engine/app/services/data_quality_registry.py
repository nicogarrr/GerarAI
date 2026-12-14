"""Registro centralizado de calidad/cobertura (P5), identidad canonica,
discrepancias entre proveedores, supervision de ingestas y drills de
restauracion.

Funciones puras sobre filas ya leidas: este modulo no consulta la BD ni
proveedores. Lo cablea ``data_health_service.inventory`` (resumen de
calidad + supervision de ingestas sobre las filas que ya lee) y queda
disponible para el registro por empresa cuando una pantalla lo pida sin
pagar el inventario completo.

Reglas (las de la casa): un dato ausente es ``None``/``missing``, nunca
cero; una sola fuente no verifica nada (``unverified``); una ingesta
empezada y no terminada no es un exito, es ``incomplete`` con accion de
recuperacion declarada; un pilar sin drill de restauracion medido es
``unknown``, nunca ``ok``.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


def _isin_check_digit_ok(isin: str) -> bool:
    """Digito de control ISIN (Luhn sobre la expansion alfanumerica)."""
    digits = "".join(
        ch if ch.isdigit() else str(ord(ch) - ord("A") + 10) for ch in isin
    )
    total = 0
    # Luhn desde la derecha: se dobla cada segundo digito empezando por
    # el penultimo; el ultimo es el de control.
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def canonical_identity(
    *,
    ticker: str | None,
    isin: str | None = None,
    exchange: str | None = None,
    currency: str | None = None,
) -> dict:
    """Identidad canonica ISIN/mercado/instrumento/moneda de un valor.

    La clave es el ISIN si es valido; si no, ``ticker|mercado|moneda``
    con lo que haya (sin inventar el hueco: queda en ``issues``). Un
    ISIN presente pero invalido no se usa como clave y se declara.
    """
    issues: list[str] = []
    clean_ticker = (ticker or "").strip().upper() or None
    clean_isin = (isin or "").strip().upper() or None
    clean_exchange = (exchange or "").strip().upper() or None
    clean_currency = (currency or "").strip().upper() or None
    if clean_ticker is None:
        issues.append("sin ticker")
    if clean_isin is None:
        issues.append("sin ISIN")
    elif not _ISIN_RE.match(clean_isin) or not _isin_check_digit_ok(clean_isin):
        issues.append("ISIN invalido")
        clean_isin = None
    if clean_exchange is None:
        issues.append("sin mercado")
    if clean_currency is None:
        issues.append("sin moneda")
    elif not _CURRENCY_RE.match(clean_currency):
        issues.append("moneda invalida")
        clean_currency = None
    if clean_isin:
        key = f"isin:{clean_isin}"
    elif clean_ticker:
        key = "ticker:" + "|".join(
            part or "?" for part in (clean_ticker, clean_exchange, clean_currency)
        )
    else:
        key = None
    return {
        "key": key,
        "ticker": clean_ticker,
        "isin": clean_isin,
        "exchange": clean_exchange,
        "currency": clean_currency,
        "issues": issues,
        "complete": not issues,
    }


def provider_discrepancies(
    observations: list[dict[str, Any]], *, tolerance_pct: float = 1.0
) -> list[dict]:
    """Discrepancias entre proveedores para la misma metrica/periodo/unidad.

    Cada observacion: ``provider``, ``metric``, ``period``, ``unit``,
    ``value`` (``None`` = ausente, se excluye, nunca cuenta como cero).
    Con un solo proveedor el grupo es ``unverified``; con dos o mas, la
    dispersion relativa (max-min)/|media| se compara con la tolerancia.
    """
    groups: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    for obs in observations:
        if obs.get("value") is None:
            continue
        key = (obs.get("metric"), obs.get("period"), obs.get("unit"))
        groups[key].append(obs)
    out: list[dict] = []
    for (metric, period, unit), rows in sorted(groups.items(), key=lambda kv: str(kv[0])):
        # Un valor no finito (NaN/inf) no es un cero ni un acuerdo: con él
        # la dispersión salía NaN, la comparación con la tolerancia era
        # False y el grupo se declaraba «agree». Se excluye del cálculo y
        # se declara; un grupo con inválidos nunca puede ser «agree».
        values: list[float] = []
        invalid = 0
        for r in rows:
            try:
                value = float(r["value"])
            except (TypeError, ValueError):
                invalid += 1
                continue
            if math.isfinite(value):
                values.append(value)
            else:
                invalid += 1
        providers = sorted({str(r.get("provider")) for r in rows})
        if len(providers) < 2 or len(values) < 2:
            status, spread_pct = "unverified", None
        else:
            mean = sum(values) / len(values)
            if max(values) == min(values):
                spread_pct = 0.0
            elif mean:
                spread_pct = round(100.0 * (max(values) - min(values)) / abs(mean), 4)
            else:
                # Media cero con valores distintos (p. ej. -100 frente a
                # +100): la dispersión relativa no está definida, pero el
                # desacuerdo es total; antes salía «agree».
                spread_pct = None
            status = (
                "discrepancy"
                if spread_pct is None or spread_pct > tolerance_pct
                else "agree"
            )
        if invalid and status == "agree":
            status = "discrepancy"
        out.append(
            {
                "metric": metric,
                "period": period,
                "unit": unit,
                "providers": providers,
                "values": values,
                "invalid_values": invalid,
                "spread_pct": spread_pct,
                "tolerance_pct": tolerance_pct,
                "status": status,
            }
        )
    return out


def company_quality_registry(companies: list[dict[str, Any]]) -> dict:
    """Registro de calidad/cobertura por empresa sobre filas ya leidas.

    Cada fila: identidad (ticker/isin/exchange/currency), ``layers``
    {capa: ``available``|``stale``|``missing``|``error``} y
    ``observations`` opcionales para discrepancias. El porcentaje de
    cobertura se calcula solo sobre capas conocidas; sin capas es
    ``None``, nunca 0 %.
    """
    rows: list[dict] = []
    for company in companies:
        identity = canonical_identity(
            ticker=company.get("ticker"),
            isin=company.get("isin"),
            exchange=company.get("exchange"),
            currency=company.get("currency"),
        )
        layers = company.get("layers") or {}
        known = [s for s in layers.values() if s in ("available", "stale")]
        discrepancies = provider_discrepancies(company.get("observations") or [])
        n_discrepancy = sum(1 for d in discrepancies if d["status"] == "discrepancy")
        if any(s == "error" for s in layers.values()):
            status = "error"
        elif not layers:
            status = "unknown"
        elif n_discrepancy or identity["issues"]:
            status = "degraded"
        elif len(known) < len(layers):
            status = "partial"
        elif any(s == "stale" for s in layers.values()):
            status = "stale"
        else:
            status = "ok"
        rows.append(
            {
                "identity": identity,
                "layers": dict(layers),
                "coverage_pct": (
                    round(100.0 * len(known) / len(layers), 2) if layers else None
                ),
                "discrepancies": discrepancies,
                "discrepancy_count": n_discrepancy,
                "status": status,
            }
        )
    summary: dict[str, int] = defaultdict(int)
    for row in rows:
        summary[row["status"]] += 1
    return {"companies": rows, "summary": dict(summary), "total": len(rows)}


def _parse_ts(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None


def ingestion_supervision(
    states: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    incomplete_after: timedelta = timedelta(hours=6),
) -> dict:
    """Supervision de tareas/ingestas y recuperacion de cargas incompletas.

    Cada estado: ``source``, ``last_attempt``, ``last_success``,
    ``errors``, ``cursor`` opcional. Una carga empezada despues del
    ultimo exito y mas vieja que ``incomplete_after`` es ``incomplete``
    (no exito ni error confirmado) con accion de recuperacion: reanudar
    desde el cursor si lo hay, recarga completa si no. Esto clasifica y
    declara la accion; ejecutarla es del worker con su lease.
    """
    now = now or datetime.now(UTC)
    rows: list[dict] = []
    for state in states:
        attempt = _parse_ts(state.get("last_attempt"))
        success = _parse_ts(state.get("last_success"))
        errors = state.get("errors") or 0
        recovery = None
        if (attempt and attempt > now) or (success and success > now):
            # Una marca en el futuro no prueba ninguna ingesta: reloj o
            # dato corrupto. Antes un éxito futuro salía «ok».
            status = "degraded"
            recovery = "retry_with_backoff"
        elif attempt and (success is None or attempt > success) and now - attempt > incomplete_after:
            status = "incomplete"
            recovery = "resume_from_cursor" if state.get("cursor") else "full_reload"
        elif errors:
            status = "degraded"
            recovery = "retry_with_backoff"
        elif attempt and (success is None or attempt > success):
            status = "running_or_unknown"
        elif success:
            status = "ok"
        else:
            status = "never_run"
            recovery = "schedule_first_run"
        rows.append(
            {
                "source": state.get("source"),
                "status": status,
                "last_attempt": attempt.isoformat() if attempt else None,
                "last_success": success.isoformat() if success else None,
                "errors": errors,
                "recovery": recovery,
            }
        )
    summary: dict[str, int] = defaultdict(int)
    for row in rows:
        summary[row["status"]] += 1
    return {"ingestions": rows, "summary": dict(summary)}


def restore_drill_status(
    pillars: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    max_age: timedelta = timedelta(days=92),
) -> dict:
    """Restauracion periodica: edad del ultimo drill verificado por pilar.

    Cada pilar: ``pillar``, ``last_verified_restore`` (ISO o None).
    Sin fecha medida el estado es ``unknown`` (nunca ok); vencido es
    ``overdue`` con la fecha en que tocaba.
    """
    now = now or datetime.now(UTC)
    rows: list[dict] = []
    for pillar in pillars:
        last = _parse_ts(pillar.get("last_verified_restore"))
        if last is None:
            rows.append(
                {
                    "pillar": pillar.get("pillar"),
                    "status": "unknown",
                    "last_verified_restore": None,
                    "age_days": None,
                    "due_at": None,
                }
            )
            continue
        age = now - last
        if age.total_seconds() < 0:
            # Drill fechado en el futuro: no ha ocurrido; edad negativa
            # salía «ok» con vencimiento aún más lejano.
            rows.append(
                {
                    "pillar": pillar.get("pillar"),
                    "status": "unknown",
                    "last_verified_restore": last.isoformat(),
                    "age_days": round(age.total_seconds() / 86400, 2),
                    "due_at": None,
                }
            )
            continue
        rows.append(
            {
                "pillar": pillar.get("pillar"),
                "status": "overdue" if age > max_age else "ok",
                "last_verified_restore": last.isoformat(),
                "age_days": round(age.total_seconds() / 86400, 2),
                "due_at": (last + max_age).isoformat(),
            }
        )
    summary: dict[str, int] = defaultdict(int)
    for row in rows:
        summary[row["status"]] += 1
    return {"pillars": rows, "summary": dict(summary)}
