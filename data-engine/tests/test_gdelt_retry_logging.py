"""Los 429 y los Retry de GDELT dejan en el log el motivo y el Retry-After."""

import asyncio
import logging

import dramatiq
import pytest

from app.workers import dramatiq_app as worker
from app.workers.rate_limit_retry import retry_or_drop
from tests.test_gdelt_pacing import (  # noqa: F401
    GDELTClient,
    _reset_gdelt_class_state,  # noqa: F401
    _resp,
    _StubClient,
    fake_clock,
)
from tests.test_rate_limit_no_dead_letter import _current
from tests.test_worker_refresh_news import env  # noqa: F401  (fixture)


def test_gdelt_429_logs_raw_retry_after_and_attempt(fake_clock, caplog):  # noqa: F811
    stub = _StubClient([_resp(429, retry_after="45"), _resp(200, {"articles": []})])
    client = GDELTClient(client=stub, min_interval=0, max_429_retries=2)
    with caplog.at_level(logging.WARNING, logger="app.services.connectors.gdelt"):
        asyncio.run(client.news_search('("Apple Inc" OR AAPL)'))
    (line,) = [r.getMessage() for r in caplog.records if "GDELT 429" in r.getMessage()]
    assert "'45'" in line and "interpretado=45.0" in line and "intento_inline=0/2" in line
    assert "AAPL" in line


def test_gdelt_429_without_header_is_logged_as_none(fake_clock, caplog):  # noqa: F811
    stub = _StubClient([_resp(429), _resp(200, {"articles": []})])
    client = GDELTClient(client=stub, min_interval=0, max_429_retries=2)
    with caplog.at_level(logging.WARNING, logger="app.services.connectors.gdelt"):
        asyncio.run(client.news_search("q"))
    assert "Retry-After crudo=None" in caplog.text


def test_retry_or_drop_logs_the_retry_reason(monkeypatch, caplog):
    _current(monkeypatch, retries=2, max_retries=6)
    with caplog.at_level(logging.WARNING, logger="app.workers.rate_limit_retry"):
        with pytest.raises(dramatiq.Retry):
            retry_or_drop("GDELT", base=60, cap=1800, retry_after=300.0)
    line = caplog.records[-1].getMessage()
    assert "GDELT: 429, reintento 3/6" in line and "Retry-After del servidor=300.0" in line


@pytest.mark.parametrize("actor", ["refresh_news", "refresh_macro_news"])
def test_circuit_open_retry_is_logged_with_reason(env, monkeypatch, caplog, actor):  # noqa: F811
    from app.workers import rate_limit_retry as rlr

    env.redis.set(worker._GDELT_CIRCUIT_KEY, "1")
    monkeypatch.setattr(worker, "_current_message_is_retry_or_delayed", lambda: True)
    monkeypatch.setattr(rlr, "retries_exhausted", lambda: False)
    with caplog.at_level(logging.WARNING, logger=worker.__name__):
        with pytest.raises(dramatiq.Retry):
            getattr(worker, actor).fn(tenant_id=1, user_id="u")
    text = caplog.text
    assert f"{actor}: disyuntor GDELT abierto" in text and "motivo=gdelt_circuit_open" in text
