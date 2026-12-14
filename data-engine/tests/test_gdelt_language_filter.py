"""GDELT: solo se ingieren artículos en inglés/español (o idioma desconocido)."""

import asyncio

from app.services.connectors.gdelt import GDELTConnector


class _FakeClient:
    def __init__(self, articles):
        self._articles = articles

    async def news_search(self, query, max_records=50):
        return {"articles": self._articles}


def _article(url, language):
    return {
        "url": url,
        "title": f"Title for {url}",
        "seendate": "20261018T120000Z",
        "domain": "example.com",
        "language": language,
    }


def test_poll_skips_known_non_en_es_languages():
    articles = [
        _article("https://x.test/en", "English"),
        _article("https://x.test/es", "Spanish"),
        _article("https://x.test/ru", "Russian"),
        _article("https://x.test/de", "German"),
        _article("https://x.test/unknown", None),
    ]
    connector = GDELTConnector(client=_FakeClient(articles))
    result = asyncio.run(connector.poll("gold OR oro"))
    urls = [item.url for item in result.items]
    assert urls == ["https://x.test/en", "https://x.test/es", "https://x.test/unknown"]


def test_poll_only_ingests_headline_link_and_discovery_metadata():
    valid = _article("https://x.test/metadata", "Spanish")
    valid.update(snippet="Text owned by publisher", socialimage="https://x.test/photo", seendate=1)
    invalid = [
        {**valid, "url": None},
        {**valid, "url": {"not": "a link"}},
        {**valid, "url": "file:///not-a-news-link"},
        {**valid, "url": "https://user:secret@example.test/news"},
        {**valid, "url": "https://x.test/empty-title", "title": " "},
    ]
    result = asyncio.run(GDELTConnector(client=_FakeClient([valid, *invalid])).poll("gold OR oro"))
    assert result.status == "ok"
    assert len(result.items) == 1
    item = result.items[0]
    assert item.url == valid["url"]
    assert item.title == valid["title"]
    assert not item.summary
    assert "social_image" not in item.metadata
    assert item.published_at is None
