"""Cobertura de valoración sin LLM: cartera/watchlist sin valor justo
persistido se valoran y persisten; lo fresco no se recalcula y el N/D
reciente no se martillea (auditoría 14-dic: 1/7 y 26/55 sin valoración)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Company, Position, Tenant, ValuationModel, ValuationOutput, WatchItem
from app.services import valuation_coverage as coverage


def _company(db, ticker):
    company = Company(
        ticker=ticker, name=f"{ticker} Inc", exchange="NASDAQ", currency="USD",
        sector="S", industry="I", company_type="c", valuation_model="unassigned",
        special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


class _FakeService:
    """Motor determinista de mentira: valor para todos menos NODATA."""

    def __init__(self):
        self.valued = []
        self.persisted = []

    def value_company(self, db, company):
        self.valued.append(company.ticker)
        if company.ticker == "NODATA":
            return {"status": "insufficient_data", "publishable": False,
                    "missing_inputs": ["revenue"], "trace": {"reason": "sin ingresos"}}
        return {"status": "partial", "publishable": False,
                "bear_value": 8.0, "base_value": 10.0, "bull_value": 12.0,
                "expected_value": 10.0, "trace": {"engine": "relative_multiples"}}

    def persist_output(self, db, company, valuation, *, commit=True):
        self.persisted.append((company.ticker, valuation.get("status")))
        db.add(ValuationModel(
            tenant_id=db.info["tenant_id"], company_id=company.id,
            model_type="fake", version=1,
            status="draft" if valuation.get("expected_value") else "insufficient_data",
            calculation_trace=valuation.get("trace") or {},
        ))
        db.commit()


def _db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    db.add(Tenant(id=1, external_id="t1"))
    db.commit()
    db.info.update(tenant_id=1, user_id="u1")
    return engine, db


def test_sweep_values_portfolio_first_then_watchlist_and_persists_nd():
    engine, db = _db()
    held = _company(db, "HELD")
    watched = _company(db, "WATCH")
    _company(db, "NODATA")
    paused = _company(db, "PAUSED")
    db.add(Position(tenant_id=1, company_id=held.id, quantity=Decimal("3")))
    db.add_all([
        WatchItem(tenant_id=1, symbol="WATCH", auto_analysis_enabled=True),
        WatchItem(tenant_id=1, symbol="NODATA", auto_analysis_enabled=True),
        WatchItem(tenant_id=1, symbol="PAUSED", auto_analysis_enabled=False),
        WatchItem(tenant_id=1, symbol="HELD", auto_analysis_enabled=True),
    ])
    db.commit()
    assert watched.id != paused.id

    service = _FakeService()
    result = coverage.sweep_tracked_valuations(db, service=service)

    # Cartera primero, sin duplicar HELD, pausada fuera; N/D persistido
    # con motivo, nunca cifra inventada.
    assert service.valued == ["HELD", "WATCH", "NODATA"]
    assert result["tracked"] == 3
    assert result["with_value"] == ["HELD", "WATCH"]
    assert result["without_value"] == ["NODATA"]
    assert result["failed"] == []
    models = db.scalars(select(ValuationModel)).all()
    assert {m.status for m in models} == {"draft", "insufficient_data"}
    db.close()
    engine.dispose()


def test_sweep_skips_fresh_and_recent_nd_attempt():
    engine, db = _db()
    fresh = _company(db, "FRESH")
    nodata = _company(db, "NODATA")
    db.add_all([
        WatchItem(tenant_id=1, symbol="FRESH", auto_analysis_enabled=True),
        WatchItem(tenant_id=1, symbol="NODATA", auto_analysis_enabled=True),
        ValuationModel(tenant_id=1, company_id=fresh.id, model_type="fake",
                       version=1, status="draft", calculation_trace={}),
        ValuationModel(tenant_id=1, company_id=nodata.id, model_type="fake",
                       version=1, status="insufficient_data", calculation_trace={}),
    ])
    db.commit()

    service = _FakeService()
    result = coverage.sweep_tracked_valuations(db, service=service)

    assert service.valued == []
    assert result["evaluated"] == 0
    # FRESH tiene corrida reciente (con o sin lectura canónica en el
    # fixture) y NODATA ya se intentó: ninguno se recalcula hoy.
    assert result["skipped_fresh"] + result["skipped_recent_attempt"] == 2
    db.close()
    engine.dispose()


def test_sweep_retries_stale_run_and_isolates_failures():
    engine, db = _db()
    stale = _company(db, "STALE")
    boom = _company(db, "BOOM")
    old = datetime.now(UTC) - timedelta(days=coverage.FRESH_DAYS + 1)
    db.add_all([
        WatchItem(tenant_id=1, symbol="BOOM", auto_analysis_enabled=True),
        WatchItem(tenant_id=1, symbol="STALE", auto_analysis_enabled=True),
        ValuationModel(tenant_id=1, company_id=stale.id, model_type="fake",
                       version=1, status="draft", calculation_trace={},
                       created_at=old, updated_at=old),
    ])
    db.commit()
    assert boom.id != stale.id

    class _BoomService(_FakeService):
        def value_company(self, db, company):
            if company.ticker == "BOOM":
                raise RuntimeError("motor caído")
            return super().value_company(db, company)

    result = coverage.sweep_tracked_valuations(db, service=_BoomService())
    assert result["failed"] == ["BOOM"]
    assert result["with_value"] == ["STALE"]
    db.close()
    engine.dispose()


def _persisted_reading(db, company, *, status, age_days, blockers):
    """Corrida persistida con cifra: orientativa si ``draft``, firme si ``final``."""
    created = datetime.now(UTC) - timedelta(days=age_days)
    model = ValuationModel(
        tenant_id=1, company_id=company.id, model_type="fake", version=1,
        status=status, calculation_trace={}, created_at=created, updated_at=created,
    )
    db.add(model)
    db.flush()
    db.add(ValuationOutput(
        tenant_id=1, valuation_model_id=model.id, scenario="base",
        value_per_share=Decimal("10"),
        output_payload={
            "bear_value": 8.0, "base_value": 10.0, "bull_value": 12.0,
            "expected_value": 10.0, "current_price": 10.0,
            "value_currency": "USD", "value_per_share_basis": "ordinary_share",
            "publication_blockers": blockers,
        },
    ))
    db.commit()


def test_sweep_retries_non_publishable_before_fresh_week():
    # Re-test 2026-12-20 (10/56 publicables): una cifra orientativa de
    # hace 4 días ya no espera la semana de lo publicable; la publicable
    # vigente de la misma edad sí se salta como fresca.
    engine, db = _db()
    indicative = _company(db, "INDIC")
    publishable = _company(db, "PUBLI")
    db.add_all([
        WatchItem(tenant_id=1, symbol="INDIC", auto_analysis_enabled=True),
        WatchItem(tenant_id=1, symbol="PUBLI", auto_analysis_enabled=True),
    ])
    db.commit()
    _persisted_reading(db, indicative, status="draft", age_days=4,
                       blockers=["traceable_wacc"])
    _persisted_reading(db, publishable, status="final", age_days=4, blockers=[])

    service = _FakeService()
    result = coverage.sweep_tracked_valuations(db, service=service)

    assert service.valued == ["INDIC"]
    assert result["skipped_fresh"] == 1
    assert result["with_value"] == ["INDIC"]
    # El motor de mentira devuelve orientativo: el desglose lo declara.
    assert result["with_publishable"] == []
    db.close()
    engine.dispose()


def test_sweep_without_tenant_is_skipped():
    engine, db = _db()
    db.info.clear()
    assert coverage.sweep_tracked_valuations(db, service=_FakeService())["status"] == "skipped"
    db.close()
    engine.dispose()
