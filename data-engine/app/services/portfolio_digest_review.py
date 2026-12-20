"""Private read model: recent official filing criteria for current long holdings.

Not used by alert emitters or any external channel. The existing price digest
and its persistence, clock and destination rules are unchanged.
"""
from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Company, Document, FinancialFact, Position, ResearchAlert
from app.services.filing_intelligence import official_document

_WINDOW_DAYS = 7
_LIMIT = 3
_SCAN_LIMIT = 24
_OPERATORS = frozenset({"<", "<=", ">", ">=", "==", "!="})


def _utc(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def _finite(value: object) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _public_filing(document: Document) -> bool:
    # Deliberately omit query-bearing and fragment-bearing URLs in this initial
    # read model; no signed or tokenised URL is copied from stored metadata.
    raw = document.source_url or ""
    if not raw.startswith("https://") or any(ord(char) <= 32 or ord(char) == 127 or char in "?#\\" for char in raw):
        return False
    try:
        parsed = urlsplit(raw)
        return official_document(document) and parsed.port in (None, 443) and not (parsed.query or parsed.fragment)
    except ValueError:
        return False


def _review_now() -> datetime:
    return datetime.now(UTC)


def thesis_review_window(db: Session) -> dict:
    """At most 3 pending official triggers, a rolling read, not a delivery schedule.

    The window is intentionally independent of price sessions, so an open
    Saturday filing can surface on Monday even if Friday is the latest close.
    """
    tenant = db.info.get("tenant_id")
    if tenant is None:
        raise ValueError("Tenant context required")
    end = _utc(_review_now())
    start = end - timedelta(days=_WINDOW_DAYS)
    companies = set(db.scalars(select(Position.company_id).where(
        Position.tenant_id == tenant, Position.quantity > 0,
    ).distinct()))
    result = {
        "window_start": start.isoformat(), "window_end": end.isoformat(),
        "window_days": _WINDOW_DAYS, "items": [], "has_more": False, "scan_limited": False,
    }
    if not companies:
        return result

    triggered = func.coalesce(ResearchAlert.last_triggered_at, ResearchAlert.created_at)
    rule = ResearchAlert.metadata_["thesis_rule"]
    rows = db.execute(
        select(ResearchAlert.id, ResearchAlert.company_id, Company.ticker, triggered, ResearchAlert.metadata_)
        .join(Company, Company.id == ResearchAlert.company_id)
        .where(ResearchAlert.tenant_id == tenant, ResearchAlert.company_id.in_(companies),
               ResearchAlert.alert_type == "thesis_invalidation_filing", ResearchAlert.status == "open",
               ResearchAlert.severity == "high", rule["status"].as_string() == "crossed",
               (ResearchAlert.snoozed_until.is_(None) | (ResearchAlert.snoozed_until <= end)),
               triggered > start, triggered <= end)
        .order_by(triggered.desc(), ResearchAlert.id.desc()).limit(_SCAN_LIMIT)
    ).all()
    if not rows:
        return result
    # Fixed-size batches use primary keys instead of joining casts of stored
    # JSON against large document/fact tables. Tenant predicates still apply.
    document_ids = {meta.get("document_id") for *_, meta in rows if type(meta.get("document_id")) is int}
    fact_ids = {meta["thesis_rule"].get("fact_id") for *_, meta in rows
                if type(meta["thesis_rule"].get("fact_id")) is int}
    documents = {doc.id: doc for doc in db.scalars(select(Document).where(
        Document.id.in_(document_ids), Document.tenant_id == tenant,
        Document.retention_tombstoned_at.is_(None),
    ))}
    facts = {fact.id: fact for fact in db.scalars(select(FinancialFact).where(
        FinancialFact.id.in_(fact_ids), FinancialFact.tenant_id == tenant,
    ))}
    items = []
    for alert_id, company_id, ticker, timestamp, metadata in rows:
        check = metadata["thesis_rule"]
        document_id, fact_id = metadata.get("document_id"), check.get("fact_id")
        if type(document_id) is not int or type(fact_id) is not int:
            continue
        document, fact = documents.get(document_id), facts.get(fact_id)
        if not document or not fact or document.company_id != company_id or fact.company_id != company_id:
            continue
        if fact.source_id != document.id or fact.metric != check.get("metric"):
            continue
        observed, threshold, operator = check.get("observed"), check.get("threshold"), check.get("operator")
        if not _finite(observed) or not _finite(threshold) or not isinstance(operator, str) or operator not in _OPERATORS:
            continue
        if not _public_filing(document) or document.source_url != metadata.get("source_url"):
            continue
        if len(items) == _LIMIT:
            result["has_more"] = True
            break
        items.append({
            "alert_id": alert_id, "ticker": ticker, "triggered_at": _utc(timestamp).isoformat(),
            "reason": "official_filing_threshold_crossed", "metric": check["metric"],
            "observed": observed, "operator": operator, "threshold": threshold, "unit": fact.unit,
            "period": fact.period,
            "source": {"url": document.source_url, "type": document.source_type,
                       "published_at": _utc(document.published_at).isoformat() if document.published_at else None},
        })
    result["items"] = items
    result["scan_limited"] = len(rows) == _SCAN_LIMIT
    return result
