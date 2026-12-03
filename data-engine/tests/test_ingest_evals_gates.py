"""Vigias del eval de ingesta que quedan en la puerta de deploy.

tests/test_ingest_evals.py se elimino por duplicar scripts/run_ingest_evals.py
dentro de la suite (el runner se ejecuta en la fase de evals de
scripts/deploy_gate.sh y en el job Evals de ci.yml). Estas cuatro vigias NO
las cubre el runner y se quedan aqui, en la puerta: determinismo, meta-test
de umbral imposible, corpus sintetico declarado y metricas que miden algo
(total > 0). Corren el runner en proceso (~60 s en total).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "evals" / "ingest" / "ingest_v1.json"
FIXTURES = ROOT / "tests" / "fixtures" / "ingest_eval"

THRESHOLDS = {
    "field_accuracy": 0.98,
    "period_attribution_accuracy": 0.95,
    "source_attribution_accuracy": 0.99,
    "abstention_rate": 1.0,
}


@pytest.fixture(scope="session")
def dataset() -> dict:
    return json.loads(DATASET.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def report(dataset) -> dict:
    import scripts.run_ingest_evals as runner

    result = runner.run(dataset)
    assert result["passed"], result["failures"]
    return result


def test_metrics_measure_something(report):
    metrics = report["metrics"]
    assert set(metrics) == set(THRESHOLDS)
    for name, data in metrics.items():
        assert data["total"] > 0, f"{name} no midio nada: un umbral sobre cero no es un control"
        assert data["value"] >= THRESHOLDS[name]


def test_runner_is_deterministic(dataset):
    import scripts.run_ingest_evals as runner

    first = runner.run(dataset)
    second = runner.run(dataset)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True), (
        "dos corridas del runner difieren: el eval no es reproducible"
    )


def test_runner_fails_when_a_threshold_is_unreachable(dataset):
    """Con un umbral imposible el runner tiene que salir rojo, no bajar el liston."""
    import scripts.run_ingest_evals as runner

    original = runner.METRICS
    try:
        runner.METRICS = {**THRESHOLDS, "abstention_rate": 1.01}
        result = runner.run(dataset)
    finally:
        runner.METRICS = original
    assert result["passed"] is False
    assert any("abstention_rate" in failure for failure in result["failures"])


def test_corpus_is_declared_synthetic(dataset):
    readme = (FIXTURES / "README.md").read_text(encoding="utf-8")
    assert "synthetic_fixture" in readme
    assert dataset["note"]
    assert "sintetico" in dataset["note"].lower()
