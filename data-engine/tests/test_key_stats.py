"""Datos clave de la ficha (estilo Stock Analysis): rango 52 semanas, proximos
resultados, ex-dividendo y beta. Solo fuentes gratuitas ya presentes; nada
inventado (campo sin dato = None)."""

from datetime import UTC, date, datetime, timedelta

from fastapi.testclient import TestClient

import main
from app.core.database import SessionLocal, init_db
from app.models import Company, MarketPrice
from app.models.entities import EarningsDate
from app.services import key_stats_service as ks

TODAY = date(2026, 10, 31)


def _epoch(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, 12, tzinfo=UTC).timestamp())


def test_range_from_closes_uses_last_year_only():
    rows = [
        (TODAY - timedelta(days=400), 1.0),  # fuera de las 52 semanas
        (TODAY - timedelta(days=300), 80.0),
        (TODAY - timedelta(days=10), 130.0),
        (TODAY, 100.0),
    ]
    rng = ks.range_from_closes(rows, TODAY)
    assert rng is not None
    assert (rng.low, rng.high) == (80.0, 130.0)
    assert rng.low_date == (TODAY - timedelta(days=300)).isoformat()
    assert rng.sessions == 3
    assert ks.range_from_closes([], TODAY) is None


def test_normalize_yahoo_info_keeps_only_real_values():
    info = {
        "beta": 1.234,
        "exDividendDate": _epoch(TODAY + timedelta(days=5)),
        "earningsTimestamp": _epoch(TODAY + timedelta(days=12)),
        "isEarningsDateEstimate": True,
        "fiftyTwoWeekLow": 90.5,
        "fiftyTwoWeekHigh": 150.25,
        "currency": "USD",
        "marketCap": 5_200_000_000_000,
        "trailingPE": 39.4,
        "trailingEps": 8.98,
        "trailingAnnualDividendYield": 0.0044,
        "dividendRate": 1.04,
        "payoutRatio": 0.156,
        "volume": 52_000_000,
        "averageVolume": 48_000_000,
        "sharesOutstanding": 14_720_000_000,
    }
    out = ks.normalize_yahoo_info(info, TODAY)
    assert out["beta"] == 1.23
    assert out["ex_dividend"] == (TODAY + timedelta(days=5)).isoformat()
    assert out["earnings"] == (TODAY + timedelta(days=12)).isoformat()
    assert out["earnings_confirmed"] is False
    assert (out["low_52w"], out["high_52w"]) == (90.5, 150.25)
    assert out["market_cap"] == 5_200_000_000_000
    assert out["provider_pe_ratio"] == 39.4
    assert out["provider_eps_ttm"] == 8.98
    assert out["provider_dividend_yield"] == 0.0044
    assert out["dividend_rate"] == 1.04
    assert out["provider_payout_ratio"] == 0.156
    assert out["volume"] == 52_000_000
    assert out["avg_volume"] == 48_000_000
    assert out["shares_outstanding"] == 14_720_000_000
    percent_yield = ks.normalize_yahoo_info({"dividendYield": 0.44}, TODAY)
    assert percent_yield["provider_dividend_yield"] == 0.0044
    bad = ks.normalize_yahoo_info(
        {
            "beta": float("nan"),
            "exDividendDate": None,
            "earningsTimestamp": _epoch(TODAY - timedelta(days=3)),
            "fiftyTwoWeekLow": 0,
            "fiftyTwoWeekHigh": "x",
        },
        TODAY,
    )
    assert bad["beta"] is None and bad["ex_dividend"] is None
    assert bad["earnings"] is None, "una fecha de resultados pasada no es la proxima"
    assert bad["low_52w"] is None and bad["high_52w"] is None


def _seed(ticker: str) -> None:
    init_db()
    db = SessionLocal()
    try:
        company = db.query(Company).filter(Company.ticker == ticker).first()
        if company is None:
            company = Company(
                ticker=ticker,
                name="Key Stats Co",
                exchange="NASDAQ",
                currency="USD",
                company_type="listed",
                valuation_model="dcf",
            )
            db.add(company)
            db.flush()
        today = date.today()
        db.query(MarketPrice).filter(MarketPrice.company_id == company.id).delete()
        for i in range(0, 364):
            day = today - timedelta(days=i)
            close = 50.0 if i == 100 else 200.0 if i == 20 else 100.0
            db.merge(
                MarketPrice(
                    company_id=company.id,
                    date=day,
                    open=close,
                    high=close,
                    low=close,
                    close=close,
                    adj_close=None,
                )
            )
        db.query(EarningsDate).filter(EarningsDate.ticker == ticker).delete()
        db.add(
            EarningsDate(
                ticker=ticker,
                event_date=today + timedelta(days=9),
                confirmed=True,
                source="yahoo",
                source_label="Yahoo Finance (calendarEvents)",
            )
        )
        db.commit()
    finally:
        db.close()


