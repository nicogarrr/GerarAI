"""Read-time monetary policy for persisted insider transactions.

UK PDMR: provider price and total can be wrong together, so price * volume
is not a verification; amounts stay quarantined pending the FCA document.

SEC Form 4 derivative debt (e.g. a convertible note): Table II reports the
principal in ``transactionShares`` and the aggregate price paid in
``transactionPricePerShare``. Multiplying them invents an absurd amount
(Vodafone/ASTS 2024-01-16: 25,000,000 x 25,000,000). The aggregate price IS
the amount; there is no per-share price. A sanity guard quarantines any
remaining implausible price/value instead of publishing it. Existing
persisted rows get the same policy without rewriting stored evidence.
"""
from __future__ import annotations

import math
import re
from typing import Any

# Checked against the original FCA notices on 2026-11-14. In these five
# provider rows totalValue was actually the document's unit/average price.
CONFIRMED_INCONSISTENT_FILINGS = frozenset({
    'a25fe9c8-34b0-4c21-8b83-4b8cf9ea717a|1',
    'bdf8e93e-f1da-49ae-8685-6c62c83cd3ef|1',
    'a6e19f1b-9753-4139-995c-f01f100b8a28|1',
    '0dcc6ca0-c013-445e-8cd7-387cdd1259fa|1',
    '8714cd09-c85d-48bb-b4c3-f70ea843728d|1',
})


def pdmr_monetary_quality(filing_id: str) -> dict[str, Any]:
    """An unreviewed row is unverified, not a confirmed provider error."""
    inconsistent = filing_id in CONFIRMED_INCONSISTENT_FILINGS
    return {
        'monetary_verification': 'inconsistent' if inconsistent else 'unverified',
        'provider_monetary_inconsistent': inconsistent,
    }


#: A per-share price above this is a units error, not a trade (the priciest
#: listed share, BRK.A, trades below it). A single insider amount above the
#: value cap is likewise not publishable as fact.
MAX_PLAUSIBLE_PRICE = 2_000_000.0
MAX_PLAUSIBLE_VALUE = 1_000_000_000_000.0
_DEBT_TITLE = re.compile(r"\b(note|notes|bond|bonds|debenture|debentures)\b", re.IGNORECASE)


def _finite(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def monetary_fields(
    form: str | None,
    filing_id: str,
    price: Any,
    value: Any,
    *,
    shares: Any = None,
    is_derivative: bool = False,
    security_title: str | None = None,
) -> dict[str, Any]:
    """No UK monetary values are verified by this module.

    Non-PDMR inputs pass through, including known zero amounts, except the
    derivative-debt aggregate-price correction and the sanity guard above.
    """
    if form == 'PDMR':
        return {'price': None, 'value': None, **pdmr_monetary_quality(filing_id)}
    amount = _finite(shares)
    unit_price = _finite(price)
    total = _finite(value)
    # Derivative debt: amount field = principal, price field = aggregate
    # price paid. Identified by the debt title, or by the stored product
    # being absurd with amount == price (rows persisted before titles).
    if (
        is_derivative
        and amount is not None
        and unit_price is not None
        and amount == unit_price
        and amount >= 100_000
        and (
            (security_title and _DEBT_TITLE.search(security_title))
            or (total is not None and total > MAX_PLAUSIBLE_VALUE)
        )
    ):
        return {'price': None, 'value': unit_price, 'aggregate_principal': True}
    if (unit_price is not None and unit_price > MAX_PLAUSIBLE_PRICE) or (
        total is not None and total > MAX_PLAUSIBLE_VALUE
    ):
        return {'price': None, 'value': None, 'monetary_sanity': 'quarantined'}
    return {'price': price, 'value': value}


def transaction_money(tx: Any, form: str | None = None) -> dict[str, Any]:
    """Read-time policy also covers old stored rows without rewriting evidence."""
    quality = getattr(tx, 'data_quality', None)
    title = quality.get('security_title') if isinstance(quality, dict) else None
    fields = monetary_fields(
        form or tx.form,
        tx.accession_number,
        tx.price,
        tx.value,
        shares=getattr(tx, 'shares', None),
        is_derivative=bool(getattr(tx, 'is_derivative', False)),
        security_title=title if isinstance(title, str) else None,
    )
    if isinstance(quality, dict) and quality.get('aggregate_principal'):
        fields.setdefault('aggregate_principal', True)
    return fields


def transaction_value(tx: Any, form: str | None = None) -> float | None:
    """Never reconstruct quarantined PDMR totals from the correlated price."""
    fields = transaction_money(tx, form)
    if fields['value'] is not None:
        return float(fields['value'])
    if tx.shares is not None and fields['price'] is not None:
        return float(tx.shares) * float(fields['price'])
    return None
