"""Count rows only where the company/date uniqueness invariant guarantees parity."""
import os
import random
from datetime import date, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

from app.models import Company, MarketPrice
from app.services import market_change as mc
from tests.test_market_change_latest_by_index import _capture, _close, _company


@pytest.fixture
def db():
    url = os.environ.get('COMMON_SESSIONS_TEST_PG_URL')
    raw = create_engine(url or 'sqlite:///:memory:')
    schema = 'sessions_test_' + uuid4().hex
    if url:
        with raw.begin() as conn:
            conn.execute(CreateSchema(schema))
        engine = raw.execution_options(schema_translate_map={None: schema})
    else:
        engine = raw
    try:
        Company.__table__.create(engine)
        MarketPrice.__table__.create(engine)
        with Session(engine) as session:
            yield session
    finally:
        if url:
            with raw.begin() as conn:
                conn.execute(DropSchema(schema, cascade=True))
        raw.dispose()


def old_sessions(db):
    rows = db.execute(select(MarketPrice.date, func.count(func.distinct(MarketPrice.company_id)))
        .where(MarketPrice.source.in_(mc.OFFICIAL_CLOSE_SOURCES), MarketPrice.date <= date.today())
        .group_by(MarketPrice.date).order_by(MarketPrice.date.desc()).limit(30)).all()
    days = [(day, n) for day, n in rows if day.weekday() < 5][:10]
    if not days:
        return None, None
    counts = sorted(n for _, n in days)
    mid = len(counts) // 2
    median = counts[mid] if len(counts) % 2 else (counts[mid-1] + counts[mid]) / 2
    result = [day for day, n in days if n >= median/2]
    return (result[0] if result else None, result[1] if len(result) > 1 else None)


@pytest.mark.parametrize('seed', range(10))
def test_row_count_matches_old_distinct_with_gaps_sources_weekends_future(db, seed):
    rng = random.Random(seed)
    companies = [_company(db, f'C{i}') for i in range(12)]
    for offset in range(-5, 70):
        for company in companies:
            if rng.random() < 0.6:
                _close(db, company, date.today()-timedelta(days=offset), '100',
                       'yfinance' if rng.random() < 0.7 else 'finnhub')
    db.commit()
    assert mc.common_sessions(db) == old_sessions(db)
    with _capture(db) as sql:
        mc._compute_common_sessions(db)
    assert len(sql) == 1
    assert 'count(*)' in sql[0].lower()
    assert 'distinct' not in sql[0].lower()


def test_count_relies_on_enforced_unique_company_date(db):
    company = _company(db, 'UNIQUE')
    _close(db, company, date.today(), '100')
    db.commit()
    # A second source cannot introduce another company count on the same date.
    _close(db, company, date.today(), '101', 'finnhub')
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()
    assert not MarketPrice.__table__.c.company_id.nullable
    assert not MarketPrice.__table__.c.date.nullable


def _seed_two_sessions(db):
    company = _company(db, 'CACHED')
    d = date.today()
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    prev = d - timedelta(days=1)
    while prev.weekday() >= 5:
        prev -= timedelta(days=1)
    _close(db, company, d, '100')
    _close(db, company, prev, '99')
    db.commit()
    return d, prev, company


def test_common_sessions_cached_until_prices_written(db):
    from app.services import movers_cache
    d, prev, company = _seed_two_sessions(db)
    with _capture(db) as first:
        assert mc.common_sessions(db) == (d, prev)
    with _capture(db) as second:
        assert mc.common_sessions(db) == (d, prev)
    assert len(first) == 1
    assert second == []  # segunda llamada: sin SQL
    movers_cache.invalidate()
    with _capture(db) as third:
        assert mc.common_sessions(db) == (d, prev)
    assert len(third) == 1


def test_common_sessions_cache_key_changes_with_the_day(db, monkeypatch):
    d, prev, _ = _seed_two_sessions(db)
    mc.common_sessions(db)

    class _Tomorrow(date):
        @classmethod
        def today(cls):
            return date.today() + timedelta(days=1)

    monkeypatch.setattr(mc, 'date', _Tomorrow)
    with _capture(db) as sql:
        mc.common_sessions(db)
    assert len(sql) == 1


def test_common_sessions_ttl_expires(db, monkeypatch):
    from app.services import movers_cache
    _seed_two_sessions(db)
    mc.common_sessions(db)
    now = movers_cache.time.monotonic()
    monkeypatch.setattr(movers_cache.time, 'monotonic', lambda: now + mc.COMMON_SESSIONS_STALE_MAX_SECONDS + 1)
    with _capture(db) as sql:
        mc.common_sessions(db)
    assert len(sql) == 1
    assert mc.COMMON_SESSIONS_TTL_SECONDS > movers_cache.TTL_SECONDS


def test_common_sessions_error_is_not_cached(db, monkeypatch):
    _seed_two_sessions(db)
    calls = {'n': 0}
    real = mc._compute_common_sessions

    def flaky(session):
        calls['n'] += 1
        if calls['n'] == 1:
            raise RuntimeError('db down')
        return real(session)

    monkeypatch.setattr(mc, '_compute_common_sessions', flaky)
    with pytest.raises(RuntimeError):
        mc.common_sessions(db)
    assert mc.common_sessions(db)[0] is not None


def test_common_sessions_inside_a_cached_compute_does_not_deadlock(db):
    """compute_session_changes (cacheada) llama a common_sessions (cacheada):
    no pueden compartir un Lock no reentrante."""
    import threading
    import time

    from app.services import movers_cache
    _seed_two_sessions(db)
    movers_cache._compute_lock.acquire()  # como dentro de get_or_compute*
    # Red de seguridad: si hubiera regresion, el Timer libera el lock a los 3 s.
    timer = threading.Timer(3, lambda: movers_cache._compute_lock.release())
    timer.start()
    started = time.monotonic()
    try:
        result = mc.common_sessions(db)
        elapsed = time.monotonic() - started
    finally:
        if timer.is_alive():
            timer.cancel()
            movers_cache._compute_lock.release()
    assert result[0] is not None
    assert elapsed < 2


def test_common_sessions_serves_stale_and_refreshes_in_own_session(db, monkeypatch):
    """Tras el TTL (sin escrituras) devuelve el valor viejo sin consulta bloqueante
    y el refresco en segundo plano abre SU sesion (SessionLocal), no la de la peticion."""
    import time as _time

    from app.core import database
    from app.services import movers_cache
    _seed_two_sessions(db)
    first = mc.common_sessions(db)
    opened = []

    class FakeSessionLocal:
        def __call__(self):
            opened.append(1)
            return db

    monkeypatch.setattr(database, 'SessionLocal', FakeSessionLocal())
    now = movers_cache.time.monotonic()
    monkeypatch.setattr(movers_cache.time, 'monotonic', lambda: now + mc.COMMON_SESSIONS_TTL_SECONDS + 1)
    with _capture(db) as sql:
        assert mc.common_sessions(db) == first
    assert sql == []
    for _ in range(200):
        if not movers_cache._refreshing:
            break
        _time.sleep(0.01)
    assert opened == [1]
