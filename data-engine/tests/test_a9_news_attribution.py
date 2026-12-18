"""Ticker reuse must not mix the former ETF with SpaceX's Nasdaq listing."""

from datetime import UTC, datetime
from types import SimpleNamespace

from app.services import news_service
from app.services.company_aliases import LINK_RELATED, CompanyLink
from app.services.connectors.base import ConnectorItem, ConnectorResult
from app.services.news_related_tickers import CompanyRef, build_index, mentioned_companies
from app.services.news_service import NewsService, _ticker_evidence_level
from app.services.spcx_news_identity import spcx_matches_listing
from app.services.ticker_news_lane import _cites_company_in_title, label_google, label_yahoo

SPACEX = SimpleNamespace(ticker="SPCX", name="Space Exploration Technologies Corp.")
OLD_FUND = SimpleNamespace(ticker="SPCX", name="The SPAC and New Issue ETF")
APRIL_6 = datetime(2026, 4, 6, 14, tzinfo=UTC)
APRIL_7 = datetime(2026, 4, 7, 14, tzinfo=UTC)
JUNE_11 = datetime(2026, 6, 11, 14, tzinfo=UTC)
JUNE_12 = datetime(2026, 6, 12, 14, tzinfo=UTC)


def test_company_identity_and_listing_dates():
    assert _cites_company_in_title(SPACEX, "SpaceX launches Starship")
    assert not _cites_company_in_title(OLD_FUND, "SpaceX launches Starship")
    assert spcx_matches_listing(SPACEX, "SpaceX launches Starship", JUNE_12)
    assert not spcx_matches_listing(SPACEX, "NASDAQ: SPCX posts results", JUNE_11)
    assert not spcx_matches_listing(SPACEX, "SPCX ETF posts results", JUNE_12)
    assert not spcx_matches_listing(SPACEX, "NASDAQ: SPCX posts results", None)
    assert spcx_matches_listing(OLD_FUND, "SPCX ETF posts results", APRIL_6)
    assert not spcx_matches_listing(OLD_FUND, "SPCX ETF posts results", APRIL_7)


def test_unknown_master_identity_and_etf_name_variants_abstain():
    unknown = SimpleNamespace(ticker="SPCX", name="")
    assert not spcx_matches_listing(unknown, "SpaceX launches Starship", JUNE_12)
    assert not spcx_matches_listing(unknown, "SPCX ETF posts results", APRIL_6)
    assert not spcx_matches_listing(
        SPACEX, "SPAC and New Issue ETF adds SpaceX exposure", JUNE_12
    )
    assert not spcx_matches_listing(
        SPACEX, "Tuttle Capital SPCX adds SpaceX exposure", JUNE_12
    )


def test_both_ticker_feeds_drop_pre_ipo_history_but_keep_spacex():
    def feed():
        return ConnectorResult(source="rss", items=[
            ConnectorItem(source="rss", title="NASDAQ: SPCX posts results", published_at=APRIL_6),
            ConnectorItem(source="rss", title="SpaceX launches Starship", published_at=JUNE_12),
        ])

    for result in (label_google(feed(), SPACEX, _ticker_evidence_level), label_yahoo(feed(), SPACEX)):
        assert [item.title for item in result.items] == ["SpaceX launches Starship"]


def test_related_tickers_apply_same_history_boundary():
    by_name, by_ticker = build_index([CompanyRef(1, "SPCX", SPACEX.name, "USD")])
    assert [c.ticker for c in mentioned_companies("SpaceX launches", by_name, by_ticker, published_at=JUNE_12)] == ["SPCX"]
    assert mentioned_companies("SpaceX launches", by_name, by_ticker, published_at=JUNE_11) == []
    assert mentioned_companies("$SPCX and Tuttle announce ETF news", by_name, by_ticker, published_at=APRIL_6) == []
    by_name, by_ticker = build_index([CompanyRef(2, "SPCX", OLD_FUND.name, "USD")])
    assert mentioned_companies("SpaceX launches", by_name, by_ticker, published_at=JUNE_12) == []


def test_dual_issuer_signals_do_not_attribute_a_fund_headline_to_spacex():
    mixed = "Tuttle SPCX ETF adds SpaceX exposure after the listing"
    for published_at in (JUNE_12, None):
        for label in (lambda result: label_google(result, SPACEX, _ticker_evidence_level),
                      lambda result: label_yahoo(result, SPACEX)):
            feed = ConnectorResult(source="rss", items=[
                ConnectorItem(source="rss", title=mixed, published_at=published_at),
                ConnectorItem(source="rss", title="SpaceX launches Starship", published_at=published_at),
            ])
            assert [item.title for item in label(feed).items] == ["SpaceX launches Starship"]


def test_trusted_feed_filters_the_related_spcx_link_as_well(monkeypatch):
    asts = SimpleNamespace(ticker="ASTS", name="AST SpaceMobile")
    monkeypatch.setattr(news_service, "resolve_company", lambda db, ticker: asts)
    monkeypatch.setattr(news_service, "find_links", lambda db, text, primary: (
        primary, [CompanyLink(SPACEX, LINK_RELATED, "test")],
    ))
    service = NewsService()
    headline = "AST SpaceMobile compares its network with SpaceX"
    primary, related = service._links_for_item(None, headline, "ASTS", published_at=JUNE_11)
    assert primary is not None and primary.company is asts
    assert related == []
    _, related = service._links_for_item(None, headline, "ASTS", published_at=JUNE_12)
    assert [link.company for link in related] == [SPACEX]
    _, related = service._links_for_item(None, "AST SpaceMobile; Tuttle SPCX ETF adds SpaceX", "ASTS", published_at=JUNE_12)
    assert related == []
