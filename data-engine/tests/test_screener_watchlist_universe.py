"""Universo «solo Seguimiento» del screener.

El filtro guardado con universe=watchlist debe evaluar únicamente las
empresas de la watchlist del tenant: al ejecutar ad-hoc, al guardar y en
run_saved (la corrida que alimenta las alertas de nuevas coincidencias en
el refresh y en la manual). Si el universo se perdiera en cualquiera de
esos pasos, las alertas avisarían de empresas que el usuario no sigue.
"""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import CalculatedMetric, Company, Tenant, WatchItem
from app.services.screener_service import ScreenerService, screen_universe

CRITERIA = [{"left": "roic", "operator": ">", "right": "0.1"}]


def _company(ticker: str) -> Company:
    return Company(
        ticker=ticker,
        name=f"{ticker} Co",
        exchange="TEST",
        currency="USD",
        sector="Test",
        industry="Test",
        company_type="standard",
        valuation_model="standard_dcf",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )


def _setup(db: Session) -> tuple[Tenant, Company, Company]:
    tenant = Tenant(external_id="universe-test", name="Universe test")
    other = Tenant(external_id="universe-other", name="Other")
    db.add_all([tenant, other])
    db.flush()
    db.info["tenant_id"] = tenant.id
    followed = _company("FOLL")
    unfollowed = _company("UNFO")
    db.add_all([followed, unfollowed])
    db.flush()
    for company in (followed, unfollowed):
        db.add(
            CalculatedMetric(
                company_id=company.id,
                metric="roic",
                value=Decimal("0.18"),
                unit="decimal",
                period="FY2025",
                fiscal_year=2025,
                status="ok",
                definition_version="test-v1",
                formula="roic",
                source_fact_ids=[],
                calculation_trace={},
                confidence=Decimal("0.9"),
            )
        )
    # Minúsculas a propósito: la watchlist normaliza al comparar.
    db.add(WatchItem(tenant_id=tenant.id, symbol="foll", company="FOLL Co"))
    # La watchlist de OTRO tenant no debe meter UNFO en este universo.
    db.add(WatchItem(tenant_id=other.id, symbol="UNFO", company="UNFO Co"))
    db.commit()
    return tenant, followed, unfollowed


def test_adhoc_watchlist_universe_only_evaluates_followed():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        _setup(db)
        service = ScreenerService()

        watched = service.run(db, criteria=CRITERIA, universe="watchlist")
        assert watched["universe"] == "watchlist"
        assert watched["company_count"] == 1
        assert [row["ticker"] for row in watched["results"]] == ["FOLL"]
        assert watched["match_count"] == 1

        everything = service.run(db, criteria=CRITERIA)
        assert everything["universe"] == "all"
        assert everything["company_count"] == 2
        assert everything["match_count"] == 2


def test_saved_watchlist_screen_keeps_universe_for_alerts():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        _tenant, followed, _unfollowed = _setup(db)
        service = ScreenerService()
        screen = service.create_screen(
            db,
            name="Solo seguimiento",
            description="",
            criteria=CRITERIA,
            ranking_formula=None,
            ranking_direction="desc",
            alerts_enabled=True,
            universe="watchlist",
        )
        assert screen_universe(screen) == "watchlist"

        # run_saved es la corrida de las alertas (refresh + manual): las
        # nuevas coincidencias solo pueden salir de Seguimiento.
        first = service.run_saved(db, screen)
        assert first["universe"] == "watchlist"
        assert first["company_count"] == 1
        assert first["new_match_company_ids"] == [followed.id]

        second = service.run_saved(db, screen)
        assert second["new_match_company_ids"] == []


def test_empty_watchlist_is_empty_universe_not_everything():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        tenant = Tenant(external_id="universe-empty", name="Empty")
        db.add(tenant)
        db.flush()
        db.info["tenant_id"] = tenant.id
        company = _company("SOLO")
        db.add(company)
        db.flush()
        db.add(
            CalculatedMetric(
                company_id=company.id,
                metric="roic",
                value=Decimal("0.18"),
                unit="decimal",
                period="FY2025",
                fiscal_year=2025,
                status="ok",
                definition_version="test-v1",
                formula="roic",
                source_fact_ids=[],
                calculation_trace={},
                confidence=Decimal("0.9"),
            )
        )
        db.commit()

        result = ScreenerService().run(db, criteria=CRITERIA, universe="watchlist")
        assert result["company_count"] == 0
        assert result["match_count"] == 0
        assert result["results"] == []


def test_unknown_universe_is_rejected():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        _setup(db)
        with pytest.raises(ValueError, match="universe"):
            ScreenerService().run(db, criteria=CRITERIA, universe="portfolio")