def test_key_stats_route_prefers_own_data_and_marks_sources(monkeypatch):
    _seed("KSTEST")
    seen: list[str] = []

    def fake_info(symbol: str) -> dict:
        seen.append(symbol)
        return {
            "beta": 0.87,
            "exDividendDate": _epoch(date.today() - timedelta(days=20)),
            "fiftyTwoWeekLow": 1.0,
            "fiftyTwoWeekHigh": 999.0,
            "currency": "USD",
        }

    monkeypatch.setattr(ks, "_fetch_yahoo_info", fake_info)
    ks.key_stats_service.clear()
    res = TestClient(main.app).get("/api/companies/kstest/key-stats")
    assert res.status_code == 200
    body = res.json()
    assert seen == ["KSTEST"]
    rng = body["range_52w"]
    assert (rng["low"], rng["high"]) == (50.0, 200.0), "manda el historico propio, no el de Yahoo"
    assert rng["source"] == ks.DB_CLOSES_SOURCE
    assert body["next_earnings"]["date"] == (date.today() + timedelta(days=9)).isoformat()
    assert body["next_earnings"]["confirmed"] is True
    assert body["ex_dividend"] == {
        "date": (date.today() - timedelta(days=20)).isoformat(),
        "upcoming": False,
        "confirmed": None,
        "source": ks.YAHOO_SOURCE,
    }
    assert body["beta"] == {"value": 0.87, "source": ks.YAHOO_BETA_SOURCE}


def test_key_stats_route_survives_yahoo_failure(monkeypatch):
    def boom(symbol: str) -> dict:
        raise RuntimeError("yahoo caido")

    monkeypatch.setattr(ks, "_fetch_yahoo_info", boom)
    ks.key_stats_service.clear()
    res = TestClient(main.app).get("/api/companies/NOEXISTE-KS/key-stats")
    assert res.status_code == 200
    body = res.json()
    assert body["range_52w"] is None and body["beta"] is None and body["ex_dividend"] is None
    assert body["next_earnings"] is None
    assert body["note"]


def test_key_stats_market_cap_is_the_canonical_backend_fact(monkeypatch):
    """A18: la ficha lee la MISMA capitalización que las listas (hecho
    market_cap de la base), no la de Yahoo; Yahoo solo respalda sin hecho."""
    from decimal import Decimal

    from app.models import FinancialFact

    _seed("KSCAP")
    db = SessionLocal()
    try:
        company = db.query(Company).filter(Company.ticker == "KSCAP").first()
        db.query(FinancialFact).filter(
            FinancialFact.company_id == company.id,
            FinancialFact.metric == "market_cap",
        ).delete()
        db.add(FinancialFact(
            company_id=company.id, metric="market_cap",
            value=Decimal("123000000000"), unit="USD",
            period=date.today().isoformat(), source_type="FMP_profile",
            is_reported=True,
        ))
        db.commit()
    finally:
        db.close()

    def fake_info(symbol: str) -> dict:
        return {"currency": "USD", "marketCap": 999_000_000_000}

    monkeypatch.setattr(ks, "_fetch_yahoo_info", fake_info)
    ks.key_stats_service.clear()
    body = TestClient(main.app).get("/api/companies/kscap/key-stats").json()
    assert body["market_cap"] == 123_000_000_000
    assert body["market_cap_source"] == "FMP_profile"
    assert body["market_cap_as_of"] == date.today().isoformat()


def test_key_stats_shares_cover_all_classes_and_diluted_labelled(monkeypatch):
    """ASTS: la ficha enseñaba acciones de Yahoo (una clase) junto a una
    capitalización sobre todas las clases (+25,3 % sin explicar). El
    recuento es la portada oficial (todas las clases), la media diluida
    va aparte con su fecha y la capitalización declara su base."""
    from decimal import Decimal

    from app.models import FinancialFact

    _seed("KSCLASS")
    db = SessionLocal()
    try:
        company = db.query(Company).filter(Company.ticker == "KSCLASS").first()
        db.query(FinancialFact).filter(
            FinancialFact.company_id == company.id,
            FinancialFact.metric.in_(("market_cap", "shares_outstanding", "shares_diluted")),
        ).delete()
        today = date.today()
        db.add_all([
            FinancialFact(company_id=company.id, metric="market_cap",
                          value=Decimal("38900000000"), unit="USD",
                          period=today.isoformat(), source_type="FMP_profile",
                          is_reported=True),
            # Portada SEC sin desglose: 389 M (todas las clases).
            FinancialFact(company_id=company.id, metric="shares_outstanding",
                          value=Decimal("389000000"), unit="shares",
                          period=f"{today.isoformat()}:DEI", source_type="SEC",
                          is_reported=True),
            FinancialFact(company_id=company.id, metric="shares_diluted",
                          value=Decimal("310000000"), unit="shares",
                          period="2025-12-31:FY", source_type="SEC",
                          is_reported=True),
        ])
        db.commit()
    finally:
        db.close()

    def fake_info(symbol: str) -> dict:
        # Yahoo: una sola clase, 310 M.
        return {"currency": "USD", "marketCap": 31000000000,
                "sharesOutstanding": 310000000}

    monkeypatch.setattr(ks, "_fetch_yahoo_info", fake_info)
    ks.key_stats_service.clear()
    body = TestClient(main.app).get("/api/companies/ksclass/key-stats").json()
    assert body["shares_outstanding"] == 389000000
    assert body["shares_outstanding_basis"] == "cover"
    assert body["shares_outstanding_as_of"] == date.today().isoformat()
    assert body["shares_diluted"] == 310000000
    assert body["shares_diluted_as_of"] == "2025-12-31"
    assert body["market_cap"] == 38900000000
    assert body["market_cap_basis"] == "vendor_reported"
