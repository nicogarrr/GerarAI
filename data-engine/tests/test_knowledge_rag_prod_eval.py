import importlib.util
import sys
from pathlib import Path

from app.services.knowledge_rag.pilot import PilotCase

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "run_knowledge_eval", ROOT / "scripts" / "run_knowledge_eval.py"
)
assert SPEC and SPEC.loader
SCRIPT = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = SCRIPT
SPEC.loader.exec_module(SCRIPT)


def citation(number: int, title: str, quote: str, rerank: float | None) -> dict:
    return {
        "number": number,
        "title": title,
        "quote": quote,
        "context": quote,
        "verified": True,
        "source_sha256": "x",
        "scores": {"rerank": rerank},
    }


def test_evaluate_cases_y_sweep_de_reranker() -> None:
    cases = [
        PilotCase("a", "q1", "cita uno", expected_title="T1"),
        PilotCase("b", "q2", "cita dos", expected_title="T2"),
        PilotCase("c", "q3", None),
        PilotCase("d", "q4", None),
    ]

    def search(case: PilotCase) -> list[dict]:
        if case.id == "a":
            return [citation(1, "T1", "la cita uno literal", 5.0), citation(2, "T9", "ruido irrelevante", 3.0)]
        if case.id == "b":
            return [citation(1, "T2", "cita dos literal", -1.0)]
        if case.id == "c":
            return [citation(1, "T3", "ruido", -7.0)]
        return []

    out = SCRIPT.evaluate_cases(cases, search)
    assert out["recall@6"] == 1.0
    assert out["abstention_rate"] == 0.5
    assert out["citation_precision"] == 2 / 3
    assert out["threshold_sweep"]["sin_umbral"]["recall@6"] == 1.0

    at_zero = out["threshold_sweep"]["0.0"]
    assert at_zero["recall@6"] == 0.5
    assert at_zero["abstention_rate"] == 1.0

    at_minus_two = out["threshold_sweep"]["-2.0"]
    assert at_minus_two["recall@6"] == 1.0
    assert at_minus_two["abstention_rate"] == 1.0


def test_rerank_threshold_conserva_citas_sin_score() -> None:
    kept = SCRIPT._rerank_threshold(
        [citation(1, "T", "x", None), citation(2, "T", "y", -3.0)],
        0.0,
    )
    assert [item["number"] for item in kept] == [1]
