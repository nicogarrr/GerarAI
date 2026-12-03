"""scripts/ingest_official_sources.py: descarga acotada del manifiesto (sin red real)."""

from __future__ import annotations

import copy
import importlib.util
import json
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
    return 200, ("application/pdf" if suffix == ".pdf" else "text/html; charset=utf-8"), b"x", ""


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
        entries, tmp_path, http_get=lambda u: (*response, ""), robots_ok=lambda u: True, sleep=lambda s: None
    )
    assert result["failed"] == ["sec-etfs"]
    assert not (tmp_path / entries[0].inbox_filename).exists()


def test_http_scheme_is_refused(script, tmp_path):
    entries = _entries(script, {"sec-etfs"})
    object.__setattr__(entries[0].meta, "source_uri", "http://www.investor.gov/x")
    result = script.fetch_missing(
        entries,
        tmp_path,
        http_get=lambda u: (200, "text/html", b"x", ""),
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
        http_get=lambda u: (200, "text/html", b"x", ""),
        robots_ok=lambda u: True,
        sleep=waits.append,
        delay_s=1.0,
    )
    assert len(waits) == 1 and 0 < waits[0] <= 1.0


def _run_one(script, tmp_path, get, robots=lambda u: True):
    entries = _entries(script, {"sec-etfs"})
    result = script.fetch_missing(entries, tmp_path, http_get=get, robots_ok=robots, sleep=lambda s: None)
    return entries[0], result


def test_redirect_to_http_is_refused_and_not_followed(script, tmp_path):
    seen = []

    def get(url):
        seen.append(url)
        return 301, "", b"", "http://www.investor.gov/elsewhere"

    entry, result = _run_one(script, tmp_path, get)
    assert result["refused"] == [entry.id] and len(seen) == 1
    assert not (tmp_path / entry.inbox_filename).exists()


def test_redirect_to_another_host_is_refused(script, tmp_path):
    seen = []

    def get(url):
        seen.append(url)
        return 302, "", b"", "https://evil.example/x.html"

    entry, result = _run_one(script, tmp_path, get)
    assert result["refused"] == [entry.id] and len(seen) == 1


def test_redirect_hop_is_checked_against_robots(script, tmp_path):
    entries = _entries(script, {"sec-etfs"})
    first = entries[0].meta.source_uri
    checked = []

    def robots(url):
        checked.append(url)
        return url == first

    def get(url):
        return 301, "", b"", "/otra-ruta.html"

    result = script.fetch_missing(entries, tmp_path, http_get=get, robots_ok=robots, sleep=lambda s: None)
    assert result["refused"] == ["sec-etfs"] and len(checked) == 2


def test_same_host_https_redirect_is_followed_and_saved(script, tmp_path):
    entries = _entries(script, {"sec-etfs"})
    calls = []

    def get(url):
        calls.append(url)
        if len(calls) == 1:
            return 301, "", b"", "/nueva.html"
        return 200, "text/html", b"ok", ""

    result = script.fetch_missing(
        entries, tmp_path, http_get=get, robots_ok=lambda u: True, sleep=lambda s: None
    )
    assert result["fetched"] == ["sec-etfs"] and calls[1].endswith("/nueva.html")


def test_redirect_loop_fails_closed(script, tmp_path):
    calls = []

    def loop(url):
        calls.append(url)
        return 302, "", b"", url

    entry, result = _run_one(script, tmp_path, loop)
    assert len(calls) == 4
    assert result["failed"] == [entry.id] and not (tmp_path / entry.inbox_filename).exists()


def test_body_over_the_cap_is_not_saved(script, tmp_path, monkeypatch):
    monkeypatch.setattr(script, "MAX_BYTES", 10)
    entry, result = _run_one(script, tmp_path, lambda url: (200, "text/html", b"x" * 11, ""))
    assert result["failed"] == [entry.id]
    entry, result = _run_one(script, tmp_path, lambda url: (200, "text/html", b"x" * 10, ""))
    assert result["fetched"] == [entry.id]


