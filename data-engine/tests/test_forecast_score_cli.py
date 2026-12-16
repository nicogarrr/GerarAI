"""Liquidación de los dos registros de previsiones con precios y FX locales."""

from __future__ import annotations

import json
import sys
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core import database
from app.models.entities import Company, DividendRecord, FXRate, MarketPrice, Tenant
from scripts import expert_bench, nota_tesis

START = date(2023, 6, 10)
DUE = date(2024, 6, 10)
FRIDAY = date(2024, 6, 7)
EX_DATE = date(2024, 3, 4)


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite://")
    database.Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        session.add(Tenant(id=1, external_id="test"))
        session.add(
            Company(
                id=1,
                ticker="XYZ.TO",
                name="XYZ",
                exchange="TSX",
                currency="USD",
                company_type="standard",
                valuation_model="standard_dcf",
            )
        )
        session.commit()
        monkeypatch.setattr(database, "SessionLocal", lambda: session)
        monkeypatch.setitem(sys.modules, "expert_bench", expert_bench)
        yield session
    engine.dispose()


@pytest.fixture(params=["analyst", "expert"])
def cli(request):
    return nota_tesis if request.param == "analyst" else expert_bench


def price(db, value=135, day=FRIDAY, currency="CAD", source="yfinance"):
    db.add(
        MarketPrice(
            company_id=1, date=day, close=value, adj_close=777, quote_currency=currency, source=source
        )
    )


def fx(db, day, value, source="ecb"):
    db.add(
        FXRate(
            tenant_id=1, rate_date=day, quote_currency="CAD", base_currency="USD", rate=value, source=source
        )
    )


def div(db, amount=5, currency="CAD", day=EX_DATE):
    db.add(DividendRecord(tenant_id=1, company_id=1, amount=amount, currency=currency, ex_date=day))


def record(**overrides):
    return {
        "ticker": "XYZ.TO",
        "price": 100,
        "currency": "USD",
        "as_of": START.isoformat(),
        "score_at": {"1y": DUE.isoformat()},
        "irr": {"5": {"base": 0.1}},
        "value_per_share": {"base": 112},
        "analyst": {"mean": 125, "currency": "USD", "status": "available"},
        **overrides,
    }


def score(db, tmp_path, capsys, cli, *rows, horizon=1):
    db.commit()
    path = tmp_path / "log.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    cli.main(["forecast-score", "--log", str(path), "--horizon", str(horizon)])
    return json.loads(capsys.readouterr().out)


def test_close_and_dividend_each_use_their_own_date(db, tmp_path, capsys, cli):
    price(db)
    price(db, 180, DUE, source="yfinance_intraday_quote")
    price(db, 900, DUE + timedelta(days=1))
    fx(db, FRIDAY, 0.8)
    fx(db, DUE, 0.95)
    fx(db, EX_DATE, 0.6)
    div(db)
    div(db, 90, day=START)
    div(db, 90, day=DUE)  # posterior al cierre observado, no forma parte del retorno del viernes
    div(db, 90, day=DUE + timedelta(days=1))
    output = score(db, tmp_path, capsys, cli, record())
    (row,) = output["scores"]
    # Cierre del viernes 135 × 0,8 + dividendo 5 × 0,6 = 111 USD.
    assert output["summary"]["n"] == 1
    assert row["realized_total" if cli is nota_tesis else "realized_annual"] == pytest.approx(0.11)
    assert row["close_date"] == FRIDAY.isoformat()
    assert [(e["kind"], e["rate_date"], e["source"]) for e in row["fx_events"]] == [
        ("close", FRIDAY.isoformat(), "ecb"),
        ("dividend", EX_DATE.isoformat(), "ecb"),
    ]
    if cli is nota_tesis:
        assert row["price_then"] == 108 and row["mas_cerca"] == "nuestro"


@pytest.mark.parametrize("bad_fx", ["missing", "stale", "future", "no_source"])
def test_one_unconvertible_dividend_invalidates_the_return(db, tmp_path, capsys, cli, bad_fx):
    price(db)
    fx(db, FRIDAY, 0.8)
    div(db, 1, "USD", EX_DATE - timedelta(days=2))
    div(db)
    if bad_fx == "stale":
        fx(db, EX_DATE - timedelta(days=8), 0.6)
    elif bad_fx == "future":
        fx(db, EX_DATE + timedelta(days=1), 0.6)
    elif bad_fx == "no_source":
        fx(db, EX_DATE, 0.6, " ")
    output = score(db, tmp_path, capsys, cli, record())
    (row,) = output["scores"]
    assert row["realized_total" if cli is nota_tesis else "realized_annual"] is None
    assert "dividendo" in row["reason"] and "CAD" in row["reason"]
    assert output["summary"] == {"n": 0}


