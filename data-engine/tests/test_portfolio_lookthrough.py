"""Look-through ETF/fondos: exposición indirecta y solapamientos.

La concentración clásica ve SMH como una posición y NVDA como otra; el
riesgo real a NVDA es directo + lo que SMH trae dentro. Solo cuentan
holdings oficiales frescos: caducado/sin datos se declara, no se inventa.
"""
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, EtfHolding, Portfolio, Position
from app.schemas.api import PortfolioIntelligenceOut
from app.services.portfolio_intelligence_service import PortfolioIntelligenceService
from app.services.portfolio_lookthrough import consolidate_fund_symbols, portfolio_lookthrough
from app.services.portfolio_xray import portfolio_xray

TODAY = date(2026, 12, 14)
KNOWN = {"SMH", "UFO", "NASA", "JEDI"}


def _look(weights, holdings):
    return portfolio_lookthrough(weights, holdings, known_funds=KNOWN, today=TODAY)


def test_direct_plus_fund_overlap_sums_both_ways():
    result = _look(
        {"NVDA": 0.30, "SMH": 0.50, "KO": 0.20},
        [("SMH", "NVDA", 15.0, TODAY - timedelta(days=3)),
         ("SMH", "AVGO", 8.0, TODAY - timedelta(days=3))],
    )
    assert result["status"] == "parcial"
    # AVGO solo llega por una vía (el fondo): exposición normal, no solape.
    assert [row["ticker"] for row in result["overlaps"]] == ["NVDA"]
    overlap = result["overlaps"][0]
    assert overlap["direct"] == 0.30
    assert abs(overlap["indirect"] - 0.075) < 1e-12
    assert abs(overlap["total"] - 0.375) < 1e-12
    assert overlap["sources"] == [{"fund": "SMH", "indirect": 0.075, "weight_pct": 15.0}]
    assert result["funds"][0]["status"] == "fresco"
    assert result["funds"][0]["covered_pct"] == 23.0


def test_same_company_in_two_funds_overlaps_without_direct():
    result = _look(
        {"UFO": 0.40, "NASA": 0.40, "KO": 0.20},
        [("UFO", "ASTS", 10.0, TODAY), ("NASA", "ASTS", 5.0, TODAY)],
    )
    overlap = result["overlaps"][0]
    assert overlap["ticker"] == "ASTS" and overlap["direct"] == 0.0
    assert abs(overlap["total"] - (0.04 + 0.02)) < 1e-12
    assert [source["fund"] for source in overlap["sources"]] == ["UFO", "NASA"]


def test_stale_holdings_are_declared_not_counted():
    result = _look(
        {"NVDA": 0.30, "SMH": 0.70},
        [("SMH", "NVDA", 15.0, TODAY - timedelta(days=46))],
    )
    assert result["status"] == "sin_datos"
    assert result["overlaps"] == []
    assert result["funds"][0]["status"] == "caducado"
    assert result["funds"][0]["holdings_as_of"] == (TODAY - timedelta(days=46)).isoformat()


def test_partial_coverage_counts_only_fresh_fund():
    result = _look(
        {"ASTS": 0.10, "UFO": 0.45, "SMH": 0.45},
        [("UFO", "ASTS", 10.0, TODAY), ("SMH", "ASTS", 20.0, TODAY - timedelta(days=90))],
    )
    assert result["status"] == "parcial"
    assert abs(result["overlaps"][0]["indirect"] - 0.045) < 1e-12
    statuses = {fund["ticker"]: fund["status"] for fund in result["funds"]}
    assert statuses == {"SMH": "caducado", "UFO": "fresco"}


def test_no_known_fund_held_is_no_data_without_noise():
    result = _look({"NVDA": 0.5, "KO": 0.5}, [("SMH", "NVDA", 15.0, TODAY)])
    assert result == {"status": "sin_datos", "funds": [], "overlaps": []}
    rules = {rule["id"]: rule for rule in portfolio_xray(
        {"weights": {"NVDA": 0.5}}, {}, "EUR", lookthrough=result)}
    assert "solapamiento_indirecto" not in rules


def test_duplicate_constituent_and_old_snapshot_do_not_double_count():
    result = _look(
        {"NVDA": 0.20, "SMH": 0.80},
        [("SMH", "NVDA", 15.0, TODAY), ("SMH", "NVDA", 15.0, TODAY),
         ("SMH", "NVDA", 90.0, TODAY - timedelta(days=10))],
    )
    assert abs(result["overlaps"][0]["indirect"] - 0.12) < 1e-12


def test_xray_warns_on_effective_exposure_above_single_position_limit():
    lookthrough = _look(
        {"NVDA": 0.15, "SMH": 0.60, "KO": 0.25},
        [("SMH", "NVDA", 15.0, TODAY)],
    )
    rules = {rule["id"]: rule for rule in portfolio_xray(
        {"weights": {"NVDA": 0.15, "SMH": 0.60, "KO": 0.25}}, {}, "EUR",
        lookthrough=lookthrough)}
    rule = rules["solapamiento_indirecto"]
    # Directo solo (15 %) no avisaba; efectivo 15 + 9 = 24 % sí.
    assert rule["status"] == "aviso" and rule["subject"] == "NVDA"
    assert abs(rule["value"] - 0.24) < 1e-12 and rule["threshold"] == 0.20


def test_xray_stale_fund_is_no_data_never_ok():
    lookthrough = _look({"SMH": 1.0}, [("SMH", "NVDA", 15.0, TODAY - timedelta(days=60))])
    rules = {rule["id"]: rule for rule in portfolio_xray(
        {"weights": {"SMH": 1.0}}, {}, "EUR", lookthrough=lookthrough)}
    assert rules["solapamiento_indirecto"]["status"] == "sin_datos"


