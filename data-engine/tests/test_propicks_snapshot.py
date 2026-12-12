from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select

from app.models import MarketPrice
from app.models.propick_snapshot import PropickSnapshot
from app.services.propicks_snapshot_service import freeze_monthly_snapshot
from tests.test_propicks_funnel import _company, _db, _five_good_years, _full_metrics


def test_empty_month_is_not_frozen():
    with _db() as db:
        assert freeze_monthly_snapshot(db) is None
        assert db.scalars(select(PropickSnapshot)).all() == []


def test_snapshot_is_point_in_time_and_immutable_per_month():
    with _db() as db:
        c = _company("SNAP")
        db.add(c)
        db.flush()
        _full_metrics(db, c)
        _five_good_years(db, c)
        db.add(MarketPrice(company_id=c.id, date=date(2026, 10, 16), close=Decimal("12.5"), volume=10))
        db.commit()
        first = freeze_monthly_snapshot(db, now=datetime(2026, 10, 19, tzinfo=UTC))
        assert first is not None and first.month == "2026-10"
        pick = first.payload["picks"][0]
        assert pick["ticker"] == "SNAP" and pick["price"] == 12.5 and pick["price_date"] == "2026-10-16"
        assert pick["company_id"] == c.id and pick["rank"] == 1
        assert first.payload["rules_fingerprint"]
        assert first.payload["completeness"]["price_coverage"] == 1.0
        # second call in the same month returns the first one, unchanged
        again = freeze_monthly_snapshot(db, now=datetime(2026, 10, 30, tzinfo=UTC))
        assert again.id == first.id and again.as_of == first.as_of
        # a new month creates a new row (con precio fresco: el suelo de
        # frescura no congela una cohorte que entra con precio viejo)
        db.add(MarketPrice(company_id=c.id, date=date(2026, 10, 30), close=Decimal("13"), volume=10))
        db.commit()
        nov = freeze_monthly_snapshot(db, now=datetime(2026, 11, 1, tzinfo=UTC))
        assert nov.id != first.id and nov.month == "2026-11"


def test_rules_fingerprint_changes_with_params():
    from app.services.propicks_snapshot_service import rules_fingerprint

    a = rules_fingerprint({"weights": {"x": 0.5}, "min_coverage": 6})
    b = rules_fingerprint({"min_coverage": 6, "weights": {"x": 0.5}})
    c = rules_fingerprint({"weights": {"x": 0.6}, "min_coverage": 6})
    assert a == b and a != c and len(a) == 16


def test_thin_cohort_does_not_burn_the_month(monkeypatch):
    """1 pick sobre universo 2.138 (visto en prod) no congela: se reintenta."""
    import app.services.propicks_snapshot_service as svc
    from app.services.propicks_funnel_service import FunnelResult

    def fake_funnel(db, *, top_n=100):
        return [FunnelResult(company_id=1, passed=True, score=50.0)], {
            "universe_size": 2138,
            "passed_count": 1,
            "params": {},
        }

    monkeypatch.setattr(svc, "run_funnel", fake_funnel)
    with _db() as db:
        assert freeze_monthly_snapshot(db, now=datetime(2026, 12, 1, tzinfo=UTC)) is None
        assert db.scalars(select(PropickSnapshot)).all() == []


def test_passed_but_missing_companies_do_not_burn_the_month(monkeypatch):
    """Pasaron el embudo pero las companias ya no existen: cohorte vacia
    o bajo el suelo no congela (antes se quemaba el mes con picks=[])."""
    import app.services.propicks_snapshot_service as svc
    from app.services.propicks_funnel_service import FunnelResult

    def fake_funnel(db, *, top_n=100):
        return [FunnelResult(company_id=999001, passed=True, score=50.0)], {
            "universe_size": 10,
            "passed_count": 1,
            "params": {},
        }

    monkeypatch.setattr(svc, "run_funnel", fake_funnel)
    with _db() as db:
        assert freeze_monthly_snapshot(db, now=datetime(2026, 12, 1, tzinfo=UTC)) is None
        assert db.scalars(select(PropickSnapshot)).all() == []


def test_low_price_coverage_does_not_burn_the_month(monkeypatch):
    """Cohorte sobre el suelo pero sin precios de entrada: no congela."""
    import app.services.propicks_snapshot_service as svc
    from app.services.propicks_funnel_service import FunnelResult

    with _db() as db:
        cs = [_company(f"NP{i}") for i in range(3)]
        db.add_all(cs)
        db.flush()
        ids = [c.id for c in cs]
        db.commit()

        def fake_funnel(db, *, top_n=100):
            return [FunnelResult(company_id=i, passed=True, score=50.0) for i in ids], {
                "universe_size": 10,
                "passed_count": 3,
                "params": {},
            }

        monkeypatch.setattr(svc, "run_funnel", fake_funnel)
        assert freeze_monthly_snapshot(db, now=datetime(2026, 12, 1, tzinfo=UTC)) is None
        assert db.scalars(select(PropickSnapshot)).all() == []


def test_stale_entry_prices_do_not_burn_the_month(monkeypatch):
    """Precios de entrada de hace 65 dias (visto en prod): no congela."""
    import app.services.propicks_snapshot_service as svc
    from app.services.propicks_funnel_service import FunnelResult

    with _db() as db:
        cs = [_company(f"ST{i}") for i in range(3)]
        db.add_all(cs)
        db.flush()
        for c in cs:
            db.add(MarketPrice(company_id=c.id, date=date(2026, 9, 27), close=Decimal("10"), volume=10))
        ids = [c.id for c in cs]
        db.commit()

        def fake_funnel(db, *, top_n=100):
            return [FunnelResult(company_id=i, passed=True, score=50.0) for i in ids], {
                "universe_size": 10,
                "passed_count": 3,
                "params": {},
            }

        monkeypatch.setattr(svc, "run_funnel", fake_funnel)
        # 2026-12-01: precio de 65 dias. Cobertura de precio 100%, frescura 0%.
        assert freeze_monthly_snapshot(db, now=datetime(2026, 12, 1, tzinfo=UTC)) is None
        assert db.scalars(select(PropickSnapshot)).all() == []
