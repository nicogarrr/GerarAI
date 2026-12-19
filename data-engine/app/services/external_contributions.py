"""Libro único de aportaciones/retiradas externas al bróker.

El mismo dinero puede estar registrado dos veces: a mano en el plan
(``plan_contributions``) y en el extracto del bróker (``transactions``
con acción ``deposit``/``withdrawal`` o ``cash_misc`` externo antiguo).
Antes cada pestaña leía una fuente distinta: Gastos y ahorro y las
métricas del plan solo veían el registro manual, el historial de
Cartera también, y la rentabilidad solo el extracto. Un depósito
importado no bajaba el resto del flujo ni cubría la cuota del plan, y
una retirada manual se leía en Plan como importe positivo sin tipo.

Este módulo es la única lectura compartida: unión de ambas fuentes con
deduplicación por multiconjunto exacto (fecha, tipo, importe y divisa).
Si hay dos aportaciones manuales idénticas el mismo día y un depósito
idéntico en el extracto, la unión cuenta dos, no tres ni una: una de
las manuales es el mismo dinero que el depósito y la otra es otro
movimiento. La fila manual gana como representante (es la editable y
borrable desde Plan); la del bróker solo aparece si no tiene gemela
manual. Importes ambiguos de ``cash_misc`` (cantidad fuera de {0, 1} o
importe no finito) no entran: la rentabilidad ya los bloquea como
flujo ambiguo y aquí no se inventa una cifra.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import PlanContribution, Transaction
from app.services.portfolio_reconstruction_service import is_external_transfer
from app.services.tax_report_service import cash_amount, cash_quantity_is_canonical

_CENT = Decimal("0.01")


@dataclass(frozen=True)
class ExternalMovement:
    """Aportación o retirada externa, venga del plan o del bróker."""

    id: int
    source: str  # "plan" | "broker"
    kind: str  # "contribution" | "withdrawal"
    date: date
    amount: Decimal  # siempre positivo; el signo lo pone kind
    currency: str
    note: str
    created_at: datetime | None = None

    @property
    def signed_amount(self) -> Decimal:
        return -self.amount if self.kind == "withdrawal" else self.amount


def _cents(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def broker_movement(transaction: Transaction) -> ExternalMovement | None:
    """Movimiento externo de una fila del extracto, o None si no lo es."""
    if not is_external_transfer(transaction):
        return None
    action = (transaction.action or "").lower()
    if action in {"deposit", "withdrawal"}:
        amount = _cents(abs(transaction.quantity * transaction.price))
        kind = "contribution" if action == "deposit" else "withdrawal"
    else:  # cash_misc externo antiguo: importe con signo en price
        if not cash_quantity_is_canonical(transaction):
            return None
        signed = cash_amount(transaction)
        if not signed.is_finite() or signed == 0:
            return None
        amount = _cents(abs(signed))
        kind = "contribution" if signed > 0 else "withdrawal"
    if amount <= 0:
        return None
    payload = transaction.raw_payload or {}
    note = payload.get("notes") if payload.get("notes_author") == "user" else ""
    return ExternalMovement(
        id=transaction.id,
        source="broker",
        kind=kind,
        date=transaction.trade_date,
        amount=amount,
        currency=(transaction.currency or "").upper(),
        note=note if isinstance(note, str) else "",
        created_at=transaction.created_at,
    )


def external_movements(
    db: Session,
    *,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[ExternalMovement]:
    """Unión deduplicada del tenant, ordenada por fecha y creación.

    Sin filtro de plan: el historial de Cartera ya enseñaba las
    aportaciones de cualquier plan del tenant mientras el flujo solo
    contaba las del primer plan, y ambas cifras no cuadraban si había
    más de uno.
    """
    plan_query = select(PlanContribution).where(
        *tenant_filters(db, PlanContribution)
    )
    broker_query = select(Transaction).where(
        Transaction.action.in_(["deposit", "withdrawal", "cash_misc"]),
        *tenant_filters(db, Transaction),
    )
    if date_from is not None:
        plan_query = plan_query.where(PlanContribution.date >= date_from)
        broker_query = broker_query.where(Transaction.trade_date >= date_from)
    if date_to is not None:
        plan_query = plan_query.where(PlanContribution.date <= date_to)
        broker_query = broker_query.where(Transaction.trade_date <= date_to)

    movements: list[ExternalMovement] = []
    manual_keys: Counter[tuple[date, str, Decimal, str]] = Counter()
    for row in db.scalars(plan_query):
        movement = ExternalMovement(
            id=row.id,
            source="plan",
            kind=row.kind or "contribution",
            date=row.date,
            amount=_cents(row.amount),
            currency=(row.currency or "").upper(),
            note=row.note or "",
            created_at=row.created_at,
        )
        movements.append(movement)
        manual_keys[
            (movement.date, movement.kind, movement.amount, movement.currency)
        ] += 1

    for row in db.scalars(broker_query):
        movement = broker_movement(row)
        if movement is None:
            continue
        key = (movement.date, movement.kind, movement.amount, movement.currency)
        if manual_keys[key] > 0:
            # Gemela manual: es el mismo dinero registrado dos veces.
            manual_keys[key] -= 1
            continue
        movements.append(movement)

    movements.sort(
        key=lambda m: (m.date, m.created_at or datetime.min, m.source, m.id)
    )
    return movements