def test_main_without_flags_is_a_dry_run_and_touches_nothing(script, tmp_path, monkeypatch, capsys):
    def boom(*a, **k):
        raise AssertionError("no debe tocar red ni BD")

    monkeypatch.setattr(script, "_real_http_get", boom)
    monkeypatch.setattr(script, "_real_robots_ok", boom)
    monkeypatch.setattr(script, "ingest_official_sources", boom)
    monkeypatch.setattr("sys.argv", ["x", "--owner-tenant", "2", "--inbox", str(tmp_path)])
    script.main()
    out = json.loads(capsys.readouterr().out)
    assert out["dry_run"] is True and len(out["plan"]) == 16 and "fetch" not in out
    assert not list(tmp_path.iterdir())


def test_main_fetch_exits_nonzero_when_something_is_refused(script, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(script, "_real_robots_ok", lambda u: False)
    monkeypatch.setattr(script, "_real_http_get", lambda u: (_ for _ in ()).throw(AssertionError("red")))
    monkeypatch.setattr("sys.argv", ["x", "--owner-tenant", "2", "--inbox", str(tmp_path), "--fetch"])
    with pytest.raises(SystemExit) as exc:
        script.main()
    assert exc.value.code == 1
    assert json.loads(capsys.readouterr().out)["dry_run"] is False


@pytest.fixture
def pdb():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.models.entities import Base

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _src(entry, tenant, status="queued"):
    from app.models.knowledge_rag import KnowledgeRagSource

    return KnowledgeRagSource(
        tenant_id=tenant,
        sha256=entry.id.ljust(64, "0")[:64],
        title=entry.id,
        source_uri=entry.meta.source_uri,
        filename=entry.inbox_filename,
        language="es",
        doc_type="guide",
        corpus="evergreen",
        rights=entry.rights,
        status=status,
        warnings=[],
    )


def test_index_pending_indexes_private_and_public_with_their_own_tenant(script, pdb, tmp_path):
    entries = _entries(script, {"sec-etfs", "cnmv-guia-etf"})
    pub, priv = entries[0], entries[1]
    assert pub.id == "sec-etfs" or priv.id == "sec-etfs"
    for e in entries:
        (tmp_path / e.inbox_filename).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / e.inbox_filename).write_bytes(b"x")
    pdb.add_all([_src(pub, None), _src(priv, 2)])
    pdb.commit()
    tenants = {}

    def index_fn(db, source_id, path):
        tenants[source_id] = db.info.get("tenant_id")
        return {"status": "indexed"}

    out = script.index_pending(pdb, entries, tmp_path, index_fn=index_fn, max_mb=5)
    assert len(out["indexed"]) == 2 and not out["errors"] and not out["not_in_queue"]
    by_title = {i["title"]: tenants[i["source_id"]] for i in out["indexed"]}
    assert by_title["cnmv-guia-etf"] == 2 and by_title["sec-etfs"] is None
    assert "tenant_id" not in pdb.info


def test_index_pending_reports_what_is_not_queued_and_errors(script, pdb, tmp_path):
    entries = _entries(script, {"sec-etfs", "cnmv-guia-etf", "sec-fund-fees"})
    by_id = {e.id: e for e in entries}
    (tmp_path / by_id["cnmv-guia-etf"].inbox_filename).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / by_id["cnmv-guia-etf"].inbox_filename).write_bytes(b"x")
    pdb.add_all([_src(by_id["cnmv-guia-etf"], 2), _src(by_id["sec-etfs"], None, status="indexed")])
    pdb.commit()
    out = script.index_pending(
        pdb, entries, tmp_path, index_fn=lambda *a: (_ for _ in ()).throw(RuntimeError("x")), max_mb=5
    )
    assert out["not_in_queue"] == ["sec-fund-fees"]  # el ya indexado no cuenta como fallo
    assert [e["title"] for e in out["errors"]] == ["cnmv-guia-etf"] and not out["indexed"]


def _hops(script, tmp_path, n_redirects):
    entries = _entries(script, {"sec-etfs"})
    calls = []

    def get(url):
        calls.append(url)
        if len(calls) <= n_redirects:
            return 301, "", b"", f"/r{len(calls)}.html"
        return 200, "text/html", b"ok", ""

    result = script.fetch_missing(
        entries, tmp_path, http_get=get, robots_ok=lambda u: True, sleep=lambda s: None
    )
    return result


def test_three_redirects_pass_and_four_fail(script, tmp_path):
    assert _hops(script, tmp_path / "a", 3)["fetched"] == ["sec-etfs"]
    assert _hops(script, tmp_path / "b", 4)["failed"] == ["sec-etfs"]


