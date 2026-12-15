from pathlib import Path
from types import SimpleNamespace

import pytest

import app.services.feed_ingestion_service as feed
from app.workers import dramatiq_app as actors
from app.workers import sec_batch


@pytest.fixture
def harness(monkeypatch):
    calls, sends, documents = [], [], []
    db = SimpleNamespace(close=lambda: calls.append("close"), rollback=lambda: calls.append("rollback"))
    companies = [SimpleNamespace(ticker=x, cik="123") for x in ("A", "B", "C", "D", "E", "F", "G")]
    monkeypatch.setattr(actors, "_session", lambda *a: db)
    def fake_companies(db, ticker=None, *, start_after=None, limit=None):
        # Emula el SQL acotado: cik presente, ticker tras el cursor, LIMIT.
        rows = [c for c in companies if c.cik and (ticker is None or c.ticker == ticker.upper())
                and (start_after is None or c.ticker > start_after)]
        return rows[:limit] if limit is not None else rows
    monkeypatch.setattr(actors, "_companies", fake_companies)
    monkeypatch.setattr(actors, "_redis_client", lambda: None)
    monkeypatch.setattr(actors.settings, "sec_document_jobs_enabled", False)
    monkeypatch.setattr(actors.refresh_sec_filings, "send", lambda **k: sends.append(k))
    monkeypatch.setattr(actors.process_document, "send", lambda *a, **k: documents.append((a, k)))
    monkeypatch.setattr(actors, "_document_urls_ingested", lambda db, urls: set())
    monkeypatch.setattr(actors, "_document_ingest_excluded", lambda *a: False)
    errors = {}
    items = []

    class Service:
        async def poll_sec(self, cik, *, ticker, limit):
            calls.append((ticker, limit))
            if ticker in errors:
                raise errors[ticker]
            return SimpleNamespace(items=items, errors=[], status="ok")

        def ingest_news_result(self, *a, **k):
            return {"created": 1}

    monkeypatch.setattr(feed, "FeedIngestionService", Service)
    return SimpleNamespace(calls=calls, sends=sends, documents=documents,
                           companies=companies, items=items, errors=errors)


def test_batch_continuations_cover_all_companies_once_and_preserve_context(harness):
    args = dict(tenant_id=7, user_id="owner", ticker=None, limit=20)
    results = []
    while True:
        results.append(actors.refresh_sec_filings.fn(**args))
        if not results[-1]["truncated"]:
            break
        args = harness.sends[-1]
        assert args["tenant_id"] == 7 and args["user_id"] == "owner"
    assert [x[0] for x in harness.calls if isinstance(x, tuple)] == list("ABCDEFG")
    assert [r["companies_attempted"] for r in results] == [3, 3, 1]
    assert [r["next_cursor"] for r in results] == ["C", "F", None]
    assert results[-1]["status"] == "ok"


def test_time_budget_checkpoints_after_one_company(harness, monkeypatch):
    ticks = iter([0, 61])
    monkeypatch.setattr(sec_batch, "monotonic", lambda: next(ticks))
    result = actors.refresh_sec_filings.fn()
    assert result["companies_attempted"] == 1
    assert harness.sends[0]["start_after"] == "A"


def test_errors_are_visible_and_cursor_progresses(harness):
    harness.errors["A"] = TimeoutError("source budget")
    result = actors.refresh_sec_filings.fn()
    assert result["errors"][0]["ticker"] == "A"
    assert result["companies_processed"] == 2
    assert result["next_cursor"] == "C"
    assert "rollback" in harness.calls


def test_no_cik_empty_or_finished_batches_do_not_requeue(harness):
    harness.companies[:] = [SimpleNamespace(ticker="A", cik=None)]
    result = actors.refresh_sec_filings.fn()
    assert result["companies_attempted"] == 0
    assert not result["truncated"]
    assert harness.sends == []


