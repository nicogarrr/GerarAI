"""scripts/ingest_official_sources.py: descarga acotada del manifiesto (sin red real)."""

from __future__ import annotations

import copy
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "ingest_official_sources.py"


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("ingest_official_sources_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _entries(script, ids=None):
    raws = script.load_manifest(script.MANIFEST)
    if ids:
        raws = [r for r in raws if r["id"] in ids]
    return script.ingest_entries(copy.deepcopy(raws))


def _ok(script, entry):
    suffix = Path(entry.inbox_filename).suffix
    return 200, ("application/pdf" if suffix == ".pdf" else "text/html; charset=utf-8"), b"x"


def test_link_only_entries_are_never_in_the_plan(script):
    ids = {e.id for e in _entries(script)}
    assert ids and not ids & {"finra-4210", "occ-odd", "ibkr-margin-requirements"}
    assert len(ids) == 16


def test_fetch_downloads_missing_and_never_overwrites(script, tmp_path):
    entries = _entries(script, {"sec-etfs", "cnmv-guia-etf"})
    calls = []

    def get(url):
        calls.append(url)
        entry = next(e for e in entries if e.meta.source_uri == url)
        return _ok(script, entry)

    present = tmp_path / entries[0].inbox_filename
    present.parent.mkdir(parents=True, exist_ok=True)
    present.write_bytes(b"original")
    result = script.fetch_missing(
        entries, tmp_path, http_get=get, robots_ok=lambda u: True, sleep=lambda s: None
    )
    assert result["present"] == [entries[0].id] and result["fetched"] == [entries[1].id]
    assert present.read_bytes() == b"original"
    assert calls == [entries[1].meta.source_uri]


def test_robots_refusal_blocks_the_request(script, tmp_path):
    entries = _entries(script, {"sec-etfs"})

    def get(url):
        raise AssertionError("no debe pedirse")

    result = script.fetch_missing(
        entries, tmp_path, http_get=get, robots_ok=lambda u: False, sleep=lambda s: None
    )
    assert result["refused"] == ["sec-etfs"] and result["fetched"] == []


@pytest.mark.parametrize(
    "response",
    [
        (404, "text/html", b"x"),
        (200, "application/json", b"x"),
        (200, "text/html", b""),
        (200, "application/pdf", b"x"),
    ],
)
def test_bad_responses_are_failed_not_saved(script, tmp_path, response):
    entries = _entries(script, {"sec-etfs"})  # espera html
    result = script.fetch_missing(
        entries, tmp_path, http_get=lambda u: response, robots_ok=lambda u: True, sleep=lambda s: None
    )
    assert result["failed"] == ["sec-etfs"]
    assert not (tmp_path / entries[0].inbox_filename).exists()


def test_http_scheme_is_refused(script, tmp_path):
    entries = _entries(script, {"sec-etfs"})
    object.__setattr__(entries[0].meta, "source_uri", "http://www.investor.gov/x")
    result = script.fetch_missing(
        entries,
        tmp_path,
        http_get=lambda u: (200, "text/html", b"x"),
        robots_ok=lambda u: True,
        sleep=lambda s: None,
    )
    assert result["refused"] == ["sec-etfs"]


def test_same_host_requests_are_spaced(script, tmp_path):
    entries = _entries(script, {"sec-etfs", "sec-fund-fees"})
    waits = []
    script.fetch_missing(
        entries,
        tmp_path,
        http_get=lambda u: (200, "text/html", b"x"),
        robots_ok=lambda u: True,
        sleep=waits.append,
        delay_s=1.0,
    )
    assert len(waits) == 1 and 0 < waits[0] <= 1.0