@pytest.mark.parametrize("currency", ["USD", "", "XYZ"])
def test_no_rate_or_no_unit_is_not_a_winner(db, tmp_path, capsys, cli, currency):
    price(db)
    output = score(db, tmp_path, capsys, cli, record(currency=currency))
    (row,) = output["scores"]
    assert row["realized_total" if cli is nota_tesis else "realized_annual"] is None
    assert "cierre" in row["reason"]
    assert output["summary"] == {"n": 0}


def test_pence_to_pounds_and_batched_json_is_never_truncated(db, tmp_path, capsys, cli):
    price(db, 11000, currency="GBp")
    div(db, 100, "GBX")
    batch = [record(currency="GBP", analyst={"mean": 11400, "currency": "GBp"}) for _ in range(32)]
    output = score(db, tmp_path, capsys, cli, *batch)
    assert output["summary"]["n"] == len(output["scores"]) == 32
    for row in output["scores"]:
        assert row["realized_total" if cli is nota_tesis else "realized_annual"] == pytest.approx(0.11)


@pytest.mark.parametrize("source", ["spot", "yfinance_intraday_quote"])
def test_no_intraday_price_stands_in_for_a_close(db, tmp_path, capsys, cli, source):
    price(db, day=DUE, source=source)
    output = score(db, tmp_path, capsys, cli, record(currency="CAD"))
    assert output["scores"] == [] and output["summary"] == {"n": 0}


def test_analyst_target_must_be_in_the_logged_currency(db, tmp_path, capsys):
    price(db, 110, currency="USD")
    target = {"mean": 110, "currency": "CAD", "status": "available"}
    converted = {"mean": 88, "currency": "USD", "status": "available", "fx": "CAD × 0.80"}
    output = score(
        db,
        tmp_path,
        capsys,
        nota_tesis,
        record(analyst=target),
        record(analyst={**target, "converted": converted}),
    )
    unavailable, valid = output["scores"]
    assert unavailable["realized_total"] == pytest.approx(0.10)
    assert unavailable["mas_cerca"] is None and unavailable["error_analistas"] is None
    assert output["summary"]["n"] == 1 and valid["mas_cerca"] == "nuestro"


def test_three_year_total_versus_annualized_without_fx(db, tmp_path, capsys, cli):
    price(db, 120, DUE, currency="USD")
    div(db, 5, "USD", DUE)
    output = score(
        db, tmp_path, capsys, cli, record(as_of="2021-06-10", score_at={"3y": DUE.isoformat()}), horizon=3
    )
    (row,) = output["scores"]
    assert row["horizon_years"] == 3 and row["currency"] == "USD"
    assert "fx_events" not in row
    if cli is nota_tesis:
        assert row["realized_total"] == pytest.approx(0.25)
    else:
        assert row["realized_annual"] == pytest.approx(1.25 ** (1 / 3) - 1)


def test_invalid_start_is_not_scored_and_does_not_stop_the_batch(db, tmp_path, capsys, cli):
    price(db, 110, currency="USD")
    output = score(db, tmp_path, capsys, cli, record(price=0), record(price="NaN"), record())
    key = "realized_total" if cli is nota_tesis else "realized_annual"
    assert output["summary"]["n"] == 1
    assert [row[key] for row in output["scores"]] == [None, None, pytest.approx(0.10)]


def test_consensus_marked_unavailable_or_without_fx_trace_does_not_win(db, tmp_path, capsys):
    price(db, 110, currency="USD")
    target = {"mean": 110, "currency": "USD", "status": "available"}
    output = score(
        db,
        tmp_path,
        capsys,
        nota_tesis,
        record(analyst={**target, "status": "unavailable"}),
        record(analyst={"mean": 151, "currency": "CAD", "converted": target}),
    )
    assert output["summary"] == {"n": 0}
    assert len(output["scores"]) == 2
    assert all(row["mas_cerca"] is None and row["error_analistas"] is None for row in output["scores"])


@pytest.mark.parametrize("unit", ["GBp", "GBX"])
def test_logged_pence_do_not_silently_become_pounds(db, tmp_path, capsys, cli, unit):
    price(db, 110, currency="GBP")
    div(db, 1, "GBP")
    row = record(
        currency=unit, price=10000, value_per_share={"base": 11500}, analyst={"mean": 111, "currency": "GBP"}
    )
    output = score(db, tmp_path, capsys, cli, row)
    (result,) = output["scores"]
    assert result["realized_total" if cli is nota_tesis else "realized_annual"] == pytest.approx(0.11)
    if cli is nota_tesis:
        assert result["price_then"] == 11000 and result["mas_cerca"] == "analistas"
