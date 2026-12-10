"""Opt-in, bounded diagnostics. No question, content, source IDs or tenant labels."""
from __future__ import annotations

import logging
import math
from collections import Counter
from collections.abc import Iterable
from numbers import Real

logger = logging.getLogger(__name__)

_ORIGINS = {"knowledge_rag_v2", "legacy_vector", "lexical"}
_SCORES = ("dense", "sparse", "rerank", "rrf")
_SURFACES = {"brain", "guide", "library"}
_OUTCOMES = {"sources", "no_sources", "abstained", "synthesized", "fragments", "no_evidence", "unknown"}
_REASONS = {"gate_rejected_all", "no_verified_passages", "no_candidates", "selected"}


def _enabled() -> bool:
    if not logger.isEnabledFor(logging.INFO):
        return False
    from app.core.config import get_settings

    return get_settings().retrieval_diagnostics_enabled


def score_ranges(passages: Iterable) -> dict:
    ranges: dict = {}
    for passage in passages:
        origin = passage.origin
        if origin not in _ORIGINS:
            continue
        for score in _SCORES:
            n = passage.scores.get(score)
            if not isinstance(n, Real) or isinstance(n, bool) or not math.isfinite(n):
                continue
            values = ranges.setdefault(origin, {}).setdefault(score, [])
            values.append(float(n))
    return {
        origin: {score: (round(min(ns), 4), round(max(ns), 4)) for score, ns in group.items()}
        for origin, group in ranges.items()
    }


def log_unified_stages(merged: list, selected: list, dropped: int) -> None:
    if not _enabled():
        return
    candidate_counts = Counter(p.origin for p in merged)
    candidates = {key: candidate_counts[key] for key in sorted(_ORIGINS)}
    selected_counts = Counter(p.origin for p in selected if p.origin in _ORIGINS)
    logger.info(
        "retrieval_unified candidates=%s selected=%s dropped_unverified=%d outcome=%s scores_min_max=%s",
        candidates, dict(selected_counts), dropped, "sources" if selected else "no_sources", score_ranges(selected),
    )


def log_v2_selection(reason: str, candidates: int) -> None:
    if _enabled() and reason in _REASONS:
        logger.info("retrieval_v2 selection=%s candidates=%d", reason, candidates)


def log_route_outcome(surface: str, outcome: str, selected: int) -> None:
    if _enabled() and surface in _SURFACES and outcome in _OUTCOMES:
        logger.info("retrieval_surface surface=%s outcome=%s selected=%d", surface, outcome, selected)


def log_library_modes(semantic: int, lexical: int, selected: int) -> None:
    if _enabled():
        logger.info("retrieval_library semantic_candidates=%d lexical_candidates=%d selected=%d", semantic, lexical, selected)
