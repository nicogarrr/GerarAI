"""Bordes de jev_gates: fallo cerrado, credito agotado y prefiltro KPI."""

from __future__ import annotations

import asyncio

from app.llm.jev import JevCreditExhausted
from app.services import jev_gates
from app.services.jev_gates import jev_choice_or_none, kpi_chunk_keep_flags, mark_only

CRITERIA = {"signal": "hay señal", "noise": "no la hay"}


class _Decision:
    def __init__(self, label: str, confidence: float = 0.9, backend: str = "jev-stub"):
        self.label = label
        self.confidence = confidence
        self.backend = backend


class _Client:
    def __init__(self, *, classify_exc=None, systemone_exc=None, answers=None):
        self.classify_exc = classify_exc
        self.systemone_exc = systemone_exc
        self.answers = answers or {}

    async def classify(self, text, name=None, instructions=None, criteria=None):
        if self.classify_exc is not None:
            raise self.classify_exc
        return _Decision("signal")

    async def systemone(self, state, questions):
        if self.systemone_exc is not None:
            raise self.systemone_exc
        return {"answers": self.answers}


def _activo(monkeypatch, client):
    monkeypatch.setattr(jev_gates, "credit_status", lambda: {"status": "activo"})
    monkeypatch.setattr(jev_gates, "build_client", lambda: client)


def test_choice_credit_exhausted_marks_and_fails_closed(monkeypatch):
    marked = []
    _activo(monkeypatch, _Client(classify_exc=JevCreditExhausted("sin credito")))
    monkeypatch.setattr(jev_gates, "mark_credit_exhausted", lambda: marked.append(1))
    out = asyncio.run(
        jev_choice_or_none(name="g", text="t", instructions="i", criteria=CRITERIA)
    )
    assert out is None
    # El agotamiento se registra para que el resto del ciclo no reintente.
    assert marked == [1]


def test_choice_unexpected_error_fails_closed(monkeypatch):
    _activo(monkeypatch, _Client(classify_exc=RuntimeError("boom")))
    out = asyncio.run(
        jev_choice_or_none(name="g", text="t", instructions="i", criteria=CRITERIA)
    )
    assert out is None


def test_kpi_flags_empty_input_returns_empty_list():
    assert asyncio.run(kpi_chunk_keep_flags([])) == []


def test_kpi_flags_without_client_returns_none(monkeypatch):
    monkeypatch.setattr(jev_gates, "credit_status", lambda: {"status": "activo"})

    def boom():
        raise RuntimeError("sin config")

    monkeypatch.setattr(jev_gates, "build_client", boom)
    assert asyncio.run(kpi_chunk_keep_flags(["texto"])) is None


def test_kpi_flags_credit_exhausted_marks_and_conserves_all(monkeypatch):
    marked = []
    _activo(monkeypatch, _Client(systemone_exc=JevCreditExhausted("sin credito")))
    monkeypatch.setattr(jev_gates, "mark_credit_exhausted", lambda: marked.append(1))
    assert asyncio.run(kpi_chunk_keep_flags(["a", "b"])) is None
    assert marked == [1]


def test_kpi_flags_unexpected_error_returns_none(monkeypatch):
    _activo(monkeypatch, _Client(systemone_exc=RuntimeError("boom")))
    assert asyncio.run(kpi_chunk_keep_flags(["a"])) is None


def test_kpi_flags_unparseable_confidence_and_unknown_label_conserve(monkeypatch):
    answers = {
        "chunk_0": {"choice": "noise", "confidence": "alta"},  # no parseable -> 0.0
        "chunk_1": {"choice": "quiz", "confidence": 0.99},  # etiqueta desconocida
        "chunk_2": {"choice": "noise", "confidence": 0.99},  # ruido seguro: filtrar
        "chunk_3": {"choice": "signal", "confidence": 0.1},  # señal: conservar
    }
    _activo(monkeypatch, _Client(answers=answers))
    flags = asyncio.run(kpi_chunk_keep_flags(["a", "b", "c", "d"]))
    # Ante la duda se conserva: solo se filtra el ruido con confianza alta.
    assert flags == [True, True, False, True]


