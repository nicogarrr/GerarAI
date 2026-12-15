"""Shadow benchmark for thesis arithmetic. Run from data-engine with:

    python -m scripts.benchmark_thesis_lean
    python -m scripts.benchmark_thesis_lean --shadow < scenarios.jsonl

This is an isolated operator check, not an API handler or a readiness gate.
Only five numeric fields are accepted from local JSONL. No database, issuer
identifier, provider, event, saved seal or publication request is involved.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from collections import Counter
from types import SimpleNamespace
from typing import BinaryIO

from app.services import thesis_lean as lean

_FIELDS = {"bear_value", "base_value", "bull_value", "expected_value", "scenario_probabilities"}
_MAX_ROWS = 30
_MAX_BYTES = 4096
_TIMEOUT_SECONDS = 8


def _sample(weights=(.25, .50, .25), values=(40, 50, 60), expected=50):
    return {
        "bear_value": values[0], "base_value": values[1], "bull_value": values[2],
        "expected_value": expected,
        "scenario_probabilities": dict(zip(("bear", "base", "bull"), weights, strict=True)),
    }


_CONTROLS = (
    ("ordinary", _sample(), "compiled"),
    ("valid_fine_weights", _sample((.2504, .4992, .2504)), "compiled"),
    ("over_100_pct", _sample((.2504, .50, .2504)), "weights"),
    ("mixed_units", _sample((.25, 50, .25)), "weights"),
    ("wrong_expected", _sample(expected=50.02), "expected"),
    ("reversed", _sample(values=(60, 50, 40)), "order"),
)


def _classify(result: lean.LeanVerification) -> str:
    if result.compiled:
        return "compiled"
    # Missing compiler, timeout, invalid template or empty stderr must
    # never count as a successful negative control.
    error = result.error or ""
    if "decide" in error and "is false" in error:
        for token, name in (("sumaProb", "weights"), ("ponderado", "expected"),
                            ("bear.valorDiezMilesimas", "order")):
            if token in error:
                return name
    return "compiler_error"


def _measure(row: dict) -> tuple[str, int | None, str | None]:
    if not isinstance(row, dict) or set(row) != _FIELDS:
        return "unsupported", None, None
    probabilities = row["scenario_probabilities"]
    if not isinstance(probabilities, dict) or set(probabilities) != {"bear", "base", "bull"}:
        return "unsupported", None, None
    item = SimpleNamespace(
        **row, version=1, current_price=None, valuation_basis={}, hypothesis="", invalidation_rules=[],
    )
    inp = lean.from_thesis_version(item, "SHADOW")
    if inp is None:
        return "unsupported", None, None
    start = time.monotonic()
    result = lean.verify_lean_source(lean.generate_lean_source(inp), timeout=_TIMEOUT_SECONDS)
    return _classify(result), round((time.monotonic() - start) * 1000), result.lean_version


def _timings(samples: list[int]) -> dict:
    if not samples:
        return {"calls": 0}
    ordered = sorted(samples)
    return {
        "calls": len(samples),
        "first_ms": samples[0],
        "p50_ms": ordered[math.ceil(0.50 * len(samples)) - 1],
        "p95_ms": ordered[math.ceil(0.95 * len(samples)) - 1],
        "max_ms": ordered[-1],
    }


def _rows(stream: BinaryIO):
    for index in range(_MAX_ROWS + 1):
        line = stream.readline(_MAX_BYTES + 1)
        if not line:
            return
        if index == _MAX_ROWS or len(line) > _MAX_BYTES:
            raise ValueError("input_limit")
        yield json.loads(line)


def benchmark(stream: BinaryIO | None = None) -> tuple[dict, int]:
    report: dict = {"scope": "offline_scenario_arithmetic", "controls": {}, "schema": getattr(lean, "PROOF_SCHEMA", None)}
    if report["schema"] != 2 or not lean.lean_binary():
        report["status"] = "missing_schema_or_compiler"
        return report, 2

    durations = []
    for case, record, expected in _CONTROLS:
        category, elapsed, version = _measure(record)
        report["controls"][case] = category
        if elapsed is not None:
            durations.append(elapsed)
        report["control_timing"] = _timings(durations)
        if category != expected or not version or version != report.setdefault("compiler", version):
            report["status"] = "control_failed"
            return report, 2

    report["status"] = "synthetic_checks_passed"
    if stream is None:
        return report, 0

    durations = []
    counts: Counter[str] = Counter()
    try:
        for row in _rows(stream):
            category, elapsed, version = _measure(row)
            if elapsed is not None:
                durations.append(elapsed)
                if version != report["compiler"]:
                    category = "compiler_error"
            counts[category] += 1
            if category == "compiler_error":
                break
    except (ValueError, RecursionError, OSError):
        # Do not echo a malformed line, filename or compiler diagnostics.
        report["status"] = "input_invalid_or_too_large"
        return report, 2
    report["counts"] = dict(counts)
    report["sample_timing"] = _timings(durations)
    if not counts or counts["compiler_error"]:
        report["status"] = "empty_or_interrupted"
        return report, 2
    report["status"] = "review_required" if sum(counts.values()) != counts["compiled"] else "sample_consistent"
    return report, 3 if report["status"] == "review_required" else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shadow", action="store_true", help="Read at most 30 numeric JSON rows from stdin.")
    args = parser.parse_args()
    report, status = benchmark(sys.stdin.buffer if args.shadow else None)
    print(json.dumps(report, sort_keys=True))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
