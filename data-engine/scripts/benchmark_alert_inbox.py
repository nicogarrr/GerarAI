"""Synthetic alert reader timings, SQLite only, never production.

From the data-engine folder of each checkout to compare:
  APP_ENV=test PYTHONPATH=. python /path/to/benchmark_alert_inbox.py --sizes 5000 20000 --runs 5

One warm-up per route, fresh sessions, same synthetic data for every read.
Wall time includes SQL + Python triage + DTOs, not HTTP or browser rendering.
The process-wide Linux RSS high-water mark includes imports and seeding.
"""

import argparse
import gc
import json
import statistics
import sys
import time
from datetime import UTC, datetime, timedelta
from tempfile import TemporaryDirectory

from sqlalchemy import create_engine, event, insert
from sqlalchemy.orm import Session

from app.api.routes import alerts
from app.models.entities import Base, Company, NewsEvent, ResearchAlert

TENANT = "fixture-tenant"


def seed(engine, n):
    now = datetime.now(UTC)
    with Session(engine) as db:
        db.info["tenant_id"] = TENANT
        for i in range(50):
            db.add(
                Company(
                    ticker=f"FIX{i:02}",
                    name=f"Ficticia{i:02} Industries",
                    currency="USD",
                    exchange="NASDAQ",
                    company_type="standard",
                    valuation_model="standard_dcf",
                )
            )
        db.flush()
        for i in range(500):
            c = i % 50
            db.add(
                NewsEvent(
                    tenant_id=TENANT,
                    company_id=c + 1,
                    title=f"Ficticia{c:02} Industries updates full year forecast {i}",
                    summary="Management adjusts revenue outlook.",
                    source="Synthetic source",
                    url=f"https://example.test/t/{i}",
                    date=now - timedelta(hours=i % 500),
                    event_type="news",
                    materiality_score=6,
                    impact_direction="negative",
                    requires_update=False,
                    metadata_={"date_source": "source", "public": True},
                )
            )
        db.flush()
        chunk = []
        for i in range(n):
            key = i - (1 if i % 5 == 4 else 0)
            company = key % 50
            status = (
                "open",
                "open",
                "open",
                "open",
                "resolved",
                "open",
                "acknowledged",
                "resolved",
                "snoozed",
                "snoozed",
            )[i % 10]
            until = now + timedelta(days=(1 if i % 10 == 8 else -1)) if status == "snoozed" else None
            severity = (
                "high",
                "medium",
                "critical",
                "high",
                "low",
                "medium",
                "high",
                "critical",
                "info",
                "critical",
                "medium",
            )[i % 11]
            kind = (
                "news_alert",
                "price_above",
                "thesis_invalidation",
                "valuation",
                "new_filing",
                "price_below",
                "tracked_news",
            )[key % 7]
            metadata = {
                "source_url": f"https://www.sec.gov/ix?doc=/Archives/{key}.htm",
                "source": "Synthetic",
                "deliveries": {"in_app": {"status": "sent"}},
            }
            if kind in ("news_alert", "tracked_news") and key % 8:
                metadata["news_event_id"] = (key % 500) + 1
            if i % 97 == 0:
                metadata["audience"] = "internal_ops"
            if i % 149 == 0:
                kind = "queue_stuck"
            chunk.append(
                {
                    "tenant_id": TENANT,
                    "company_id": company + 1,
                    "title": f"Ficticia{company:02} reports revised cash flow {i}",
                    "message": "Synthetic benchmark card. " * 12,
                    "fingerprint": f"bench-{i}",
                    "severity": severity,
                    "status": status,
                    "channels": ["in_app"],
                    "alert_type": kind,
                    "metadata_": metadata,
                    "snoozed_until": until,
                    "last_triggered_at": now - timedelta(minutes=i * 3 + 1),
                }
            )
            if len(chunk) >= 250:
                db.execute(insert(ResearchAlert), chunk)
                chunk.clear()
        if chunk:
            db.execute(insert(ResearchAlert), chunk)
        db.commit()


def read(db, route):
    if route == "badge":
        badge = alerts.open_alerts_count(db=db)
        return {"open": badge.open, "priority": badge.critical + badge.high}
    if route.startswith("inbox"):
        offset = 0 if route == "inbox-1" else 15
        page = alerts.alert_inbox(db=db, offset=offset, limit=15, priority_only=True)
        badge = page.open_count
        return {
            "open": badge.open,
            "priority": badge.critical + badge.high,
            "total": page.total,
            "offset": page.offset,
            "items": len(page.items),
        }
    items = alerts.list_alerts(db=db, limit=int(route), ticker=None, status=None, include_snoozed=False)
    return {"items": len(items)}


def run(n, runs):
    with TemporaryDirectory(prefix="ga-inbox-") as directory:
        engine = create_engine(f"sqlite:///{directory}/fixture.sqlite")
        try:
            Base.metadata.create_all(engine)
            seed(engine, n)
            statements = 0

            @event.listens_for(engine, "before_cursor_execute")
            def count(*args):
                nonlocal statements
                statements += 1

            routes = ["3", "30", "badge"]
            if hasattr(alerts, "alert_inbox"):
                routes.extend(["inbox-1", "inbox-2"])
            badge = None
            for route in routes:
                elapsed, sql = [], []
                for i in range(runs + 1):
                    gc.collect()
                    with Session(engine) as db:
                        db.info["tenant_id"] = TENANT
                        statements = 0
                        start = time.perf_counter()
                        result = read(db, route)
                        ms = (time.perf_counter() - start) * 1000
                        if i:
                            elapsed.append(round(ms, 1))
                            sql.append(statements)
                        if route == "badge":
                            badge = result
                        elif route.startswith("inbox"):
                            assert (result["open"], result["priority"]) == (badge["open"], badge["priority"])
                metrics = {
                    "rows": n,
                    "route": route,
                    "median_ms": statistics.median(elapsed),
                    "max_ms": max(elapsed),
                    "sql": sorted(set(sql)),
                    "result": result,
                }
                if sys.platform == "linux":
                    import resource

                    metrics["process_peak_mib"] = round(
                        resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1
                    )
                print(json.dumps(metrics), flush=True)
        finally:
            engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=[5000, 20000])
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    if args.runs < 1 or min(args.sizes) < 1:
        parser.error("Sizes and runs must be positive")
    for size in args.sizes:
        run(size, args.runs)
