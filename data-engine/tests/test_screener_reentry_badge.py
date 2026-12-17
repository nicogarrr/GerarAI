"""Re-entrada en un screener guardado: cuenta como entrada nueva de hoy.

El badge «nuevas hoy» lee first_matched_at >= medianoche de Madrid, pero al
reactivarse un match que habia salido, first_matched_at conservaba la
primera entrada historica: la re-entrada avisaba (is_new) y a la vez el
badge decia 0. first_matched_at pasa a ser el inicio de la racha actual.
"""
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.api.routes.screeners import _new_matches_today
from app.core.database import Base
from app.models import Company, SavedScreenMatch, Tenant
from app.services.screener_service import ScreenerService


@pytest.fixture
def db():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        tenant = Tenant(external_id="reentry-test", name="Reentry test")
        session.add(tenant)
        session.flush()
        session.info["tenant_id"] = tenant.id
        session.info["user_id"] = "user-test"
        yield session
    engine.dispose()


def test_reentrada_actualiza_first_matched_y_badge(db, monkeypatch):
    company = Company(
        ticker="AAA", name="AAA Co", exchange="TEST", currency="USD",
        sector="Test", industry="Test", company_type="standard",
        valuation_model="standard_dcf", special_sources=[],
        special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.flush()
    screen = ScreenerService().create_screen(
        db, name="Reentry", description="",
        criteria=[{"left": "roic", "operator": ">", "right": "0.1"}],
        ranking_formula=None, ranking_direction="desc", alerts_enabled=True,
    )
    monkeypatch.setattr(
        ScreenerService, "run",
        lambda self, db_, **kw: {"results": [
            {"company_id": company.id, "matched": True}]},
    )
    ScreenerService().run_saved(db, screen)
    match = db.scalar(select(SavedScreenMatch).where(
        SavedScreenMatch.saved_screen_id == screen.id))
    assert match is not None and match.active
    # Salio del filtro hace un mes: inactivo y con la fecha historica.
    old = datetime.now(UTC) - timedelta(days=30)
    match.active = False
    match.first_matched_at = old
    db.commit()
    assert _new_matches_today(db, [screen.id]).get(screen.id, 0) == 0

    response = ScreenerService().run_saved(db, screen)
    assert response["new_match_company_ids"] == [company.id]
    db.refresh(match)
    assert match.active
    first = match.first_matched_at
    if first.tzinfo is None:
        first = first.replace(tzinfo=UTC)
    assert first > old
    assert _new_matches_today(db, [screen.id])[screen.id] == 1
