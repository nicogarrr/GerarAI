"""Public Deals: cálculo puro, parseo EDGAR grabado, ingesta sin red y flag."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.entities import Company, MarketPrice
from app.models.public_deal import PublicDeal
from app.services import public_deals as svc

FIXTURE = Path(__file__).parent / "fixtures" / "public_deals_recorded.json"


def _session() -> Session:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(
        engine, tables=[PublicDeal.__table__, Company.__table__, MarketPrice.__table__]
    )
    return Session(engine)


# --- cálculo puro -----------------------------------------------------------


def test_math_spread_gain_loss_and_implied_probability():
    math = svc.deal_math(
        cash_price=41.0,
        current_price=39.0,
        pre_announcement_price=32.54,
        estimated_close_on=date(2027, 4, 1),
        today=date(2026, 12, 12),
    )
    assert math.spread_gross_pct == pytest.approx(5.1282, abs=1e-3)
    assert math.gain_per_share == pytest.approx(2.0)
    assert math.gain_per_1000 == pytest.approx(51.28, abs=0.01)
    assert math.days_to_estimated_close == 110
    assert math.spread_annualized_pct == pytest.approx(18.05, abs=0.05)
    assert math.loss_if_broken_pct == pytest.approx(-16.5641, abs=1e-3)
    assert math.implied_probability_pct == pytest.approx(76.39, abs=0.05)


def test_math_without_current_price_invents_nothing():
    math = svc.deal_math(
        cash_price=41.0,
        current_price=None,
        pre_announcement_price=32.54,
        estimated_close_on=None,
        today=date(2026, 12, 12),
    )
    assert math.spread_gross_pct is None
    assert math.gain_per_1000 is None
    assert math.implied_probability_pct is None


def test_math_no_annualized_without_estimated_date():
    math = svc.deal_math(
        cash_price=41.0,
        current_price=39.0,
        pre_announcement_price=None,
        estimated_close_on=None,
        today=date(2026, 12, 12),
    )
    assert math.spread_gross_pct is not None
    assert math.spread_annualized_pct is None
    assert math.loss_if_broken_pct is None  # sin pre-anuncio declarado no hay pérdida


def test_math_implied_probability_hidden_outside_range():
    # Precio actual por encima del cash: la fórmula daría >100 %, no se muestra.
    math = svc.deal_math(
        cash_price=41.0,
        current_price=42.0,
        pre_announcement_price=32.54,
        estimated_close_on=None,
        today=date(2026, 12, 12),
    )
    assert math.implied_probability_pct is None
    assert math.spread_gross_pct < 0


# --- parseo de filings reales grabados --------------------------------------


@pytest.mark.parametrize("deal", json.loads(FIXTURE.read_text())["deals"])
def test_parse_recorded_real_filings(deal):
    parsed = svc.parse_deal_text(deal["excerpt"])
    assert parsed.cash_price == Decimal(deal["expected_cash_price"])
    assert parsed.cash_quote and deal["expected_cash_price"] in parsed.cash_quote
    assert parsed.status == "anunciado"


def test_parse_conditions_and_expected_close():
    deals = {d["target_ticker"]: d for d in json.loads(FIXTURE.read_text())["deals"]}
    mod = svc.parse_deal_text(deals["MOD"]["excerpt"])
    kinds = {(c["kind"], c["status"]) for c in mod.conditions}
    assert ("regulatorio", "pendiente") in kinds
    assert ("financiacion", "no_aplica") in kinds
    assert mod.expected_close_text and "mid-calendar year 2027" in mod.expected_close_text
    lind = svc.parse_deal_text(deals["LIND"]["excerpt"])
    kinds = {(c["kind"], c["status"]) for c in lind.conditions}
    assert ("accionistas", "pendiente") in kinds
    assert ("regulatorio", "pendiente") in kinds


def test_parse_rejects_par_value_and_stock_deals():
    par_only = svc.parse_deal_text(
        "Common Stock, par value $0.0001 per share, AYTU, Nasdaq."
    )
    assert par_only.cash_price is None
    stock = svc.parse_deal_text(
        "Shareholders will receive $10.00 per share in cash and 0.5 shares "
        "per share in stock of the buyer."
    )
    assert stock.stock_consideration is True
    assert stock.cash_price is None  # mezcla: no se publica como cash puro


def test_parse_outside_date_and_terminal_status():
    parsed = svc.parse_deal_text(
        "Either party may terminate if the merger is not consummated by "
        "June 30, 2027 (the outside date)."
    )
    assert parsed.outside_date == date(2027, 6, 30)
    assert svc.parse_deal_text("Viatris completed its acquisition of Pacira.").status == "cerrado"
    assert svc.parse_deal_text("The parties terminated the merger agreement.").status == "roto"


def test_completeness_fail_closed():
    assert svc.completeness_of(cash_price=None, target_ticker="AYTU", quote_text="x") == (
        "incompleto",
        ["cash_price"],
    )
    assert svc.completeness_of(
        cash_price=Decimal("2.70"), target_ticker="AYTU", quote_text="cita"
    ) == ("completo", [])


def test_parse_display_name():
    assert svc.parse_display_name("AYTU BIOPHARMA, INC  (AYTU)  (CIK 0001385818)") == {
        "name": "AYTU BIOPHARMA, INC",
        "ticker": "AYTU",
        "cik": "0001385818",
    }
    assert svc.parse_display_name("RoseApollo Merger Sub, Inc.  (CIK 0002166510)")["ticker"] is None


# --- ingesta sin red (fetch inyectado) ---------------------------------------


def _efts_payload() -> str:
    deal = json.loads(FIXTURE.read_text())["deals"][0]
    return json.dumps(
        {
            "hits": {
                "hits": [
                    {
                        "_id": f"{deal['accession']}:aytu20261113_8k.htm",
                        "_source": {
                            "adsh": deal["accession"],
                            "form": "8-K",
                            "file_date": deal["filed_on"],
                            "ciks": ["0001385818", "0002166510"],
                            "display_names": [
                                "AYTU BIOPHARMA, INC  (AYTU)  (CIK 0001385818)",
                                "RoseApollo Merger Sub, Inc.  (CIK 0002166510)",
                            ],
                        },
                    }
                ]
            }
        }
    )


def test_ingest_upserts_and_is_idempotent(monkeypatch):
    monkeypatch.setenv(svc.FLAG_ENV, "1")
    deal = json.loads(FIXTURE.read_text())["deals"][0]
    calls: list[str] = []

    def fake_fetch(url: str) -> str:
        calls.append(url)
        return _efts_payload() if "efts.sec.gov" in url else f"<html>{deal['excerpt']}</html>"

    db = _session()
    stats = svc.ingest_public_deals(
        db, start=date(2026, 11, 1), end=date(2026, 12, 12), fetch=fake_fetch
    )
    assert stats == {"hits": 1, "saved": 1, "complete": 1, "skipped": 0}
    row = db.query(PublicDeal).one()
    assert row.target_ticker == "AYTU"
    assert row.cash_price == Decimal("2.70")
    assert row.completeness == "completo"
    assert row.sources[0]["url"].startswith("https://www.sec.gov/Archives/edgar/data/")
    assert "2.70" in row.sources[0]["quote"]
    svc.ingest_public_deals(
        db, start=date(2026, 11, 1), end=date(2026, 12, 12), fetch=fake_fetch
    )
    assert db.query(PublicDeal).count() == 1  # reingerir no duplica


def test_ingest_flag_off_never_touches_network(monkeypatch):
    monkeypatch.delenv(svc.FLAG_ENV, raising=False)

    def explode(url: str) -> str:  # pragma: no cover - no debe llamarse
        raise AssertionError(f"red tocada con el flag apagado: {url}")

    with pytest.raises(svc.PublicDealsDisabled):
        svc.ingest_public_deals(
            _session(), start=date(2026, 11, 1), end=date(2026, 12, 12), fetch=explode
        )


def test_list_only_complete_announced(monkeypatch):
    db = _session()
    db.add_all(
        [
            PublicDeal(
                dedupe_key="a" * 64, target_ticker="AYTU", cash_price=Decimal("2.70"),
                status="anunciado", completeness="completo", missing=[],
                conditions=[], sources=[{"quote": "cita"}],
            ),
            PublicDeal(
                dedupe_key="b" * 64, target_ticker="XXXX", cash_price=None,
                status="anunciado", completeness="incompleto", missing=["cash_price"],
                conditions=[], sources=[],
            ),
        ]
    )
    db.commit()
    payload = svc.list_deals(db, today=date(2026, 12, 12))
    assert [d["target_ticker"] for d in payload["deals"]] == ["AYTU"]
    assert payload["incomplete_hidden"] is True
    assert "no asesoramiento" in payload["disclaimer"]


# --- API tras flag ------------------------------------------------------------


def test_api_404_when_flag_off(monkeypatch):
    monkeypatch.delenv(svc.FLAG_ENV, raising=False)
    from fastapi import FastAPI

    from app.api.routes import public_deals as routes

    app = FastAPI()
    app.include_router(routes.router, prefix="/api/public-deals")
    client = TestClient(app)
    assert client.get("/api/public-deals").status_code == 404
    assert client.get("/api/public-deals/1").status_code == 404


def test_payload_no_spread_across_currencies():
    # Precio cash USD contra cotizacion EUR: spread seria inventado.
    db = _session()
    company = Company(ticker="AYTU", name="Aytu", exchange="NASDAQ", company_type="operating", valuation_model="dcf")
    db.add(company)
    db.flush()
    db.add(
        MarketPrice(
            company_id=company.id, date=date(2026, 12, 11), close=Decimal("2.50"),
            quote_currency="EUR", source="test",
        )
    )
    deal = PublicDeal(
        dedupe_key="c" * 64, target_ticker="AYTU", cash_price=Decimal("2.70"),
        currency="USD", status="anunciado", completeness="completo",
        missing=[], conditions=[], sources=[{"quote": "cita"}],
    )
    db.add(deal)
    db.commit()
    payload = svc.deal_payload(db, deal, today=date(2026, 12, 12))
    assert payload["current_price"]["currency"] == "EUR"  # se declara, no se oculta
    assert payload["math"]["spread_gross_pct"] is None
    assert payload["math"]["gain_per_1000"] is None


def test_api_detail_hides_incomplete_deals(monkeypatch):
    monkeypatch.setenv(svc.FLAG_ENV, "1")
    from fastapi import FastAPI

    from app.api.routes import public_deals as routes
    from app.core.database import get_db

    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(
        engine, tables=[PublicDeal.__table__, Company.__table__, MarketPrice.__table__]
    )
    db = Session(engine)
    incomplete = PublicDeal(
        dedupe_key="d" * 64, target_ticker="XXXX", cash_price=None,
        status="anunciado", completeness="incompleto", missing=["cash_price"],
        conditions=[], sources=[],
    )
    complete = PublicDeal(
        dedupe_key="e" * 64, target_ticker="AYTU", cash_price=Decimal("2.70"),
        status="anunciado", completeness="completo", missing=[],
        conditions=[], sources=[{"quote": "cita"}],
    )
    db.add_all([incomplete, complete])
    db.commit()
    app = FastAPI()
    app.include_router(routes.router, prefix="/api/public-deals")
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    assert client.get(f"/api/public-deals/{incomplete.id}").status_code == 404
    assert client.get(f"/api/public-deals/{complete.id}").status_code == 200
