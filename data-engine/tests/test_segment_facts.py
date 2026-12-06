"""Hechos por segmento (RKLB) desde la instancia XBRL del 10-K. Sin red.

Las cifras del fixture son las literales del 10-K FY2025 de Rocket Lab
(accn 0001819994-26-000013, nota de segmentos, USD): Launch Services 199.042k /
117.772k / 81.270k; Space Systems 402.757k / 276.846k / 125.911k.
"""

from __future__ import annotations

import io
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Company, Document, FinancialFact, Tenant
from app.services.connectors.sec_xbrl_instance import (
    SEGMENT_MONEY_TAGS,
    parse_instance_dimensioned_facts,
)
from app.services.segment_facts_service import backfill_segment_facts

CIK = "0001819994"
ACC = "000181999426000013"
INSTANCE_URL = f"https://www.sec.gov/Archives/edgar/data/1819994/{ACC}/rklb-20251231_htm.xml"
Q = "https://data.sec.gov/submissions/CIK0001819994.json"
INDEX = f"https://www.sec.gov/Archives/edgar/data/1819994/{ACC}/index.json"


def _ctx(cid: str, members: list[tuple[str, str]], start="2025-01-01", end="2025-12-31") -> str:
    seg = "".join(f'<explicitMember dimension="{axis}">{member}</explicitMember>' for axis, member in members)
    scope = f"<segment>{seg}</segment>" if seg else ""
    return (
        f'<context id="{cid}"><entity><identifier scheme="s">0001819994</identifier>{scope}</entity>'
        f"<period><startDate>{start}</startDate><endDate>{end}</endDate></period></context>"
    )


AXIS = "us-gaap:StatementBusinessSegmentsAxis"
LAUNCH = (AXIS, "rklb:LaunchServicesMember")
SPACE = (AXIS, "rklb:SpaceSystemsMember")


def _instance(extra: str = "", *, space_revenue: str = "402757") -> str:
    return f"""<?xml version="1.0"?>
<xbrl xmlns="http://www.xbrl.org/2003/instance" xmlns:iso4217="http://www.xbrl.org/2003/iso4217"
      xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:us-gaap="http://fasb.org/us-gaap/2025"
      xmlns:rklb="http://rocketlabusa.com/20251231">
  <unit id="usd"><measure>iso4217:USD</measure></unit>
  <unit id="eur"><measure>iso4217:EUR</measure></unit>
  <unit id="usdps"><divide><unitNumerator><measure>iso4217:USD</measure></unitNumerator><unitDenominator><measure>xbrli:shares</measure></unitDenominator></divide></unit>
  {_ctx("l", [LAUNCH])}{_ctx("s", [SPACE])}{_ctx("l24", [LAUNCH], "2024-01-01", "2024-12-31")}
  {_ctx("lp", [LAUNCH, (AXIS.replace("Statement", "Other"), "rklb:ProductsMember")])}
  {_ctx("lq", [LAUNCH], "2025-07-01", "2025-09-30")}{_ctx("tot", [])}
  <us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax contextRef="l" unitRef="usd" scale="3">199042</us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax>
  <us-gaap:CostOfRevenue contextRef="l" unitRef="usd" scale="3">117772</us-gaap:CostOfRevenue>
  <us-gaap:GrossProfit contextRef="l" unitRef="usd" scale="3">81270</us-gaap:GrossProfit>
  <us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax contextRef="s" unitRef="usd" scale="3">{space_revenue}</us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax>
  <us-gaap:CostOfRevenue contextRef="s" unitRef="usd" scale="3">276846</us-gaap:CostOfRevenue>
  <us-gaap:GrossProfit contextRef="s" unitRef="usd" scale="3">125911</us-gaap:GrossProfit>
  <us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax contextRef="l24" unitRef="usd" scale="3">125376</us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax>
  <us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax contextRef="l" unitRef="usd" scale="3">199042</us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax>
  <us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax contextRef="lp" unitRef="usd" scale="3">1</us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax>
  <us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax contextRef="lq" unitRef="usd" scale="3">55000</us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax>
  <us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax contextRef="tot" unitRef="usd" scale="3">601799</us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax>
  {_ctx("geo", [("srt:StatementGeographicalAxis", "rklb:LaunchServicesMember")])}
  <us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax contextRef="geo" unitRef="usd" scale="3">7</us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax>
  {extra}
</xbrl>
"""


