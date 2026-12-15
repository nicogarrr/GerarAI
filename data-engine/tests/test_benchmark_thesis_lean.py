"""An offline health check must not mistake a dead compiler for a rejection."""
from __future__ import annotations

import io
import json

import pytest

from app.services import thesis_lean as lean
from scripts import benchmark_thesis_lean as probe


@pytest.mark.parametrize(
    "message",
    [None, "timeout", "lean exit 1", "unknown identifier sumaProb", "decide: invalid syntax"],
)
def test_failed_compiler_does_not_count_as_a_proof(message):
    result = lean.LeanVerification(False, "a" * 64, message)
    assert probe._classify(result) == "compiler_error"


def test_no_lean_returns_nonzero_before_reading_input(monkeypatch):
    monkeypatch.setattr(lean, "lean_binary", lambda: None)
    stream = io.BytesIO(b"private-input")
    report, status = probe.benchmark(stream)
    assert status == 2 and stream.tell() == 0
    assert report["status"] == "missing_schema_or_compiler"


def test_timeout_in_negative_control_stops_before_sample(monkeypatch):
    monkeypatch.setattr(lean, "lean_binary", lambda: "lean")
    calls = iter(["compiled", "compiled", "compiler_error"])
    monkeypatch.setattr(probe, "_measure", lambda row: (next(calls), 8, "4.36"))
    stream = io.BytesIO(b"private-input")
    report, status = probe.benchmark(stream)
    assert status == 2 and stream.tell() == 0
    assert report["status"] == "control_failed"


@pytest.mark.parametrize(
    "raw", [b"", b"not-json: private-label", b"[]" * 2049, b"{}\n" * 31],
)
def test_invalid_or_empty_input_is_not_success_and_content_stays_private(raw, monkeypatch):
    monkeypatch.setattr(lean, "lean_binary", lambda: "lean")
    controls = iter([label for _, _, label in probe._CONTROLS])
    monkeypatch.setattr(probe, "_measure", lambda row: (next(controls, "compiled"), 11, "4.36"))
    report, status = probe.benchmark(io.BytesIO(raw))
    assert status == 2 and "private-label" not in json.dumps(report)


def test_does_not_compile_free_text_or_unrepresentable_amounts():
    assert probe._measure({**probe._sample(), "ticker": "private"}) == ("unsupported", None, None)
    assert probe._measure(probe._sample(expected="0.00001")) == ("unsupported", None, None)


@pytest.mark.skipif(lean.lean_binary() is None, reason="Lean no instalado")
def test_real_probe_measures_outcomes_without_publishing_or_echoing_inputs():
    rows = (probe._sample(), probe._sample(expected=50.02), {"note": "private-label"})
    stream = io.BytesIO(b"\n".join(json.dumps(item).encode() for item in rows))
    report, status = probe.benchmark(stream)
    assert status == 3 and report["status"] == "review_required"
    assert report["counts"] == {"compiled": 1, "expected": 1, "unsupported": 1}
    assert report["control_timing"]["calls"] == 6
    assert report["sample_timing"]["calls"] == 2
    assert "private-label" not in json.dumps(report)
