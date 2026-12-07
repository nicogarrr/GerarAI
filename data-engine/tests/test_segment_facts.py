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


def test_emisor_no_revisado_descubre_miembros_pero_exige_consolidado(db):
    company = _company(db, ticker="ZZZ")
    out = backfill_segment_facts(
        db, company, cik=CIK, **dict(zip(("fetch_json", "fetch_bytes"), _fetchers(_instance())))
    )
    assert out.facts_written == 0
    assert "segment:2025-12-31:FY:sin_consolidado" in out.skipped_axes
    assert "2025-12-31:FY" in out.skipped_periods


def test_sin_instancia_o_sin_hechos_devuelve_motivo(db):
    company = _company(db)
    out = backfill_segment_facts(
        db,
        company,
        cik=CIK,
        fetch_json=lambda u: {"filings": {"recent": {"form": []}}},
        fetch_bytes=lambda u: b"",
    )
    assert out.skipped_reason == "sin instancia 10-K bajo este CIK"
    bare = '<?xml version="1.0"?><xbrl xmlns="http://www.xbrl.org/2003/instance"></xbrl>'
    out = backfill_segment_facts(
        db, company, cik=CIK, **dict(zip(("fetch_json", "fetch_bytes"), _fetchers(bare)))
    )
    assert out.skipped_reason == "sin hechos de segmento, geografia ni producto"


GEO = "us-gaap:StatementGeographicalAxis"
PROD = "srt:ProductOrServiceAxis"
REV = "us-gaap:Revenues"


def _rev(cid: str, value: int, tag: str = "us-gaap:Revenues") -> str:
    return f'<{tag} contextRef="{cid}" unitRef="usd" scale="3">{value}</{tag}>'


def _axes_instance(*, geo_us=300000, geo_row=301799, tag="us-gaap:Revenues") -> str:
    ctxs = (
        _ctx("us", [(GEO, "country:USMember")])
        + _ctx("row", [(GEO, "rklb:RestOfWorldMember")])
        + _ctx("hw", [(PROD, "rklb:HardwareProductMember")])
        + _ctx("sv", [(PROD, "rklb:ServicesMember")])
        + _ctx(
            "a1",
            [
                (AXIS, "rklb:IphoneMember"),
                ("us-gaap:ConsolidationItemsAxis", "us-gaap:OperatingSegmentsMember"),
            ],
        )
        + _ctx(
            "a2",
            [(AXIS, "rklb:MacMember"), ("us-gaap:ConsolidationItemsAxis", "us-gaap:OperatingSegmentsMember")],
        )
        + _ctx("tot", [(AXIS, "us-gaap:OperatingSegmentsMember")])
        + _ctx(
            "bad",
            [
                (AXIS, "rklb:MacMember"),
                ("us-gaap:ConsolidationItemsAxis", "us-gaap:CorporateNonSegmentMember"),
            ],
        )
    )
    facts = "".join(
        [
            _rev("us", geo_us, tag),
            _rev("row", geo_row, tag),
            _rev("hw", 400000, tag),
            _rev("sv", 201799, tag),
            _rev("a1", 400000, tag),
            _rev("a2", 201799, tag),
            _rev("tot", 601799, tag),
            _rev("bad", 5, tag),
        ]
    )
    return f"""<?xml version="1.0"?>
<xbrl xmlns="http://www.xbrl.org/2003/instance" xmlns:iso4217="http://www.xbrl.org/2003/iso4217"
      xmlns:us-gaap="http://fasb.org/us-gaap/2025" xmlns:rklb="http://x">
  <unit id="usd"><measure>iso4217:USD</measure></unit>{ctxs}{facts}
</xbrl>"""


def _run(db, xml, ticker="ZZZ", consolidated=601799000):
    company = _company(db, ticker=ticker)
    _consolidated(db, company, consolidated)
    return backfill_segment_facts(
        db, company, cik=CIK, **dict(zip(("fetch_json", "fetch_bytes"), _fetchers(xml)))
    )


