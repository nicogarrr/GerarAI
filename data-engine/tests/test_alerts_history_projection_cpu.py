"""Preserve the real history response without work for impossible branches."""

from collections import Counter
from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes.alerts import alert_inbox
from app.models.entities import Base, Company, ResearchAlert, Tenant
from app.services import alert_triage


def test_history_avoids_unused_triage_but_preserves_scoped_pages(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    observed = Counter()
    for name in ("_story_signature", "_direction_cap", "_genre_cap", "_evidence"):
        original = getattr(alert_triage, name)

        def counted(row, *, name=name, original=original):
            observed[(name, row.alert_type)] += 1
            return original(row)

        monkeypatch.setattr(alert_triage, name, counted)

    group_sizes = []
    original_cluster_impact = alert_triage._cluster_impact

    def counted_impact(group):
        group_sizes.append(len(group))
        return original_cluster_impact(group)

    monkeypatch.setattr(alert_triage, "_cluster_impact", counted_impact)

    with Session(engine) as db:
        owner = Tenant(external_id="history-owner", name="Owner")
        other = Tenant(external_id="history-other", name="Other")
        company = Company(
            ticker="SYN", name="Synthetic", exchange="NYSE", company_type="stock", valuation_model="dcf",
        )
        db.add_all([owner, other, company])
        db.flush()
        db.info["tenant_id"] = owner.id
        t0 = datetime.now(UTC) - timedelta(days=1)

        def alert(tenant_id, kind, severity, state, title, *, index, metadata=None):
            return ResearchAlert(
                tenant_id=tenant_id, company_id=company.id, alert_type=kind, severity=severity,
                status=state, title=title, message=title, fingerprint=f"history-{index}",
                created_at=t0 + timedelta(seconds=index),
                last_triggered_at=t0 + timedelta(seconds=index),
                channels=["in_app"], metadata_=metadata or {},
            )

        db.add_all(
            alert(owner.id, "price_above", "low", "resolved", f"Price condition {i}", index=i)
            for i in range(24)
        )
        headline = "Synthetic announces final acquisition of Redwoods plant"
        with_source = {"headline": headline, "source_url": "https://example.test/filing"}
        db.add_all([
            alert(owner.id, "tracked_news", "high", "open", headline, index=100, metadata=with_source),
            alert(owner.id, "tracked_news", "high", "resolved", headline, index=101, metadata=with_source),
        ])
        db.commit()
        db.info["tenant_id"] = other.id
        db.add(alert(other.id, "price_above", "critical", "open", "Other tenant", index=102))
        db.commit()
        db.info["tenant_id"] = owner.id
        first = alert_inbox(limit=10, offset=0, priority_only=False, db=db)
        later = alert_inbox(limit=10, offset=20, priority_only=False, q="SY", db=db)
        assert first.total == later.total == later.filtered_total == 25
        assert first.open_count == later.open_count
        assert first.open_count.open == 1
        assert first.items[0].title == headline
        assert first.items[0].metadata["grouped_count"] == 1
        assert [row.title for row in later.items] == [f"Price condition {n}" for n in range(4, -1, -1)]
        assert later.offset == 20
        assert all(row.fingerprint != "history-102" for row in (*first.items, *later.items))
        # Una segunda lectura relee SQL, pero no vuelve a reevaluar el relato.
        assert group_sizes == [2]
        assert observed[("_story_signature", "tracked_news")] == 2

        # Navegar no ignora cambios editoriales ni de estado en la BD viva.
        changed = db.query(ResearchAlert).filter_by(fingerprint="history-100").one()
        changed.status = "resolved"
        db.commit()
        new_history = alert_inbox(limit=10, offset=0, priority_only=False, db=db)
        assert new_history.total == 25
        assert new_history.open_count.open == 0
        assert group_sizes == [2, 2]

        for name in ("_story_signature", "_direction_cap", "_genre_cap", "_evidence"):
            assert not observed[(name, "price_above")], observed

        db.info["tenant_id"] = other.id
        foreign = alert_inbox(limit=10, offset=0, priority_only=False, db=db)
        assert foreign.total == 1
        assert foreign.items[0].fingerprint == "history-102"



def test_history_expiry_is_bounded_by_snooze_and_age_transitions():
    from app.api.routes.alerts import _history_next_boundary
    from app.services.alert_triage import CRITICAL_MAX_AGE, TriageRow

    now = datetime(2026, 12, 20, 20, tzinfo=UTC)
    row = TriageRow(
        id=1, severity="critical", status="snoozed", alert_type="tracked_news", title="Example",
        event_date=now - CRITICAL_MAX_AGE + timedelta(seconds=5),
        snoozed_until=now + timedelta(seconds=2),
    )
    assert _history_next_boundary([row], now) == now + timedelta(seconds=2)
    assert _history_next_boundary([row], now + timedelta(seconds=2)) == now + timedelta(seconds=2)
    assert _history_next_boundary([row], now + timedelta(seconds=3)) == now + timedelta(seconds=5)
