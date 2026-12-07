"""El cutoff por defecto del snapshot es la fecha de Madrid, no la UTC.

Prod corre con TZ=UTC: entre las 00:00 y la 01:00/02:00 de Madrid el dia UTC
sigue siendo «ayer» y un split con fecha efectiva «hoy» (Madrid) quedaba fuera
del ajuste de acciones.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app.core import local_date
from app.valuation import financial_snapshot as snapshot_module
from app.valuation.financial_snapshot import FinancialSnapshotBuilder
from tests.test_snapshot_pit_filed import _db_with_facts
from tests.test_snapshot_split_adjustment import _split


def _snapshot_shares(monkeypatch, utc_now: datetime) -> float:
    monkeypatch.setattr(local_date, "_utc_now", lambda: utc_now)

    # Reloj del servidor congelado: date.today() devolveria el dia UTC.
    class _FrozenDate(date):
        @classmethod
        def today(cls):
            return utc_now.date()

    monkeypatch.setattr(snapshot_module, "date", _FrozenDate)
    db, company = _db_with_facts(filed=date(2025, 3, 1))
    try:
        _split(db, company, date(2026, 12, 7), "4")
        return FinancialSnapshotBuilder().build(db, company).value("shares_diluted")
    finally:
        db.close()


def test_split_de_hoy_madrid_entra_a_las_0030_madrid(monkeypatch):
    # 23:30 UTC del 6-dic = 00:30 del 7-dic en Madrid (UTC+1).
    assert _snapshot_shares(monkeypatch, datetime(2026, 12, 6, 23, 30, tzinfo=UTC)) == pytest.approx(400.0)


def test_split_de_manana_madrid_no_entra_a_las_2330_madrid(monkeypatch):
    # 22:30 UTC del 6-dic = 23:30 del 6-dic en Madrid: el split del 7 es futuro.
    assert _snapshot_shares(monkeypatch, datetime(2026, 12, 6, 22, 30, tzinfo=UTC)) == pytest.approx(100.0)