def _fetchers(xml: str):
    def fetch_json(url: str) -> dict:
        if url == Q:
            return {
                "filings": {
                    "recent": {
                        "form": ["10-Q", "10-K"],
                        "accessionNumber": ["0001819994-26-000074", "0001819994-26-000013"],
                    }
                }
            }
        if url == INDEX:
            return {"directory": {"item": [{"name": "rklb-20251231.htm"}, {"name": "rklb-20251231_htm.xml"}]}}
        raise AssertionError(url)

    def fetch_bytes(url: str) -> bytes:
        assert url == INSTANCE_URL
        return xml.encode()

    return fetch_json, fetch_bytes


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(
        engine, tables=[Tenant.__table__, Company.__table__, Document.__table__, FinancialFact.__table__]
    )
    with Session(engine) as session:
        yield session


def _company(db: Session, ticker: str = "RKLB") -> Company:
    row = Company(
        ticker=ticker,
        name=f"{ticker} Corp",
        exchange="NASDAQ",
        currency="USD",
        sector="S",
        industry="I",
        company_type="operating",
        valuation_model="sotp",
    )
    db.add(row)
    db.commit()
    return row


def _facts(db: Session, prefix: str = "segment_") -> dict[tuple[str, str], FinancialFact]:
    rows = db.scalars(select(FinancialFact).where(FinancialFact.metric.like(f"{prefix}%"))).all()
    return {(f.metric, f.period): f for f in rows}


def test_parser_sin_extra_tags_no_ve_los_ingresos():
    facts = parse_instance_dimensioned_facts(io.BytesIO(_instance().encode()))
    assert facts == []


def test_parser_con_extra_tags_aplica_escala_y_exige_unidad_usd():
    tags = frozenset(SEGMENT_MONEY_TAGS)
    ok = parse_instance_dimensioned_facts(io.BytesIO(_instance().encode()), extra_tags=tags)
    launch = [
        f.value for f in ok if f.tag == "GrossProfit" and f.members == ((AXIS, "LaunchServicesMember"),)
    ]
    assert launch == [Decimal(81270000)]
    # Un beneficio bruto en EUR (misma estructura) no es USD: el hecho se descarta entero.
    eur_only = '<us-gaap:GrossProfit contextRef="l24" unitRef="eur" scale="3">5</us-gaap:GrossProfit>'
    parsed = parse_instance_dimensioned_facts(io.BytesIO(_instance(eur_only).encode()), extra_tags=tags)
    assert [f for f in parsed if f.tag == "GrossProfit" and f.end.year == 2024] == []
    # Un BPA (USD por accion) tampoco vale como magnitud monetaria.
    per_share = '<us-gaap:GrossProfit contextRef="l24" unitRef="usdps" scale="3">5</us-gaap:GrossProfit>'
    parsed = parse_instance_dimensioned_facts(io.BytesIO(_instance(per_share).encode()), extra_tags=tags)
    assert [f for f in parsed if f.tag == "GrossProfit" and f.end.year == 2024] == []