def test_document_budget_does_not_reset_between_chunks(harness, monkeypatch):
    monkeypatch.setattr(actors.settings, "sec_document_jobs_enabled", True)
    monkeypatch.setattr(actors.settings, "document_enqueue_max_per_poll", 2)
    harness.items.append(SimpleNamespace(url="https://www.sec.gov/a", title="8-K", published_at=None))
    first = actors.refresh_sec_filings.fn(limit=500)
    assert first["documents_queued"] == 2
    assert harness.sends[-1]["document_budget"] == 0
    second = actors.refresh_sec_filings.fn(**harness.sends[-1])
    assert second["documents_queued"] == 0
    assert all(x[1] == 20 for x in harness.calls if isinstance(x, tuple))


def test_continuation_enqueue_failure_is_not_reported_as_success(harness, monkeypatch):
    def fail(**kwargs):
        raise RuntimeError("broker unavailable")
    monkeypatch.setattr(actors.refresh_sec_filings, "send", fail)
    result = actors.refresh_sec_filings.fn()
    assert result["status"] == "error"
    assert harness.calls[-1] == "close"


def test_sec_actor_routing_and_coalescence_cursor():
    assert actors.refresh_sec_filings.queue_name == "sec"
    assert actors.refresh_sec_filings.options["time_limit"] == 180_000
    assert "start_after" in actors._COALESCE_POLICIES["refresh_sec_filings"]["key_parts"]


def test_poll_has_timeout_and_cancels_without_extra_request(monkeypatch):
    import asyncio
    monkeypatch.setattr(sec_batch, "POLL_TIMEOUT_SECONDS", 0.001)
    cancelled = []
    async def wait():
        try:
            await asyncio.sleep(10)
        finally:
            cancelled.append(True)
    with pytest.raises(TimeoutError):
        asyncio.run(sec_batch.bounded_poll(wait()))
    assert cancelled == [True]


def test_sec_queue_is_consumed_only_outside_default():
    import yaml
    class Loader(yaml.SafeLoader):
        pass
    Loader.add_multi_constructor("!", lambda loader, suffix, node: loader.construct_sequence(node))
    compose = yaml.load((Path(__file__).resolve().parents[2] / "docker-compose.prod.yml").read_text(), Loader=Loader)
    external = compose["services"]["worker-externa"]
    command = external["command"]
    assert command[command.index("-Q") + 1:] == ["externa"]
    assert "sec" not in compose["services"]["worker"]["command"]
    assert external["deploy"]["resources"]["limits"]["memory"] == "384M"
    assert command[command.index("--threads") + 1] == "${EXTERNA_THREADS:-2}"
    assert external["environment"]["dramatiq_queue_prefetch"] == "1"
    lane = compose["services"]["worker-sec"]
    lane_cmd = lane["command"]
    assert lane_cmd[lane_cmd.index("-Q") + 1:] == ["sec"]
    assert lane_cmd[lane_cmd.index("--processes") + 1] == "1"
    threads = lane_cmd[lane_cmd.index("--threads") + 1]
    assert threads == "${SEC_THREADS:-2}"
    assert lane["environment"]["dramatiq_queue_prefetch"] == threads
    assert lane["environment"]["dramatiq_delay_queue_prefetch"] == "1"
    assert lane["deploy"]["resources"]["limits"] == {"cpus": "0.50", "memory": "768M"}


def _in_flight(prefetch, threads=2):
    from types import SimpleNamespace

    from dramatiq import Message
    from dramatiq.brokers.redis import _RedisConsumer

    def do_fetch(queue_name, count):
        return [Message(queue_name="sec", actor_name="a", args=(), kwargs={}, options={}).encode()
                for _ in range(count)]

    consumer = _RedisConsumer(SimpleNamespace(do_fetch=do_fetch), "sec", prefetch, 5000)
    got = 0
    for _ in range(threads):  # sin ack: lo que retienen hilos ocupados
        if next(consumer) is not None:
            got += 1
    return got


def test_sec_lane_uses_both_threads_with_real_dramatiq_consumer(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda *_: None)
    assert _in_flight(1) == 1  # configuracion anterior: 1 hilo efectivo
    assert _in_flight(2) == 2  # carril propio: prefetch = hilos


