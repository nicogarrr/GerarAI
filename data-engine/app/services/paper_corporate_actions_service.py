"""Dividendos y splits del paper book, con fuente y sin reescribir la historia.

Dividendos: se leen DividendRecord ya ingeridos (Yahoo, FMP de respaldo; cada
fila con fuente y fetched_at) en la ventana (entrada, hasta]. Los grupos Yahoo
ambiguos (misma fecha ex, importes distintos) son INCIERTOS y se excluyen con
la misma regla del resto de la app (`resolve_yahoo_events`). Un dividendo en
otra divisa que el trade nunca se convierte: se ignora y se cuenta. Los largos
cobran, los cortos pagan.

Splits: las posiciones ABIERTAS se ajustan (cantidad x ratio, niveles / ratio)
con auditoria por trade (ids aplicados, contador, ultima accion con fuente).
Una propuesta PENDIENTE con split posterior a su creacion NO rellena: sus
niveles pre-split no son comparables con cotizaciones post-split, asi que se
marca con aviso y queda fuera de los fills. Un trade CERRADO jamas se
reescribe: se marca con aviso y el scoreboard lo excluye del hit-rate.

Fusiones, spin-offs y cambios de ticker: los terminos (contraprestacion,
nuevo simbolo, reparto) NO estan en la fila, asi que no se inventa ajuste
alguno: se marca ``<tipo>_sin_ajustar`` con fuente, la posicion queda
congelada (sin fills ni marcas nuevas) y el scoreboard la excluye como a
los splits sin ajustar. Ajustarla exige los terminos oficiales.
"""
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models.entities import Company, CorporateAction, DividendRecord
from app.models.paper_trading import PaperTrade
from app.services.dividend_records import (
    YAHOO_SOURCE,
    amount_in_currency,
    records_in_position_currency,
    resolve_yahoo_events,
)

SPLIT_TYPES = ("split", "reverse_split")
NON_SPLIT_TYPES = ("merger", "spin_off", "ticker_change")
PENDING_SPLIT_WARNING = "split_pendiente_sin_ajustar"
CLOSED_SPLIT_WARNING = "split_cerrado_sin_ajustar"
DIVIDEND_SOURCE = "Yahoo Finance chart/dividends (fallback FMP stable/dividends), via DividendRecord"
_QUANTUM = Decimal("0.000001")


@dataclass(frozen=True)
class DividendAccrual:
    total: Decimal  # efecto firmado en el P&L: + largo, - corto
    count: int
    uncertain: int  # eventos ambiguos o sin base de acciones verificable
    wrong_currency: int  # eventos en otra divisa, ignorados (nunca se convierten)


def _day(value: datetime) -> date:
    return (value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)).date()


def _company(db: Session, ticker: str) -> Company | None:
    return db.scalar(select(Company).where(Company.ticker == ticker))


def _dividend_shares(
    row: PaperTrade,
    splits: Sequence[CorporateAction],
    applied: set[int],
    *,
    ex_date: date,
    fetched_at: datetime | None,
    source: str,
) -> Decimal | None:
    """Lleva la cantidad de la posición a la escala del importe por acción.

    Un split efectivo el propio día ex ya forma parte de la base de ese día.
    Yahoo reajusta importes históricos; FMP puede usar adjDividend o dividend
    y no se conserva cuál llegó. No adivinar la escala si falta evidencia.
    """
    shares = row.quantity
    fetched = _day(fetched_at) if fetched_at is not None else None
    for action in splits:
        effective = action.effective_date
        in_amount = effective <= ex_date
        if not in_amount:
            if fetched is None or fetched == effective:
                return None
            if fetched > effective:
                if source != YAHOO_SOURCE:
                    return None
                in_amount = True
        in_position = action.id in applied
        if in_position == in_amount:
            continue
        ratio = Decimal(action.ratio)
        if not ratio.is_finite() or ratio <= 0:
            return None
        shares = shares / ratio if in_position else shares * ratio
    return shares


