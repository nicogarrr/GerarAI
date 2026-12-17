"""Cero-bugs frente B: orden de escenarios, PER calculable y escala de acciones.

Tres defectos generales (ningun ticker), reproducidos a mano:

1. Escenarios invertidos: la convergencia pre-revenue subia el WACC del
   bull por encima del base con spread WACC-terminal < 1pp (suelo
   terminal+1pp), y el holding con NAV negativo invertia bear/base/bull
   porque valor = NAV x (1 - descuento) cambia de signo con el NAV.
2. Multiplos N/D con precio/BPA calculables: sin shares_diluted el motor
   relativo se negaba entero y los pares sin acciones se rechazaban,
   aunque PER = precio/BPA y el implicito multiplo x BPA no usan acciones.
3. Acciones en escala erronea: sector/SOTP/P-B leian el recuento crudo
   (solo splits) mientras snapshot/latest_facts ya corregian miles, y el
   sentido contrario (recuento multiplicado x1.000 frente a la portada)
   no se corregia nunca.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import Base as CoreBase  # noqa: F401  (registra listeners)
from app.models import Company, FinancialFact, Tenant
from app.models.entities import Base
from app.services.inferred_input_service import InferredInputService
from app.services.valuation_metrics_service import _book_value_per_share
from app.valuation.engines.base import ValuationContext
from app.valuation.engines.pre_revenue import PreRevenueScenarioEngine
from app.valuation.engines.relative_multiples import (
    RelativeMultiplesEngine,
    _PeerBundle,
)
from app.valuation.fact_reference import detect_share_scale, share_count_value
from app.valuation.relative_multiples import derive_multiple, implied_value
from app.valuation.scenario_definitions import holding_company_scenarios
from tests.test_inferred_global_coherent_wiring import _Snap


def _holding_values(nav, discount):
    return {
        s.name: s.assumptions["nav_per_share"] * (1 - s.assumptions["holding_discount"])
        for s in holding_company_scenarios(nav, discount, 0.5)
    }


def test_holding_nav_negativo_no_invierte_escenarios():
    # NAV -100, descuento 20 %: base -80. Antes bear -65 (descuento 35 %)
    # y bull -103,04 (NAV x1,12 con descuento 12 %): bear > base > bull.
    values = _holding_values(-100.0, 0.20)
    assert values["base"] == pytest.approx(-80.0)
    assert values["bear"] == pytest.approx(-89.6)
    assert values["bull"] == pytest.approx(-70.4)
    assert values["bear"] <= values["base"] <= values["bull"]


def test_holding_nav_positivo_sin_cambio():
    values = _holding_values(50.0, 0.20)
    assert values["bear"] == pytest.approx(50.0 * 0.65)
    assert values["base"] == pytest.approx(40.0)
    assert values["bull"] == pytest.approx(56.0 * 0.88)
    assert values["bear"] <= values["base"] <= values["bull"]


def test_convergencia_bull_no_descuenta_mas_que_el_base(monkeypatch):
    """Spread WACC-terminal de 5pb: el suelo terminal+1pp no manda."""
    from app.valuation.engines import pre_revenue

    monkeypatch.setattr(
        pre_revenue,
        "resolve_rates",
        lambda *a, **k: (0.035, "calculated_metric", 0.030, "calculated_metric", []),
    )
    eng = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(eng)
    try:
        with Session(eng) as db:
            db.info["tenant_id"] = 2
            company = Company(
                ticker="CONV", name="CONV", exchange="NASDAQ", company_type="growth",
                valuation_model="pre_revenue", factor_tags=["pre_fcf"],
            )
            db.add(company)
            db.commit()
            InferredInputService().create(
                db, company, input_key="fcf_margin", value=Decimal("0.15"),
                base="Margen objetivo con fuente SEC de pares maduros",
                source_urls=["https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany"],
            )
            values = {
                "revenue": 400_000_000.0,
                "free_cash_flow": -100_000_000.0,
                "revenue_growth": 0.30,
                "shares_diluted": 500_000_000.0,
                "net_debt": -500_000_000.0,
            }
            ctx = ValuationContext(
                db=db, company=company, snapshot=_Snap(values),
                current_price=20.0, engine_key="pre_revenue",
            )
            result = PreRevenueScenarioEngine()._margin_convergence_orientation(
                ctx, ctx.snapshot, 20.0, reported_margin=-0.25
            )
            assert result is not None
            scenarios = result["trace"]["scenarios"]
            wacc = {
                name: scenarios[name]["definition"]["assumptions"]["wacc"]
                for name in ("bear", "base", "bull")
            }
            # Antes: bull 0,040 > base 0,035. Ahora bull == base (spread
            # estrecho) y bear sigue por encima.
            assert wacc["bull"] == pytest.approx(wacc["base"])
            assert wacc["bull"] > 0.030
            assert wacc["bear"] > wacc["base"]
    finally:
        eng.dispose()


def test_per_calculable_sin_acciones():
    reading = derive_multiple(
        "pe", price=50.0, shares=None, fundamentals={"eps": 2.5}
    )
    assert reading.status == "ok"
    assert reading.value == pytest.approx(20.0)
    implied = implied_value(
        kind="pe", peer_multiple=15.0, fundamentals={"eps": 2.5},
        price=50.0, shares=None,
    )
    assert implied == pytest.approx(37.5)


def test_multiplo_agregado_sin_acciones_sigue_nd_con_motivo():
    reading = derive_multiple(
        "pb", price=50.0, shares=None, fundamentals={"book_value": 1_000.0}
    )
    assert reading.value is None
    assert reading.status == "missing_denominator"
    assert "shares" in (reading.reason or "")
    with pytest.raises(Exception, match="shares_diluted"):
        implied_value(
            kind="pb", peer_multiple=2.0, fundamentals={"book_value": 1_000.0},
            price=50.0, shares=None,
        )


def test_par_sin_acciones_aporta_su_per():
    bundle = _PeerBundle(
        ticker="PEER", price=40.0, price_as_of="2026-12-16",
        fundamentals={"eps": 2.0}, provider_multiples={},
    )
    usable, rejected = RelativeMultiplesEngine()._peer_multiples("pe", {"PEER": bundle})
    assert rejected == []
    assert [peer.value for peer in usable] == [pytest.approx(20.0)]
    # El mismo par no aporta un P/B: ahi si hacen falta acciones.
    usable_pb, rejected_pb = RelativeMultiplesEngine()._peer_multiples(
        "pb", {"PEER": bundle}
    )
    assert usable_pb == []
    assert rejected_pb and "shares" in rejected_pb[0]["reason"]


def _db():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    tenant = Tenant(external_id="cerobugs-b", name="Cero bugs B")
    db.add(tenant)
    db.flush()
    db.info["tenant_id"] = tenant.id
    company = Company(
        ticker="SCAL", name="Scale Co", currency="USD", exchange="NASDAQ",
        sector="Tech", industry="Software", company_type="standard",
        valuation_model="standard_dcf", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.flush()
    return db, company


def _fact(db, company, metric, value, period="2025-12-31:FY", fy=2025, fq="FY",
          unit="shares"):
    fact = FinancialFact(
        tenant_id=db.info["tenant_id"],
        company_id=company.id, metric=metric, value=Decimal(str(value)), unit=unit,
        period=period, fiscal_year=fy, fiscal_quarter=fq,
        filed=date(2026, 3, 30), source_type="SEC", is_reported=True,
        confidence=Decimal("1"),
    )
    db.add(fact)
    db.flush()
    return fact


def test_recuento_multiplicado_por_mil_frente_a_portada_se_corrige():
    db, company = _db()
    try:
        diluted = _fact(db, company, "shares_diluted", 380_763_481_000)
        _fact(db, company, "shares_outstanding", 380_763_481)
        db.commit()
        scale = detect_share_scale(db, company.id, diluted)
        assert scale is not None
        assert scale.factor == pytest.approx(0.001)
        assert "multiplicado" in scale.as_trace()["method"]
        assert share_count_value(db, company.id, diluted) == pytest.approx(380_763_481.0)
    finally:
        db.close()


def test_recuento_en_miles_share_count_value_corrige():
    # La lectura que usan sector/SOTP: antes split_scaled_value a secas
    # devolvia 221.769 y el valor por accion salia x1.000.
    db, company = _db()
    try:
        diluted = _fact(db, company, "shares_diluted", 221_769)
        _fact(db, company, "shares_outstanding", 380_763_481)
        db.commit()
        assert share_count_value(db, company.id, diluted) == pytest.approx(221_769_000.0)
    finally:
        db.close()


def test_pb_no_usa_acciones_en_miles_sin_corregir():
    db, company = _db()
    try:
        _fact(db, company, "total_equity", 2_217_690_000, unit="USD")
        _fact(db, company, "shares_diluted", 221_769)
        _fact(db, company, "shares_outstanding", 380_763_481)
        db.commit()
        book = _book_value_per_share(db, company, date(2026, 12, 17), date(2026, 12, 16))
        assert book is not None
        # Patrimonio / 221.769.000 acciones = 10,00 por accion; sin la
        # correccion salia 10.000,00 y el P/B mil veces menor.
        assert book["bvps"] == pytest.approx(Decimal("10"))
        assert book["share_scale_factor"] == Decimal("1000.0")
    finally:
        db.close()
