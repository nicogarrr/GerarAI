"""A18/A19: Joyas reutiliza los aptos del ultimo run completado util.

Medido en prod 2026-12-12 (servicio, una vez): embudo 21,2 s +
find_gems 1,3 s por carga de Joyas, aunque el actor diario persiste
el universo entero de candidatos. load_todays_passed_results alimenta
find_gems con esos aptos; sin run util de hoy devuelve None y la ruta
ejecuta el embudo bajo lease como hasta ahora (A17).
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes import propicks
from app.core.database import Base
from app.models import Company, ProPickCandidate, ProPickRun, Tenant
from app.services.propicks_funnel_service import load_latest_passed_results


def _db() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    tenant = Tenant(external_id="gems-reuse-test", name="Gems reuse test")
    db.add(tenant)
    db.flush()
    db.info["tenant_id"] = tenant.id
    return db


def _company(db: Session, ticker: str) -> Company:
    company = Company(
        ticker=ticker, name=f"{ticker} Co", exchange="TEST", currency="USD",
        sector="Industrials", industry="Test", company_type="standard",
        valuation_model="standard_dcf", special_sources=[],
        special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.flush()
    return company


def _run(db: Session, *, days_ago: int = 0, passed_count: int = 1,
         status: str = "completed") -> ProPickRun:
    run = ProPickRun(
        tenant_id=db.info["tenant_id"],
        as_of=datetime.now(UTC) - timedelta(days=days_ago),
        status=status, funnel_version="propicks-funnel-v1",
        universe_size=2, passed_count=passed_count, top_n=20,
        duration_ms=1, params={},
    )
    db.add(run)
    db.flush()
    return run


def test_reusa_aptos_de_hoy_con_sus_metricas():
    with _db() as db:
        gem = _company(db, "GEM")
        fail = _company(db, "FAIL")
        run = _run(db)
        db.add_all([
            ProPickCandidate(
                tenant_id=db.info["tenant_id"], run_id=run.id,
                company_id=gem.id, passed=True, rank=1, score=88.0,
                failed_gates=[],
                metrics={"roic": 0.2, "wacc": 0.08,
                         "net_debt_to_ebitda": 0.5},
                coverage={},
            ),
            ProPickCandidate(
                tenant_id=db.info["tenant_id"], run_id=run.id,
                company_id=fail.id, passed=False, failed_gates=["coverage"],
                metrics={}, coverage={},
            ),
        ])
        db.commit()

        results = load_latest_passed_results(db)
        assert results is not None
        assert [r.company_id for r in results] == [gem.id]
        assert results[0].passed is True
        assert results[0].metrics["roic"] == 0.2


def test_run_de_ayer_se_reusa_es_la_seleccion_vigente():
    # A19: el actor diario corre 21:30 UTC; de dia el run util es el de
    # anoche. Con la ventana "hoy UTC" de A18, Joyas re-ejecutaba el
    # embudo en cada carga diurna (verificado en prod 2026-12-12).
    with _db() as db:
        company = _company(db, "OLD")
        run = _run(db, days_ago=1)
        db.add(ProPickCandidate(
            tenant_id=db.info["tenant_id"], run_id=run.id,
            company_id=company.id, passed=True, score=70.0,
            failed_gates=[], metrics={}, coverage={},
        ))
        db.commit()
        results = load_latest_passed_results(db)
        assert results is not None
        assert [r.company_id for r in results] == [company.id]


def test_run_mas_viejo_que_96h_no_se_reusa():
    with _db() as db:
        company = _company(db, "STALE")
        run = _run(db, days_ago=5)
        db.add(ProPickCandidate(
            tenant_id=db.info["tenant_id"], run_id=run.id,
            company_id=company.id, passed=True, score=70.0,
            failed_gates=[], metrics={}, coverage={},
        ))
        db.commit()
        assert load_latest_passed_results(db) is None


def test_run_de_hoy_con_cero_aptos_no_se_reusa():
    with _db() as db:
        _run(db, passed_count=0)
        db.commit()
        assert load_latest_passed_results(db) is None


def test_ruta_joyas_no_ejecuta_embudo_si_hay_run_de_hoy(monkeypatch):
    from types import SimpleNamespace

    gem = SimpleNamespace(ticker="GEM", name="Gem Co", score=50.0,
                          market_cap=1e9, reasons=[])
    monkeypatch.setattr(
        propicks, "load_latest_passed_results",
        lambda db: [SimpleNamespace(company_id=1, passed=True)],
    )

    def _boom(*args, **kwargs):
        raise AssertionError("no debe ejecutar el embudo ni tomar el lease")

    monkeypatch.setattr(propicks, "run_funnel", _boom)
    monkeypatch.setattr(propicks, "funnel_lease", _boom)
    monkeypatch.setattr(propicks, "find_gems", lambda db, results, limit: [gem])

    out = propicks.list_gems(limit=20, db=object())
    assert [g.ticker for g in out] == ["GEM"]
