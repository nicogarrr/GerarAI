"""Reconciliación de caja desde el extracto + movimientos ya en BD.

El saldo guardado (``CashBalance``) es una foto del extracto fechada en su
último cierre (Flex es diario, no en tiempo real). Antes, cualquier
movimiento posterior a esa fecha invalidaba la caja entera en la foto
diaria: el NAV quedaba incompleto, el tramo continuo se rompía y el
MWRR/XIRR salía «no calculable» aunque el movimiento que movió la caja
estuviera importado en el ledger. Aquí el saldo se reconcilia:
saldo del extracto + efecto en caja de cada movimiento posterior
(``ledger_cash_effect``, la convención única compartida con la
reconstrucción/XIRR/fiscal) + conversiones de divisa, por divisa.

Nada se inventa: un movimiento ambiguo (``ledger_cash_effect`` devuelve
None), una conversión hacia una divisa sin saldo guardado (su saldo de
apertura es desconocido) o un movimiento en otra divisa que no se puede
atribuir bloquean la reconciliación de esa divisa y el llamante declara
la ausencia con su motivo. La frescura sigue mandando fuera: reconciliar
no convierte un extracto viejo en uno nuevo.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import FxConversion, Transaction
from app.services.portfolio_fx_service import currency_key


@dataclass(frozen=True)
class CashReconciliation:
    """Saldo reconciliado de una divisa o el motivo exacto de no poder."""

    currency: str
    statement_balance: Decimal
    statement_as_of: date
    as_of: date
    #: Saldo derivado (extracto + movimientos); None si bloqueado.
    balance: Decimal | None
    #: Movimientos del ledger aplicados (0 = caja arrastrada sin cambios).
    movements: int
    #: Código de bloqueo cuando balance es None.
    blocker: str | None = None


def reconcile_cash(
    db: Session,
    *,
    currency: str,
    balance: Decimal,
    statement_as_of: date,
    as_of: date,
    known_currencies: set[str],
) -> CashReconciliation:
    """Saldo de ``currency`` a ``as_of`` desde el extracto de ``statement_as_of``.

    Solo cuentan movimientos en ``(statement_as_of, as_of]``: el extracto ya
    incluye los de su propia fecha. ``known_currencies`` son las claves
    (``currency_key``) con saldo guardado: una conversión que adquiere una
    divisa sin saldo bloquea, porque ese saldo de apertura no consta.
    """
    from app.services.portfolio_reconstruction_service import ledger_cash_effect

    key = currency_key(currency)
    if as_of <= statement_as_of:
        return CashReconciliation(currency, balance, statement_as_of, as_of, balance, 0)
    transactions = list(db.scalars(
        select(Transaction).where(
            Transaction.trade_date > statement_as_of,
            Transaction.trade_date <= as_of,
            *tenant_filters(db, Transaction),
        )
    ).all())
    conversions = list(db.scalars(
        select(FxConversion).where(
            FxConversion.trade_date > statement_as_of,
            FxConversion.trade_date <= as_of,
            *tenant_filters(db, FxConversion),
        )
    ).all())
    total = balance
    movements = 0
    for transaction in transactions:
        if currency_key(transaction.currency or "") != key:
            continue
        if (transaction.action or "").lower() == "split":
            continue  # acción corporativa sin efecto en caja
        effect = ledger_cash_effect(transaction)
        if effect is None:
            return CashReconciliation(
                currency, balance, statement_as_of, as_of, None, movements,
                blocker=f"ambiguous_cash_movement:{transaction.id}",
            )
        amount, _is_external = effect
        if not amount.is_finite():
            return CashReconciliation(
                currency, balance, statement_as_of, as_of, None, movements,
                blocker=f"non_finite_cash_movement:{transaction.id}",
            )
        total += amount
        movements += 1
    for conversion in conversions:
        disposed = currency_key(conversion.disposed_currency or "")
        acquired = currency_key(conversion.acquired_currency or "")
        if key not in (disposed, acquired):
            continue
        if disposed not in known_currencies or acquired not in known_currencies:
            return CashReconciliation(
                currency, balance, statement_as_of, as_of, None, movements,
                blocker="fx_conversion_without_statement_balance",
            )
        if disposed == key:
            total -= conversion.disposed_amount or Decimal("0")
        if acquired == key:
            total += conversion.acquired_amount or Decimal("0")
        movements += 1
    return CashReconciliation(currency, balance, statement_as_of, as_of, total, movements)