def accrued_dividends(db: Session, row: PaperTrade, *, until: date) -> DividendAccrual | None:
    """Dividendos declarados con ex_date en (entrada, hasta]. None si no computable."""
    if row.entry_at is None or row.currency is None:
        return None
    company = _company(db, row.ticker)
    if company is None:
        return None
    records = db.scalars(
        select(DividendRecord).where(
            DividendRecord.company_id == company.id,
            DividendRecord.ex_date > _day(row.entry_at),
            DividendRecord.ex_date <= until,
            *tenant_filters(db, DividendRecord),
        )
    ).all()
    kept, uncertain = resolve_yahoo_events(records)
    sign = Decimal(1) if row.direction == "long" else Decimal(-1)
    # GBX (dividendo en peniques) y GBp (cotizacion Yahoo de Londres) son la
    # misma moneda en la misma unidad: se convierten sin FX, no son «otra divisa».
    wrong_currency = sum(
        1 for record in kept if amount_in_currency(record.amount, record.currency, row.currency) is None
    )
    usable = records_in_position_currency(kept, row.currency)
    if not usable:
        return DividendAccrual(Decimal(0), 0, len(uncertain), wrong_currency)

    # Una sola lectura por operación con dividendos, nunca por evento. Un
    # importe reajustado puede haberse descargado después del cierre; también
    # hay que deshacer splits ya aplicados al consultar un corte anterior.
    applied = _applied_ids(row)
    through = max([until, *(_day(r.fetched_at) for r in usable if r.fetched_at is not None)])
    splits = db.scalars(
        select(CorporateAction).where(
            CorporateAction.company_id == company.id,
            CorporateAction.action_type.in_(SPLIT_TYPES),
            CorporateAction.effective_date > _day(row.entry_at),
            (CorporateAction.effective_date <= through) | CorporateAction.id.in_(applied),
            *tenant_filters(db, CorporateAction),
        ).order_by(CorporateAction.effective_date.desc(), CorporateAction.id.desc())
    ).all()
    if (row.split_adjustments or 0) > sum(action.id in applied for action in splits):
        # Un id de auditoría sin su ratio impide reconstruir la base.
        return DividendAccrual(Decimal(0), 0, len(uncertain) + len(usable), wrong_currency)
    total = Decimal(0)
    count = 0
    for record in usable:
        quantity = _dividend_shares(
            row, splits, applied, ex_date=record.ex_date, fetched_at=record.fetched_at, source=record.source,
        )
        if quantity is None:
            continue
        total += record.amount * quantity * sign
        count += 1
    return DividendAccrual(total, count, len(uncertain) + len(usable) - count, wrong_currency)


def sync_dividends(db: Session, row: PaperTrade) -> bool:
    """Persiste el devengo de dividendos del trade (idempotente, recomputa)."""
    if row.entry_at is None:
        return False
    until = _day(row.exit_at) if row.status == "closed" and row.exit_at is not None else datetime.now(UTC).date()
    accrual = accrued_dividends(db, row, until=until)
    if accrual is None:
        return False
    changed = (
        row.dividends_total != accrual.total
        or row.dividends_count != accrual.count
        or row.dividends_uncertain != accrual.uncertain
        or row.dividends_wrong_currency != accrual.wrong_currency
    )
    row.dividends_total = accrual.total
    row.dividends_count = accrual.count
    row.dividends_uncertain = accrual.uncertain
    row.dividends_wrong_currency = accrual.wrong_currency
    if accrual.count or accrual.uncertain or accrual.wrong_currency:
        row.dividends_source = DIVIDEND_SOURCE
    return changed


def _applied_ids(row: PaperTrade) -> set[int]:
    return {int(x) for x in (row.applied_split_ids or "").split(",") if x.strip().isdigit()}


