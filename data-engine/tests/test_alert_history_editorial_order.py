"""News screening keeps its exclusions without scanning clearly unrelated items."""

from datetime import UTC, datetime

import pytest

from app.api.routes import news
from app.models.entities import Company, NewsEvent


@pytest.mark.parametrize(
    ("title", "expected", "scan"),
    [
        ("Microsoft reports quarterly earnings and raises guidance", False, True),
        ("Microsoft Xbox game review: a stunning adventure", True, True),
        ("An unrelated issuer reports quarterly earnings", True, False),
    ],
)
def test_editorial_scan_only_when_news_matches_the_issuer(monkeypatch, title, expected, scan):
    original = news.nonfinancial_noise_reason
    inspected = []

    def observe(**kwargs):
        inspected.append(kwargs["headline"])
        return original(**kwargs)

    monkeypatch.setattr(news, "nonfinancial_noise_reason", observe)
    company = Company(ticker="MSFT", name="Microsoft Corporation")
    event = NewsEvent(
        title=title,
        summary="Una descripción de prueba.",
        date=datetime(2026, 12, 20, tzinfo=UTC),
        source="Example Wire",
        url="https://example.test/article",
        metadata_={"public": True},
    )

    assert news._is_off_topic(event, company) is expected
    assert inspected == ([title] if scan else [])


def test_primary_source_and_unassigned_news_keep_their_distinct_rules():
    event = NewsEvent(
        title="Xbox game review: a stunning adventure",
        date=datetime(2026, 12, 20, tzinfo=UTC),
        source="Example Wire",
        url="https://example.test/article",
        metadata_={"public": True},
    )
    company = Company(ticker="MSFT", name="Microsoft Corporation")
    assert news._is_off_topic(event, None)
    event.metadata_ = {"public": True, "connector": "sec"}
    assert not news._is_off_topic(event, company)


def test_verified_alias_confirms_identity_but_does_not_allow_editorial_noise():
    company = Company(ticker="MSFT", name="Microsoft Corporation")
    event = NewsEvent(
        title="Xbox game review: a stunning adventure",
        date=datetime(2026, 12, 20, tzinfo=UTC),
        source="Example Wire",
        url="https://example.test/article",
        metadata_={"public": True, "vinculo": {"tipo": "sobre", "via": "alias:Xbox"}},
    )
    assert news._is_off_topic(event, company)
    event.title = "Xbox platform revenue rises after new subscription launch"
    assert not news._is_off_topic(event, company)
