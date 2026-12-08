"""Veracidad del chat: confianza sin fuentes, destinos sin «\\» y dedup coherente (#7194)."""

import pytest
from pydantic import ValidationError

from app.schemas.api import ChatResponse, ProposedActionTarget
from app.services.chat_service import _dedupe_targets_by_label
from app.services.chat_synthesis_service import ChatSynthesisService


def _resp(sources):
    return ChatResponse(answer="x", sources=sources)


def test_baseline_confidence_is_zero_without_sources_not_an_invented_20_percent():
    assert ChatSynthesisService._baseline_confidence(_resp([])) == 0.0


def test_baseline_confidence_with_sources_keeps_its_formula():
    assert ChatSynthesisService._baseline_confidence(_resp([{"type": "otra"}])) == pytest.approx(0.20)
    assert ChatSynthesisService._baseline_confidence(
        _resp([{"type": "financial_fact"}, {"type": "document_chunk"}])
    ) == pytest.approx(0.30)
    many = [{"type": "financial_fact"}] * 50
    assert ChatSynthesisService._baseline_confidence(_resp(many)) == 0.75


@pytest.mark.parametrize("href", ["/ok", "/a/b?x=1"])
def test_target_href_accepts_internal_paths(href):
    assert ProposedActionTarget(label="a", href=href).href == href


@pytest.mark.parametrize("href", ["/\\evil.com", "//evil.com", "/ x", "http://x", "x"])
def test_target_href_rejects_backslash_and_external(href):
    with pytest.raises(ValidationError):
        ProposedActionTarget(label="a", href=href)


def test_dedupe_targets_first_wins_and_keeps_order_like_the_actions():
    a1 = ProposedActionTarget(label="A", href="/1")
    b = ProposedActionTarget(label="B", href="/b")
    a2 = ProposedActionTarget(label="A", href="/2")
    out = _dedupe_targets_by_label([a1, b, a2])
    assert out == [a1, b]
    actions = list(dict.fromkeys(["A", "B", "A"]))
    assert [t.label for t in out] == actions
    assert _dedupe_targets_by_label([]) == []
