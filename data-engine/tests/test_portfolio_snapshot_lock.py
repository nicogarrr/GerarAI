"""EV-5013: capture() serializa capturas concurrentes con un lock de fila del portfolio.

SQLite no reproduce el entrelazado de dos transacciones de Postgres, asi que se
comprueba el contrato que lo evita: el SELECT ... FOR NO KEY UPDATE sobre el portfolio
sale ANTES de leer posiciones y de leer/borrar la foto del dia; y que recapturar
no duplica ni pierde filas.
"""
from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine, event, func, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, PortfolioDailySnapshot, Position, PositionDailySnapshot
from app.services.portfolio_snapshot_service import PortfolioSnapshotService

DAY = date(2026, 12, 7)


def _seed(db):
    company = Company(ticker="AAA", name="AAA", exchange="NASDAQ", currency="USD", company_type="holding",
                      valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[])
    db.add(company)
    db.flush()
    portfolio = PortfolioSnapshotService().fx.ensure_portfolio(db)
    db.add(Position(portfolio_id=portfolio.id, company_id=company.id, quantity=Decimal("2"),
                    market_price=Decimal("12"), currency="EUR", as_of=DAY))
    db.commit()
    return portfolio


def _session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine, autoflush=False)
    db.info["tenant_id"] = "tenant-test"
    return db, engine


def test_el_lock_del_portfolio_va_antes_de_leer_posiciones_y_foto():
    db, engine = _session()
    _seed(db)
    sqls: list[str] = []

    @event.listens_for(engine, "before_execute")
    def _capture(conn, clauseelement, multiparams, params, execution_options):
        try:
            sqls.append(str(clauseelement.compile(dialect=postgresql.dialect())))
        except Exception:  # noqa: BLE001 - solo interesan los SELECT
            pass

    PortfolioSnapshotService().capture(db, as_of=DAY)
    lock = [i for i, q in enumerate(sqls) if "FROM portfolios" in q and "FOR NO KEY UPDATE" in q]
    positions = [i for i, q in enumerate(sqls) if "FROM positions" in q and "portfolio_id" in q]
    snapshot = [i for i, q in enumerate(sqls) if "FROM portfolio_daily_snapshots" in q]
    assert lock, "falta SELECT ... FOR NO KEY UPDATE sobre portfolios"
    assert lock[0] < positions[0] and lock[0] < snapshot[0]
    engine.dispose()


def test_recapturar_el_mismo_dia_no_duplica_ni_pierde_filas():
    db, engine = _session()
    _seed(db)
    svc = PortfolioSnapshotService()
    first = svc.capture(db, as_of=DAY)
    db.commit()
    second = svc.capture(db, as_of=DAY)
    db.commit()
    assert first.id == second.id
    assert db.scalar(select(func.count()).select_from(PortfolioDailySnapshot)) == 1
    rows = list(db.scalars(select(PositionDailySnapshot)))
    assert len(rows) == 1 and rows[0].portfolio_snapshot_id == first.id
    engine.dispose()
