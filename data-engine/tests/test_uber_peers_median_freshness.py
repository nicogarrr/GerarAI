"""UBER (auditoría dic-2026): comparables y frescura de medianas.

1. Comparables: FinanceDatabase mete a UBER, GRAB y los ferrocarriles
   (UNP, CSX) en el grupo «Road & Rail» y salían ferrocarriles como
   pares de UBER; el par real es GRAB (ride-hailing/delivery). La
   etiqueta gruesa sola no habilita y la familia incompatible excluye.
2. Inputs: la mediana de 5 ejercicios quedaba obsoleta en la rampa de
   rentabilidad (margen FCF 9 % vs 18,8 % corriente; operativo 3 % vs
   10,7 %; impuesto 1,9 % por años de pérdidas). Ventana de 3 y, con
   tendencia monótona, manda el último ejercicio.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company, FinancialFact, MarketPrice
from app.models.entities import Base, InstrumentReference
from app.services.long_term_model_service import _fresh_annual_ratio
from app.services.peer_comparison_service import PeerComparisonService
from app.valuation.engines.standard_dcf import StandardDCFEngine


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _co(db, ticker, *, sector="Industrials", industry="Road & Rail",
        company_type="unassigned", tags=None):
    company = Company(
        ticker=ticker, name=ticker, exchange="NYSE", currency="USD",
        sector=sector, industry=industry, company_type=company_type,
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=tags or [],
    )
    db.add(company)
    db.commit()
    return company


def _ref(db, ticker, industry="Road & Rail"):
    db.add(InstrumentReference(
        ticker_normalized=ticker, sector="Industrials", industry=industry,
    ))
    db.commit()


def test_uber_peers_exclude_railroads_and_keep_grab(db):
    uber = _co(db, "UBER", industry="Mobility platform",
               company_type="platform_fcf_compounder",
               tags=["platform", "mobility", "fcf"])
    for ticker in ("UNP", "CSX", "NSC"):
        _co(db, ticker, company_type="railroad")
    # GRAB puede venir clasificado fuera de Industrials según la fuente.
    _co(db, "GRAB", sector="Consumer Cyclical", industry="Internet Retail",
        company_type="platform", tags=["delivery"])
    _co(db, "LYFT", industry="Mobility platform", tags=["mobility"])
    _co(db, "DASH", sector="Consumer Cyclical", industry="Internet Retail",
        tags=["food delivery"])
    for ticker in ("UBER", "UNP", "CSX", "NSC", "GRAB"):
        _ref(db, ticker)
    out = PeerComparisonService().compare(db, uber)
    selected = [row["ticker"] for row in out["companies"] if not row["is_target"]]
    assert not {"UNP", "CSX", "NSC"} & set(selected)
    assert {"GRAB", "LYFT", "DASH"} <= set(selected)


def test_coarse_road_and_rail_label_alone_never_qualifies(db):
    target = _co(db, "TRANSP1")
    _co(db, "TRANSP2")
    _ref(db, "TRANSP1")
    _ref(db, "TRANSP2")
    out = PeerComparisonService().compare(db, target)
    selected = [row["ticker"] for row in out["companies"] if not row["is_target"]]
    assert selected == []


def test_fresh_ratio_uber_ramp_uses_latest_not_stale_median():
    # Serie tipo UBER: la mediana de 5 daba ~9 % FCF / ~3 % operativo.
    value, trend = _fresh_annual_ratio([-0.02, 0.04, 0.09, 0.157, 0.188])
    assert (value, trend) == (0.188, True)
    value, trend = _fresh_annual_ratio([-0.08, -0.02, 0.033, 0.078, 0.107])
    assert (value, trend) == (0.107, True)


def test_fresh_ratio_without_trend_keeps_median_of_three():
    # KO-like: caída puntual sin tendencia, la mediana resiste.
    value, trend = _fresh_annual_ratio([0.222, 0.101, 0.213])
    assert value == pytest.approx(0.213) and trend is False
    # Bajada monótona: manda el último (no sobrevalorar).
    value, trend = _fresh_annual_ratio([0.302, 0.254, 0.202])
    assert (value, trend) == (0.202, True)
    assert _fresh_annual_ratio([]) == (None, False)


def test_standard_dcf_rising_trend_guard_uses_latest_fy(db):
    company = _co(db, "RAMP", industry="Mobility platform",
                  company_type="standard")
    for year, margin in ((2023, 0.09), (2024, 0.157), (2025, 0.188)):
        for metric, value in (
            ("fcf_margin", margin), ("revenue", 47_000_000_000),
            ("net_debt", 5_000_000_000), ("revenue_growth", 0.10),
            ("shares_diluted", 2_100_000_000),
        ):
            db.add(FinancialFact(
                company_id=company.id, metric=metric,
                value=Decimal(str(value)),
                unit="decimal" if abs(float(value)) < 1 else "USD",
                period=f"{year}-12-31:FY", fiscal_year=year,
                fiscal_quarter="FY", source_type="uber_freshness_test",
                is_reported=True, confidence=Decimal("0.90"),
            ))
    db.add(MarketPrice(
        company_id=company.id, date=date(2026, 10, 30),
        close=Decimal("90.00"), adj_close=Decimal("90.00"),
        source="uber_freshness_test",
    ))
    db.commit()
    engine = StandardDCFEngine()
    result = engine.value(engine.build_context(db, company, 90.0))
    normalization = result["trace"]["fcf_margin_normalization"]
    assert normalization["trend"] == "rising"
    assert normalization["trend_guard_applied"] is True
    assert normalization["median_value"] == pytest.approx(0.157)
    assert normalization["normalized_value"] == pytest.approx(0.188)