def sync_corporate_actions(db: Session, row: PaperTrade) -> bool:
    """Aplica/marca los splits declarados posteriores a la entrada o propuesta."""
    changed, _ = sync_splits_for_quote(db, row, as_of=datetime.now(UTC).date())
    return changed


def sync_splits_for_quote(
    db: Session, row: PaperTrade, *, as_of: date,
) -> tuple[bool, date | None]:
    """Ajusta niveles y devuelve el último día de cambio de escala, aun si ya se aplicó."""
    company = _company(db, row.ticker)
    if company is None:
        return False, None
    anchor = row.entry_at or row.created_at
    through = min(as_of, _day(row.exit_at)) if row.exit_at is not None else as_of
    actions = db.scalars(
        select(CorporateAction)
        .where(
            CorporateAction.company_id == company.id,
            CorporateAction.action_type.in_((*SPLIT_TYPES, *NON_SPLIT_TYPES)),
            CorporateAction.effective_date > _day(anchor),
            CorporateAction.effective_date <= through,
            *tenant_filters(db, CorporateAction),
        )
        .order_by(CorporateAction.effective_date, CorporateAction.id)
    ).all()
    if not actions:
        return False, None
    done = _applied_ids(row)
    other_changed = False
    others = [a for a in actions if a.action_type in NON_SPLIT_TYPES and a.id not in done]
    if others:
        # Sin terminos oficiales no hay ajuste honesto: aviso + congelar.
        action = others[-1]
        row.corporate_action_warning = f"{action.action_type}_sin_ajustar"
        row.last_corporate_action = _note(action)
        done.update(a.id for a in others)
        row.applied_split_ids = ",".join(str(i) for i in sorted(done))
        if row.status in ("pending", "open"):
            row.mark_at = None
            row.mark_price = None
            row.price_source = None
        other_changed = True
        # El resto (splits) sigue su curso en la misma pasada si los hay.
        if not any(a.action_type in SPLIT_TYPES for a in actions):
            return True, action.effective_date
    splits = [a for a in actions if a.action_type in SPLIT_TYPES]
    pending = [a for a in splits if a.id not in done]
    if row.status == "closed":
        # En (entrada, salida] o ingerido tarde: nunca se reescribe el cierre.
        if pending and not row.corporate_action_warning:
            row.corporate_action_warning = CLOSED_SPLIT_WARNING
            row.last_corporate_action = _note(pending[-1])
            return True, None
        return other_changed, None
    if row.status == "pending":
        if not pending:
            return other_changed, None
        row.corporate_action_warning = row.corporate_action_warning or PENDING_SPLIT_WARNING
        if not other_changed:
            row.last_corporate_action = _note(pending[-1])
        return True, None
    changed = other_changed
    for action in pending:
        ratio = Decimal(action.ratio)
        if not ratio.is_finite() or ratio <= 0:
            continue
        row.quantity = (row.quantity * ratio).quantize(_QUANTUM, rounding=ROUND_HALF_UP)
        for field in ("entry_price", "stop", "target"):
            value = getattr(row, field)
            if value is not None:
                setattr(row, field, (value / ratio).quantize(_QUANTUM, rounding=ROUND_HALF_UP))
        done.add(action.id)
        changed = True
        row.split_adjustments = (row.split_adjustments or 0) + 1
        row.last_corporate_action = _note(action)
    if changed:
        row.applied_split_ids = ",".join(str(i) for i in sorted(done))
    # La marca anterior no es un precio observado en la nueva escala. No
    # simular una cotización ajustada: esperar a una marca real posterior.
    cutoff = max((a.effective_date for a in actions if a.id in done), default=None)
    if cutoff is not None and row.mark_at is not None and _day(row.mark_at) < cutoff:
        row.mark_at = None
        row.mark_price = None
        row.price_source = None
        changed = True
    return changed, cutoff


def _note(action: CorporateAction) -> str:
    return f"{action.action_type} {action.effective_date} x{action.ratio} (fuente: {action.source})"