def test_kpi_flags_chunks_beyond_question_cap_are_kept(monkeypatch):
    monkeypatch.setattr(jev_gates, "KPI_MAX_QUESTIONS", 1)
    _activo(monkeypatch, _Client(answers={"chunk_0": {"choice": "noise", "confidence": 0.99}}))
    flags = asyncio.run(kpi_chunk_keep_flags(["a", "b", "c"]))
    # El primero se filtra por ruido seguro; los no preguntados se conservan.
    assert flags == [False, True, True]


def test_mark_only_returns_label_confidence_and_backend(monkeypatch):
    monkeypatch.setattr(
        jev_gates, "jev_choice_sync", lambda **kw: _Decision("signal", 0.91234, backend="jev-x")
    )
    out = mark_only("g", "t", "i", CRITERIA, threshold=0.85)
    assert out == {"label": "signal", "confidence": 0.9123, "backend": "jev-x"}


def test_mark_only_below_threshold_is_no_mark(monkeypatch):
    monkeypatch.setattr(jev_gates, "jev_choice_sync", lambda **kw: _Decision("signal", 0.5))
    assert mark_only("g", "t", "i", CRITERIA, threshold=0.85) is None


def test_choice_skips_client_when_credit_not_active(monkeypatch):
    monkeypatch.setattr(jev_gates, "credit_status", lambda: {"status": "desactivado_sin_credito"})
    # Con credito cortado no se consulta a Jev: si se consultara, el stub
    # devolveria una decision valida y la salida ya no seria None.
    monkeypatch.setattr(jev_gates, "build_client", lambda: _Client())
    out = asyncio.run(
        jev_choice_or_none(name="g", text="t", instructions="i", criteria=CRITERIA)
    )
    assert out is None


class _ScriptedClient:
    """Devuelve decisiones prefijadas, en orden, una por llamada."""

    def __init__(self, decisions):
        self.decisions = list(decisions)

    async def classify(self, text, name=None, instructions=None, criteria=None):
        return self.decisions.pop(0)


def test_choice_rejects_out_of_range_and_non_finite_confidence(monkeypatch):
    _activo(
        monkeypatch,
        _ScriptedClient(
            [_Decision("signal", 1.5), _Decision("signal", -0.1), _Decision("signal", float("nan"))]
        ),
    )
    for _ in range(3):
        out = asyncio.run(
            jev_choice_or_none(name="g", text="t", instructions="i", criteria=CRITERIA)
        )
        assert out is None


def test_choice_rejects_unknown_label(monkeypatch):
    _activo(monkeypatch, _ScriptedClient([_Decision("etiqueta_inventada", 0.99)]))
    out = asyncio.run(
        jev_choice_or_none(name="g", text="t", instructions="i", criteria=CRITERIA)
    )
    assert out is None


def test_kpi_flags_skip_systemone_when_credit_not_activo(monkeypatch):
    # Con credito no activo no se pregunta: si se preguntara, el stub
    # filtraria chunks y la salida ya no seria None.
    monkeypatch.setattr(
        jev_gates, "credit_status", lambda: {"status": "fallback_proveedor_alternativo"}
    )
    monkeypatch.setattr(
        jev_gates,
        "build_client",
        lambda: _Client(answers={"chunk_0": {"choice": "noise", "confidence": 0.99}}),
    )
    assert asyncio.run(kpi_chunk_keep_flags(["a"])) is None


def test_choice_credit_cut_states_do_not_consult_jev(monkeypatch):
    for state in ("fallback_proveedor_alternativo", "estado_no_disponible", "desactivado_sin_credito"):
        monkeypatch.setattr(jev_gates, "credit_status", lambda s=state: {"status": s})
        monkeypatch.setattr(jev_gates, "build_client", lambda: _Client())
        out = asyncio.run(
            jev_choice_or_none(name="g", text="t", instructions="i", criteria=CRITERIA)
        )
        assert out is None
