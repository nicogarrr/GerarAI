"""Cache Redis del monitor de watchlist (lote por tenant y dia).

Fallo medido en navegador con sesion (2026-12-16): con 47 empresas el
monitor no respondia dentro del tope del front y valor justo, periodos,
rango y resultados salian N/D para toda la lista. El backend recalculaba
el lote entero en cada carga sin cache: el cliente abortaba, el calculo
se tiraba y la siguiente carga repetia el mismo trabajo hasta el mismo
timeout.

Invariantes:
1. Miss -> calcula y guarda con TTL corto; hit -> NO recalcula (cero SQL).
2. El mismo conjunto en otro orden comparte cache (lote ordenado).
3. Otro tenant recalcula: el valor justo de tesis es por tenant y nunca
   se comparte clave.
4. Sin tenant conocido no se cachea (fail-open, nunca clave compartida).
5. Redis caido es fail-open: calcula y no propaga la excepcion.
"""
from datetime import date, timedelta

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

import app.core.cache as core_cache
from app.api.routes import watchlist
from app.models import Company, MarketPrice
from app.models.entities import Base


class FakeRedis:
    def __init__(self, raises=False):
        self.store = {}
        self.ttls = {}
        self.raises = raises

    def get(self, key):
        if self.raises:
            raise ConnectionError("redis caido")
        value = self.store.get(key)
        return value.encode() if isinstance(value, str) else value

    def set(self, key, value, ex=None):
        if self.raises:
            raise ConnectionError("redis caido")
        self.store[key] = value
        self.ttls[key] = ex
        return True


def _session(tenant_id=None):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    if tenant_id is not None:
        db.info["tenant_id"] = tenant_id
    today = date.today()
    for ticker in ("CACHEA", "CACHEB"):
        company = Company(
            ticker=ticker, name=ticker, exchange="NYSE", currency="USD",
            company_type="listed", valuation_model="dcf",
        )
        db.add(company)
        db.flush()
        db.add(MarketPrice(company_id=company.id, date=today - timedelta(days=1), close=100))
    db.commit()
    return engine, db


def _counting(engine):
    statements = []
    event.listen(engine, "before_cursor_execute", lambda *a: statements.append(a[2]))
    return statements


def test_miss_calcula_y_hit_no_recalcula(monkeypatch):
    client = FakeRedis()
    monkeypatch.setattr(core_cache, "_redis_client", lambda: client)
    engine, db = _session(tenant_id=1)
    try:
        statements = _counting(engine)
        first = watchlist.watchlist_monitor(tickers="CACHEA,CACHEB", db=db)
        assert first["items"]["CACHEA"]["last_close"] == 100
        assert statements, "el miss calcula contra la base"
        assert len(client.store) == 1
        assert list(client.ttls.values()) == [watchlist.WATCHLIST_MONITOR_CACHE_TTL]

        statements.clear()
        # Mismo conjunto en otro orden: misma lectura, misma cache.
        second = watchlist.watchlist_monitor(tickers="CACHEB,CACHEA", db=db)
        assert second == first
        assert statements == [], "el hit no debe tocar la base"
    finally:
        db.close()


def test_otro_tenant_recalcula_y_no_comparte_clave(monkeypatch):
    client = FakeRedis()
    monkeypatch.setattr(core_cache, "_redis_client", lambda: client)
    engine, db = _session(tenant_id=1)
    try:
        watchlist.watchlist_monitor(tickers="CACHEA", db=db)
        assert len(client.store) == 1
        db.info["tenant_id"] = 2
        statements = _counting(engine)
        watchlist.watchlist_monitor(tickers="CACHEA", db=db)
        assert statements, "otro tenant no puede leer la cache del primero"
        assert len(client.store) == 2
    finally:
        db.close()


def test_sin_tenant_no_se_cachea(monkeypatch):
    client = FakeRedis()
    monkeypatch.setattr(core_cache, "_redis_client", lambda: client)
    _engine, db = _session(tenant_id=None)
    try:
        out = watchlist.watchlist_monitor(tickers="CACHEA", db=db)
        assert out["items"]["CACHEA"]["last_close"] == 100
        assert client.store == {}
    finally:
        db.close()


def test_redis_caido_es_fail_open(monkeypatch):
    monkeypatch.setattr(core_cache, "_redis_client", lambda: FakeRedis(raises=True))
    _engine, db = _session(tenant_id=1)
    try:
        out = watchlist.watchlist_monitor(tickers="CACHEA", db=db)
        assert out["items"]["CACHEA"]["last_close"] == 100
        out2 = watchlist.watchlist_monitor(tickers="CACHEA", db=db)
        assert out2["items"]["CACHEA"]["last_close"] == 100
    finally:
        db.close()


def test_earnings_failure_does_not_freeze_partial_monitor_in_redis(monkeypatch):
    client = FakeRedis()
    monkeypatch.setattr(core_cache, "_redis_client", lambda: client)
    _engine, db = _session(tenant_id=1)
    try:
        # Keep a real SQLAlchemy Session and inject a single transient failure
        # only for this optional query. The same route/lote then sees recovery.
        from sqlalchemy.exc import SQLAlchemyError

        execute = db.execute
        earnings_reads = 0

        def execute_with_transient_failure(statement, *args, **kwargs):
            nonlocal earnings_reads
            if "FROM earnings_dates" in str(statement):
                earnings_reads += 1
                if earnings_reads == 1:
                    raise SQLAlchemyError("earnings temporarily unavailable")
            return execute(statement, *args, **kwargs)

        monkeypatch.setattr(db, "execute", execute_with_transient_failure)
        first = watchlist.watchlist_monitor(tickers="CACHEA", db=db)
        assert first["earnings_status"] == "unavailable"
        assert first["items"]["CACHEA"]["last_close"] == 100
        assert client.store == {}

        recovered = watchlist.watchlist_monitor(tickers="CACHEA", db=db)
        assert recovered["earnings_status"] == "stored"
        assert len(client.store) == 1
        assert watchlist.watchlist_monitor(tickers="CACHEA", db=db) == recovered
        assert earnings_reads == 2  # Partial misses; the healthy retry is cached.
    finally:
        db.close()