def test_real_getter_does_not_follow_a_302(script, monkeypatch):
    import httpx

    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://evil.example/x"})

    real_stream = httpx.stream
    transport = httpx.MockTransport(handler)

    import contextlib

    @contextlib.contextmanager
    def stream(method, url, **kw):
        assert kw.get("follow_redirects") is False
        with (
            httpx.Client(transport=transport) as client,
            client.stream(method, url, headers=kw.get("headers")) as r,
        ):
            yield r

    monkeypatch.setattr(httpx, "stream", stream)
    status, _ctype, body, location = script._real_http_get("https://www.investor.gov/a.html")
    assert (status, body, location) == (302, b"", "http://evil.example/x")
    assert seen == ["https://www.investor.gov/a.html"]
    assert real_stream is not None


def test_real_robots_check_does_not_follow_redirects(script, monkeypatch):
    import httpx

    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://other.example/robots.txt"})

    transport = httpx.MockTransport(handler)
    real_get = httpx.get

    def get(url, **kw):
        assert kw.get("follow_redirects") is False
        with httpx.Client(transport=transport) as client:
            return client.get(url, headers=kw.get("headers"))

    monkeypatch.setattr(httpx, "get", get)
    assert script._real_robots_ok("https://www.investor.gov/a.html") is False
    assert seen == ["https://www.investor.gov/robots.txt"] and real_get is not None


def test_main_index_exits_nonzero_when_a_source_is_left_out(script, tmp_path, monkeypatch, capsys):
    import app.core.database as database

    class FakeDb:
        def close(self):
            pass

    monkeypatch.setattr(database, "SessionLocal", lambda: FakeDb())
    monkeypatch.setattr(
        script,
        "index_pending",
        lambda db, entries, inbox, **kw: {"indexed": [], "errors": [], "not_in_queue": ["sec-etfs"]},
    )
    from app.services.knowledge_rag import runtime

    for name in ("make_store", "make_embedder", "make_extractor", "chunk_config"):
        monkeypatch.setattr(runtime, name, lambda *a, **k: object())
    monkeypatch.setattr(runtime, "make_counter", lambda *a, **k: object())
    monkeypatch.setattr("sys.argv", ["x", "--owner-tenant", "2", "--inbox", str(tmp_path), "--index"])
    with pytest.raises(SystemExit) as exc:
        script.main()
    assert exc.value.code == 1
    assert json.loads(capsys.readouterr().out)["index"]["not_in_queue"] == ["sec-etfs"]


def test_main_index_exits_zero_when_everything_is_indexed(script, tmp_path, monkeypatch, capsys):
    import app.core.database as database
    from app.services.knowledge_rag import runtime

    class FakeDb:
        def close(self):
            pass

    monkeypatch.setattr(database, "SessionLocal", lambda: FakeDb())
    monkeypatch.setattr(
        script,
        "index_pending",
        lambda db, entries, inbox, **kw: {"indexed": [{"source_id": 1}], "errors": [], "not_in_queue": []},
    )
    for name in ("make_store", "make_embedder", "make_extractor", "chunk_config", "make_counter"):
        monkeypatch.setattr(runtime, name, lambda *a, **k: object())
    monkeypatch.setattr("sys.argv", ["x", "--owner-tenant", "2", "--inbox", str(tmp_path), "--index"])
    script.main()
    assert json.loads(capsys.readouterr().out)["index"]["indexed"] == [{"source_id": 1}]


def test_main_index_exits_nonzero_on_per_source_errors(script, tmp_path, monkeypatch, capsys):
    import app.core.database as database
    from app.services.knowledge_rag import runtime

    class FakeDb:
        def close(self):
            pass

    monkeypatch.setattr(database, "SessionLocal", lambda: FakeDb())
    monkeypatch.setattr(
        script,
        "index_pending",
        lambda db, entries, inbox, **kw: {"indexed": [], "errors": [{"source_id": 1}], "not_in_queue": []},
    )
    for name in ("make_store", "make_embedder", "make_extractor", "chunk_config", "make_counter"):
        monkeypatch.setattr(runtime, name, lambda *a, **k: object())
    monkeypatch.setattr("sys.argv", ["x", "--owner-tenant", "2", "--inbox", str(tmp_path), "--index"])
    with pytest.raises(SystemExit) as exc:
        script.main()
    assert exc.value.code == 1