def test_escribe_los_seis_hechos_literales_con_procedencia(db):
    company = _company(db)
    out = backfill_segment_facts(
        db, company, cik=CIK, **dict(zip(("fetch_json", "fetch_bytes"), _fetchers(_instance())))
    )
    assert out.facts_written == 7 and out.skipped_reason is None
    facts = _facts(db)
    p25, p24 = "2025-12-31:FY", "2024-12-31:FY"
    assert facts[("segment_launch_revenue", p25)].value == Decimal(199042000)
    assert facts[("segment_launch_cost_of_revenue", p25)].value == Decimal(117772000)
    assert facts[("segment_launch_gross_profit", p25)].value == Decimal(81270000)
    assert facts[("segment_space_systems_revenue", p25)].value == Decimal(402757000)
    assert facts[("segment_space_systems_cost_of_revenue", p25)].value == Decimal(276846000)
    assert facts[("segment_space_systems_gross_profit", p25)].value == Decimal(125911000)
    assert facts[("segment_launch_revenue", p24)].value == Decimal(125376000)
    sample = facts[("segment_launch_revenue", p25)]
    assert sample.unit == "USD" and sample.source_type == "SEC" and sample.is_reported is True
    assert sample.fiscal_year == 2025 and sample.fiscal_quarter == "FY"
    assert sample.accession_number == "0001819994-26-000013"
    doc = db.get(Document, sample.source_id)
    assert doc.source_url == INSTANCE_URL
    assert doc.metadata_["segment_axis"] == "us-gaap:StatementBusinessSegmentsAxis"
    assert doc.metadata_["instance_url"] == INSTANCE_URL


def test_no_escribe_contrato_del_sotp_ni_ebitda_derivado(db):
    company = _company(db)
    backfill_segment_facts(
        db, company, cik=CIK, **dict(zip(("fetch_json", "fetch_bytes"), _fetchers(_instance())))
    )
    metrics = {f.metric for f in db.scalars(select(FinancialFact)).all()}
    assert not any(m.endswith("_operating_metric") or "multiple" in m or "ebitda" in m for m in metrics)
    assert metrics == {
        f"segment_{seg}_{m}"
        for seg in ("launch", "space_systems")
        for m in ("revenue", "cost_of_revenue", "gross_profit")
    }


def test_ignora_hechos_con_otra_dimension_y_trimestrales(db):
    company = _company(db)
    backfill_segment_facts(
        db, company, cik=CIK, **dict(zip(("fetch_json", "fetch_bytes"), _fetchers(_instance())))
    )
    values = {f.value for f in db.scalars(select(FinancialFact)).all()}
    assert Decimal(1000) not in values  # contexto con dos dimensiones
    assert Decimal(55000000) not in values  # trimestre
    assert Decimal(601799000) not in values  # sin dimension: lo cubre companyfacts


def test_es_idempotente(db):
    company = _company(db)
    kwargs = dict(zip(("fetch_json", "fetch_bytes"), _fetchers(_instance())))
    first = backfill_segment_facts(db, company, cik=CIK, **kwargs)
    second = backfill_segment_facts(db, company, cik=CIK, **kwargs)
    assert first.facts_written == 7 and second.facts_written == 0
    assert len(db.scalars(select(FinancialFact)).all()) == 7


def _consolidated(db: Session, company: Company, value: int) -> None:
    doc = Document(company_id=company.id, title="d", source_type="SEC")
    db.add(doc)
    db.flush()
    db.add(
        FinancialFact(
            company_id=company.id,
            metric="revenue",
            value=Decimal(value),
            unit="USD",
            period="2025-12-31:FY",
            fiscal_year=2025,
            fiscal_quarter="FY",
            source_id=doc.id,
            source_type="SEC",
            is_reported=True,
            confidence=Decimal("0.95"),
        )
    )
    db.commit()


def test_cuadra_con_el_consolidado_y_escribe(db):
    company = _company(db)
    _consolidated(db, company, 601799000)
    out = backfill_segment_facts(
        db, company, cik=CIK, **dict(zip(("fetch_json", "fetch_bytes"), _fetchers(_instance())))
    )
    assert "2025-12-31:FY" in out.periods and out.skipped_periods == ()


