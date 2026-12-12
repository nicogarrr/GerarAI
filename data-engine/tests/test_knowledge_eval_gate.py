"""Puerta fail-closed de la eval del RAG v2 (A17).

La eval de doctrina (scripts/run_knowledge_eval.py) es la puerta de encendido
de KNOWLEDGE_RAG_ENABLED. Antes el exit code exigia tambien
citation_precision >= 0.60, inalcanzable con top_k=6 y una cita esperada por
caso (piloto 2026-12-07: 0,228), y no comprobaba que hubiera una puerta de
abstencion activa: con los umbrales de compose (-0.12 / -0.0 sin reranker) la
eval podia "pasar" sin mecanismo de abstencion. Ahora bloquean recall@6,
abstencion y verificabilidad, la puerta activa es obligatoria y una metrica
ausente (None) falla en vez de omitirse.
"""

import importlib.util
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "run_knowledge_eval.py"
_spec = importlib.util.spec_from_file_location("run_knowledge_eval", _SCRIPT)
assert _spec is not None and _spec.loader is not None
eval_gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(eval_gate)


def _metrics(**overrides):
    metrics = {
        "cases": 35,
        "answerable": 27,
        "unanswerable": 8,
        "recall@6": 0.85,
        "citation_precision": 0.23,
        "citation_verifiable_rate": 1.0,
        "abstention_rate": 0.875,
    }
    metrics.update(overrides)
    return metrics


def test_pasa_con_precision_baja_no_bloqueante():
    result = eval_gate.gate(_metrics(), min_dense_score=0.12, min_rerank_score=None)
    assert result["passed"] is True
    assert result["verdict"]["citation_precision"] is False
    assert result["non_blocking"] == ["citation_precision"]


def test_sin_puerta_de_abstencion_no_pasa_aunque_las_metricas_sean_altas():
    # Configuracion actual de compose: denso -0.12 y rerank -0.0 sin modelo
    # (la eval lo recibe como None tras la guarda de rerank).
    result = eval_gate.gate(
        _metrics(**{"recall@6": 1.0, "abstention_rate": 1.0}),
        min_dense_score=-0.12,
        min_rerank_score=None,
    )
    assert result["passed"] is False
    assert result["abstention_gate_active"] is False
    assert any("puerta de abstencion" in reason for reason in result["reasons"])


def test_umbral_rerank_activa_la_puerta():
    result = eval_gate.gate(_metrics(), min_dense_score=-0.12, min_rerank_score=0.0)
    assert result["passed"] is True


def test_metrica_ausente_falla_en_vez_de_omitirse():
    result = eval_gate.gate(
        _metrics(abstention_rate=None, unanswerable=0),
        min_dense_score=0.12,
        min_rerank_score=None,
    )
    assert result["passed"] is False
    assert any("abstention_rate" in reason for reason in result["reasons"])


def test_recall_y_abstencion_bajo_umbral_bloquean():
    result = eval_gate.gate(
        _metrics(**{"recall@6": 0.79, "abstention_rate": 0.84}),
        min_dense_score=0.12,
        min_rerank_score=None,
    )
    assert result["passed"] is False
    assert len(result["reasons"]) == 2


def test_barrido_denso_sin_score_descarta_fail_closed():
    citations = [
        {"number": 1, "scores": {"dense": 0.9}},
        {"number": 2, "scores": {"dense": None}},
        {"number": 3, "scores": {}},
        {"number": 4, "scores": {"dense": 0.5}},
    ]
    kept = eval_gate._dense_threshold(citations, 0.8)
    assert [c["number"] for c in kept] == [1]
    assert eval_gate._dense_threshold(citations, None) == citations
