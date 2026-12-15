"""Libro de decisiones: qué dijimos y qué pasó a 30/90/365 días.

Precios de ejemplo y fechas fijas: evaluación pura sin lookahead, alta
desde las tres fuentes (tesis publicada, cambio de veredicto de la
recomendación, veredicto de expertos con disenso y citas), idempotencia
sin reescribir lo congelado y API aislada por tenant con sesgos.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Company, MarketPrice, Tenant, ThesisVersion
from app.models.benchmark_price import BenchmarkPrice
from app.models.decision_ledger import DecisionLedgerEntry
from app.models.recommendation_snapshot import RecommendationSnapshot
from app.services import decision_ledger_service as svc
from app.services.thesis_track_record_service import PriceRow
from tests.auth_helpers import auth_settings, signed_request
from tests.test_cross_tenant_probes import _no_network

SECRET = "decision-ledger-test-secret"
DAY = date(2026, 1, 5)  # lunes


def _series(start: date, days: int, fn) -> list[PriceRow]:
    return [
        PriceRow(day=start + timedelta(days=i), close=fn(i))
        for i in range(days)
        if (start + timedelta(days=i)).weekday() < 5
    ]


def _company(db, ticker: str, currency: str = "USD") -> Company:
    company = Company(
        ticker=ticker, name=f"Empresa {ticker}", exchange="NASDAQ", currency=currency,
        sector="Test", industry="Test", company_type="standard",
        valuation_model="standard_dcf",
    )
    db.add(company)
    db.flush()
    return company


def _benchmark(db, day: date, close: str) -> None:
    """SPY es global y único por fecha: la BD de sesión se comparte entre tests."""
    row = db.scalar(
        select(BenchmarkPrice).where(
            BenchmarkPrice.symbol == "SPY", BenchmarkPrice.date == day
        )
    )
    if row is None:
        db.add(BenchmarkPrice(symbol="SPY", date=day, close=Decimal(close), source="test"))
    else:
        row.close = Decimal(close)


def _tenant(db, label: str) -> int:
    tenant = Tenant(external_id=f"{label}-{uuid4().hex[:8]}", name=label, status="active")
    db.add(tenant)
    db.flush()
    return tenant.id


# ------------------------------------------------------------------ pura


def test_evaluacion_30_90_365_sin_lookahead_y_con_exceso():
    prices = _series(DAY, 400, lambda i: 100 + i * 0.1)
    bench = _series(DAY, 400, lambda i: 500 + i * 0.25)
    out = svc.evaluate_decision(
        decision_day=DAY, price_at_decision=100.0, prices=prices,
        benchmark_prices=bench, quote_currency="USD", today=DAY + timedelta(days=100),
    )
    by = {ev["horizon_days"]: ev for ev in out["evaluations"]}
    assert by[30]["status"] == "matured" and by[90]["status"] == "matured"
    assert by[365]["status"] == "pending" and "realized_return" not in by[365]
    assert by[90]["benchmark_status"] == "ok"
    assert by[90]["excess_return"] == pytest.approx(
        by[90]["realized_return"] - by[90]["benchmark_return"], abs=1e-6
    )
    # Un precio posterior al cierre del 90 d no cambia el 90 d.
    after = [PriceRow(day=DAY + timedelta(days=120 + i), close=1.0) for i in range(30)]
    again = svc.evaluate_decision(
        decision_day=DAY, price_at_decision=100.0, prices=prices + after,
        benchmark_prices=bench, quote_currency="USD", today=DAY + timedelta(days=400),
    )
    assert {ev["horizon_days"]: ev for ev in again["evaluations"]}[90] == by[90]
    assert {ev["horizon_days"]: ev for ev in again["evaluations"]}[365]["status"] == "matured"


def test_sin_benchmark_o_divisa_distinta_exceso_nulo():
    prices = _series(DAY, 120, lambda i: 100 + i * 0.1)
    bench = _series(DAY, 120, lambda i: 500.0)
    eur = svc.evaluate_decision(
        decision_day=DAY, price_at_decision=100.0, prices=prices,
        benchmark_prices=bench, quote_currency="EUR", today=DAY + timedelta(days=100),
    )
    ev = eur["evaluations"][0]
    assert ev["status"] == "matured"
    assert ev["benchmark_status"] == "currency_mismatch"
    assert ev["excess_return"] is None
    missing = svc.evaluate_decision(
        decision_day=DAY, price_at_decision=100.0, prices=prices,
        benchmark_prices=[], quote_currency="USD", today=DAY + timedelta(days=100),
    )
    assert missing["evaluations"][0]["benchmark_status"] == "missing"


def test_unidades_que_no_casan_no_puntuan():
    out = svc.evaluate_decision(
        decision_day=DAY, price_at_decision=1.0,
        prices=_series(DAY, 120, lambda i: 100.0), benchmark_prices=[],
        quote_currency="USD", today=DAY + timedelta(days=100),
    )
    assert out["entry_status"] == "unit_mismatch"
    assert {ev["status"] for ev in out["evaluations"]} == {"unit_mismatch"}


# ------------------------------------------------------------------ sync


def _thesis(db, tenant_id, company, **kw) -> ThesisVersion:
    values = dict(
        tenant_id=tenant_id, company_id=company.id, version=1, status="published",
        thesis_markdown="tesis", executive_summary="Resumen", rating="attractive",
        current_price=Decimal("100"), data_confidence_score=80,
        hypothesis="Crece el flujo de caja", invalidation_criteria=["Margen < 10 %"],
        created_at=datetime(2026, 1, 5, tzinfo=UTC),
    )
    values.update(kw)
    row = ThesisVersion(**values)
    db.add(row)
    db.flush()
    return row


def _snapshot(tenant_id, company, day, verdict, **kw) -> RecommendationSnapshot:
    values = dict(
        tenant_id=tenant_id, company_id=company.id, ticker=company.ticker,
        snapshot_date=day, origin="watchlist", verdict=verdict, score=70,
        confidence=0.7, score_components={"valoracion": 30},
        confidence_blocks_present=[], engine_version="v1",
        price_at_snapshot=Decimal("100"), price_as_of=day.isoformat(),
        horizons=[{"horizon": "3M", "quote_currency": "USD"}],
        outcome="too_early", counts_toward_hit_rate=False, revision=1,
        revisions=[], price_fingerprint="",
    )
    values.update(kw)
    return RecommendationSnapshot(**values)


def test_sync_tres_fuentes_idempotente_y_sin_reescribir():
    init_db()
    with SessionLocal() as db:
        tenant_id = _tenant(db, "ledger")
        company = _company(db, uuid4().hex[:8].upper())
        _thesis(db, tenant_id, company)
        _thesis(db, tenant_id, company, version=2, status="draft")  # no se dijo
        _thesis(
            db, tenant_id, company, version=3, status="draft", rating="watch",
            valuation_basis={"expert_team": {
                "verdict": {"label": "positive", "rationale": "Foso y caja", "source": "judge"},
                "conflicts": [{"type": "stance", "positive": ["foso"], "negative": ["fiscal"]}],
                "experts": [{"name": "fiscal", "stance": "negative", "summary": "Riesgo fiscal"}],
                "sources": [{"id": "ev-1", "title": "10-K", "url": "https://example.com/10k"}],
            }},
        )
        db.add(_snapshot(tenant_id, company, DAY, "vigilar"))
        db.add(_snapshot(tenant_id, company, DAY + timedelta(days=1), "vigilar"))
        db.add(_snapshot(tenant_id, company, DAY + timedelta(days=2), "estudiar",
                         confidence_cap_reason="Sin tesis publicada"))
        _benchmark(db, DAY, "500")
        db.commit()
        db.info["tenant_id"] = tenant_id

        first = svc.sync_decisions(db)
        assert first["created"] == {"thesis": 1, "recommendation": 2, "expert": 1}
        second = svc.sync_decisions(db)
        assert second["created_total"] == 0

        rows = db.scalars(select(DecisionLedgerEntry).order_by(DecisionLedgerEntry.id)).all()
        assert len(rows) == 4
        thesis = next(r for r in rows if r.decision_type == "thesis")
        assert thesis.stance == "attractive" and thesis.conviction == 0.8
        assert thesis.invalidation == ["Margen < 10 %"]
        assert float(thesis.benchmark_price_at_decision) == 500.0
        expert = next(r for r in rows if r.decision_type == "expert")
        assert expert.source_status == "draft" and expert.conviction is None
        assert "fiscal" in expert.dissent and "Riesgo fiscal" in expert.dissent
        assert expert.citations[0]["url"] == "https://example.com/10k"
        recs = [r for r in rows if r.decision_type == "recommendation"]
        assert [r.stance for r in recs] == ["vigilar", "estudiar"]
        assert recs[1].dissent == "Sin tesis publicada"


def test_refresh_evalua_y_agrega_con_sesgos():
    init_db()
    with SessionLocal() as db:
        tenant_id = _tenant(db, "ledger-score")
        company = _company(db, uuid4().hex[:8].upper())
        _thesis(db, tenant_id, company)
        for i in range(120):
            day = DAY + timedelta(days=i)
            if day.weekday() < 5:
                db.add(MarketPrice(company_id=company.id, date=day,
                                   close=Decimal(str(100 + i * 0.2)), source="test"))
                _benchmark(db, day, str(500 + i * 0.25))
        db.commit()
        db.info["tenant_id"] = tenant_id
        result = svc.refresh_decision_ledger(db, today=DAY + timedelta(days=100))
        assert result["status"] == "ok"
        payload = svc.decision_ledger(db)
        assert payload["status"] == "ready"
        assert payload["counts_by_type"]["thesis"] == 1
        summary = payload["summary"]["thesis"]["90"]
        assert summary["samples"] == 1 and summary["directional_samples"] == 1
        assert summary["directional_hit_rate"] in (0.0, 1.0)
        assert payload["biases"] == [
            "survivorship", "lookahead", "selection", "overlap", "benchmark_currency",
        ]
        entry = payload["entries"][0]
        assert entry["evaluations"][1]["status"] == "matured"
        assert entry["evaluations"][2]["status"] == "pending"
        # Re-evaluar sin precios nuevos no crea revisión.
        again = svc.score_decisions(db, today=DAY + timedelta(days=100))
        assert again["updated"] == 0


# ------------------------------------------------------------------ API


@pytest.fixture()
def env(monkeypatch):
    _no_network(monkeypatch)
    init_db()
    monkeypatch.setattr(
        auth_module, "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET, app_env="test"),
    )
    from app.workers import dramatiq_app

    monkeypatch.setattr(dramatiq_app.broker, "enqueue", lambda message, delay=None: message)
    suffix = uuid4().hex[:8]
    client = TestClient(main.app)

    def call(tenant: str, path: str, params: dict | None = None):
        return signed_request(
            client, SECRET, f"{tenant}-{suffix}", f"user-{tenant}-{suffix}",
            "GET", path, params=params,
        )

    def tenant_id(tenant: str) -> int:
        assert call(tenant, "/api/decision-ledger").status_code == 200
        with SessionLocal() as db:
            found = db.scalar(select(Tenant.id).where(Tenant.external_id == f"{tenant}-{suffix}"))
            assert found is not None
            return found

    return {"call": call, "tenant_id": tenant_id, "ticker": f"DL{suffix[:4].upper()}"}


def test_api_libro_aislado_por_tenant(env):
    a, b = env["tenant_id"]("a"), env["tenant_id"]("b")
    with SessionLocal() as db:
        company = _company(db, env["ticker"])
        _thesis(db, a, company)
        db.commit()
        db.info["tenant_id"] = a
        svc.sync_decisions(db)
    ra = env["call"]("a", "/api/decision-ledger")
    rb = env["call"]("b", "/api/decision-ledger")
    assert ra.status_code == 200 and rb.status_code == 200
    ja, jb = ra.json(), rb.json()
    assert ja["entries_total"] == 1 and ja["entries"][0]["ticker"] == env["ticker"]
    assert ja["status"] == "pending"
    assert jb["entries_total"] == 0 and jb["status"] == "no_data"
    filtered = env["call"]("a", "/api/decision-ledger", {"decision_type": "expert"}).json()
    assert filtered["entries"] == [] and filtered["entries_total"] == 1


def test_libro_vacio_con_recomendaciones_lista_pendiente_y_conteos_cuadran():
    """Sin sincronizar aún, la foto de recomendación ya es muestra pendiente."""
    init_db()
    with SessionLocal() as db:
        tenant_id = _tenant(db, "ledger-pending")
        company = _company(db, uuid4().hex[:8].upper())
        db.add(_snapshot(tenant_id, company, DAY, "vigilar"))
        db.add(_snapshot(tenant_id, company, DAY + timedelta(days=1), "vigilar"))
        db.add(_snapshot(tenant_id, company, DAY + timedelta(days=2), "estudiar"))
        db.commit()
        db.info["tenant_id"] = tenant_id

        payload = svc.decision_ledger(db)
        assert payload["entries_total"] == 0
        assert payload["status"] == "pending"
        # Primera foto + cambio de veredicto; la foto repetida no infla.
        assert payload["pending_total"] == 2
        assert [item["stance"] for item in payload["pending_sample"]] == [
            "vigilar", "estudiar",
        ]
        assert payload["pending_sample"][0]["horizons"] == [
            {"days": 30, "target_date": "2026-02-04", "status": "pending"},
            {"days": 90, "target_date": "2026-04-05", "status": "pending"},
            {"days": 365, "target_date": "2027-01-05", "status": "pending"},
        ]
        for counts in payload["horizon_counts"].values():
            assert counts == {
                "total": 2, "verified": 0, "pending": 2, "unverifiable": 0,
            }
            assert counts["total"] == (
                counts["verified"] + counts["pending"] + counts["unverifiable"]
            )
        assert payload["first_maturity_date"] == "2026-02-04"

        # Tras sincronizar no se duplica: pasa a registrada, mismos conteos.
        svc.sync_decisions(db)
        synced = svc.decision_ledger(db)
        assert synced["entries_total"] == 2
        assert synced["pending_total"] == 2
        assert all(item["registered"] for item in synced["pending_sample"])
        assert synced["horizon_counts"] == payload["horizon_counts"]
        rec = next(
            e for e in synced["entries"] if e["decision_type"] == "recommendation"
        )
        assert "Puntuación" in rec["thesis_summary"]
        assert "Score" not in rec["thesis_summary"]
