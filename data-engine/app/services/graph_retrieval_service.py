"""Typed graph retrieval for the news/second-order surface (internal only).

This is NOT a public route and NOT a generic retrieval leg: the only
intended caller is the news / second-order analysis surface. Peers and
thematic coincidence are CANDIDATE DISCOVERY ONLY — a graph path never
asserts directional economic impact and never confirms a beneficiary;
directional claims stay with the second-order hypothesis layer.

Contract:
- authorized tenant required (session ``db.info["tenant_id"]``);
- the source event is a tenant-owned ``NewsEvent``; its date is the as-of
  cutoff, so edges dated after the event never back claims about it;
- traversal is bounded (``depth``/``limit``) over active edges only;
- every returned path carries per-edge classification, record provenance
  (``source``), date and confidence: peer paths are candidate DISCOVERY
  only and never carry an observed badge — a ``peer_of`` row, even a
  curated/manual one, is not an observed economic relation;
- ``owns_stake`` paths are observed SEC 13D/G filing evidence of REPORTED
  beneficial exposure: canonical holder/issuer endpoints travel in every
  step (path ``from``/``to`` only encode traversal order); a path exists
  only with BOTH a publisher-verified event date (``date_source ==
  "source"`` — never an ingestion fallback or GDELT first-seen) and a
  valid public filing date, per securities class, excluding terminated
  classes and unresolved joint filings; they never assert current
  ownership or causal benefit;
- "no_evidence" (graph consulted, nothing found) is always distinct from
  "degraded" (graph not synced for the company, or stale data).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import KnowledgeGraphEdge, KnowledgeGraphNode, NewsEvent
from app.services.news_rag import date_source_of

# Edge types usable for candidate discovery. "peer_of" comes from
# PeerRelationship rows and is ALWAYS discovery: its "source"
# (manual/curated/automatic) is record provenance, never an observed badge
# (audit 10-dic: a curated peer is not an observed economic relation).
# "owns_stake" comes from SEC SC 13D/G filings: observed filing evidence of
# REPORTED beneficial exposure as of a filing date, never current ownership
# and never causal benefit from the news event.
_TRAVERSABLE = ("peer_of", "owns_stake")
_DISCOVERY_CLASSIFICATION = "discovery"
_OBSERVED_FILING_CLASSIFICATION = "observed_filing"

_MAX_DEPTH = 4
_MAX_LIMIT = 25


class GraphRetrievalError(ValueError):
    """Caller-facing contract error (unknown tenant or unknown event)."""


def _tenant_id(db: Session) -> int:
    tenant_id = db.info.get("tenant_id")
    if type(tenant_id) is not int or tenant_id <= 0:
        raise GraphRetrievalError("tenant context is required")
    return tenant_id


def _evidence_field(edge: KnowledgeGraphEdge, key: str) -> Any:
    for item in edge.evidence or []:
        if isinstance(item, dict) and item.get(key) is not None:
            return item[key]
    return None


def _owns_stake_stakes(edge: KnowledgeGraphEdge, as_of: str | None) -> list[dict]:
    """Latest non-joint filing per securities class at ``as_of``, open stakes only.

    Suppressed unless BOTH a known event cutoff and a valid public filing
    date exist: no cutoff or no filing date, no support. A disclosure after
    the event date never backs an as-of claim; an unresolved joint filing
    never backs an individual stake; a class whose latest filing reports an
    exit (``reported_exit``) backs nothing. Returns one summary per open
    class, or [] when the edge has no as-of support.
    """
    if not as_of:
        return []
    latest: dict[str, tuple[tuple[str, str], dict]] = {}
    for entry in edge.evidence or []:
        if not isinstance(entry, dict) or entry.get("joint_filers"):
            continue
        filing_date = str(entry.get("filing_date") or "")
        if not filing_date:
            continue  # no valid public filing date: suppressed
        if filing_date > as_of:
            continue  # future disclosure
        key = str(entry.get("securities_class_title") or "N/D")
        order = (filing_date, str(entry.get("accession_number") or ""))
        if key not in latest or order > latest[key][0]:
            latest[key] = (order, entry)
    return [
        {
            "securities_class_title": entry.get("securities_class_title"),
            "percent_of_class": entry.get("percent_of_class"),
            "aggregate_shares": entry.get("aggregate_shares"),
            "filing_date": entry.get("filing_date"),
            "report_date": entry.get("report_date"),
            "accession_number": entry.get("accession_number"),
            "source_url": entry.get("source_url"),
        }
        for _, entry in sorted(latest.values(), key=lambda item: item[0])
        if entry.get("reported_exit") is False
    ]


def second_order_graph_candidates(
    db: Session,
    *,
    news_event_id: int,
    depth: int = 2,
    limit: int = 10,
) -> dict[str, Any]:
    """Candidate companies related to the news event's company via the graph.

    Returns structured directed paths with per-edge evidence. ``status`` is
    "ok" when candidates are found, "no_evidence" when the graph was
    consulted and nothing relates to the company, and "degraded" when the
    graph cannot back the lookup (company not synced or event without
    company). Candidates are discovery hints only: the caller must not
    present them as confirmed beneficiaries or directional evidence.
    """
    tenant_id = _tenant_id(db)
    depth = max(1, min(depth, _MAX_DEPTH))
    limit = max(1, min(limit, _MAX_LIMIT))
    event = db.scalar(
        select(NewsEvent).where(NewsEvent.id == news_event_id, NewsEvent.tenant_id == tenant_id)
    )
    if event is None:
        raise GraphRetrievalError("news event not found")
    event_date = event.date.date().isoformat() if event.date else None
    # SEC as-of claims need the publisher's VERIFIED publication date: an
    # ingestion fallback or a GDELT first-seen timestamp never powers
    # owns_stake support (same source-only rule as the public publication
    # labels; first-seen may still back separately labeled discovery).
    as_of = event_date if date_source_of(event) == "source" else None

    result: dict[str, Any] = {
        "status": "no_evidence",
        "news_event_id": event.id,
        "company_id": event.company_id,
        "as_of": event_date,
        "as_of_date_source": date_source_of(event),
        "discovery_only": True,
        "candidates": [],
        "notes": [],
    }
    if event.company_id is None:
        result["status"] = "degraded"
        result["notes"].append("news event has no company: graph lookup not possible")
        return result

    root = db.scalar(
        select(KnowledgeGraphNode).where(
            KnowledgeGraphNode.tenant_id == tenant_id,
            KnowledgeGraphNode.node_type == "company",
            KnowledgeGraphNode.company_id == event.company_id,
            KnowledgeGraphNode.status == "active",
        )
    )
    if root is None:
        result["status"] = "degraded"
        result["notes"].append("knowledge graph not synced for the company")
        return result

    # BFS over active, traversable edges, excluding edges dated after the
    # event (as-of claims) and tracking the directed path to each node.
    seen = {root.id: []}
    frontier = {root.id}
    for _ in range(depth):
        rows = list(
            db.scalars(
                select(KnowledgeGraphEdge).where(
                    KnowledgeGraphEdge.tenant_id == tenant_id,
                    KnowledgeGraphEdge.status == "active",
                    KnowledgeGraphEdge.edge_type.in_(_TRAVERSABLE),
                    or_(
                        KnowledgeGraphEdge.from_node_id.in_(frontier),
                        KnowledgeGraphEdge.to_node_id.in_(frontier),
                    ),
                )
            ).all()
        )
        next_frontier: set[int] = set()
        for edge in rows:
            edge_date = _evidence_field(edge, "date")
            if event_date and edge_date and str(edge_date) > event_date:
                continue  # future evidence never backs an as-of claim
            for source_id, target_id in (
                (edge.from_node_id, edge.to_node_id),
                (edge.to_node_id, edge.from_node_id),
            ):
                if source_id not in frontier or target_id in seen:
                    continue
                if edge.edge_type == "owns_stake":
                    stakes = _owns_stake_stakes(edge, as_of)
                    if not stakes:
                        continue  # no open individual stake reported as-of
                    step: dict[str, Any] = {
                        "edge_id": edge.id,
                        "edge_type": edge.edge_type,
                        # Canonical relation endpoints (holder -> issuer),
                        # independent of traversal order: a reversed lookup
                        # never reads as the issuer owning the holder.
                        "holder_node_id": edge.from_node_id,
                        "issuer_node_id": edge.to_node_id,
                        "from": source_id,
                        "to": target_id,
                        "classification": _OBSERVED_FILING_CLASSIFICATION,
                        "provenance": edge.provenance,
                        "stakes": stakes,
                        "confidence": float(edge.confidence or 0),
                    }
                else:
                    step = {
                        "edge_id": edge.id,
                        "edge_type": edge.edge_type,
                        "from": source_id,
                        "to": target_id,
                        "classification": _DISCOVERY_CLASSIFICATION,
                        "provenance": _evidence_field(edge, "source"),
                        "date": edge_date,
                        "confidence": float(edge.confidence or 0),
                    }
                seen[target_id] = seen[source_id] + [step]
                next_frontier.add(target_id)
        if not next_frontier:
            break
        frontier = next_frontier

    company_node_ids = [node_id for node_id in seen if node_id != root.id]
    if not company_node_ids:
        return result
    nodes = {
        node.id: node
        for node in db.scalars(
            select(KnowledgeGraphNode).where(
                KnowledgeGraphNode.id.in_(company_node_ids),
                KnowledgeGraphNode.node_type == "company",
            )
        )
    }
    candidates = []
    for node_id, path in seen.items():
        node = nodes.get(node_id)
        if node is None or not path:
            continue
        candidates.append(
            {
                "company_id": node.company_id,
                "node_key": node.node_key,
                "label": node.label,
                "hypothesis": "candidate_by_graph_relationship",
                "path": path,
            }
        )
    candidates.sort(key=lambda item: (-max(step["confidence"] for step in item["path"]), item["node_key"]))
    result["candidates"] = candidates[:limit]
    result["status"] = "ok" if candidates else "no_evidence"
    return result
