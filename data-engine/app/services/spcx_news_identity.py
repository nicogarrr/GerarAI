"""Separate SpaceX from the ETF that previously used the same ticker."""

import re
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

# SEC listing term sheet: https://www.sec.gov/Archives/edgar/data/1181412/000162828026042466/spaceexplorationtechnologi.htm
# ETF ticker change: https://www.sec.gov/Archives/edgar/data/1719812/000199937126007611/cist-497_040226.htm
FIRST_TRADE = date(2026, 6, 12)
ETF_RENAME = date(2026, 4, 7)
ET = ZoneInfo("America/New_York")
_SPACEX = re.compile(r"\b(?:spacex|space exploration technologies|starlink)\b", re.I)
_ETF = re.compile(r"\b(?:the spac and new issue etf|spac and new issue etf|spck|spcx\s+(?:fund|etf)|tuttle(?:\s+capital)?)\b", re.I)
_ETF_NAME = re.compile(r"\b(?:spac and new issue|tuttle)\b", re.I)


def is_spacex_listing(company) -> bool:
    return (company.ticker or "").upper() == "SPCX" and bool(_SPACEX.search(company.name or ""))


def spcx_matches_listing(company, text: str, published_at: datetime | None) -> bool:
    """Date alone never overrides an explicit reference to the other issuer."""
    if (company.ticker or "").upper() != "SPCX":
        return True
    # Persisted SQLite timestamps may be naive UTC; provider datetimes are aware.
    day = None
    if published_at is not None:
        day = (published_at if published_at.tzinfo else published_at.replace(tzinfo=UTC)).astimezone(ET).date()
    issuer_named = bool(_SPACEX.search(text))
    etf_named = bool(_ETF.search(text))
    if not is_spacex_listing(company) and not _ETF_NAME.search(company.name or ""):
        # Identidad maestra desconocida (nombre ausente u otro emisor):
        # atribuir por el ticker reutilizado seria inventar el emisor.
        return False
    if is_spacex_listing(company):
        # The issuer can appear as an ETF holding in the same headline.
        # Neither an explicit SpaceX name nor a modern date resolves that ambiguity.
        return not etf_named and (day is None or day >= FIRST_TRADE) and (issuer_named or day is not None)
    # A stale master row for the former ETF cannot stand in for today's listing.
    return not issuer_named and etf_named and day is not None and day < ETF_RENAME
