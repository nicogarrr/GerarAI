"""Full history triage reads lean evidence; page hydration remains complete."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.api.routes import alerts
from app.api.routes.alerts import alert_inbox
from app.models.entities import AlertRule, Base, Company, NewsEvent, ResearchAlert, Tenant


def test_history_projects_related_evidence_without_wide_relation_payloads(monkeypatch):
    original_noise = alerts.nonfinancial_noise_reason
    scans = []

    def observe_noise(*, headline, summary):
        if summary is not None:
            scans.append((headline, summary))
        return original_noise(headline=headline, summary=summary)

    monkeypatch.setattr(alerts, "nonfinancial_noise_reason", observe_noise)
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    observed = []

    @event.listens_for(engine, "before_cursor_execute")
    def record(_conn, _cursor, sql, _parameters, _context, _executemany):
        if sql.startswith("SELECT") and any(
            f"FROM {relation}" in sql for relation in ("news_events", "alert_rules", "companies")
        ):
            observed.append(sql)

    now = datetime.now(UTC) - timedelta(hours=1)
    with Session(engine) as db:
        owner = Tenant(external_id="projection-owner", name="Owner")
        unrelated = Tenant(external_id="projection-other", name="Other")
        company = Company(
            ticker="SYN", name="Synthetic", exchange="NYSE", company_type="stock", valuation_model="dcf",
        )
        db.add_all([owner, unrelated, company])
        db.flush()
        db.info["tenant_id"] = owner.id
        db.add(NewsEvent(
            company_id=company.id, title="Synthetic completes acquisition of Redwoods plant",
            summary="Synthetic finalises the acquisition after approvals.", source="SEC",
            url="https://sec.gov/filing", date=now, impact_direction="positive",
            event_type="acquisition", metadata_={"date_source": "source", "connector": "sec"},
        ))
        rule = AlertRule(name="Fixture threshold", rule_type="price_above", company_id=company.id, metadata_={"source": "user"})
        db.add(rule)
        db.flush()
        event_id = db.query(NewsEvent.id).scalar()
        company_id, rule_id, owner_id, other_id = company.id, rule.id, owner.id, unrelated.id
        db.commit()
        db.info["tenant_id"] = other_id
        hidden = NewsEvent(
            company_id=company_id, title="Foreign tenant's private headline",
            source="SEC", url="https://sec.gov/private",
        )
        db.add(hidden)
        db.flush()
        hidden_id = hidden.id
        db.commit()

        db.info["tenant_id"] = owner_id
        for i, status, source_event in [(1, "open", event_id), (2, "resolved", event_id), (3, "resolved", hidden_id)]:
            db.add(ResearchAlert(
                company_id=company_id, alert_type="tracked_news", severity="high",
                status=status, title=f"Concrete history news {i}",
                message=f"Stored history message {i}", fingerprint=f"history-evidence-{i}",
                created_at=now + timedelta(seconds=i), last_triggered_at=now + timedelta(seconds=i),
                channels=["in_app"], metadata_={"news_event_id": source_event, "alert_rule_id": rule_id},
            ))
        db.commit()
        observed.clear()
        first = alert_inbox(limit=1, priority_only=False, db=db)
        later = alert_inbox(limit=1, offset=1, priority_only=False, q="SYN", db=db)
        assert first.total == later.total == later.filtered_total == 2
        assert first.open_count == later.open_count
        assert first.items[0].metadata["grouped_count"] == 1
        assert first.items[0].ticker == "SYN"
        assert later.items[0].fingerprint == "history-evidence-3"
        assert later.items[0].message == "Stored history message 3"
        assert "Foreign tenant" not in str(later.model_dump())
        assert "https://sec.gov/private" not in str(later.model_dump())

        # Una lectura de datos previa no oculta una corrección de la evidencia.
        startup_queries = observed.copy()
        assert len(scans) == 1
        event_row = db.get(NewsEvent, event_id)
        event_row.summary = "Synthetic corrects the acquisition report; full closing still pending."
        db.commit()
        refreshed = alert_inbox(limit=1, priority_only=False, db=db)
        assert refreshed.total == 2
        assert len(scans) == 2
        assert scans[-1][1] == "Synthetic corrects the acquisition report; full closing still pending."

    observed = startup_queries
    news_queries = [sql for sql in observed if "FROM news_events" in sql]
    assert len(news_queries) == 4  # projection and one selected row, per page
    assert "news_events.tenant_id =" in news_queries[0]
    assert "news_events.affected_assumptions" not in news_queries[0]
    assert "news_events.affected_assumptions" in news_queries[1]
    company_queries = [sql for sql in observed if "FROM companies" in sql]
    assert "companies.special_sources" not in company_queries[0]
    assert "companies.special_sources" in company_queries[1]
    rule_queries = [sql for sql in observed if "FROM alert_rules" in sql]
    assert "alert_rules.tenant_id =" in rule_queries[0]
    assert "alert_rules.created_at" not in rule_queries[0]
    assert "alert_rules.created_at" in rule_queries[1]
