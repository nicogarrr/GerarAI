"""CLI de previsiones: un cierre histórico es una observación, no una predicción de entonces."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core import local_date
from app.core.database import Base
from app.models import Company, MarketPrice, Tenant
from app.models.declared_input_value import DeclaredInputValue
from app.services import expert_bench as eb
from app.services.expert_team import thesis_v2
from scripts import expert_bench as cli

TODAY = date(2025, 6, 12)
PAST = date(2023, 6, 12)


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        session.add(Tenant(id=1, external_id="test"))
        session.add(Company(
            id=1, ticker="XYZ.TO", name="XYZ", exchange="TSX", currency="USD", sector="Financials",
            industry="Insurance", company_type="standard", valuation_model="standard_dcf",
            special_sources=[], special_risks=[], factor_tags=[],
        ))
        session.commit()
        monkeypatch.setattr(cli, "_session", lambda: session)
        monkeypatch.setattr(cli, "_commit", lambda: "test")
        # Aún es 11 en UTC. El corte diario se interpreta en la fecha local de la aplicación.
        monkeypatch.setattr(local_date, "_utc_now", lambda: datetime(2025, 6, 11, 23, tzinfo=UTC))
        yield session
    engine.dispose()


def _price(db, day, value, *, currency="CAD", source="yfinance"):
    db.add(MarketPrice(company_id=1, date=day, close=value, quote_currency=currency, source=source))
    db.commit()


def _log(path: Path, day: date | None, *, explicit=True):
    args = ["forecast-log", "--out", str(path)]
    if explicit:
        args += ["--tickers", "XYZ.TO"]
    if day is not None:
        args += ["--as-of", day.isoformat()]
    cli.main(args)
    return [json.loads(line) for line in path.read_text().splitlines()]


def _snapshot(db, day):
    db.add(DeclaredInputValue(
        tenant_id=1, company_id=1, input_key="thesis_v2", base=1, unit="ratio", status="derivado",
        method="derive", as_of=day, created_at=datetime.combine(day, datetime.min.time(), tzinfo=UTC),
        metadata_={"thesis": {"fingerprint": "present-only"}},
    ))
    db.commit()


def test_as_of_records_the_last_close_not_the_live_price_or_thesis(db, tmp_path, capsys):
    _price(db, PAST - timedelta(days=3), 100)
    _price(db, PAST, 120, source="yfinance_intraday_quote")
    _price(db, TODAY, 900)
    _snapshot(db, TODAY)
    path = tmp_path / "log.jsonl"
    row, = _log(path, PAST)
    assert (row["price"], row["currency"], row["price_as_of"]) == (100, "CAD", "2023-06-09")
    assert row["as_of"] == PAST.isoformat()
    assert row["valuation_status"] == "historical_price_only"
    assert row["forecast_eligible"] is False and row["irr"]["5"]["base"] is None
    assert row["has_thesis_v2"] is False and row["thesis_fingerprint"] is None
    assert not row["kill_switches"] and not row["claims"] and not row["sotp_value_per_share"]
    assert "valuation_price" not in row
    assert _log(tmp_path / "implicit.jsonl", PAST, explicit=False) == []
    # Ni con datos de vencimiento ni en un lote mixto se cuenta la observación como predicción.
    _price(db, date(2024, 6, 12), 110)
    assert eb.score_forecast(row, horizon_years=1, price_then=110)["realized_annual"] is None
    legacy = {key: value for key, value in row.items() if key not in ("forecast_eligible", "valuation_status")}
    legacy["irr"]["5"]["base"] = 0.10
    path.write_text(path.read_text() + json.dumps(legacy) + "\n")
    capsys.readouterr()
    cli.main(["forecast-score", "--log", str(path), "--horizon", "1"])
    result = json.loads(capsys.readouterr().out)
    assert result["excluded"] == 1 and result["pending"] == 0
    assert len(result["scores"]) == result["summary"]["n"] == 1
    assert result["scores"][0]["realized_annual"] == pytest.approx(0.10)


@pytest.mark.parametrize(("offset", "currency", "source"), [
    (1, "CAD", "yfinance"), (-8, "CAD", "yfinance"), (0, None, "yfinance"), (0, "CAD", "spot"),
])
def test_no_eligible_listing_close_no_record(db, tmp_path, offset, currency, source):
    _price(db, PAST + timedelta(days=offset), 100, currency=currency, source=source)
    assert _log(tmp_path / "skip.jsonl", PAST) == []


def test_future_cutoff_rejected_before_appending(db, tmp_path):
    path = tmp_path / "previous.jsonl"
    path.write_text("unchanged\n")
    with pytest.raises(SystemExit, match="futur"):
        _log(path, TODAY + timedelta(days=1))
    assert path.read_text() == "unchanged\n"


@pytest.mark.parametrize("as_of", [None, TODAY])
def test_live_log_keeps_listing_and_valuation_separate(db, tmp_path, monkeypatch, as_of):
    _price(db, TODAY, 140)
    _snapshot(db, TODAY)

    def context(db, company, *, today, tenant_id):
        assert today == TODAY and tenant_id == 1
        return SimpleNamespace(
            switches=[], valuation={
                "status": "ok", "fingerprint": "current",
                "starting_point": {"price": 100, "currency": "USD"},
                "citations": {"price": {"as_of": TODAY.isoformat()}},
                "scenarios": {"base": {"horizons": {"5": {"irr": 0.09}}}},
            },
        )

    monkeypatch.setattr(thesis_v2, "build_context", context)
    row, = _log(tmp_path / "live.jsonl", as_of, explicit=False)
    assert row["price_as_of"] == row["as_of"] == TODAY.isoformat()
    assert (row["price"], row["currency"]) == (140, "CAD")
    assert (row["valuation_price"], row["valuation_currency"]) == (100, "USD")
    assert row["forecast_eligible"] is True and row["irr"]["5"]["base"] == 0.09
    assert row["thesis_fingerprint"] == "present-only"


def test_today_without_irr_cannot_be_scored(db, tmp_path):
    _price(db, TODAY, 140)
    row, = _log(tmp_path / "missing.jsonl", TODAY)
    assert row["valuation_status"] == "insufficient"
    assert row["forecast_eligible"] is False

@pytest.mark.parametrize(("hour", "expected"), [(21, True), (22, False)])
def test_implicit_historical_sample_uses_madrid_midnight_not_the_latest_thesis(db, tmp_path, hour, expected):
    _price(db, PAST, 120)
    db.add(DeclaredInputValue(
        tenant_id=1, company_id=1, input_key="thesis_v2", base=1, unit="ratio", status="derivado",
        method="derive", as_of=PAST, created_at=datetime(2023, 6, 12, hour, 59, tzinfo=UTC),
        superseded_at=datetime(2024, 6, 12, tzinfo=UTC),
    ))
    db.commit()
    rows = _log(tmp_path / "set.jsonl", PAST, explicit=False)
    assert bool(rows) == expected
    if expected:
        assert rows[0]["forecast_eligible"] is False


def test_daily_valuation_from_another_quote_is_not_paired_with_the_close(db, tmp_path, monkeypatch):
    _price(db, TODAY - timedelta(days=1), 140)
    _price(db, TODAY, 210, source="quote")
    context = SimpleNamespace(
        switches=[], valuation={
            "status": "ok",
            "citations": {"price": {"as_of": TODAY.isoformat()}},
            "scenarios": {"base": {"horizons": {"5": {"irr": 0.1}}}},
        },
    )
    monkeypatch.setattr(thesis_v2, "build_context", lambda *args, **kwargs: context)
    assert _log(tmp_path / "mixed.jsonl", TODAY) == []
