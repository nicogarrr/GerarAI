"""ITU listing connector: every fail-closed branch with small synthetic pages."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.entities import Base, ITUNotice, Tenant
from app.services import itu_listing_connector as module
from app.services.itu_listing_connector import (
    COLUMNS,
    ITUCandidate,
    _parse_page,
    discover_itu_notices,
    parse_listing,
    persist_unassigned_notices,
)

ROW = ["D2026-84958", "123", "F", "ORG", "SAT-1", "10E", "24.09.2026", "A", "R", "M"]


def page(rows=None, *, total=1, skip=0, take=30, headings=None, paging="auto", tables=1, total_attr="auto"):
    rows = [(("1", ROW))] if rows is None else rows
    paging_value = json.dumps({"Skip": skip, "Take": take}) if paging == "auto" else paging
    total_value = str(total) if total_attr == "auto" else total_attr
    head = "".join(f"<th>{c}</th>" for c in (headings or COLUMNS))
    body = "".join(
        f'<tr data-submission-id="{sid}">' + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"
        for sid, cells in rows
    )
    one = (f'<table id="publication-table" data-paging=\'{paging_value}\' data-total-items="{total_value}">'
           f"<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>")
    return ("<html><body>" + one * tables + "</body></html>").encode()


def test_valid_page_parses():
    items, total = _parse_page(page(), skip=0)
    assert total == 1 and items[0].submission_id == "1"
    assert parse_listing(page(), max_rows=1)[0].reference == "D2026-84958"


@pytest.mark.parametrize("kwargs", [{"skip": -1}, {"skip": 0, "take": 10}])
def test_parser_bounds_are_enforced(kwargs):
    with pytest.raises(ValueError, match="bounded"):
        _parse_page(page(), **kwargs)


def test_oversized_page_is_rejected():
    with pytest.raises(ValueError, match="bounded"):
        _parse_page(b"x" * (1024 * 1024 + 1), skip=0)


@pytest.mark.parametrize(("raw", "message"), [
    (page(tables=0), "table unavailable"),
    (page(tables=2), "table unavailable"),
    (page(headings=COLUMNS[::-1]), "headings changed"),
    (page(paging="not json"), "pagination missing"),
    (page(total_attr="abc"), "pagination missing"),
    (page(paging=""), "pagination missing"),
    (page(skip=30, total=1), "does not match"),  # paging says skip=30 but parser asked 0
    (page(total=100_001), "does not match"),
    (page(rows=[], total=1), "row count"),
    (page(rows=[("1", ROW)], total=2), "row count"),
])
def test_structural_changes_fail_closed(raw, message):
    with pytest.raises(ValueError, match=message):
        _parse_page(raw, skip=0)


def test_empty_last_page_is_valid_when_skip_reaches_total():
    items, total = _parse_page(page(rows=[], total=30, skip=30), skip=30)
    assert items == [] and total == 30


@pytest.mark.parametrize("rows", [
    [("abc", ROW)],
    [("1", ROW[:-1])],
    [("1", ["bad-ref", *ROW[1:]])],
    [("1", [*ROW[:4], "", *ROW[5:]])],
    [("1", [*ROW[:6], "2026-09-24", *ROW[7:]])],
    [("1", [ROW[0], "x1", *ROW[2:]])],
])
def test_bad_rows_fail_closed(rows):
    with pytest.raises(ValueError, match="ITU listing row|Malformed"):
        _parse_page(page(rows=rows, total=1), skip=0)


def test_duplicate_submission_ids_in_one_page_fail():
    with pytest.raises(ValueError, match="identity unavailable"):
        _parse_page(page(rows=[("1", ROW), ("1", ROW)], total=2), skip=0)


@pytest.mark.parametrize("max_rows", [0, 31])
def test_parse_listing_max_rows_bounds(max_rows):
    with pytest.raises(ValueError, match="between 1 and 30"):
        parse_listing(page(), max_rows=max_rows)


@pytest.mark.parametrize("max_pages", [0, 21])
def test_discover_max_pages_bounds(max_pages):
    with pytest.raises(ValueError, match="1-20"):
        discover_itu_notices(max_pages=max_pages)


def test_discover_rejects_non_html_first_page(monkeypatch):
    monkeypatch.setattr(module, "fetch_public_url", lambda url, **kw: (page(), "application/json", url))
    with pytest.raises(ValueError, match="Unexpected ITU listing"):
        discover_itu_notices()


def _thirty(start, total, skip):
    rows = [(str(start + i), [f"D2026-{10000 + start + i}", str(start + i), *ROW[2:]]) for i in range(30)]
    return page(rows=rows, total=total, skip=skip)


def test_discover_single_complete_page(monkeypatch):
    monkeypatch.setattr(module, "fetch_public_url", lambda url, **kw: (page(), "text/html; charset=utf-8", url))
    items, coverage = discover_itu_notices()
    assert len(items) == 1
    assert coverage == {"seen": 1, "reported_total": 1, "pages": 1, "complete": True}


def test_discover_rejects_bad_second_page_variants(monkeypatch):
    first = _thirty(1, 60, 0)

    def make(second, mime="text/html", rewrite=False):
        def fetch(url, **kw):
            if url == module.LIST_URL:
                return first, "text/html", url
            return second, mime, (url + "x" if rewrite else url)
        return fetch

    monkeypatch.setattr(module, "fetch_public_url", make(_thirty(31, 60, 30), mime="text/plain"))
    with pytest.raises(ValueError, match="Unexpected ITU page"):
        discover_itu_notices()
    monkeypatch.setattr(module, "fetch_public_url", make(_thirty(31, 60, 30), rewrite=True))
    with pytest.raises(ValueError, match="Unexpected ITU page"):
        discover_itu_notices()
    monkeypatch.setattr(module, "fetch_public_url", make(_thirty(31, 90, 30)))
    with pytest.raises(ValueError, match="changed during pagination"):
        discover_itu_notices()
    monkeypatch.setattr(module, "fetch_public_url", make(_thirty(31, 60, 30)))
    items, coverage = discover_itu_notices()
    assert len(items) == 60 and coverage["complete"] is True


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with sessionmaker(engine)() as session:
        session.add(Tenant(id=1, external_id="one"))
        session.commit()
        session.info["tenant_id"] = 1
        yield session
    engine.dispose()


def _cand(sid="1", **over):
    base = ITUCandidate(
        submission_id=sid, reference="D2026-84958", notice_id="123", satellite_name="SAT-1",
        br_registry_date="24.09.2026", type_of_submission="A", act_code="M",
        detail_url=f"https://www.itu.int{module.DETAIL_PATH}{sid}",
    )
    return replace(base, **over)


def test_persist_needs_tenant_and_aware_bounded_input(db):
    with pytest.raises(ValueError, match="Aware"):
        persist_unassigned_notices(db, [_cand()], observed_at=datetime(2026, 9, 25))
    with pytest.raises(ValueError, match="Aware"):
        persist_unassigned_notices(db, [_cand(str(i)) for i in range(601)])
    db.info.pop("tenant_id")
    with pytest.raises(ValueError, match="Tenant"):
        persist_unassigned_notices(db, [_cand()])


@pytest.mark.parametrize("over", [
    {"listing_url": "https://example.com"},
    {"detail_url": "https://evil.example/x"},
    {"detail_url": f"https://www.itu.int{module.DETAIL_PATH}999"},
    {"date_source": "publication"},
])
def test_persist_rejects_invalid_provenance(db, over):
    with pytest.raises(ValueError, match="identity or provenance"):
        persist_unassigned_notices(db, [_cand(**over)])


def test_persist_rejects_ticker_and_duplicate_in_batch(db):
    with pytest.raises(ValueError, match="identity or provenance"):
        persist_unassigned_notices(db, [_cand(ticker="X")])
    with pytest.raises(ValueError, match="identity or provenance"):
        persist_unassigned_notices(db, [_cand(), _cand()])


def test_persist_is_idempotent_and_detects_identity_drift(db):
    first = datetime(2026, 9, 25, tzinfo=UTC)
    later = datetime(2026, 9, 26, tzinfo=UTC)
    assert persist_unassigned_notices(db, [_cand()], observed_at=first)["created"] == 1
    again = persist_unassigned_notices(db, [_cand()], observed_at=later)
    assert again == {"received": 1, "created": 0, "unassigned": 1, "company_alerts": 0}
    row = db.query(ITUNotice).one()
    assert row.last_seen_at.replace(tzinfo=UTC) == later
    for drift in ({"reference": "D2026-99999"}, {"notice_id": "999"}):
        with pytest.raises(ValueError, match="drift"):
            persist_unassigned_notices(db, [_cand(**drift)], observed_at=later)
