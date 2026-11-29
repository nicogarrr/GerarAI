"""F2: ingesta de precios ProPicks + momentum (yahoo symbol, upsert, metricas)."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import (
    CalculatedMetric,
    Company,
    MarketPrice,
    ProPickCandidate,
    ProPickRun,
    Tenant,
)
from app.services.propicks_price_service import (
    PriceBar,
    momentum_from_series,
    refresh_propicks_prices,
    upsert_prices,
    yahoo_symbol,
)


def _company(ticker: str, currency: str = "USD") -> Company:
    return Company(
        ticker=ticker,
        name=f"{ticker} Co",
        exchange="NASDAQ",
        currency=currency,
        sector="Industrials",
        industry="Test",
        company_type="standard",
        valuation_model="standard_dcf",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )


def _db() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    tenant = Tenant(external_id="prices-test", name="Prices test")
    db.add(tenant)
    db.flush()
    db.info["tenant_id"] = tenant.id
    return db


def _series(days: int, start: str = "100") -> list[tuple[date, Decimal]]:
    base = date(2026, 9, 25) - timedelta(days=days)
    price = Decimal(start)
    out = []
    for i in range(days + 1):
        out.append((base + timedelta(days=i), price))
        price = price + Decimal("1")
    return out


def _fake_fetcher(symbols, *, period="1y"):
    bars = {}
    for symbol in symbols:
        bars[symbol] = [
            PriceBar(day=d, close=p, adj_close=p, volume=1000) for d, p in _series(400)
        ]
    return bars


def test_yahoo_symbol_mapea_bolsa_o_devuelve_none_honesto():
    # Bolsa mapeada: sufijo del listado real.
    assert yahoo_symbol(_company("TEF", currency="EUR")) is None  # NASDAQ+EUR: incoherente, sin símbolo
    assert yahoo_symbol(_company("AAPL", currency="USD")) == "AAPL"


def test_momentum_6m_and_12m():
    series = _series(400)
    mom6 = momentum_from_series(series, 182)
    mom12 = momentum_from_series(series, 365)
    assert mom6 is not None and mom6 > 0
    assert mom12 is not None and mom12 > mom6  # serie creciente: 12m > 6m
    # Esperado 6m: ultimo 500, hace 182 dias 318
    expected = (Decimal(500) - Decimal(318)) / Decimal(318)
    assert abs(mom6 - expected) < Decimal("0.001")


def test_momentum_honest_without_data():
    assert momentum_from_series([], 126) is None
    assert momentum_from_series(_series(30), 126) is None  # punto pasado demasiado lejos


def test_upsert_idempotent():
    with _db() as db:
        company = _company("IDEM")
        db.add(company)
        db.flush()
        bars = [PriceBar(day=date(2026, 9, 24), close=Decimal("10"), adj_close=Decimal("9.5"), volume=100)]
        assert upsert_prices(db, company, bars) == 1
        bars2 = [PriceBar(day=date(2026, 9, 24), close=Decimal("11"), adj_close=Decimal("10.5"), volume=200)]
        assert upsert_prices(db, company, bars2) == 1
        db.commit()
        rows = db.scalars(select(MarketPrice).where(MarketPrice.company_id == company.id)).all()
        assert len(rows) == 1
        assert rows[0].close == Decimal("11")
        assert rows[0].source == "yfinance"


def test_refresh_writes_metrics_only_with_coverage():
    with _db() as db:
        from datetime import UTC, datetime
        run = ProPickRun(as_of=datetime.now(UTC), status="completed", funnel_version="test",
                         universe_size=1, passed_count=1, top_n=5, duration_ms=1, params={})
        db.add(run)
        company = _company("MOMCO")
        db.add(company)
        db.flush()
        db.add(ProPickCandidate(run_id=run.id, company_id=company.id, passed=True,
                                rank=1, score=90.0, failed_gates=[], metrics={}, coverage={}))
        db.commit()

        result = refresh_propicks_prices(db, top_n=5, fetcher=_fake_fetcher,
                                         as_of=date(2026, 9, 25))
        assert result["status"] == "ok"
        assert result["covered"] == 1
        assert result["bars_written"] == 401
        metrics = db.scalars(
            select(CalculatedMetric).where(CalculatedMetric.company_id == company.id)
        ).all()
        assert {m.metric for m in metrics} == {"momentum_6m", "momentum_12m", "momentum_12_1"}
        assert all(m.value is not None and m.value > 0 for m in metrics)
        assert all("yfinance" in m.formula for m in metrics)


def test_refresh_skips_without_run():
    with _db() as db:
        result = refresh_propicks_prices(db, fetcher=_fake_fetcher)
        assert result["status"] == "skipped"


def test_refresh_cubre_todas_las_aprobadas_no_solo_el_top():
    """Las joyas viven fuera del top rankeado: sin precio fresco de todas las
    aprobadas, find_gems nunca las ve (regresion: pestana de joyas vacia)."""
    with _db() as db:
        from datetime import UTC, datetime

        run = ProPickRun(
            as_of=datetime.now(UTC), status="completed", funnel_version="test",
            universe_size=3, passed_count=3, top_n=1, duration_ms=1, params={},
        )
        db.add(run)
        companies = [_company("RANK1"), _company("GEM1"), _company("GEM2")]
        for company in companies:
            db.add(company)
        db.flush()
        db.add_all(
            [
                ProPickCandidate(run_id=run.id, company_id=companies[0].id, passed=True,
                                 rank=1, score=95.0, failed_gates=[], metrics={}, coverage={}),
                ProPickCandidate(run_id=run.id, company_id=companies[1].id, passed=True,
                                 rank=None, score=70.0, failed_gates=[], metrics={}, coverage={}),
                ProPickCandidate(run_id=run.id, company_id=companies[2].id, passed=True,
                                 rank=None, score=60.0, failed_gates=[], metrics={}, coverage={}),
            ]
        )
        db.commit()

        result = refresh_propicks_prices(
            db, top_n=1, fetcher=_fake_fetcher, as_of=date(2026, 9, 25)
        )
        assert result["status"] == "ok"
        assert result["companies"] == 3
        assert result["covered"] == 3
        assert result["bars_written"] == 3 * 401
        metrics = db.scalars(select(CalculatedMetric)).all()
        assert {m.company_id for m in metrics} == {c.id for c in companies}


def test_fetch_history_descarta_barras_nan(monkeypatch):
    import sys
    import types

    import pandas as pd

    from app.services.propicks_price_service import fetch_history_yfinance

    idx = pd.to_datetime(["2026-10-14", "2026-10-15", "2026-10-16"])
    frame = pd.DataFrame(
        {
            "Close": [10.0, float("nan"), 11.0],
            "Adj Close": [10.0, float("nan"), 11.0],
            "Volume": [100, 0, 200],
        },
        index=idx,
    )
    fake = types.SimpleNamespace(Ticker=lambda s: types.SimpleNamespace(history=lambda **k: frame))
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    out = fetch_history_yfinance(["AAA"], period="1y")
    assert [b.day.isoformat() for b in out["AAA"]] == ["2026-10-14", "2026-10-16"]


def test_upsert_descarta_la_barra_de_hoy_con_sesion_abierta():
    """La foto intradia de hoy no es un cierre: no se escribe a media sesión."""
    company_bar = PriceBar(day=date(2026, 10, 19), close=Decimal("10"), adj_close=Decimal("9.5"), volume=100)
    old_bar = PriceBar(day=date(2026, 10, 16), close=Decimal("9"), adj_close=Decimal("8.5"), volume=100)
    # Lunes 19 oct 2026, 11:00 ET = sesión abierta.
    during = datetime(2026, 10, 19, 15, 0, tzinfo=UTC)
    # Lunes 19 oct 2026, 17:00 ET = sesión cerrada (>16:30 ET).
    after = datetime(2026, 10, 19, 21, 0, tzinfo=UTC)
    with _db() as db:
        company = _company("INTR")
        db.add(company)
        db.flush()
        assert upsert_prices(db, company, [company_bar, old_bar], now=during) == 1
        db.commit()
        rows = db.scalars(select(MarketPrice).where(MarketPrice.company_id == company.id)).all()
        assert [row.date for row in rows] == [date(2026, 10, 16)]
        # Con la sesión cerrada, la barra del día sí es el cierre oficial.
        assert upsert_prices(db, company, [company_bar], now=after) == 1
        db.commit()
        days = {row.date for row in db.scalars(select(MarketPrice).where(MarketPrice.company_id == company.id)).all()}
        assert days == {date(2026, 10, 16), date(2026, 10, 19)}


def test_volume_parser_distinguishes_absent_from_explicit_zero():
    """_volume: None/NaN/basura/negativo -> None (ausente); 0 explicito -> 0."""
    from app.services.propicks_price_service import _volume

    assert _volume(None) is None
    assert _volume(float("nan")) is None
    assert _volume("no-numerico") is None
    assert _volume(-3) is None
    assert _volume(0) == 0
    assert _volume(0.0) == 0
    assert _volume(1_234_567) == 1_234_567


class _FakeInstrument:
    """yfinance.Ticker falso: una sesion con Volume=NaN y otra con Volume=0."""

    def __init__(self, symbol, volumes):
        self._volumes = volumes

    def history(self, **kwargs):
        import pandas as pd

        idx = pd.to_datetime(["2026-10-28", "2026-10-29"])
        return pd.DataFrame(
            {
                "Close": [100.0, 101.0],
                "Adj Close": [100.0, 101.0],
                "Volume": self._volumes,
            },
            index=idx,
        )

    def get_history_metadata(self):
        return {"currency": "USD", "exchangeTimezoneName": "America/New_York"}


def _fetch_with_fake_yf(volumes):
    import sys
    import types

    from app.services import propicks_price_service as svc

    fake = types.ModuleType("yfinance")
    fake.Ticker = lambda symbol: _FakeInstrument(symbol, volumes)
    old = sys.modules.get("yfinance")
    sys.modules["yfinance"] = fake
    try:
        return svc.fetch_history_yfinance(["FAKE"], period="1y")["FAKE"]
    finally:
        if old is not None:
            sys.modules["yfinance"] = old
        else:
            del sys.modules["yfinance"]


def test_fetch_then_upsert_nan_is_null_and_explicit_zero_is_zero():
    """Cadena real parser->upsert: NaN llega como NULL; 0 explicito llega 0."""
    bars = _fetch_with_fake_yf([float("nan"), 0])
    assert bars[0].volume is None and bars[1].volume == 0
    db = _db()
    company = _company("VOL1")
    db.add(company)
    db.commit()
    upsert_prices(db, company, bars, now=datetime(2026, 11, 2, tzinfo=UTC))
    db.commit()
    rows = db.scalars(
        select(MarketPrice).where(MarketPrice.company_id == company.id)
        .order_by(MarketPrice.date)
    ).all()
    assert rows[0].volume is None
    assert rows[1].volume == 0


def test_upsert_absent_volume_does_not_overwrite_real_volume():
    """Un re-sync con volumen ausente (None) NO borra el volumen real."""
    db = _db()
    company = _company("VOL2")
    db.add(company)
    db.commit()
    day = date(2026, 10, 28)
    db.add(MarketPrice(company_id=company.id, date=day, open=100, high=100,
                       low=100, close=100, adj_close=100, volume=5_000_000,
                       quote_currency="USD", source="yfinance"))
    db.commit()
    bar = PriceBar(day=day, close=Decimal("101"), adj_close=Decimal("101"),
                   volume=None, quote_currency="USD")
    written = upsert_prices(db, company, [bar], now=datetime(2026, 10, 30, tzinfo=UTC))
    db.commit()
    row = db.scalar(select(MarketPrice).where(MarketPrice.company_id == company.id))
    assert written == 1
    assert row.close == Decimal("101")
    assert row.volume == 5_000_000


def test_upsert_explicit_zero_overwrites_real_volume():
    """Un 0 EXPLICITO de la fuente si actualiza: es dato, no ausencia."""
    db = _db()
    company = _company("VOL3")
    db.add(company)
    db.commit()
    day = date(2026, 10, 28)
    db.add(MarketPrice(company_id=company.id, date=day, open=100, high=100,
                       low=100, close=100, adj_close=100, volume=5_000_000,
                       quote_currency="USD", source="yfinance"))
    db.commit()
    bar = PriceBar(day=day, close=Decimal("101"), adj_close=Decimal("101"),
                   volume=0, quote_currency="USD")
    upsert_prices(db, company, [bar], now=datetime(2026, 10, 30, tzinfo=UTC))
    db.commit()
    row = db.scalar(select(MarketPrice).where(MarketPrice.company_id == company.id))
    assert row.volume == 0


def test_upsert_pg_on_conflict_coalesces_volume():
    """Contrato Postgres: el ON CONFLICT lleva coalesce(excluded, actual).

    Sin bind PG se ejecuta contra un stub con dialecto postgresql y se
    compila la sentencia capturada con su dialecto real.
    """
    from sqlalchemy.dialects import postgresql

    class _Bind:
        class dialect:
            name = "postgresql"

    class _Db:
        bind = _Bind()
        executed = None
        info: dict = {}

        def execute(self, stmt):
            _Db.executed = stmt

    from app.services.propicks_price_service import PriceBar as _PB
    from app.services.propicks_price_service import upsert_prices as _up

    company = _company("VOL4")
    bar = _PB(day=date(2026, 10, 28), close=Decimal("101"),
              adj_close=Decimal("101"), volume=None, quote_currency="USD")
    written = _up(_Db(), company, [bar], now=datetime(2026, 10, 30, tzinfo=UTC))
    assert written == 1
    compiled = str(_Db.executed.compile(dialect=postgresql.dialect()))
    assert "ON CONFLICT" in compiled.upper()
    assert "coalesce" in compiled.lower()


def _bars(*prices: str) -> list[PriceBar]:
    base = date(2026, 9, 20)
    return [
        PriceBar(
            day=base + timedelta(days=i),
            close=Decimal(p),
            adj_close=Decimal(p),
            volume=100,
        )
        for i, p in enumerate(prices)
    ]


def _stored_days(db, company):
    return {
        row.date: row.adj_close
        for row in db.scalars(
            select(MarketPrice).where(MarketPrice.company_id == company.id)
        ).all()
    }


def test_upsert_descarta_tick_ida_y_vuelta():
    """100 -> 0.001 -> 100.5: la barra interior es un tick malo (ratio >= 6x
    en ambas piernas) y no se persiste. Caso real: UBS 2026-09-25."""
    with _db() as db:
        company = _company("TICK")
        db.add(company)
        db.flush()
        bars = _bars("100", "0.001", "100.5")
        assert upsert_prices(db, company, bars) == 2
        db.commit()
        stored = _stored_days(db, company)
        assert list(stored.values()) == [Decimal("100"), Decimal("100.5")]


def test_upsert_conserva_crash_real_que_se_mantiene():
    """100 -> 1 -> 1.01: caida >= 6x pero SIN vuelta. Es dato (un crash real
    se queda bajo); la guarda nunca borra un movimiento sostenido."""
    with _db() as db:
        company = _company("CRSH")
        db.add(company)
        db.flush()
        bars = _bars("100", "1", "1.01")
        assert upsert_prices(db, company, bars) == 3
        db.commit()
        assert len(_stored_days(db, company)) == 3


def test_upsert_conserva_spike_real_que_se_mantiene():
    """10 -> 100 -> 101: subida >= 6x sostenida (p.ej. split inverso real
    reflejado por la fuente). Se conserva."""
    with _db() as db:
        company = _company("SPIK")
        db.add(company)
        db.flush()
        bars = _bars("10", "100", "101")
        assert upsert_prices(db, company, bars) == 3
        db.commit()
        assert len(_stored_days(db, company)) == 3


def test_upsert_conserva_extremos_sin_contexto():
    """Con menos de 3 barras no hay ida-y-vuelta demostrable: se conserva
    todo (la guarda nunca inventa contexto)."""
    with _db() as db:
        company = _company("EDGE")
        db.add(company)
        db.flush()
        bars = _bars("100", "0.001")
        assert upsert_prices(db, company, bars) == 2
        db.commit()
        assert len(_stored_days(db, company)) == 2


def test_upsert_conserva_caida_sostenida_escalonada():
    """100 -> 10 -> 1: cada pierna es >= 6x pero van en la MISMA direccion
    (no hay reversion). Es una caida sostenida y la barra intermedia se
    conserva."""
    with _db() as db:
        company = _company("STEP")
        db.add(company)
        db.flush()
        bars = _bars("100", "10", "1")
        assert upsert_prices(db, company, bars) == 3
        db.commit()
        assert len(_stored_days(db, company)) == 3


def test_upsert_conserva_subida_sostenida_escalonada():
    """1 -> 10 -> 100: misma direccion en ambas piernas, sin reversion."""
    with _db() as db:
        company = _company("STUP")
        db.add(company)
        db.flush()
        bars = _bars("1", "10", "100")
        assert upsert_prices(db, company, bars) == 3
        db.commit()
        assert len(_stored_days(db, company)) == 3


def test_upsert_descarta_pico_ida_y_vuelta_al_alza():
    """100 -> 1000 -> 101: spike al alza que revierte; se descarta."""
    with _db() as db:
        company = _company("SPKR")
        db.add(company)
        db.flush()
        bars = _bars("100", "1000", "101")
        assert upsert_prices(db, company, bars) == 2
        db.commit()
        assert list(_stored_days(db, company).values()) == [Decimal("100"), Decimal("101")]


def _stored_values(db, company):
    return list(_stored_days(db, company).values())


def test_upsert_descarta_dos_ticks_consecutivos():
    """100 -> 0.001 -> 0.001 -> 100: racha de 2 ticks que vuelve al origen."""
    with _db() as db:
        company = _company("TWO2")
        db.add(company)
        db.flush()
        assert upsert_prices(db, company, _bars("100", "0.001", "0.001", "100")) == 2
        db.commit()
        assert _stored_values(db, company) == [Decimal("100"), Decimal("100")]


def test_upsert_descarta_racha_maxima_de_tres_ticks():
    with _db() as db:
        company = _company("TRI3")
        db.add(company)
        db.flush()
        assert upsert_prices(db, company, _bars("100", "1", "1", "1", "99")) == 2
        db.commit()
        assert _stored_values(db, company) == [Decimal("100"), Decimal("99")]


def test_upsert_conserva_racha_de_cuatro_barras():
    """Una vuelta que tarda 4 barras ya no se distingue de un movimiento real."""
    with _db() as db:
        company = _company("QUA4")
        db.add(company)
        db.flush()
        assert upsert_prices(db, company, _bars("100", "1", "1", "1", "1", "99")) == 6
        db.commit()
        assert len(_stored_days(db, company)) == 6


def test_upsert_conserva_recuperacion_parcial_lejos_del_origen():
    """100 -> 1 -> 7: 7 sigue a 14x del origen; el 1 se conserva."""
    with _db() as db:
        company = _company("PART")
        db.add(company)
        db.flush()
        assert upsert_prices(db, company, _bars("100", "1", "7")) == 3
        db.commit()
        assert len(_stored_days(db, company)) == 3


def test_upsert_descarta_recuperacion_cerca_del_origen():
    """100 -> 1 -> 50: vuelve a 2x del origen (< 6x); el 1 es un tick."""
    with _db() as db:
        company = _company("NEAR")
        db.add(company)
        db.flush()
        assert upsert_prices(db, company, _bars("100", "1", "50")) == 2
        db.commit()
        assert _stored_values(db, company) == [Decimal("100"), Decimal("50")]


def test_upsert_conserva_racha_que_cambia_de_lado():
    """100 -> 0.001 -> 1000 -> 100: no es una racha coherente; se conserva."""
    with _db() as db:
        company = _company("SIDE")
        db.add(company)
        db.flush()
        assert upsert_prices(db, company, _bars("100", "0.001", "1000", "100")) == 4
        db.commit()
        assert len(_stored_days(db, company)) == 4


def test_upsert_barra_futura_descartada_no_actua_como_vuelta_del_tick():
    """26-nov=100, 27-nov=1, 30-nov=100 con now=29-nov: la barra del 30 no es
    admisible (futura) y no puede servir de «vuelta». El 27 sin vuelta valida
    es dato y no se borra."""
    with _db() as db:
        company = _company("FUTR")
        db.add(company)
        db.flush()
        bars = [
            PriceBar(day=date(2026, 11, d), close=Decimal(p), adj_close=Decimal(p), volume=100)
            for d, p in ((26, "100"), (27, "1"), (30, "100"))
        ]
        now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
        assert upsert_prices(db, company, bars, now=now) == 2
        db.commit()
        assert _stored_values(db, company) == [Decimal("100"), Decimal("1")]
