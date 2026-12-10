from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.entities import Base, MarketObservation
from app.services.market_regime_quant import filtered_hmm, paired_beta, top_ten_concentration
from app.services.market_snapshot_service import build_snapshot


def test_beta_requires_paired_sessions_and_ignores_missing_closes():
    start = date(2026, 1, 5)
    days = [start + timedelta(days=i) for i in range(253)]
    market = {day: 100 * 1.001**i for i, day in enumerate(days)}
    asset = {day: 80 * 1.002**i for i, day in enumerate(days)}
    assert paired_beta(asset, market, 63)["status"] == "disponible"
    assert paired_beta(asset, market, 252)["status"] == "disponible"
    asset.pop(days[-3])
    assert paired_beta(asset, market, 252)["status"] == "sin datos"
    assert paired_beta({}, market, 63)["status"] == "sin datos"


def test_beta_ignores_extreme_closes_and_never_reports_nan():
    start = date(2026, 1, 5)
    # 255 dias: el cierre extremo contamina sus dos pares adyacentes y aun
    # quedan 252 sesiones validas.
    days = [start + timedelta(days=i) for i in range(255)]
    market = {day: 100 * (1.001 if i % 2 else 0.999) ** i for i, day in enumerate(days)}
    asset = {day: 80 * 1.002**i for i, day in enumerate(days)}
    # Un cierre extremo (1e-300 -> 1e308) desborda el retorno a infinito: no
    # es una sesion valida y no puede contaminar la beta con NaN.
    asset[days[-3]] = 1e-300
    asset[days[-2]] = 1e308
    out = paired_beta(asset, market, 252)
    assert out["status"] == "disponible"
    assert out["beta"] == out["beta"]
    # Sin otras sesiones validas no se inventa una beta.
    extreme = {day: (1e-300 if i % 2 else 1e308) for i, day in enumerate(days)}
    assert paired_beta(extreme, market, 252)["status"] == "sin datos"


def test_top_ten_never_reports_nan_fraction_with_extreme_caps():
    day = date(2026, 9, 25)
    constituents = {f"T{i}" for i in range(11)}
    # Capitalizaciones finitas pero enormes: la suma desborda a infinito y la
    # fraccion no es computable; sale como 'sin datos', nunca NaN ni 0.
    caps = dict.fromkeys(constituents, (1.5e308, "vendor citation", day))
    out = top_ten_concentration(constituents, caps, day)
    assert out["status"] == "sin datos"


def test_top_ten_needs_complete_same_day_caps():
    day = date(2026, 9, 25)
    constituents = {f"T{i}" for i in range(11)}
    caps = {symbol: (float(i + 1), "vendor citation", day) for i, symbol in enumerate(sorted(constituents))}
    assert top_ten_concentration(constituents, caps, day)["status"] == "disponible"
    caps.pop("T0")
    assert top_ten_concentration(constituents, caps, day)["status"] == "sin datos"


def test_hmm_no_future_lookahead_and_snapshot_exposes_probability():
    pytest.importorskip("hmmlearn")
    start = date(2026, 1, 1)
    points = [(start + timedelta(days=i), 15 + (i % 9) / 3 + (i % 4) / 5,
               3 + (i % 7) / 9 + (i % 5) / 4) for i in range(130)]
    baseline = filtered_hmm(points)
    assert baseline["status"] == "disponible"
    assert baseline["trained_through"] == points[-2][0].isoformat()
    future = points + [(points[-1][0] + timedelta(days=1), 100, 100)]
    assert filtered_hmm(future[:-1])["probabilities"] == baseline["probabilities"]
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with sessionmaker(engine)() as db:
        generated = datetime(2026, 9, 25, tzinfo=UTC)
        for day, vix, spread in points:
            for key, value in (("vix_us", vix), ("high_yield_spread_us", spread)):
                db.add(MarketObservation(metric_key=key, geography="US", observation_date=day,
                    value=Decimal(str(value)), unit="index", source="FRED", source_url="https://fred.stlouisfed.org/",
                    fetched_at=generated, vintage="initial", status="observed"))
        db.commit()
        snap = build_snapshot(db, points[-1][0], generated)
        assert snap.probabilities == baseline["probabilities"]
        assert snap.metrics["hmm"]["status"] == "disponible"


def test_fresh_fred_backfill_produces_regime_snapshot(monkeypatch):
    import asyncio

    from app.services.market_observation_service import FRED_SERIES, refresh_fred

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    calls = []
    today = datetime.now(UTC)
    # 240 consecutive dates; skip weekends to mimic matched trading sessions.
    end = today.date() - timedelta(days=1)
    days = [end - timedelta(days=i) for i in range(340)]
    days = sorted(day for day in days if day.weekday() < 5)[-220:]
    assert len(days) >= 127

    class StubFRED:
        async def series_csv(self, series_id, limit=10):
            calls.append((series_id, limit))
            observations = [
                {"date": day.isoformat(), "value": str(15 + (i % 9) / 3 + (i % 4) / 5
                    if series_id == "VIXCLS" else 3 + (i % 7) / 9 + (i % 5) / 4)}
                for i, day in enumerate(days)
            ]
            return {"observations": list(reversed(observations[:limit]))}

    with sessionmaker(engine)() as db:
        outcome = asyncio.run(refresh_fred(db, StubFRED()))
        assert outcome["errors"] == {}
        assert {series for series, _ in calls} == {item[0] for item in FRED_SERIES.values()}
        assert all(limit >= 400 for _, limit in calls)
        snapshot = build_snapshot(db, today.date(), datetime.now(UTC))
        assert snapshot.metrics["hmm"]["status"] == "disponible"
        assert snapshot.metrics["hmm"]["training_sessions"] >= 126
        assert snapshot.probabilities["state_0"] + snapshot.probabilities["state_1"] == pytest.approx(1, abs=2e-6)
        assert snapshot.metrics["top_ten_sp500"]["status"] == "sin datos"