def test_tres_ejes_separados_con_prefijo_y_tag_revenues(db):
    out = _run(db, _axes_instance())
    p = "2025-12-31:FY"
    assert dict(out.written_by_axis) == {"geo": 2, "product": 2, "segment": 2}
    geo = _facts(db, "geo_")
    assert geo[("geo_us_revenue", p)].value == Decimal(300000000)
    assert geo[("geo_rest_of_world_revenue", p)].value == Decimal(301799000)
    prod = _facts(db, "product_")
    assert prod[("product_hardware_product_revenue", p)].value == Decimal(400000000)
    assert prod[("product_services_revenue", p)].value == Decimal(201799000)
    seg = _facts(db, "segment_")
    assert seg[("segment_iphone_revenue", p)].value == Decimal(400000000)
    assert ("segment_mac_revenue", p) in seg
    assert len(db.scalars(select(FinancialFact).where(FinancialFact.metric != "revenue")).all()) == 6


def test_acepta_sales_revenue_net(db):
    out = _run(db, _axes_instance(tag="us-gaap:SalesRevenueNet"))
    assert out.facts_written == 6


def test_miembro_agregado_y_otra_consolidacion_no_se_escriben(db):
    _run(db, _axes_instance())
    names = {f.metric for f in db.scalars(select(FinancialFact)).all()}
    assert not [n for n in names if "operating_segments" in n]
    # MacMember con CorporateNonSegment (5) no pisa el hecho real de Mac.
    assert _facts(db)[("segment_mac_revenue", "2025-12-31:FY")].value == Decimal(201799000)


def test_un_eje_que_no_cuadra_se_descarta_y_los_demas_se_escriben(db):
    out = _run(db, _axes_instance(geo_us=290000))
    assert "geo:2025-12-31:FY:no_cuadra" in out.skipped_axes
    assert _facts(db, "geo_") == {}
    assert dict(out.written_by_axis) == {"product": 2, "segment": 2}


def test_geo_sin_consolidado_no_se_escribe(db):
    company = _company(db, ticker="ZZZ")
    out = backfill_segment_facts(
        db, company, cik=CIK, **dict(zip(("fetch_json", "fetch_bytes"), _fetchers(_axes_instance())))
    )
    assert out.facts_written == 0
    assert "geo:2025-12-31:FY:sin_consolidado" in out.skipped_axes


def test_geo_y_producto_no_escriben_coste_ni_beneficio_bruto(db):
    extra = _ctx("us", [(GEO, "country:USMember")])
    xml = _axes_instance().replace(
        "</xbrl>",
        '<us-gaap:GrossProfit contextRef="us" unitRef="usd" scale="3">9</us-gaap:GrossProfit></xbrl>',
    )
    xml = xml.replace("<unit", extra.replace('id="us"', 'id="usx"') + "<unit", 1)
    _run(db, xml)
    assert not [k for k in _facts(db, "geo_") if not k[0].endswith("_revenue")]


def test_idempotente_en_los_tres_ejes(db):
    company = _company(db, ticker="ZZZ")
    _consolidated(db, company, 601799000)
    kw = dict(zip(("fetch_json", "fetch_bytes"), _fetchers(_axes_instance())))
    assert backfill_segment_facts(db, company, cik=CIK, **kw).facts_written == 6
    assert backfill_segment_facts(db, company, cik=CIK, **kw).facts_written == 0


def test_valor_contradictorio_en_geo_descarta_ese_eje(db):
    xml = _axes_instance().replace("</xbrl>", _rev("us", 1) + "</xbrl>")
    out = _run(db, xml)
    assert "geo:2025-12-31:FY:valor_contradictorio" in out.skipped_axes
    assert _facts(db, "geo_") == {}


def test_member_slug():
    from app.services.segment_facts_service import member_slug

    assert member_slug("country:USMember") == "us"
    assert member_slug("x:UnitedStatesMember") == "united_states"
    assert member_slug("x:GreaterChinaMember") == "greater_china"
    assert member_slug("x:" + "A" * 80 + "Member") is None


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


