"""Metodologia SOTP de RKLB: multiplos EV/ventas y descuento con fuente citable.

Decision del propietario (7-dic-2026): solo RKLB. KKR no tiene ingreso por
segmento comparable y queda fuera. Las cifras de segmento son las del 10-K FY2025
(Launch 199.042k, Space Systems 402.757k, USD).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models import Company, Document, FinancialFact
from app.services.sotp_methodology_service import (
    DAMODARAN_URL,
    METHODOLOGY_SOURCE_TYPE,
    RULES,
    apply_sotp_methodology,
)
from app.services.thesis_service import estimated_inputs_markdown
from app.services.valuation_service import ValuationService


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)() as session:
        yield session


def _company(db, ticker="RKLB"):
    row = Company(
        ticker=ticker, name=f"{ticker} Corp", exchange="NASDAQ", currency="USD", sector="Industrials",
        industry="Aerospace", company_type="multi_segment", valuation_model="sotp",
        special_sources=[], special_risks=[], factor_tags=["sotp"],
    )
    db.add(row)
    db.commit()
    return row


def _fact(db, company, metric, value, *, unit="USD", year=2025, source_type="SEC", period=None):
    doc = Document(company_id=company.id, title=f"d-{metric}-{year}", source_type=source_type)
    db.add(doc)
    db.flush()
    db.add(FinancialFact(
        company_id=company.id, metric=metric, value=Decimal(str(value)), unit=unit,
        period=period or f"{year}-12-31:FY", fiscal_year=year, fiscal_quarter="FY",
        source_id=doc.id, source_type=source_type, is_reported=True, confidence=Decimal("0.95"),
        filed=date(year + 1, 2, 20),
    ))
    db.commit()


def _seed(db, company):
    _fact(db, company, "segment_launch_revenue", 199042000)
    _fact(db, company, "segment_space_systems_revenue", 402757000)
    _fact(db, company, "shares_diluted", 500000000, unit="shares")
    _fact(db, company, "net_debt", -100000000)


def _facts(db, company, metric):
    return db.scalars(
        select(FinancialFact).where(FinancialFact.company_id == company.id, FinancialFact.metric == metric)
    ).all()


def test_escribe_metrica_operativa_multiplo_y_descuento_con_fuente(db):
    company = _company(db)
    _seed(db, company)
    out = apply_sotp_methodology(db, company)
    db.commit()
    assert sorted(out.written) == sorted([
        "segment_launch_operating_metric", "segment_launch_valuation_multiple",
        "segment_space_systems_operating_metric", "segment_space_systems_valuation_multiple",
        "holding_company_discount",
    ])
    (launch_metric,) = _facts(db, company, "segment_launch_operating_metric")
    assert launch_metric.value == Decimal("199042000") and launch_metric.unit == "USD"
    assert launch_metric.fiscal_year == 2025
    (multiple,) = _facts(db, company, "segment_launch_valuation_multiple")
    assert multiple.value == Decimal("3.57") and multiple.source_type == METHODOLOGY_SOURCE_TYPE
    assert multiple.is_reported is False and multiple.unit == "x"
    assert multiple.confidence == Decimal("0.5")
    assert multiple.fiscal_year == 2026 and multiple.period == "2026-01-01:FY"
    doc = db.get(Document, multiple.source_id)
    assert doc.source_url == DAMODARAN_URL and doc.metadata_["methodology"] is True
    # URLs fijadas en literal: una constante cambiada no puede pasar con el test.
    literal = "https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/psdata.html"
    assert doc.source_url == literal and doc.metadata_["source_url"] == literal
    (discount,) = _facts(db, company, "holding_company_discount")
    assert discount.value == Decimal("0.13")
    discount_doc = db.get(Document, discount.source_id)
    assert "Berger" in discount_doc.metadata_["source_name"]
    berger = "https://doi.org/10.1016/0304-405x(94)00798-6"
    assert discount_doc.source_url == berger and discount_doc.metadata_["source_url"] == berger


def test_es_idempotente_y_no_pisa(db):
    company = _company(db)
    _seed(db, company)
    apply_sotp_methodology(db, company)
    db.commit()
    again = apply_sotp_methodology(db, company)
    db.commit()
    assert again.written == []
    assert len(_facts(db, company, "segment_launch_valuation_multiple")) == 1


def test_solo_emisores_del_registro(db):
    assert set(RULES) == {"RKLB"}
    other = _company(db, "KKR")
    _seed(db, other)
    out = apply_sotp_methodology(db, other)
    assert out.written == [] and out.reason == "emisor sin metodologia aprobada"
    assert _facts(db, other, "holding_company_discount") == []


def test_segmento_sin_ingresos_no_entra_y_se_declara(db):
    company = _company(db)
    _fact(db, company, "segment_launch_revenue", 199042000)
    out = apply_sotp_methodology(db, company)
    db.commit()
    assert "space_systems: sin ingresos del 10-K" in out.skipped
    assert _facts(db, company, "segment_space_systems_valuation_multiple") == []
    assert _facts(db, company, "segment_space_systems_operating_metric") == []
    assert len(_facts(db, company, "segment_launch_operating_metric")) == 1


def test_no_mezcla_ejercicios_entre_segmentos(db):
    company = _company(db)
    _fact(db, company, "segment_launch_revenue", 199042000, year=2025)
    _fact(db, company, "segment_launch_revenue", 125376000, year=2024)
    _fact(db, company, "segment_space_systems_revenue", 402757000, year=2025)
    _fact(db, company, "segment_space_systems_revenue", 300000000, year=2024)
    apply_sotp_methodology(db, company)
    db.commit()
    assert {f.fiscal_year for f in _facts(db, company, "segment_launch_operating_metric")} == {2025}


def test_sin_ingresos_de_segmento_no_escribe_nada(db):
    company = _company(db)
    out = apply_sotp_methodology(db, company)
    assert out.written == [] and out.reason == "sin ingresos por segmento"
    assert _facts(db, company, "holding_company_discount") == []


def test_sin_ejercicio_comun_no_escribe(db):
    company = _company(db)
    _fact(db, company, "segment_launch_revenue", 1, year=2025)
    _fact(db, company, "segment_space_systems_revenue", 1, year=2024)
    out = apply_sotp_methodology(db, company)
    assert out.written == [] and out.reason == "los segmentos no comparten ejercicio"


def test_la_tesis_cita_la_fuente_y_marca_metodologia(db):
    company = _company(db)
    _seed(db, company)
    apply_sotp_methodology(db, company)
    db.commit()
    result = ValuationService().value_company(db, company)
    assert result["status"] == "ok", result.get("missing_inputs")
    metrics = {item["metric"]: item for item in result["estimated_inputs"]}
    assert metrics["segment_launch_valuation_multiple"]["status"] == "metodologia"
    assert metrics["holding_company_discount"]["status"] == "metodologia"
    assert result["trace"]["holding_discount_source"] == "methodology"
    text = estimated_inputs_markdown(result)
    assert "metodología, no dato de mercado propio" in text
    assert "; fuente: Damodaran (NYU Stern)" in text
    assert DAMODARAN_URL in text and "https://doi.org/10.1016/0304-405x(94)00798-6" in text
    assert "Múltiplo EV/ventas del segmento launch 3,57" in text
    assert "Descuento de holding 0,13" in text
    # La etiqueta de estado va primero entre parentesis (no solo la nota).
    assert "launch 3,57 (metodología, no dato de mercado propio; múltiplo EV/ventas sectorial" in text
    # NAV = (199,042M + 402,757M) x 3,57 - deuda neta (-100M) = 2.248,6M; / 500M acciones; x (1 - 0,13)
    nav_ps = (601_799_000 * 3.57 + 100_000_000) / 500_000_000
    assert result["trace"]["sotp"]["value_per_share"] == pytest.approx(nav_ps)
    assert result["base_value"] == pytest.approx(nav_ps * 0.87)


def test_sin_metodologia_el_sotp_sigue_sin_dato(db):
    company = _company(db)
    _seed(db, company)
    result = ValuationService().value_company(db, company)
    assert result["status"] != "ok"
    assert "holding_company_discount" in result["missing_inputs"]


def test_hechos_ajenos_a_la_metodologia_no_se_etiquetan_como_metodologia(db):
    company = _company(db)
    _seed(db, company)
    for seg in ("launch", "space_systems"):
        _fact(db, company, f"segment_{seg}_operating_metric", 100, source_type="SEC")
        _fact(db, company, f"segment_{seg}_valuation_multiple", 4, unit="x", source_type="SEC")
    _fact(db, company, "holding_company_discount", 0.1, unit="decimal", source_type="SEC")
    result = ValuationService().value_company(db, company)
    assert result["status"] == "ok"
    assert result["trace"]["holding_discount_source"] == "financial_facts"
    assert not [i for i in result.get("estimated_inputs") or [] if i.get("status") == "metodologia"]


@pytest.mark.parametrize(
    "metric",
    [
        "segment_launch_valuation_multiple",
        "segment_launch_operating_metric",
        "segment_space_systems_valuation_multiple",
        "segment_space_systems_operating_metric",
        "holding_company_discount",
    ],
)
@pytest.mark.parametrize("source_type", ["manual", "SEC"])
def test_no_tapa_un_dato_previo_de_otra_fuente(db, metric, source_type):
    company = _company(db)
    _seed(db, company)
    _fact(db, company, metric, 6, unit="x", year=2024, source_type=source_type)
    out = apply_sotp_methodology(db, company)
    db.commit()
    assert metric not in out.written
    assert f"{metric}: ya hay un dato de otra fuente" in out.skipped
    rows = _facts(db, company, metric)
    assert [r.source_type for r in rows] == [source_type]
    # El resto de metricas si se escribe.
    assert len(out.written) == 4


def test_la_metodologia_no_enmascara_un_manual_en_el_motor(db):
    company = _company(db)
    _seed(db, company)
    _fact(db, company, "segment_launch_valuation_multiple", 6, unit="x", source_type="manual", year=2024)
    apply_sotp_methodology(db, company)
    db.commit()
    result = ValuationService().value_company(db, company)
    items = {i["metric"] for i in result.get("estimated_inputs") or []}
    assert "segment_launch_valuation_multiple" not in items
    assert "segment_space_systems_valuation_multiple" in items


@pytest.fixture()
def sin_loader_criteria():
    """Quita el loader criteria global: deja SOLO los predicados explicitos de tenant."""
    from sqlalchemy import event
    from sqlalchemy.orm import Session

    from app.core import database

    event.remove(Session, "do_orm_execute", database._scope_tenant_queries)
    try:
        yield
    finally:
        event.listen(Session, "do_orm_execute", database._scope_tenant_queries)


def _two_tenants():
    from app.models import Tenant

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as s:
        s.info["tenant_id"] = 2
        s.add_all([Tenant(id=2, external_id="t2"), Tenant(id=11, external_id="t11")])
        s.commit()
        company_id = _company(s).id
    return factory, company_id


def test_los_ingresos_de_otro_tenant_no_se_usan(sin_loader_criteria):
    factory, company_id = _two_tenants()
    with factory() as s:
        s.info["tenant_id"] = 11
        company = s.get(Company, company_id)
        _fact(s, company, "segment_launch_revenue", 199042000)
        _fact(s, company, "segment_space_systems_revenue", 402757000)
    with factory() as s:
        s.info["tenant_id"] = 2
        company = s.get(Company, company_id)
        out = apply_sotp_methodology(s, company)
        assert out.written == [] and out.reason == "sin ingresos por segmento"
    with factory() as s:
        s.info["tenant_id"] = 11
        company = s.get(Company, company_id)
        assert len(apply_sotp_methodology(s, company).written) == 5


def test_un_dato_de_otro_tenant_no_bloquea_la_escritura(sin_loader_criteria):
    factory, company_id = _two_tenants()
    for tenant in (2, 11):
        with factory() as s:
            s.info["tenant_id"] = tenant
            company = s.get(Company, company_id)
            _fact(s, company, "segment_launch_revenue", 199042000)
            _fact(s, company, "segment_space_systems_revenue", 402757000)
    with factory() as s:
        s.info["tenant_id"] = 11
        company = s.get(Company, company_id)
        _fact(s, company, "holding_company_discount", 0.2, unit="decimal", source_type="manual")
    with factory() as s:
        s.info["tenant_id"] = 2
        company = s.get(Company, company_id)
        out = apply_sotp_methodology(s, company)
        assert "holding_company_discount" in out.written