def test_no_escribe_un_ejercicio_que_no_cuadra_con_el_consolidado(db):
    company = _company(db)
    _consolidated(db, company, 700000000)
    out = backfill_segment_facts(
        db, company, cik=CIK, **dict(zip(("fetch_json", "fetch_bytes"), _fetchers(_instance())))
    )
    assert out.skipped_periods == ("2025-12-31:FY",)
    assert not [k for k in _facts(db) if k[1] == "2025-12-31:FY"]


def test_valor_contradictorio_para_la_misma_clave_se_descarta(db):
    company = _company(db)
    extra = '<us-gaap:GrossProfit contextRef="l" unitRef="usd" scale="3">99999</us-gaap:GrossProfit>'
    out = backfill_segment_facts(
        db, company, cik=CIK, **dict(zip(("fetch_json", "fetch_bytes"), _fetchers(_instance(extra))))
    )
    assert "2025-12-31:FY" in out.skipped_periods
    assert not [k for k in _facts(db) if k[1] == "2025-12-31:FY"]


def test_emisor_sin_segmentos_revisados_no_escribe(db):
    company = _company(db, ticker="ZZZ")
    out = backfill_segment_facts(
        db, company, cik=CIK, fetch_json=lambda u: 1 / 0, fetch_bytes=lambda u: 1 / 0
    )
    assert out.facts_written == 0 and out.skipped_reason == "emisor sin segmentos revisados"


def test_sin_instancia_o_sin_segmentos_devuelve_motivo(db):
    company = _company(db)
    out = backfill_segment_facts(
        db,
        company,
        cik=CIK,
        fetch_json=lambda u: {"filings": {"recent": {"form": []}}},
        fetch_bytes=lambda u: b"",
    )
    assert out.skipped_reason == "sin instancia 10-K"
    bare = '<?xml version="1.0"?><xbrl xmlns="http://www.xbrl.org/2003/instance"></xbrl>'
    out = backfill_segment_facts(
        db, company, cik=CIK, **dict(zip(("fetch_json", "fetch_bytes"), _fetchers(bare)))
    )
    assert out.skipped_reason == "sin hechos de segmento"


def test_cuadre_en_el_borde_de_la_tolerancia(db):
    # Brecha de ~0,4 % sobre el consolidado: dentro de 0,5 %, escribe.
    company = _company(db)
    _consolidated(db, company, round(601799000 * 1.004))
    out = backfill_segment_facts(
        db, company, cik=CIK, **dict(zip(("fetch_json", "fetch_bytes"), _fetchers(_instance())))
    )
    assert out.skipped_periods == () and "2025-12-31:FY" in out.periods
    assert len([k for k in _facts(db) if k[1] == "2025-12-31:FY"]) == 6


def test_desfase_de_0_6_por_ciento_salta_el_ejercicio(db):
    # Brecha de ~0,6 % sobre el consolidado: fuera de 0,5 %, no escribe.
    company = _company(db)
    _consolidated(db, company, round(601799000 * 1.006))
    out = backfill_segment_facts(
        db, company, cik=CIK, **dict(zip(("fetch_json", "fetch_bytes"), _fetchers(_instance())))
    )
    assert out.skipped_periods == ("2025-12-31:FY",)
    assert [k for k in _facts(db) if k[1] == "2025-12-31:FY"] == []


def test_brecha_exactamente_en_la_tolerancia_todavia_escribe(db):
    # Suma de segmentos 201.000.000 frente a un consolidado de 200.000.000: brecha
    # de 1.000.000 = 0,5 % exacto del consolidado. El borde es inclusivo.
    company = _company(db)
    _consolidated(db, company, 200000000)
    fetchers = _fetchers(_instance(space_revenue="1958"))
    out = backfill_segment_facts(db, company, cik=CIK, **dict(zip(("fetch_json", "fetch_bytes"), fetchers)))
    assert out.skipped_periods == () and "2025-12-31:FY" in out.periods
