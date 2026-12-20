import asyncio
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models import FXRate, Tenant
from app.models.entities import Base
from app.services.connectors.ecb_history import backfill_ecb_rates
from app.services.portfolio_fx_service import PortfolioFXService
from scripts import backfill_ecb_fx


def test_benchmark_backfill_without_fx_from_transactions(monkeypatch):
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    with Session(eng) as setup:
        setup.add(Tenant(id=1, name="Test", external_id="bench"))
        setup.add(Tenant(id=2, name="Other", external_id="other"))
        setup.commit()
        setup.info["tenant_id"] = 1
        PortfolioFXService().upsert_rate(
            setup, base_currency="EUR", quote_currency="USD",
            rate=Decimal("0.91"), rate_date=date(2025, 3, 3), source="manual",
        )
        setup.commit()
        setup.info["tenant_id"] = 2
        PortfolioFXService().upsert_rate(
            setup, base_currency="EUR", quote_currency="USD",
            rate=Decimal("0.95"), rate_date=date(2025, 3, 4), source="other",
        )
        setup.commit()

    async def fetch(codes, start, end):
        assert codes == ["USD"]
        assert start == date(2024, 2, 20)
        assert end == date(2025, 3, 5)
        return ("CURRENCY,TIME_PERIOD,OBS_VALUE\nUSD,2025-03-03,1.25\n"
                "USD,2025-03-04,1.25\nUSD,2025-03-06,1.25\n")

    async def run(db, **options):
        return await backfill_ecb_rates(db, **options, fetcher=fetch)

    monkeypatch.setattr(backfill_ecb_fx, "SessionLocal", lambda: Session(eng))
    monkeypatch.setattr(backfill_ecb_fx, "local_today", lambda: date(2025, 3, 5), raising=False)
    monkeypatch.setattr(backfill_ecb_fx, "backfill_ecb_rates", run)
    args = SimpleNamespace(tenant_external_id="bench", benchmark_years=1, desde=None, hasta=None, ejercicio=2025)
    assert asyncio.run(backfill_ecb_fx._run(args))["written"] == {"USD": 1}
    with Session(eng) as check:
        check.info["tenant_id"] = 1
        rates = list(check.scalars(select(FXRate).order_by(FXRate.rate_date)))
        assert [r.rate_date for r in rates] == [date(2025, 3, 3), date(2025, 3, 4)]
        assert rates[0].source == "manual"
        assert rates[0].rate == Decimal("0.91")
        assert rates[1].rate == Decimal("0.8")

        check.info["tenant_id"] = 2
        other = check.scalar(select(FXRate))
        assert other.source == "other"
        assert other.rate == Decimal("0.95")
