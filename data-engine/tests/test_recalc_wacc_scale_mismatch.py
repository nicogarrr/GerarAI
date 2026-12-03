"""Seleccion y ejecucion del recalculo one-off de scale_mismatch (#6505).

Los pares candidatos son los del falso rechazo medido en prod (3-dic-2026):
ultimo run de wacc unavailable por capital_amounts_scale_mismatch con cap
derived/USD y deuda SEC/USD. ESEF, divisas cruzadas y pares ya ok quedan
fuera. Mutantes asociados: quitar el filtro de combo selecciona el par ESEF;
quitar el "ultimo run manda" selecciona el par con run viejo mismatch y run
nuevo ok; ignorar dry_run llama a refresh; no fijar tenant rompe el test de
tenant por sesion.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

import app.core.database  # noqa: F401  (registra el hook do_orm_execute)
import app.models  # noqa: F401  (register every table on Base.metadata)
from app.models import CalculatedMetric, Company, FinancialFact, Tenant
from app.models.entities import Base
from scripts.recalc_wacc_scale_mismatch import (
    find_pending_pairs,
    main,
    recalc_pairs,
)


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _company(db: Session, ticker: str) -> Company:
    company = Company(
        ticker=ticker,
        name=f"{ticker} Co",
        exchange="NASDAQ",
        company_type="company",
        valuation_model="standard",
    )
    db.add(company)
    db.flush()
    return company


def _wacc_run(
    db: Session, tenant_id: int, company_id: int, *, status: str, missing: list[str], age_h: int
) -> None:
    # La PK logica es (tenant, empresa, metrica, periodo, version): dos runs
    # del mismo par llevan periodos distintos (el viejo y el nuevo).
    period = f"2026-11-{max(1, 28 - age_h):02d}"
    db.add(
        CalculatedMetric(
            tenant_id=tenant_id,
            company_id=company_id,
            metric="wacc",
            value=Decimal("0.07000000") if status == "ok" else None,
            unit="decimal",
            period=period,
            status=status,
            formula="wacc",
            calculation_trace={"missing_inputs": missing},
            created_at=datetime.now(UTC) - timedelta(hours=age_h),
        )
    )


def _fact(
    db: Session, tenant_id: int, company_id: int, metric: str, source: str, unit: str
) -> None:
    db.add(
        FinancialFact(
            tenant_id=tenant_id,
            company_id=company_id,
            metric=metric,
            value=Decimal("1000000"),
            unit=unit,
            period="2026-12-01",
            fiscal_year=2026,
            source_type=source,
            is_reported=source != "derived",
            confidence=Decimal("0.70"),
        )
    )


MISMATCH = ["capital_amounts_scale_mismatch"]


def _seed_scenario(db: Session):
    """Cinco pares: A seleccionable, B ESEF, C otro tenant, D run nuevo ok,
    E unavailable por otro motivo."""
    t1 = Tenant(external_id="t1", name="t1", metadata_={})
    t2 = Tenant(external_id="t2", name="t2", metadata_={})
    db.add_all([t1, t2])
    db.flush()
    co_a = _company(db, "PENDA")
    co_b = _company(db, "PENDB")
    co_e = _company(db, "PENDE")
    co_f = _company(db, "PENDF")
    # A: el caso dominante -> seleccionable.
    _wacc_run(db, t1.id, co_a.id, status="unavailable", missing=MISMATCH, age_h=1)
    _fact(db, t1.id, co_a.id, "market_cap", "derived", "USD")
    _fact(db, t1.id, co_a.id, "total_debt", "SEC", "USD")
    # B: deuda ESEF (misma divisa) -> fuente distinta, no es falso rechazo.
    _wacc_run(db, t1.id, co_b.id, status="unavailable", missing=MISMATCH, age_h=1)
    _fact(db, t1.id, co_b.id, "market_cap", "derived", "USD")
    _fact(db, t1.id, co_b.id, "total_debt", "ESEF", "USD")
    # F: deuda SEC pero en EUR (misma fuente) -> divisa cruzada, fuera.
    _wacc_run(db, t1.id, co_f.id, status="unavailable", missing=MISMATCH, age_h=1)
    _fact(db, t1.id, co_f.id, "market_cap", "derived", "USD")
    _fact(db, t1.id, co_f.id, "total_debt", "SEC", "EUR")
    # C: la MISMA empresa A en otro tenant tambien pendiente -> seleccionable
    # (el par es (tenant, empresa), no la empresa).
    _wacc_run(db, t2.id, co_a.id, status="unavailable", missing=MISMATCH, age_h=1)
    _fact(db, t2.id, co_a.id, "market_cap", "derived", "USD")
    _fact(db, t2.id, co_a.id, "total_debt", "SEC", "USD")
    # D: tenant 2, empresa B: run viejo mismatch pero el NUEVO ya es ok -> fuera.
    _wacc_run(db, t2.id, co_b.id, status="unavailable", missing=MISMATCH, age_h=5)
    _wacc_run(db, t2.id, co_b.id, status="ok", missing=[], age_h=1)
    _fact(db, t2.id, co_b.id, "market_cap", "derived", "USD")
    _fact(db, t2.id, co_b.id, "total_debt", "SEC", "USD")
    # E: unavailable por otro motivo -> fuera.
    _wacc_run(db, t1.id, co_e.id, status="unavailable", missing=["market_cap"], age_h=1)
    db.commit()
    return t1, t2, co_a, co_b, co_e, co_f


def test_seleccion_solo_el_caso_dominante(db: Session):
    t1, t2, co_a, _co_b, _co_e, _co_f = _seed_scenario(db)
    assert sorted(find_pending_pairs(db)) == sorted([(t1.id, co_a.id), (t2.id, co_a.id)])


def test_dry_run_no_llama_a_refresh(db: Session, monkeypatch):
    t1, t2, co_a, _co_b, _co_e, _co_f = _seed_scenario(db)
    llamadas = []

    async def _rec(self, db, company, *, shared=None):
        llamadas.append(company.id)
        return {}

    monkeypatch.setattr(
        "app.services.wacc_input_service.WaccInputService.refresh", _rec
    )
    pairs = [(t1.id, co_a.id), (t2.id, co_a.id)]
    summary = recalc_pairs(
        pairs, dry_run=True, limit=None, sleep_s=0, session_factory=lambda: db
    )
    assert llamadas == []
    assert summary == {
        "candidates": 2,
        "refreshed": 2,
        "skipped": 0,
        "failed": 0,
        "statuses": {},
    }


def _patch_post_refresh(monkeypatch, llamadas_cap=None):
    """Tras el refresh, el barrido real deriva el cap y calcula el WACC:
    en los tests de unidad se sustituyen para aislar el orquestador."""

    def _cap(db, company, *, ttl=None):
        if llamadas_cap is not None:
            llamadas_cap.append((db.info.get("tenant_id"), company.id))
        return {"status": "skipped", "reason": "vendor_market_cap_fresh"}

    def _calc(self, db, company, metric, persist=True, **kw):
        return SimpleNamespace(status="ok")

    monkeypatch.setattr(
        "app.services.derived_market_cap_service.refresh_derived_market_cap", _cap
    )
    monkeypatch.setattr(
        "app.services.metric_calculation_service.MetricCalculationService.calculate",
        _calc,
    )


def test_recalculo_con_tenant_por_sesion(db: Session, monkeypatch):
    """Cada par se recalcula con SU tenant fijado en la sesion: las metricas
    son tenant-owned y un refresh con tenant ajeno escribiria cruzado."""
    t1, t2, co_a, _co_b, _co_e, _co_f = _seed_scenario(db)
    t1_id, t2_id, co_a_id = t1.id, t2.id, co_a.id  # la sesion se cierra dentro
    llamadas = []

    async def _rec(self, db, company, *, shared=None):
        llamadas.append((db.info.get("tenant_id"), company.id))
        return {}

    monkeypatch.setattr(
        "app.services.wacc_input_service.WaccInputService.refresh", _rec
    )
    _patch_post_refresh(monkeypatch)
    pairs = [(t1_id, co_a_id), (t2_id, co_a_id)]
    summary = recalc_pairs(
        pairs, dry_run=False, limit=None, sleep_s=0, session_factory=lambda: db
    )
    assert sorted(llamadas) == sorted([(t1_id, co_a_id), (t2_id, co_a_id)])
    assert summary["refreshed"] == 2 and summary["failed"] == 0
    assert summary["statuses"] == {"ok": 2}


def test_par_ya_ok_se_salta_en_el_recalculo(db: Session, monkeypatch):
    """Idempotencia: si entre la seleccion y la ejecucion el par quedo ok
    (la cola natural lo toco), no se recalcula."""
    t1, _t2, co_a, _co_b, _co_e, _co_f = _seed_scenario(db)
    _wacc_run(db, t1.id, co_a.id, status="ok", missing=[], age_h=0)
    db.commit()
    llamadas = []

    async def _rec(self, db, company, *, shared=None):
        llamadas.append(company.id)
        return {}

    monkeypatch.setattr(
        "app.services.wacc_input_service.WaccInputService.refresh", _rec
    )
    summary = recalc_pairs(
        [(t1.id, co_a.id)], dry_run=False, limit=None, sleep_s=0, session_factory=lambda: db
    )
    assert llamadas == []
    assert summary["skipped"] == 1


def test_limit_acota_la_ejecucion(db: Session, monkeypatch):
    t1, t2, co_a, _co_b, _co_e, _co_f = _seed_scenario(db)
    llamadas = []

    async def _rec(self, db, company, *, shared=None):
        llamadas.append((db.info.get("tenant_id"), company.id))
        return {}

    monkeypatch.setattr(
        "app.services.wacc_input_service.WaccInputService.refresh", _rec
    )
    _patch_post_refresh(monkeypatch)
    pairs = [(t1.id, co_a.id), (t2.id, co_a.id)]
    summary = recalc_pairs(
        pairs, dry_run=False, limit=1, sleep_s=0, session_factory=lambda: db
    )
    assert len(llamadas) == 1
    assert summary["candidates"] == 2 and summary["refreshed"] == 1


def test_main_dry_run_imprime_resumen(db: Session, monkeypatch, capsys):
    """El CLI: parsea flags, selecciona y resume sin tocar proveedores."""
    t1, t2, co_a, _co_b, _co_e, _co_f = _seed_scenario(db)
    monkeypatch.setattr("app.core.database.SessionLocal", lambda: db)
    rc = main(["--dry-run", "--limit", "1", "--sleep", "0"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "pares pendientes: 2" in out
    assert "1 recalculados, 0 saltados, 0 fallidos" in out


def test_fallo_de_proveedor_se_anota_y_sigue(db: Session, monkeypatch, capsys):
    """Un fallo de red en una empresa no para el barrido ni lanza."""
    t1, t2, co_a, _co_b, _co_e, _co_f = _seed_scenario(db)

    async def _rec(self, db, company, *, shared=None):
        raise TimeoutError("proveedor caido")

    monkeypatch.setattr(
        "app.services.wacc_input_service.WaccInputService.refresh", _rec
    )
    summary = recalc_pairs(
        [(t1.id, co_a.id), (t2.id, co_a.id)],
        dry_run=False,
        limit=None,
        sleep_s=0,
        session_factory=lambda: db,
    )
    assert summary["failed"] == 2 and summary["refreshed"] == 0
    assert "TimeoutError" in capsys.readouterr().out


def test_pares_con_created_at_empatado_se_deduplican(db: Session):
    """Dos runs del mismo par con created_at identico empatan el max: el
    join los devuelve dos veces y sin dedup se recalcularia dos veces."""
    t1, _t2, _a, _b, _e, _f = _seed_scenario(db)
    co_g = _company(db, "PENDG")
    instante = datetime.now(UTC) - timedelta(minutes=5)  # el mas reciente
    for periodo in ("2026-11-27", "2026-11-28"):
        db.add(
            CalculatedMetric(
                tenant_id=t1.id, company_id=co_g.id, metric="wacc", value=None,
                unit="decimal", period=periodo, status="unavailable",
                formula="wacc",
                calculation_trace={"missing_inputs": MISMATCH},
                created_at=instante,
            )
        )
    _fact(db, t1.id, co_g.id, "market_cap", "derived", "USD")
    _fact(db, t1.id, co_g.id, "total_debt", "SEC", "USD")
    db.commit()
    pairs = find_pending_pairs(db)
    assert pairs.count((t1.id, co_g.id)) == 1


def _patch_solo_proveedores(monkeypatch):
    """Frontera de red real: FRED, Damodaran y Yahoo. refresh, el cap
    derivado y el calculo del WACC corren de verdad."""

    class _Fred:
        def configured(self):
            return True

        async def series(self, series_id, limit=10):
            return {"observations": [{"date": "2026-09-21", "value": "4.25"}]}

        async def series_csv(self, series_id, limit=10):
            return {"observations": []}

    async def _market(self, ticker):
        return {"beta": Decimal("1.20"), "market_cap": Decimal("500000000")}

    async def _no_erp(self, as_of):
        return None

    monkeypatch.setattr(
        "app.services.wacc_input_service.FREDClient", lambda *a, **k: _Fred()
    )
    monkeypatch.setattr(
        "app.services.wacc_input_service.WaccInputService._yfinance_market_inputs",
        _market,
    )
    monkeypatch.setattr(
        "app.services.wacc_input_service.WaccInputService._damodaran_implied_erp",
        _no_erp,
    )


def _fact_counts(db, tenant_id):
    previo = db.info.pop("tenant_id", None)
    db.info["tenant_id"] = tenant_id
    try:
        return dict(
            db.execute(
                select(FinancialFact.company_id, func.count())
                .group_by(FinancialFact.company_id)
            ).all()
        )
    finally:
        db.info.pop("tenant_id", None)
        if previo is not None:
            db.info["tenant_id"] = previo


def _cap_sources(db, tenant_id, company_id):
    previo = db.info.pop("tenant_id", None)
    db.info["tenant_id"] = tenant_id
    try:
        return sorted(
            db.scalars(
                select(FinancialFact.source_type).where(
                    FinancialFact.company_id == company_id,
                    FinancialFact.metric == "market_cap",
                )
            ).all()
        )
    finally:
        db.info.pop("tenant_id", None)
        if previo is not None:
            db.info["tenant_id"] = previo


def _wacc_rows(db, tenant_id, company_id):
    # El hook do_orm_execute filtra por db.info["tenant_id"]: hay que fijar
    # el tenant consultado o las filas de otro tenant quedan ocultas. Se
    # restaura al salir para no contaminar las consultas siguientes.
    previo = db.info.pop("tenant_id", None)
    db.info["tenant_id"] = tenant_id
    try:
        return db.scalars(
            select(CalculatedMetric)
            .where(
                CalculatedMetric.tenant_id == tenant_id,
                CalculatedMetric.company_id == company_id,
                CalculatedMetric.metric == "wacc",
            )
            .order_by(CalculatedMetric.created_at, CalculatedMetric.id)
        ).all()
    finally:
        db.info.pop("tenant_id", None)
        if previo is not None:
            db.info["tenant_id"] = previo


def test_integracion_recalcula_de_verdad_y_no_toca_al_resto(db, monkeypatch):
    """Sin mockear refresh ni el calculo: cada par pendiente acaba con una
    fila wacc NUEVA (con el mismatch ya fuera de su trace) y ningun par
    fuera de la seleccion cambia."""
    t1, t2, co_a, co_b, co_e, co_f = _seed_scenario(db)
    # La sesion se cierra dentro de recalc_pairs: ids capturados antes.
    t1_id, t2_id = t1.id, t2.id
    a_id, b_id, e_id, f_id = co_a.id, co_b.id, co_e.id, co_f.id
    _patch_solo_proveedores(monkeypatch)
    antes_runs = {
        (t, c): len(_wacc_rows(db, t, c))
        for t, c in [
            (t1_id, a_id), (t2_id, a_id),
            (t1_id, b_id), (t2_id, b_id),
            (t1_id, e_id), (t1_id, f_id),
        ]
    }
    antes_facts = {t: _fact_counts(db, t) for t in (t1_id, t2_id)}

    pairs = find_pending_pairs(db)
    assert sorted(pairs) == sorted([(t1_id, a_id), (t2_id, a_id)])
    summary = recalc_pairs(
        pairs, dry_run=False, limit=None, sleep_s=0, session_factory=lambda: db
    )

    assert summary["failed"] == 0 and summary["refreshed"] == 2
    for t, c in [(t1_id, a_id), (t2_id, a_id)]:
        rows = _wacc_rows(db, t, c)
        assert len(rows) == antes_runs[(t, c)] + 1
        ultimo = rows[-1]
        assert ultimo.calculation_trace is None or MISMATCH[0] not in (
            ultimo.calculation_trace.get("missing_inputs") or []
        )
    # Efecto documentado (auditor): el cap yfinance queda como el hecho
    # mas reciente y refresh_derived_market_cap BORRA el derivado previo
    # (sin precio fresco no lo reescribe). Es la regla del barrido.
    for t in (t1_id, t2_id):
        assert _cap_sources(db, t, a_id) == ["yfinance"]
    # Fuera de la seleccion: ni un run nuevo ni un hecho nuevo.
    for t, c in [
        (t1_id, b_id), (t2_id, b_id), (t1_id, e_id), (t1_id, f_id)
    ]:
        assert len(_wacc_rows(db, t, c)) == antes_runs[(t, c)]
    for t in (t1_id, t2_id):
        despues_facts = _fact_counts(db, t)
        for c in (b_id, e_id, f_id):
            assert despues_facts.get(c, 0) == antes_facts[t].get(c, 0)
