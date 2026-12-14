"""GET /api/alerts/open-count: campana con severidad discriminada."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes.alerts import list_alerts, open_alerts_count
from app.models.entities import Base, ResearchAlert


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _alert(db, key, *, severity="medium", status="open", alert_type="price_above",
           snoozed_until=None, metadata=None):
    db.add(ResearchAlert(
        company_id=None, alert_type=alert_type, severity=severity,
        title=f"Alerta {key} con titular concreto y verificable",
        message="m", fingerprint=f"fp-{key}",
        channels=["in_app"], status=status, snoozed_until=snoozed_until,
        last_triggered_at=datetime.now(UTC),
        # Crítica/alta solo cuentan como tales con fuente verificable
        # (triaje 2026-12-14); el resto de severidades no la necesita.
        metadata_=metadata or {"source_url": f"https://example.com/{key}"},
    ))


def test_open_count_discrimina_severidad_y_excluye_ruido(db):
    now = datetime.now(UTC)
    _alert(db, "crit", severity="critical")
    _alert(db, "alta", severity="high")
    _alert(db, "media1", severity="medium")
    _alert(db, "media2", severity="medium")
    _alert(db, "rara", severity="desconocida")  # cuenta en info, no crítica
    _alert(db, "caducada", severity="low", status="snoozed",
           snoozed_until=now - timedelta(hours=1))
    # No cuentan: resuelta, reconocida, snooze activo/indefinido, interna.
    _alert(db, "resuelta", severity="critical", status="resolved")
    _alert(db, "reconocida", severity="critical", status="acknowledged")
    _alert(db, "silenciada", severity="critical", status="snoozed",
           snoozed_until=now + timedelta(hours=2))
    _alert(db, "indefinida", severity="critical", status="snoozed")
    _alert(db, "ops", severity="critical", alert_type="queue_stuck")
    _alert(db, "ops2", severity="critical",
           metadata={"audience": "internal_ops"})
    db.commit()

    result = open_alerts_count(db=db)

    assert result.open == 6
    assert result.critical == 1
    assert result.high == 1
    assert result.medium == 2
    assert result.low == 1
    assert result.info == 1


def test_open_count_sin_alertas_es_cero(db):
    result = open_alerts_count(db=db)
    assert result.open == 0
    assert result.critical == 0


def _feed(db, status=None):
    return list_alerts(db=db, ticker=None, status=status, include_snoozed=True, limit=30)


def test_sec_document_query_distinguishes_facts_without_counting_tracking_twice(db):
    base = "https://www.sec.gov/ix?"
    for key, query in [
        ("a", "doc=/Archives/a.htm"),
        ("b", "doc=/Archives/b.htm"),
        ("a-copy", "utm_campaign=filing&doc=%2FArchives%2Fa.htm#summary"),
    ]:
        _alert(db, key, severity="critical", metadata={"source_url": base + query})
    db.commit()

    assert open_alerts_count(db=db).critical == 2
    feed = _feed(db)
    assert len(feed) == 2
    assert any("b.htm" in row.source_url for row in feed)


@pytest.mark.parametrize("state", ["open", "snoozed"])
def test_resolved_copy_cannot_replace_the_open_fact_or_change_badge(db, state):
    source = {"source_url": "https://example.com/event"}
    _alert(db, "active", severity="high", status=state, metadata=source,
           snoozed_until=datetime.now(UTC) - timedelta(minutes=2) if state == "snoozed" else None)
    _alert(db, "closed", severity="critical", status="resolved", metadata=source)
    db.commit()

    assert open_alerts_count(db=db).high == 1
    assert [(row.status, row.severity) for row in _feed(db)] == [("open", "high")]
    assert [row.status for row in _feed(db, "resolved")] == ["resolved"]
    assert db.query(ResearchAlert).filter_by(fingerprint="fp-active").one().status == state


@pytest.mark.parametrize("kind", ["tracked_news", "news_material_update", "news", "news_alert"])
def test_generic_rule_title_is_not_news_evidence_for_badge_or_feed(db, kind):
    _alert(db, "unverified", severity="critical", alert_type=kind)
    _alert(db, "verified", severity="critical", alert_type=kind,
           metadata={"source_url": "https://example.com/report",
                     "event_headline": "Company cuts quarterly guidance"})
    db.commit()

    counts = open_alerts_count(db=db)
    assert (counts.open, counts.critical, counts.high, counts.medium) == (2, 1, 0, 1)
    verified, unverified = _feed(db)
    assert verified.event_headline == "Company cuts quarterly guidance"
    assert unverified.severity == "medium"
    assert unverified.metadata["severity_original"] == "critical"


def test_legacy_embedded_news_headline_is_preserved(db):
    _alert(db, "legacy", severity="critical", alert_type="tracked_news")
    db.flush()
    db.query(ResearchAlert).one().title = "Noticia sobre NVDA: NVIDIA recorta su previsión anual"
    db.commit()
    assert open_alerts_count(db=db).critical == 1
    assert _feed(db)[0].severity == "critical"
