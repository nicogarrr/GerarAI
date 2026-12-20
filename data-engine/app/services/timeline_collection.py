"""Bounded timeline collection, preserving total eligible event count."""
from __future__ import annotations

import re
from heapq import heappush, heappushpop
from typing import Any


class TimelineEvents(list[dict[str, Any]]):
    """List-compatible result; total counts eligible events before the cap."""

    def __init__(self, events: list[dict[str, Any]], total: int):
        super().__init__(events)
        self.total = total
        self.truncated = total > len(events)


# Kinds whose identity is the headline itself: the same story/results date/
# thesis version arriving from two sources is one event, however each source
# summarised it. For the rest (insider trades, dividends, decisions) the
# detail carries the distinguishing amount/rationale, so it is part of the
# identity: two trades by the same person on one day stay two events.
_HEADLINE_KINDS = frozenset({"news", "filing", "results", "thesis"})


def _normalized(value: Any) -> str:
    return " ".join(re.findall(r"\w+", str(value or "").casefold()))


def _identity(event: dict[str, Any]) -> tuple[str, str, str, str]:
    kind = str(event.get("kind") or "")
    detail = "" if kind in _HEADLINE_KINDS else _normalized(event.get("detail"))
    return (str(event.get("date") or ""), kind, _normalized(event.get("title")), detail)


class TimelineCollector:
    def __init__(self, limit: int):
        self.limit = limit
        self.total = 0
        self._heap: list[tuple[str, str, dict[str, Any]]] = []
        self._seen: set[tuple[str, str, str, str]] = set()

    def append(self, event: dict[str, Any]) -> None:
        # Duplicate rows (same event from two sources/ingestions) neither
        # paint twice nor inflate the total: total counts distinct events.
        identity = _identity(event)
        if identity in self._seen:
            return
        self._seen.add(identity)
        # IDs are unique across persisted event types. Retain the exact
        # previous ordering (ISO day, lexical ID), not timestamp ordering.
        self.total += 1
        entry = (event['date'], event['id'], event)
        if len(self._heap) < self.limit:
            heappush(self._heap, entry)
        else:
            heappushpop(self._heap, entry)

    def result(self) -> TimelineEvents:
        return TimelineEvents([entry[2] for entry in sorted(self._heap, reverse=True)], self.total)
