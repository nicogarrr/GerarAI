"""Relevancia conservadora: solo baja materialidad, nunca descarta."""

from types import SimpleNamespace

from app.services.materiality_service import (
    UNRELATED_NEWS_MAX_MATERIALITY,
    is_unrelated_generic_news,
    mentions_company,
)

AAPL = SimpleNamespace(ticker="AAPL", name="Apple Inc.")


def test_mentions_ticker_or_name():
    assert mentions_company("Apple unveils new iPhone", AAPL)
    assert mentions_company("AAPL shares rise", AAPL)
    assert not mentions_company("CoreWeave signs new cloud contract", AAPL)
    assert not mentions_company("Robinhood KPI for September", AAPL)


def test_mentions_verified_alias_without_ticker_or_legal_name():
    # Gate 2026-12-21 (tras #10876): _cites_company aceptaba el alias
    # verificado y mentions_company lo vetaba despues; la noticia material
    # guardada salia en el Cerebro como «sin noticias materiales».
    asts = SimpleNamespace(ticker="ASTS", name="ASTS Inc")
    assert mentions_company("AST SpaceMobile anuncia acuerdo con operadora europea", asts)
    assert mentions_company("BlueBirds launch delayed", asts)
    googl = SimpleNamespace(ticker="GOOGL", name="Alphabet Inc")
    assert mentions_company("Google unveils new model", googl)
    # Plural del producto: cita igual que el singular.
    assert mentions_company("iPhones may be falling shy of the sales mark", AAPL)
    assert not mentions_company("CoreWeave signs new cloud contract", asts)


def test_cites_company_accepts_alias_plural():
    from app.services.ticker_news_lane import _cites_company

    aapl = SimpleNamespace(ticker="AAPL", name="AAPL Inc")
    assert _cites_company(aapl, "Apple stock at a record high given slowing iPhone 18 demand?", "")
    assert _cites_company(aapl, "Apple's new crop of iPhones may fall shy of the sales mark", "")
    assert not _cites_company(aapl, "CoreWeave signs new cloud contract", "")


def test_generic_source_unrelated_is_flagged():
    assert is_unrelated_generic_news("CoreWeave signs cloud deal", AAPL, "news", "https://x.com/a")
    assert UNRELATED_NEWS_MAX_MATERIALITY < 7


def test_filing_or_related_never_flagged():
    assert not is_unrelated_generic_news("Apple unveils iPhone", AAPL, "news", "https://x.com/a")
    assert not is_unrelated_generic_news(
        "Current report", AAPL, "sec_filing", "https://www.sec.gov/Archives/x"
    )
    assert not is_unrelated_generic_news("Whatever", None, "news", None)