def test_intelligence_build_returns_lookthrough_and_xray_rule():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.info["tenant_id"] = "t"
        db.add(Portfolio(name="Main", base_currency="USD", is_default=True))
        values = {"NVDA": "1000", "SMH": "5000", "KO": "2000"}
        for ticker, value in values.items():
            company = Company(ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD",
                              sector="Technology", industry="T", company_type="holding",
                              valuation_model="unassigned", special_sources=[],
                              special_risks=[], factor_tags=[])
            db.add(company)
            db.commit()
            if ticker == "NVDA":
                db.add(Position(company_id=company.id, quantity=Decimal("20"),
                                average_cost=Decimal("100"), market_price=Decimal("100"),
                                market_value=Decimal("2000"), market_value_base=Decimal("2000"),
                                currency="USD", base_currency="USD", as_of=date.today(), source="second"))
            db.add(Position(company_id=company.id, quantity=Decimal("10"),
                            average_cost=Decimal("100"), market_price=Decimal("100"),
                            market_value=Decimal(value), unrealized_pnl=Decimal("0"),
                            realized_pnl=Decimal("0"), currency="USD", base_currency="USD",
                            market_value_native=Decimal(value),
                            cost_basis_native=Decimal(value),
                            market_value_base=Decimal(value),
                            cost_basis_base=Decimal(value), as_of=date.today(),
                            source="probe"))
        db.add(EtfHolding(etf="SMH", ticker="NVDA", weight_pct=Decimal("15"),
                          as_of=date.today(), source_url="https://example.invalid/smh"))
        db.commit()
        result = PortfolioIntelligenceService().build(db, years=5)
    assert result["concentration"]["weights"] == {"NVDA": 0.3, "SMH": 0.5, "KO": 0.2}
    assert len(result["attribution"]["positions"]) == 3
    lookthrough = result["lookthrough"]
    assert lookthrough["status"] == "parcial"
    assert lookthrough["overlaps"][0]["ticker"] == "NVDA"
    assert abs(lookthrough["overlaps"][0]["total"] - 0.375) < 1e-9
    rules = {rule["id"]: rule for rule in result["xray"]}
    assert rules["solapamiento_indirecto"]["status"] == "aviso"
    PortfolioIntelligenceOut.model_validate(result)


def test_xray_counts_single_fund_constituent_without_calling_it_an_overlap():
    weights = {"SMH": 0.8, "KO": 0.2}
    lookthrough = _look(weights, [("SMH", "NVDA", 30.0, TODAY)])
    assert lookthrough["overlaps"] == []
    rule = portfolio_xray({"weights": weights}, {}, "EUR", lookthrough=lookthrough)[-1]
    assert rule["status"] == "aviso"
    assert rule["subject"] == "NVDA" and abs(rule["value"] - 0.24) < 1e-12


def test_xray_partial_coverage_cannot_pass_but_known_breach_still_warns():
    weights = {"SMH": 0.4, "UFO": 0.6}
    stale = ("UFO", "ASTS", 50.0, TODAY - timedelta(days=90))
    for fresh_pct, expected in [(20, "sin_datos"), (60, "aviso")]:
        lookthrough = _look(weights, [("SMH", "NVDA", fresh_pct, TODAY), stale])
        assert lookthrough["status"] == "parcial"
        rule = portfolio_xray({"weights": weights}, {}, "EUR", lookthrough=lookthrough)[-1]
        assert rule["status"] == expected
        assert (rule["value"] is None) == (expected == "sin_datos")


def test_xray_complete_coverage_reports_known_below_limit_value():
    weights = {"SMH": 0.4, "KO": 0.6}
    lookthrough = _look(weights, [("SMH", t, 20.0, TODAY) for t in ("NVDA", "Q", "R", "S", "T")])
    rule = portfolio_xray({"weights": weights}, {}, "EUR", lookthrough=lookthrough)[-1]
    assert rule["status"] == "ok" and rule["subject"] == "NVDA"
    assert abs(rule["value"] - 0.08) < 1e-12


def test_partial_fresh_composition_cannot_clear_risk():
    weights = {"SMH": 0.4, "KO": 0.6}
    result = _look(weights, [("SMH", "NVDA", 20.0, TODAY)])
    assert result["status"] == "parcial"
    assert portfolio_xray({"weights": weights}, {}, "EUR", lookthrough=result)[-1]["status"] == "sin_datos"


def test_invalid_total_does_not_create_spurious_concentration():
    result = _look({"SMH": 0.7, "NVDA": 0.3}, [("SMH", "NVDA", 60, TODAY), ("SMH", "Q", 50, TODAY)])
    assert result["status"] == "sin_datos"
    assert result["overlaps"] == []


def test_future_cut_does_not_hide_valid_disclosure():
    result = _look({"SMH": 0.7, "NVDA": 0.3}, [
        ("SMH", "NVDA", 10, TODAY), ("SMH", "Q", 40, TODAY + timedelta(days=1)),
    ])
    assert result["overlaps"][0]["ticker"] == "NVDA"


def test_only_registered_listing_aliases_are_consolidated():
    assert consolidate_fund_symbols(
        {"JEDI.DE": 0.25, "JEDI": 0.25, "JEDI.L": 0.5}, {"JEDI.DE": "JEDI"}
    ) == {"JEDI": 0.5, "JEDI.L": 0.5}
