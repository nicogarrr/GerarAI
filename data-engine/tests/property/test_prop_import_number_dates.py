"""Importador: lectura de numeros y fechas localizados (propiedades).

Invariante: si el detector declara un separador decimal para el fichero, nunca
es el contrario del que uso el fichero (solidez), y con el separador declarado
cada celda se lee con su valor exacto. Si no puede decidir (None) no afirma nada.
"""

from datetime import date
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from app.services.transaction_import_service import (
    _parse_decimal,
    detect_decimal_mark,
    parse_flexible_date,
)


def render(value: Decimal, locale: str, grouping: bool) -> str:
    sign = "-" if value < 0 else ""
    text = f"{abs(value):f}"
    whole, _, frac = text.partition(".")
    if grouping:
        sep = "." if locale == "es" else ","
        groups = []
        while len(whole) > 3:
            groups.insert(0, whole[-3:])
            whole = whole[:-3]
        groups.insert(0, whole)
        whole = sep.join(groups)
    mark = "," if locale == "es" else "."
    return sign + whole + (mark + frac if frac else "")


amounts = st.decimals(min_value=Decimal("-99999"), max_value=Decimal("99999"), places=2, allow_nan=False)
prices3 = st.decimals(min_value=Decimal("0"), max_value=Decimal("99999"), places=3, allow_nan=False)
prices4 = st.decimals(min_value=Decimal("0"), max_value=Decimal("99999"), places=4, allow_nan=False)


@settings(max_examples=300, deadline=None)
@given(
    values=st.lists(st.one_of(amounts, prices3, prices4), min_size=1, max_size=12),
    locale=st.sampled_from(["es", "en"]),
    grouping=st.booleans(),
)
def test_declared_decimal_mark_is_never_the_wrong_one_and_values_roundtrip(values, locale, grouping):
    cells = [render(v, locale, grouping) for v in values]
    mark = detect_decimal_mark(cells)
    expected = "," if locale == "es" else "."
    assert mark in (None, expected), (cells, mark)
    if mark is not None:
        for cell, value in zip(cells, values, strict=True):
            assert _parse_decimal(cell, mark) == value, (cell, value, mark)


@settings(max_examples=300, deadline=None)
@given(d=st.dates(min_value=date(1990, 1, 1), max_value=date(2026, 1, 1)))
def test_iso_and_day_first_dates_roundtrip(d):
    assert parse_flexible_date(d.isoformat()) == d
    assert parse_flexible_date(d.strftime("%d/%m/%Y")) == d


@settings(max_examples=300, deadline=None)
@given(d=st.dates(min_value=date(1990, 1, 1), max_value=date(2026, 1, 1)))
def test_month_first_files_read_us_dates_exactly(d):
    assert parse_flexible_date(d.strftime("%m/%d/%Y"), month_first=True) == d
