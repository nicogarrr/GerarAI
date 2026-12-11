"""Verify the stored valuation's money and per-share units without relabeling it."""
from __future__ import annotations

import math
from datetime import date

from app.core.local_date import as_date
from app.models import Company, ThesisVersion
from app.valuation.currency import is_currency_code, normalize_currency
from app.valuation.engines.base import adr_ratio, is_adr_without_ratio


def value_currency(raw: object) -> str | None:
    # ValuationService outputs in major units. Never relabel a minor-unit value.
    if not isinstance(raw, str) or not is_currency_code(raw, allow_subunits=False):
        return None
    currency, divisor = normalize_currency(raw)
    return currency if divisor == 1 else None


def positive_value(raw: object) -> float | None:
    if isinstance(raw, bool):
        return None
    try:
        number = float(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def listed_basis(company: Company, raw_basis: object, raw_ratio: object, *, used_listed_value: bool) -> str | None:
    if is_adr_without_ratio(company):
        return None
    listing_ratio = adr_ratio(company)
    if listing_ratio is not None:
        # The ratio is the number of ordinary shares per ADR, even at 1:1.
        if used_listed_value and raw_basis == 'ordinary_share' and positive_value(raw_ratio) == listing_ratio:
            return 'adr'
        return None
    if raw_ratio is not None or used_listed_value:
        return None
    return 'ordinary_share' if raw_basis == 'ordinary_share' else None


def snapshot_valuation_units(company: Company, thesis: ThesisVersion) -> dict | None:
    """Only the dated decision fields, never the private valuation_basis JSON."""
    source = thesis.valuation_basis
    if not isinstance(source, dict):
        return None
    listed = source.get('listed_share_values')
    share_basis = listed_basis(
        company, source.get('value_per_share_basis'), source.get('adr_ratio'),
        used_listed_value=isinstance(listed, dict),
    )
    currency = value_currency(source.get('value_currency'))
    if not share_basis or not currency:
        return None
    expected = positive_value(listed.get('expected') if isinstance(listed, dict) else thesis.expected_value)
    price_currency = value_currency(source.get('price_currency'))
    raw_date = source.get('price_as_of')
    try:
        price_as_of = date.fromisoformat(raw_date) if isinstance(raw_date, str) else as_date(raw_date)
    except ValueError:
        price_as_of = None
    created = as_date(thesis.created_at)
    if not price_as_of or not created or price_as_of > min(date.today(), created):
        price_as_of = None
    return {
        'expected_value': expected,
        'currency': currency,
        'share_basis': share_basis,
        'price': positive_value(thesis.current_price) if price_currency and price_as_of else None,
        'price_currency': price_currency if price_as_of else None,
        'price_as_of': price_as_of,
    }
