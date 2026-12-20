"""Slow projection timing is useful without recording tenant or alert data."""

import logging
import os
import subprocess
import sys
import textwrap
from datetime import UTC, datetime

import pytest

from app.api.routes import alerts


class EmptyRows:
    def partitions(self):
        return iter(())


class FakeDB:
    def __init__(self, *, fail=False):
        self.fail = fail

    def execute(self, _statement):
        if self.fail:
            raise TimeoutError("do not log connection or user details")
        return EmptyRows()


def test_projection_reports_slow_candidate_query_without_logging_its_values(monkeypatch, caplog):
    moments = iter([0.0, 3.0, 3.25])
    monkeypatch.setattr(alerts.time, "perf_counter", lambda: next(moments))
    statement = alerts.select(alerts.ResearchAlert).where(alerts.ResearchAlert.title == "do not log a title")
    with caplog.at_level(logging.INFO, logger=alerts._projection_logger.name):
        assert alerts._compute_alert_projection(FakeDB(), statement, datetime.now(UTC)) == ([], {}, {})
    assert "candidate_ms=3000.0" in caplog.text
    assert "triage_ms=250.0" in caplog.text
    assert "outcome=ok" in caplog.text
    assert "do not log" not in caplog.text


def test_projection_reports_failed_phase_even_when_no_page_is_built(monkeypatch, caplog):
    moments = iter([0.0, 0.2])
    monkeypatch.setattr(alerts.time, "perf_counter", lambda: next(moments))
    with pytest.raises(TimeoutError), caplog.at_level(logging.INFO, logger=alerts._projection_logger.name):
        alerts._compute_alert_projection(
            FakeDB(fail=True), alerts.select(alerts.ResearchAlert), datetime.now(UTC),
        )
    assert "stage=candidate" in caplog.text
    assert "candidate_ms=200.0" in caplog.text
    assert "outcome=TimeoutError" in caplog.text
    assert "do not log" not in caplog.text


def test_slow_projection_reaches_stderr_under_default_uvicorn_logging():
    # caplog raises the application logger's level; the production entrypoint
    # instead uses stock Uvicorn logging with no root INFO handler.
    script = textwrap.dedent("""
        from datetime import UTC, datetime

        import uvicorn

        from app.api.routes import alerts

        class EmptyRows:
            def partitions(self):
                return iter(())

        class FakeDB:
            def execute(self, _statement):
                return EmptyRows()

        uvicorn.Config("main:app")
        for elapsed in (0.25, 3.25):
            moments = iter([0.0, 0.1, elapsed])
            alerts.time.perf_counter = lambda: next(moments)
            alerts._compute_alert_projection(
                FakeDB(), alerts.select(alerts.ResearchAlert), datetime.now(UTC),
            )
    """)
    env = {key: value for key, value in os.environ.items() if key != "ALERTS_TIMING"}
    result = subprocess.run(
        [sys.executable, "-c", script], env=env, capture_output=True, text=True,
        check=True, timeout=30,
    )
    assert result.stderr.count("alerts_projection outcome=ok") == 1
    assert "total_ms=3250.0" in result.stderr
