"""ASGI de la matriz: motor real, reloj fijo y SQLite de una corrida."""

from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from os import environ
from pathlib import Path
from unittest.mock import patch

# No cargar main si el proceso no es el lanzador con BD local desechable.
_db = environ.get("DATABASE_URL", "").removeprefix("sqlite:///")
if (
    environ.get("APP_ENV") != "test"
    or environ.get("WORKERS_ENABLED") != "false"
    or environ.get("DATABASE_URL") != f"sqlite:///{_db}"
    or not Path(_db).is_absolute()
    or not Path(_db).parent.name.startswith("gerarai-qa-matrix-")
    or Path(_db).name != "matrix.sqlite"
):
    raise RuntimeError(
        "La fixture requiere APP_ENV=test, workers apagados y la BD desechable de la matriz"
    )

from app.core.database import SessionLocal
from app.models.entities import FXRate, InvestmentPlan, Portfolio
from main import app

_lifespan = app.router.lifespan_context


@asynccontextmanager
async def fixture_lifespan(application):
    async with _lifespan(application):
        with SessionLocal() as db:
            portfolio = Portfolio(
                name="QA fixture", base_currency="EUR", is_default=True
            )
            db.add(portfolio)
            db.flush()
            db.add(
                InvestmentPlan(
                    portfolio_id=portfolio.id,
                    monthly_contribution=Decimal(500),
                    monthly_contribution_currency="USD",
                    start_date=date(2026, 1, 15),
                )
            )
            db.add_all(
                [
                    FXRate(
                        base_currency="EUR",
                        quote_currency="USD",
                        rate=Decimal("0.90"),
                        rate_date=date(2026, 2, 1),
                        source="qa-stale",
                    ),
                    FXRate(
                        base_currency="USD",
                        quote_currency="EUR",
                        rate=Decimal(2),
                        rate_date=date(2026, 3, 8),
                        source="qa-fresh",
                    ),
                    FXRate(
                        base_currency="EUR",
                        quote_currency="USD",
                        rate=Decimal(9),
                        rate_date=date(2026, 3, 16),
                        source="qa-future",
                    ),
                ]
            )
            db.commit()
        with patch(
            "app.services.investment_plan_service.local_today",
            return_value=date(2026, 3, 20),
        ):
            yield


app.router.lifespan_context = fixture_lifespan