def _aapl_ctx(order: str) -> str:
    cons = ("us-gaap:ConsolidationItemsAxis", "us-gaap:OperatingSegmentsMember")
    a, b = (
        (cons, (AXIS, "rklb:IphoneMember"))
        if order == "consolidation_first"
        else ((AXIS, "rklb:IphoneMember"), cons)
    )
    return _ctx("a1", [a, b])


def _aapl_xml(order: str) -> str:
    return f"""<?xml version="1.0"?>
<xbrl xmlns="http://www.xbrl.org/2003/instance" xmlns:iso4217="http://www.xbrl.org/2003/iso4217"
      xmlns:us-gaap="http://fasb.org/us-gaap/2025" xmlns:rklb="http://x">
  <unit id="usd"><measure>iso4217:USD</measure></unit>{_aapl_ctx(order)}{_rev("a1", 601799)}
</xbrl>"""


@pytest.mark.parametrize("order", ["consolidation_first", "segment_first"])
def test_forma_aapl_en_ambos_ordenes_de_dimension(db, order):
    # Medido en el 10-K real de AAPL: ConsolidationItemsAxis va ANTES del segmento.
    out = _run(db, _aapl_xml(order))
    assert out.facts_written == 1
    assert _facts(db)[("segment_iphone_revenue", "2025-12-31:FY")].value == Decimal(601799000)


def test_eje_sin_ingresos_no_se_escribe_aunque_haya_consolidado(db):
    xml = _aapl_xml("segment_first").replace(
        _rev("a1", 601799),
        '<us-gaap:CostOfRevenue contextRef="a1" unitRef="usd" scale="3">5</us-gaap:CostOfRevenue>',
    )
    out = _run(db, xml)
    assert out.facts_written == 0
    assert "segment:2025-12-31:FY:sin_ingresos_para_cuadrar" in out.skipped_axes
    assert db.scalars(select(Document).where(Document.title.like("SEC XBRL instance%"))).all() == []


def test_no_crea_documento_de_procedencia_si_no_escribe(db):
    out = _run(db, _axes_instance(geo_us=1), consolidated=1)
    assert out.facts_written == 0
    assert db.scalars(select(Document).where(Document.title.like("SEC XBRL instance%"))).all() == []


def test_contradiccion_en_coste_descarta_todo_el_eje_de_segmentos(db):
    xml = _aapl_xml("segment_first").replace(
        "</xbrl>",
        '<us-gaap:CostOfRevenue contextRef="a1" unitRef="usd" scale="3">5</us-gaap:CostOfRevenue>'
        '<us-gaap:CostOfRevenue contextRef="a1" unitRef="usd" scale="3">6</us-gaap:CostOfRevenue></xbrl>',
    )
    out = _run(db, xml)
    assert out.facts_written == 0
    assert "segment:2025-12-31:FY:valor_contradictorio" in out.skipped_axes


def test_las_peticiones_por_defecto_pasan_por_el_pacer_sec(monkeypatch):
    from app.services import segment_facts_service as svc

    calls: list[str] = []
    monkeypatch.setattr(svc.sec_pacing.pacer, "wait_sync", lambda: calls.append("wait"))
    monkeypatch.setattr(svc, "_raw_fetch_json", lambda url: calls.append("json") or {})
    monkeypatch.setattr(svc, "_raw_fetch_bytes", lambda url: calls.append("bytes") or b"")
    svc._paced_fetch_json("https://data.sec.gov/x")
    svc._paced_fetch_bytes("https://www.sec.gov/y")
    assert calls == ["wait", "json", "wait", "bytes"]


def test_eje_repetido_en_el_contexto_se_descarta(db):
    # Dos miembros del mismo eje en un contexto: ambiguo, no se atribuye a ninguno.
    xml = _aapl_xml("segment_first").replace(
        _aapl_ctx("segment_first"),
        _ctx("a1", [(AXIS, "rklb:IphoneMember"), (AXIS, "rklb:MacMember")]),
    )
    out = _run(db, xml)
    assert out.facts_written == 0
    assert _facts(db) == {}
