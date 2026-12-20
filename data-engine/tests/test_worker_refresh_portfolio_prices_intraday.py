"""refresh_portfolio_prices_intraday con sesion SQLite real: skip sin
posiciones, refresco de las empresas en cartera (dedup por id, orden por
ticker), lease held, sesion cerrada si el lease lanza, y payload de
error con lease liberado."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import app.services.market_refresh_service as mrs
from app.models.entities import AlertRule, Base, Company, Position, WatchItem
from app.workers import dramatiq_app as worker


@pytest.fixture()
def env(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    db.info["tenant_id"] = 1
    monkeypatch.setattr(worker, "_session", lambda tenant, user: db)
    monkeypatch.setattr(db, "close", lambda: None)
    e = SimpleNamespace(db=db, released=[], refreshed=None,
                        result={"status": "ok", "updated": 2})
    monkeypatch.setattr(worker, "_lease_redis_url", lambda: None)
    monkeypatch.setattr(worker, "acquire_job_lease", lambda key, **kw: "LEASE")
    monkeypatch.setattr(worker, "release_job_lease",
                        lambda key, lease, **kw: e.released.append((key, lease)))
    monkeypatch.setattr(mrs, "YahooIntradayPriceProvider", lambda: SimpleNamespace())

    class FakeRefresh:
        def __init__(self, price_provider=None):
            pass

        async def refresh(self, db_, companies=None):
            e.refreshed = [c.ticker for c in companies]
            if isinstance(e.result, Exception):
                raise e.result
            return e.result

    monkeypatch.setattr(mrs, "MarketRefreshService", FakeRefresh)
    # El actor importa ambos dentro de la funcion.
    import app.workers.dramatiq_app as w

    monkeypatch.setattr(w, "MarketRefreshService", FakeRefresh, raising=False)
    monkeypatch.setattr(w, "YahooIntradayPriceProvider",
                        lambda: SimpleNamespace(), raising=False)
    return e


def _company(db, ticker):
    c = Company(ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD",
                sector="T", industry="T", company_type="holding",
                valuation_model="unassigned", special_sources=[], special_risks=[],
                factor_tags=[])
    db.add(c)
    db.flush()  # id disponible para las posiciones
    return c


def test_sin_posiciones_skips(env):
    out = worker.refresh_portfolio_prices_intraday.fn(tenant_id=1, user_id="u")
    assert out["status"] == "skipped" and out["reason"] == "no_tracked_companies"
    assert env.refreshed is None and env.released  # lease liberado en skip


def test_refresca_las_empresas_en_cartera_ordenadas(env):
    a = _company(env.db, "ACME")
    b = _company(env.db, "BETA")
    _company(env.db, "FUERA")  # sin posicion ni watchlist: no se refresca
    w = _company(env.db, "WATCH")
    env.db.add(WatchItem(tenant_id=1, symbol="WATCH"))
    env.db.add(Position(tenant_id=1, company_id=b.id, quantity=1))
    env.db.add(Position(tenant_id=1, company_id=a.id, quantity=1))
    env.db.add(Position(tenant_id=1, company_id=a.id, quantity=2))  # duplicada: dedup
    env.db.commit()
    out = worker.refresh_portfolio_prices_intraday.fn(tenant_id=1, user_id="u")
    assert out["status"] == "ok" and out["updated"] == 2
    assert env.refreshed == ["ACME", "BETA", "WATCH"]


@pytest.mark.parametrize(("month", "day", "hour", "expected"), [
    (7, 14, 7, ["SAN.MC", "VOD.L"]),
    (12, 14, 7, None),
    (12, 14, 8, ["SAN.MC", "VOD.L"]),
    (12, 25, 10, None),
    (12, 14, 13, None),
])
def test_european_morning_respects_listing_calendar(env, monkeypatch, month, day, hour, expected):
    now = datetime(2026, month, day, hour, 15, tzinfo=UTC)
    monkeypatch.setattr(worker, "datetime", SimpleNamespace(now=lambda tz: now))
    for symbol in ["SAN.MC", "VOD.L", "MSFT"]:
        company = _company(env.db, symbol)
        env.db.add(Position(tenant_id=1, company_id=company.id, quantity=1))
    env.db.commit()
    result = worker.refresh_portfolio_prices_intraday.fn(tenant_id=1, user_id="u", european_morning=True)
    assert result["status"] == ("ok" if expected else "skipped")
    assert result["actor"] == "refresh_portfolio_prices_intraday"
    if expected is None:
        expected_reason = "outside_morning_window" if hour >= 13 else "no_open_european_listings"
        assert result["reason"] == expected_reason
    assert env.refreshed == expected
    assert env.released


def test_coalesce_key_distinguishes_european_morning_flag(monkeypatch):
    stored_keys = []

    class FakeRedis:
        def __init__(self):
            self.store = {}

        def set(self, key, value, nx=False, ex=None):
            if nx and key in self.store:
                return None
            self.store[key] = value
            stored_keys.append(key)
            return True

        def delete(self, key):
            self.store.pop(key, None)

        def eval(self, *args):
            return 1

    client = FakeRedis()
    monkeypatch.setattr(worker, "_redis_client", lambda: client)

    policy = worker._COALESCE_POLICIES["refresh_portfolio_prices_intraday"]
    assert policy["key_parts"] == ("tenant_id", "european_morning")

    sent = []
    fake_actor = SimpleNamespace(
        actor_name="refresh_portfolio_prices_intraday",
        send=lambda *a, **kw: sent.append((a, kw)) or SimpleNamespace(message_id=f"m{len(sent)}"),
    )
    assert worker.coalesced_send(fake_actor, 1, "u", european_morning=True) is not None
    # Un segundo envio con european_morning=True se suprime por copia en vuelo.
    assert worker.coalesced_send(fake_actor, 1, "u", european_morning=True) is None
    # El barrido completo (european_morning=False o por defecto) NO se suprime.
    assert worker.coalesced_send(fake_actor, 1, "u", european_morning=False) is not None
    assert len(sent) == 2
    assert any(k.endswith(":1:True") for k in client.store)
    assert any(k.endswith(":1:False") for k in client.store)


def test_lease_en_curso_skips(env, monkeypatch):
    monkeypatch.setattr(worker, "acquire_job_lease", lambda key, **kw: None)
    out = worker.refresh_portfolio_prices_intraday.fn(tenant_id=1, user_id="u")
    assert out["reason"] == "lease_held"


def test_lease_que_lanza_cierra_la_sesion(env, monkeypatch):
    cerrada = []
    monkeypatch.setattr(env.db, "close", lambda: cerrada.append(1))
    monkeypatch.setattr(worker, "acquire_job_lease",
                        lambda key, **kw: (_ for _ in ()).throw(RuntimeError("redis caido")))
    with pytest.raises(RuntimeError):
        worker.refresh_portfolio_prices_intraday.fn(tenant_id=1, user_id="u")
    assert cerrada == [1]  # la sesion no queda abierta


def test_error_del_servicio_rollback_y_lease_liberado(env):
    a = _company(env.db, "ACME")
    env.db.add(Position(tenant_id=1, company_id=a.id, quantity=1))
    env.db.commit()
    env.result = RuntimeError("yahoo caido")
    out = worker.refresh_portfolio_prices_intraday.fn(tenant_id=1, user_id="u")
    assert out["status"] == "error"
    assert out["actor"] == "refresh_portfolio_prices_intraday"
    assert env.released


def test_refresca_empresa_solo_con_alerta_activa(env):
    # Sin cartera ni watchlist: antes su spot de hoy dependia solo del
    # refresco horario FMP/Finnhub y la regla evaluaba el cierre de ayer
    # durante toda la sesion. Entra en el carril intradia de 15 min.
    a = _company(env.db, "ALRT")
    _company(env.db, "FUERA")
    env.db.add(AlertRule(
        tenant_id=1, company_id=a.id, name="ALRT: price_change > 5",
        rule_type="price_change", condition={"operator": ">", "value": 5},
        target={"kind": "price_change_percent"}, active=True,
    ))
    env.db.commit()
    out = worker.refresh_portfolio_prices_intraday.fn(tenant_id=1, user_id="u")
    assert out["status"] == "ok"
    assert env.refreshed == ["ALRT"]
