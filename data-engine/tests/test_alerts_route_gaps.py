"""Ramas de error de routes/alerts.py: 404 por id/ticker y 400 de transicion."""

from datetime import UTC, datetime

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes import alerts as route
from app.models.entities import Base, Company, ResearchAlert
from app.schemas.api import ResearchAlertAction, ResearchAlertChannels


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session
    engine.dispose()


def _alert(db) -> ResearchAlert:
    alert = ResearchAlert(company_id=None, alert_type="price_above", severity="high", title="t",
                          message="m", fingerprint="fp", channels=["in_app"], status="open")
    db.add(alert)
    db.commit()
    return alert


def test_rules_unknown_ticker_is_404(db):
    with pytest.raises(HTTPException) as exc:
        route.list_alert_rules(ticker="NOEXISTE", active=None, limit=10, offset=0, db=db)
    assert exc.value.status_code == 404 and exc.value.detail == "Company not found"


def test_evaluate_rules_without_rules_reports_zero(db):
    assert route.evaluate_alert_rules(db=db) == {"status": "ok", "evaluated": 0, "results": []}


def test_unknown_alert_id_is_404_in_action_dispatch_and_channels(db):
    with pytest.raises(HTTPException) as a:
        route.action_alert(999, ResearchAlertAction(action="resolve"), db=db)
    with pytest.raises(HTTPException) as b:
        route.dispatch_alert(999, db=db)
    with pytest.raises(HTTPException) as c:
        route.update_alert_channels(999, ResearchAlertChannels(channels=["in_app"]), db=db)
    assert [a.value.status_code, b.value.status_code, c.value.status_code] == [404, 404, 404]
    assert {a.value.detail, b.value.detail, c.value.detail} == {"Alert not found"}


def test_snooze_without_future_date_is_400_and_leaves_status(db):
    alert = _alert(db)
    with pytest.raises(HTTPException) as exc:
        route.action_alert(alert.id, ResearchAlertAction(action="snooze"), db=db)
    assert exc.value.status_code == 400 and "future" in exc.value.detail
    db.refresh(alert)
    assert alert.status == "open"


def test_dismiss_closes_every_copy_of_the_same_fact(db):
    """Descartar el representante no deja copias que resuciten el aviso.

    La bandeja pliega las copias del mismo hecho en un representante;
    la acción solo cerraba esa fila y la siguiente copia abierta volvía
    a enseñar el mismo aviso tras «Alerta descartada» (2026-12-15).
    """
    companies = []
    for ticker in ("ASTS", "ASTS.MC"):
        company = Company(ticker=ticker, name="AST SpaceMobile", exchange="NASDAQ",
                          currency="USD", company_type="holding",
                          valuation_model="unassigned")
        db.add(company)
        companies.append(company)
    db.flush()
    now = datetime.now(UTC)
    headline = "AST SpaceMobile stock sees fair value cut as analysts weigh delays"

    def news(key, *, company, alert_type="news_material_update", status="open",
             metadata=None):
        alert = ResearchAlert(
            company_id=company.id, alert_type=alert_type, severity="high",
            title=headline, message="m", fingerprint=f"fp-{key}",
            channels=["in_app"], status=status, last_triggered_at=now,
            metadata_=metadata or {},
        )
        db.add(alert)
        return alert

    representative = news("rep", company=companies[0], metadata={
        "news_event_id": 7, "headline": headline,
        "source_url": "https://example.com/rep",
    })
    # Misma noticia enlazada, otra URL y otro titular de agregador.
    by_event = news("evento", company=companies[0], alert_type="tracked_news",
                    metadata={"news_event_id": 7,
                              "headline": "Analysts cut AST SpaceMobile fair value on delays",
                              "source_url": "https://example.com/evento"})
    # Sin enlace al evento: solo casa transitivamente por titular-día
    # con la copia anterior, y vive en la fila Company con sufijo.
    by_headline = news("titular", company=companies[1], alert_type="news",
                       status="acknowledged", metadata={
                           "headline": "Analysts cut AST SpaceMobile fair value on delays",
                           "source_url": "https://example.com/titular"})
    other_fact = news("otro", company=companies[0], metadata={
        "news_event_id": 8, "headline": "AST SpaceMobile wins a new satellite contract",
        "source_url": "https://example.com/otro"})
    # Revisión direccional sobre el mismo titular: decisión distinta,
    # no una copia; descartar el hecho no la cierra.
    directional = news("direccional", company=companies[0],
                       alert_type="news_potential_invalidation", metadata={
                           "headline": headline,
                           "source_url": "https://example.com/direccional"})
    db.commit()

    route.action_alert(representative.id, ResearchAlertAction(action="resolve"), db=db)

    for alert in (representative, by_event, by_headline):
        db.refresh(alert)
        assert alert.status == "resolved"
        assert alert.resolved_at is not None
    db.refresh(other_fact)
    db.refresh(directional)
    assert other_fact.status == "open"
    assert directional.status == "open"


def test_channels_are_deduplicated_keeping_order(db):
    alert = _alert(db)
    out = route.update_alert_channels(
        alert.id, ResearchAlertChannels(channels=["email", "in_app", "email"]), db=db)
    assert out.channels == ["email", "in_app"]