def test_two_sec_threads_still_respect_the_150ms_pacer():
    import asyncio
    import time

    from app.services.connectors.sec_pacing import SecPacer

    pacer = SecPacer("sec-test", min_interval_seconds=0.15, redis_client_factory=lambda: None)
    stamps = []

    async def thread_loop():
        for _ in range(3):
            await pacer.wait()
            stamps.append(time.monotonic())

    async def main():
        await asyncio.gather(thread_loop(), thread_loop())

    asyncio.run(main())
    stamps.sort()
    gaps = [b - a for a, b in zip(stamps, stamps[1:])]
    assert len(stamps) == 6
    assert min(gaps) >= 0.14, gaps  # 2 hilos en paralelo, mismo hueco global


def test_document_dedup_opt_out_and_missing_url(harness, monkeypatch):
    monkeypatch.setattr(actors.settings, "sec_document_jobs_enabled", True)
    item = SimpleNamespace(url="https://www.sec.gov/same", title="8-K", published_at=None)
    harness.companies[:] = harness.companies[:1]
    harness.items[:] = [SimpleNamespace(url=None), item, item]
    result = actors.refresh_sec_filings.fn()
    assert result["documents_queued"] == 1
    monkeypatch.setattr(actors, "_document_urls_ingested", lambda db, urls: set(urls))
    result = actors.refresh_sec_filings.fn()
    assert result["documents_skipped_known"] == 2
    monkeypatch.setattr(actors, "_document_ingest_excluded", lambda *a: True)
    result = actors.refresh_sec_filings.fn()
    assert result["documents_skipped_excluded"] == 1


def test_connector_errors_do_not_disappear(harness, monkeypatch):
    class Service:
        async def poll_sec(self, *a, **k):
            return SimpleNamespace(errors=["SEC 429"], items=[], status="error")
        def ingest_news_result(self, *a, **k):
            return {"created": 0}
    monkeypatch.setattr(feed, "FeedIngestionService", Service)
    result = actors.refresh_sec_filings.fn()
    assert result["companies_processed"] == 0
    assert result["errors"][0] == {"ticker": "A", "source": "sec", "message": "SEC 429"}


def test_single_ticker_and_finished_cursor_do_not_continue(harness):
    harness.companies[:] = harness.companies[:1]
    result = actors.refresh_sec_filings.fn(ticker="A", limit=0)
    assert result["status"] == "ok"
    assert harness.calls[0] == ("A", 1)
    result = actors.refresh_sec_filings.fn(ticker="A", start_after="A")
    assert result["companies_attempted"] == 0
    assert harness.sends == []


def test_coalescence_does_not_drop_continuation_but_suppresses_completed_duplicate(harness, monkeypatch):
    class Redis:
        def __init__(self):
            self.store = {}
        def delete(self, key):
            self.store.pop(key, None)
        def set(self, key, value, nx=False, ex=None):
            if key in self.store:
                return False
            self.store[key] = value
            return True
        def eval(self, script, nkeys, key, token):
            if self.store.get(key) == token:
                self.delete(key)
    # Use one persistent client so coalescence is real across messages.
    redis = Redis()
    monkeypatch.setattr(actors, "_redis_client", lambda: redis)
    args = {}
    for _ in range(3):
        result = actors.refresh_sec_filings.fn(**args)
        if result["truncated"]:
            args = harness.sends[-1]
    assert result["status"] == "ok"
    duplicate = actors.refresh_sec_filings.fn(**args)
    assert duplicate["reason"] == "fresh_or_running"
    assert len([x for x in harness.calls if isinstance(x, tuple)]) == 7


def test_companies_bounded_query_selects_only_next_batch_columns():
    captured = {}

    class FakeDB:
        def execute(self, statement):
            captured["sql"] = str(statement.compile(compile_kwargs={"literal_binds": True}))
            return SimpleNamespace(all=lambda: [("A", "123")])

    rows = actors._companies(FakeDB(), start_after="A", limit=4)
    assert rows == [("A", "123")]
    sql = captured["sql"]
    assert "LIMIT 4" in sql
    assert "cik IS NOT NULL" in sql
    assert "ticker > 'A'" in sql
    # Solo ticker+cik: nada de hidratar la fila Company completa por chunk.
    assert sql.split("FROM")[0].count(",") == 1
