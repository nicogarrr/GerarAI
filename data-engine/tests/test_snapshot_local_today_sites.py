"""Cutoff por defecto = fecha de Madrid en CADA sitio de financial_snapshot.

Reloj congelado a 23:30 UTC del 6-dic-2026 (00:30 del 7-dic en Madrid): un
date.today() daria el 6. Cada test espia el argumento que recibe la funcion
interna, asi un sitio revertido a date.today() lo delata por separado.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from app.core import local_date
from app.models import FinancialFact
from app.valuation import bridge_sources as bs
from app.valuation import fact_reference
from app.valuation import financial_snapshot as snapshot_module
from app.valuation.financial_snapshot import FinancialSnapshotBuilder
from tests.test_snapshot_pit_filed import _db_with_facts

MADRID_TODAY = date(2026, 12, 7)


@pytest.fixture()
def frozen(monkeypatch):
    utc_now = datetime(2026, 12, 6, 23, 30, tzinfo=UTC)
    monkeypatch.setattr(local_date, "_utc_now", lambda: utc_now)

    class _FrozenDate(date):
        @classmethod
        def today(cls):
            return utc_now.date()

    monkeypatch.setattr(snapshot_module, "date", _FrozenDate)


def _setup():
    db, company = _db_with_facts(filed=date(2025, 3, 1))
    facts = list(db.query(FinancialFact).filter(FinancialFact.company_id == company.id))

    def facts_for(metric: str):
        return [f for f in facts if f.metric == metric]

    snapshot = FinancialSnapshotBuilder().build(db, company)
    return db, company, facts, facts_for, snapshot


def _spy_split(monkeypatch) -> list[date]:
    seen: list[date] = []

    def spy(db, company_id, *, period, filed, cutoff):
        seen.append(cutoff)
        return Decimal(1)

    monkeypatch.setattr(snapshot_module, "split_factor_for_fact", spy)
    return seen


def test_resolve_bridge_gaps_ancla_sin_fecha_usa_hoy_madrid(frozen, monkeypatch):
    db, company, facts, facts_for, snapshot = _setup()
    try:
        snapshot.facts.pop("net_debt", None)
        anchor = FinancialFact(company_id=company.id, metric="revenue", value=Decimal(1), unit="USD", period=None)
        windows: list[date | None] = []
        real = bs.newest_per_source

        def spy(f, *, not_after=None, not_before=None):
            windows.append(not_before)
            return real(f, not_after=not_after, not_before=not_before)

        monkeypatch.setattr(bs, "newest_per_source", spy)
        FinancialSnapshotBuilder._resolve_bridge_gaps(
            db, company, snapshot, anchor, facts_for, as_of=None, price_as_of=None
        )
    finally:
        db.close()
    assert windows[0] == MADRID_TODAY - timedelta(days=bs.MAX_STALENESS_DAYS)


def test_resolve_bridge_gaps_split_de_acciones_usa_hoy_madrid(frozen, monkeypatch):
    db, company, facts, facts_for, snapshot = _setup()
    try:
        snapshot.facts.pop("shares_diluted", None)
        anchor = facts_for("revenue")[0]
        seen = _spy_split(monkeypatch)
        FinancialSnapshotBuilder._resolve_bridge_gaps(
            db, company, snapshot, anchor, facts_for, as_of=None, price_as_of=None
        )
    finally:
        db.close()
    assert seen == [MADRID_TODAY]


def test_latest_share_count_usa_hoy_madrid(frozen, monkeypatch):
    db, company, facts, facts_for, snapshot = _setup()
    try:
        annual = facts_for("shares_diluted")[0]
        quarter = FinancialFact(
            company_id=company.id,
            metric="shares_diluted",
            value=Decimal("110"),
            unit="shares",
            period="2025-03-31:Q1",
            fiscal_year=2025,
            fiscal_quarter="Q1",
            filed=date(2025, 5, 1),
            source_type=annual.source_type,
            is_reported=True,
            confidence=Decimal("1"),
        )
        extra = [*facts, quarter]

        def facts_for_q(metric: str):
            return [f for f in extra if f.metric == metric]

        snapshot.facts["shares_diluted"] = annual
        seen = _spy_split(monkeypatch)
        FinancialSnapshotBuilder._latest_share_count(db, company, snapshot, facts_for_q, None)
    finally:
        db.close()
    assert seen == [MADRID_TODAY]


def test_apply_share_scale_usa_hoy_madrid(frozen, monkeypatch):
    db, company, facts, facts_for, snapshot = _setup()
    try:
        snapshot.facts["shares_diluted"] = facts_for("shares_diluted")[0]
        cutoffs: list[date] = []

        def spy(db_, company_id, fact, *, cutoff, filed_not_after):
            cutoffs.append(cutoff)

        monkeypatch.setattr(fact_reference, "detect_share_scale", spy)
        FinancialSnapshotBuilder._apply_share_scale(db, company, snapshot, as_of=None, price_as_of=None)
    finally:
        db.close()
    assert cutoffs == [MADRID_TODAY]
