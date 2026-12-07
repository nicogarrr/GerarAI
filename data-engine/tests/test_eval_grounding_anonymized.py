import asyncio
import re
from pathlib import Path

import pytest

from scripts import eval_grounding_anonymized as ev
from scripts.eval_cerebro_harness import StubProvider
from tests.cerebro_seed_anon import mapping


class Counting:
    name = "counting"

    def __init__(self):
        self.calls = 0

    async def complete(self, request):
        self.calls += 1
        return await StubProvider().complete(request)


def test_dry_run_with_stub_makes_no_external_calls_and_reads_trace():
    out = asyncio.run(ev.run(StubProvider()))
    assert out["proveedor"] == "stub"
    assert len(out["filas"]) == 6
    assert out["llamadas"] <= out["tope"] == 30
    assert all(set(r) >= {"grounding", "ungrounded_numbers", "ungrounded_tickers", "fallback_reason"} for r in out["filas"])


def test_cap_cuts_calls_before_sending():
    inner = Counting()
    capped = ev.CappedProvider(inner, 2)

    async def go():
        for _ in range(3):
            try:
                await capped.complete(object())
            except ev.BudgetExceeded:
                return "cut"
            except Exception:
                pass

    assert asyncio.run(go()) == "cut"
    assert inner.calls == 2 and capped.count == 2


@pytest.mark.parametrize("bad", [0, -1, 31, 1000])
def test_cap_cannot_exceed_30(bad):
    with pytest.raises(ValueError):
        ev.CappedProvider(Counting(), bad)


def test_questions_have_no_real_entities():
    for _id, q in ev.QUESTIONS:
        for real in mapping():
            assert not re.search(rf"(?<![A-Za-z0-9]){re.escape(real)}(?![A-Za-z0-9])", q)


def test_guard_stops_on_leaky_seed_or_question():
    with pytest.raises(SystemExit):
        ev.anchoring_guard(ev.QUESTIONS, ["x.y: ASTS"])
    with pytest.raises(SystemExit):
        ev.anchoring_guard([("q", "¿cuánto tengo en ASTS?")], [])


def test_summary_counts_ungrounded():
    rows = [
        {"id": "a", "grounding": "ok", "ungrounded_numbers": [], "ungrounded_tickers": [], "fallback_reason": None},
        {"id": "b", "grounding": None, "ungrounded_numbers": [1.5], "ungrounded_tickers": [], "fallback_reason": "ungrounded"},
        {"id": "c", "grounding": None, "ungrounded_numbers": [], "ungrounded_tickers": [], "fallback_reason": "empty"},
    ]
    s = ev.summarize(rows)
    assert (s["no_ancladas"], s["casos"]) == (2, ["b", "c"])


def test_external_flag_is_refused():
    with pytest.raises(SystemExit):
        ev.main(["--external"])


def test_script_builds_no_real_provider():
    src = Path(ev.__file__).read_text(encoding="utf-8")
    assert "build_zen_provider" not in src and "verify_free_model" not in src


def _row(**kw):
    base = {"id": "x", "grounding": "ok", "ungrounded_numbers": [], "ungrounded_tickers": [], "fallback_reason": None}
    return {**base, **kw}


@pytest.mark.parametrize("kw", [
    {"grounding": "failed"},
    {"ungrounded_numbers": [3.0]},
    {"ungrounded_tickers": ["ZA01"]},
    {"fallback_reason": "ungrounded"},
])
def test_each_signal_alone_counts_as_ungrounded(kw):
    assert ev.summarize([_row(**kw)])["no_ancladas"] == 1
    assert ev.summarize([_row()])["no_ancladas"] == 0


def test_run_rejects_any_provider_that_is_not_the_stub():
    class Other:
        name = "real"

        async def complete(self, request):
            raise AssertionError("no debe llamarse")

    with pytest.raises(SystemExit):
        asyncio.run(ev.run(Other()))
    with pytest.raises(SystemExit):  # ni siquiera un envoltorio del simulado
        asyncio.run(ev.run(Counting()))


def test_run_stops_when_original_amounts_survive(monkeypatch):
    from tests import cerebro_seed_anon as m
    monkeypatch.setattr(m, "_scale_numbers", lambda db: None)
    with pytest.raises(SystemExit, match="Importes originales"):
        asyncio.run(ev.run(StubProvider()))
