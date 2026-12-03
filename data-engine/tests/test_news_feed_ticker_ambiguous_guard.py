"""El ticker que trae un feed por consulta (GDELT/RSS) no vincula sin cita explicita.

Repros reales:
- (news ids 411767/411828) GDELT busca por empresa con «("C3.ai, Inc." OR AI)»
  y «AI» casa con cualquier articulo del sector IA; el titular «Profitmind
  Launches Awase, Bringing Competitive Intelligence to Every Product a
  Retailer Sells» quedo vinculado a C3.ai (ticker AI) por el ticker del feed,
  sin que el texto citara a la empresa.
- (QA movil prod 3-dic-2026, news ids 1594088+): 27 de las 30 ultimas filas
  bajo BRK.B eran notas RSS ajenas (Business Wire: Jazz, Infobip, Megaport;
  KTVB/KETV locales) vinculadas a Berkshire por el ticker del feed; solo 3
  citaban a Berkshire Hathaway.

Regla: en carriles NO autoritativos el vinculo por ticker de feed exige
SIEMPRE que el texto cite a la empresa (emisor/ticker explicito, no texto
libre), para cualquier ticker, ambiguo o no. Los carriles autoritativos (SEC
por CIK, IR de la propia empresa) y el envio manual por la API conservan el
vinculo directo. Los carriles Yahoo/Google ya filtran por cita en el titular
antes de ingerir, asi que no pierden nada.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company
from app.schemas.api import NewsFeedItem
from app.services.news_service import NewsService

PROFITMIND_HEADLINE = (
    "Profitmind Launches Awase, Bringing Competitive Intelligence "
    "to Every Product a Retailer Sells"
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db: Session, ticker: str, name: str) -> Company:
    company = Company(
        ticker=ticker, name=name, exchange="NYSE", currency="USD",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _ingest(db: Session, item: NewsFeedItem, connector: str | None):
    return NewsService().ingest_news_items(db, [item], connector=connector)


def test_gdelt_sector_article_does_not_link_to_c3ai(db):
    """El titular de Profitmind con ticker de feed AI NO se vincula a C3.ai."""
    c3ai = _company(db, "AI", "C3.ai, Inc.")
    result = _ingest(
        db,
        NewsFeedItem(
            ticker="AI",
            title=PROFITMIND_HEADLINE,
            text="Profitmind announced the launch of Awase, a competitive intelligence platform.",
            source="GlobeNewswire",
            url="https://wire.test/profitmind-awase",
        ),
        connector="gdelt",
    )
    assert result.created == 1
    assert result.events[0].ticker != c3ai.ticker
    assert result.events[0].ticker is None


def test_gdelt_legit_c3ai_brand_headline_still_links(db):
    """La noticia que cita la marca «C3.ai» si se vincula con el ticker del feed."""
    c3ai = _company(db, "AI", "C3.ai, Inc.")
    result = _ingest(
        db,
        NewsFeedItem(
            ticker="AI",
            title="C3.ai Announces Date for Third Quarter Fiscal 2027 Financial Results",
            text="C3.ai will release results after market close.",
            source="GlobeNewswire",
            url="https://wire.test/c3ai-q3-date",
        ),
        connector="gdelt",
    )
    assert result.created == 1
    assert result.events[0].ticker == c3ai.ticker


def test_gdelt_legit_c3ai_exchange_anchor_still_links(db):
    c3ai = _company(db, "AI", "C3.ai, Inc.")
    result = _ingest(
        db,
        NewsFeedItem(
            ticker="AI",
            title="C3.ai (NYSE: AI) Reports Fiscal Second Quarter Results",
            text=None,
            source="feed",
            url="https://wire.test/c3ai-q2",
        ),
        connector="gdelt",
    )
    assert result.created == 1
    assert result.events[0].ticker == c3ai.ticker


def test_sec_lane_keeps_authoritative_ticker_link(db):
    """Un filing SEC (CIK de la empresa) se vincula aunque el titular no la cite."""
    c3ai = _company(db, "AI", "C3.ai, Inc.")
    result = _ingest(
        db,
        NewsFeedItem(
            ticker="AI",
            title="8-K presentado ante la SEC",
            text=None,
            source="SEC",
            url="https://www.sec.gov/Archives/edgar/data/1577526/000157752626000123/a.htm",
        ),
        connector="sec",
    )
    assert result.created == 1
    assert result.events[0].ticker == c3ai.ticker


def test_manual_api_submission_keeps_explicit_ticker(db):
    """El envio manual por la API (connector=None) es explicito: vinculo directo."""
    c3ai = _company(db, "AI", "C3.ai, Inc.")
    result = _ingest(
        db,
        NewsFeedItem(
            ticker="AI",
            title="Nota sobre el sector de inteligencia artificial",
            text=None,
            source="manual",
            url=None,
        ),
        connector=None,
    )
    assert result.created == 1
    assert result.events[0].ticker == c3ai.ticker


def test_unambiguous_feed_ticker_without_citation_does_not_link(db):
    """Cambio de pin justificado (QA movil prod 3-dic-2026): antes un ticker
    «sin ambiguedad» de un feed por consulta vinculaba directo aunque el
    titular no citara a la empresa; ese bypass es la causa de las filas basura
    de BRK.B en prod. Ahora cualquier carril no autoritativo exige cita.
    """
    _company(db, "MSFT", "Microsoft Corporation")
    result = _ingest(
        db,
        NewsFeedItem(
            ticker="MSFT",
            title="Unrelated headline with no company mention at all",
            text=None,
            source="feed",
            url="https://wire.test/unrelated",
        ),
        connector="gdelt",
    )
    assert result.created == 1
    assert result.events[0].ticker is None


def test_unambiguous_feed_ticker_with_company_citation_still_links(db):
    """Ticker sin ambiguedad con cita del nombre: el vinculo se mantiene."""
    msft = _company(db, "MSFT", "Microsoft Corporation")
    result = _ingest(
        db,
        NewsFeedItem(
            ticker="MSFT",
            title="Microsoft raises quarterly dividend by 10%",
            text=None,
            source="feed",
            url="https://wire.test/msft-dividend",
        ),
        connector="gdelt",
    )
    assert result.created == 1
    assert result.events[0].ticker == msft.ticker


def test_rss_brkb_junk_headline_does_not_link(db):
    """Repro prod 3-dic-2026: nota RSS de «Think on Your Feet» bajo BRK.B."""
    _company(db, "BRK.B", "Berkshire Hathaway Inc.")
    result = _ingest(
        db,
        NewsFeedItem(
            ticker="BRK.B",
            title="Think on Your Feet presenta Jazz, un nuevo instructor de comunicacion de IA",
            text="Jazz es un coach de comunicacion basado en inteligencia artificial.",
            source="Business Wire",
            url="https://wire.test/jazz",
        ),
        connector="rss",
    )
    assert result.created == 1
    assert result.events[0].ticker is None


def test_ir_lane_keeps_authoritative_ticker_link(db):
    """Deuda auditor #6778 (1): el IR propio de la empresa (connector=ir) es
    carril autoritativo: vincula aunque el texto no la cite."""
    msft = _company(db, "MSFT", "Microsoft Corporation")
    result = _ingest(
        db,
        NewsFeedItem(
            ticker="MSFT",
            title="Actualizacion del programa de recompra",
            text=None,
            source="ir",
            url="https://ir.test/msft-buyback",
        ),
        connector="ir",
    )
    assert result.created == 1
    assert result.events[0].ticker == msft.ticker


def test_citation_in_body_only_still_links(db):
    """Deuda auditor #6778 (2): la cita puede estar solo en el cuerpo; no
    hace falta que este en el titular."""
    msft = _company(db, "MSFT", "Microsoft Corporation")
    result = _ingest(
        db,
        NewsFeedItem(
            ticker="MSFT",
            title="Quarterly update from a software giant",
            text="Microsoft said revenue grew 12% in the quarter.",
            source="feed",
            url="https://wire.test/msft-body-citation",
        ),
        connector="gdelt",
    )
    assert result.created == 1
    assert result.events[0].ticker == msft.ticker


def test_dedup_and_competitor_filter_ignore_injected_prefix(db):
    """Deuda auditor #6778 (3): el ticker que la ingesta antepone al texto
    como contexto NO aporta empresa al dedup ni al filtro de competidor: un
    item basura queda desvinculado (company=None) y la dedup opera sobre la
    noticia sin vincular (la segunda llegada del mismo item es duplicado).
    """
    _company(db, "MSFT", "Microsoft Corporation")
    item = NewsFeedItem(
        ticker="MSFT",
        title="Unrelated headline with no company mention at all",
        text=None,
        source="feed",
        url="https://wire.test/unrelated-dedup",
    )
    first = _ingest(db, item, connector="gdelt")
    assert first.created == 1
    assert first.events[0].ticker is None
    second = _ingest(db, item, connector="gdelt")
    assert second.created == 0
    assert second.skipped_duplicates == 1


def test_rss_brkb_headline_citing_berkshire_still_links(db):
    """La nota RSS que cita a Berkshire Hathaway si se vincula (repro prod: KETV)."""
    brkb = _company(db, "BRK.B", "Berkshire Hathaway Inc.")
    result = _ingest(
        db,
        NewsFeedItem(
            ticker="BRK.B",
            title="The Buffett Impact: How Berkshire Hathaway wealth has changed Omaha",
            text=None,
            source="KETV",
            url="https://wire.test/buffett-omaha",
        ),
        connector="rss",
    )
    assert result.created == 1
    assert result.events[0].ticker == brkb.ticker


def test_gdelt_strict_ticker_visa_headline_does_not_link(db):
    """CPT (visado de estudiantes) con ticker de feed: sin cita de Camden, no vincula."""
    _company(db, "CPT", "Camden Property Trust")
    result = _ingest(
        db,
        NewsFeedItem(
            ticker="CPT",
            title="CPT Work Authorization Guide for F-1 Students in 2026",
            text="Curricular Practical Training lets students work during their studies.",
            source="feed",
            url="https://wire.test/cpt-visa",
        ),
        connector="gdelt",
    )
    assert result.created == 1
    assert result.events[0].ticker is None


def test_gdelt_strict_ticker_legit_headline_still_links(db):
    camden = _company(db, "CPT", "Camden Property Trust")
    result = _ingest(
        db,
        NewsFeedItem(
            ticker="CPT",
            title="Camden Property Trust Reports Third Quarter Results",
            text="The REIT posted quarterly funds from operations above consensus.",
            source="feed",
            url="https://wire.test/cpt-q3",
        ),
        connector="gdelt",
    )
    assert result.created == 1
    assert result.events[0].ticker == camden.ticker
