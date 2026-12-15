"""Validación histórica de recomendaciones (P0): foto diaria + resultado.

La señal compuesta no se persistía nunca; estos tests fijan el contrato
nuevo: foto idempotente por día (sin_base incluida, señal nunca reescrita),
puntuación 3M/6M/12M sin lookahead con exceso vs SPY solo si hay benchmark
fechado, agregados por veredicto/cubo con n visible y aislamiento por
tenant del endpoint. El actor se prueba en test_recommendation_history_actor.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Company, MarketPrice, Tenant
from app.models.recommendation_snapshot import RecommendationSnapshot
from app.services import recommendation_history_service as svc
from app.services.recommendation_engine import (
    ENGINE_VERSION,
    RecommendationInputs,
    build_recommendation,
)
from app.services.thesis_track_record_service import PriceRow
from tests.auth_helpers import auth_settings, signed_request
from tests.test_cross_tenant_probes import _no_network

SECRET = "recommendation-history-secret"
DAY = date(2026, 1, 5)  # lunes


def _series(start: date, days: int, fn) -> list[PriceRow]:
    out = []
    for i in range(days):
        d = start + timedelta(days=i)
        if d.weekday() < 5:
            out.append(PriceRow(day=d, close=fn(i)))
    return out


def _rec(ticker: str, *, fair: float | None = 130.0, price: float = 100.0):
    return build_recommendation(
        RecommendationInputs(
            ticker=ticker,
            fair_value=(
                {
                    "value": fair,
                    "currency": "USD",
                    "source": "thesis",
                    "stale": False,
                    "publishable": True,
                    "as_of": "2026-01-02",
                }
                if fair is not None
                else None
            ),
            price=price,
            price_currency="USD",
            price_as_of="2026-01-05",
            thesis_version=3 if fair is not None else None,
            thesis_status="published" if fair is not None else None,
            thesis_as_of="2026-01-02" if fair is not None else None,
            held=False,
        )
    )


def _company(db, ticker: str) -> Company:
    company = Company(
        ticker=ticker, name=f"Empresa {ticker}", exchange="NASDAQ", currency="USD",
        sector="Test", industry="Test", company_type="standard",
        valuation_model="standard_dcf",
    )
    db.add(company)
    db.flush()
    return company


def _tenant(db, label: str) -> int:
    tenant = Tenant(external_id=f"{label}-{uuid4().hex[:8]}", name=label, status="active")
    db.add(tenant)
    db.flush()
    return tenant.id


def _snapshot(tenant_id: int, company: Company, **kw) -> RecommendationSnapshot:
    values = dict(
        tenant_id=tenant_id,
        company_id=company.id,
        ticker=company.ticker,
        snapshot_date=DAY,
        origin="watchlist",
        verdict="vigilar",
        score=55,
        confidence=0.5,
        score_components={"valoracion": 28},
        confidence_blocks_present=["fair_value", "price"],
        engine_version=ENGINE_VERSION,
        price_at_snapshot=Decimal("100"),
        horizons=[dict(h, quote_currency="USD") for h in svc._initial_horizons(DAY)],
        outcome="too_early",
        counts_toward_hit_rate=False,
        revision=1,
        revisions=[],
        price_fingerprint="",
    )
    values.update(kw)
    return RecommendationSnapshot(**values)


# ------------------------------------------------------------------ función pura


def test_puntuacion_3m_con_exceso_vs_spy_y_sin_lookahead():
    prices = _series(DAY, 200, lambda i: 100 + i * 0.2)  # ~+18 % al 3M
    bench = _series(DAY, 200, lambda i: 500 + i * 0.5)  # ~+9 % al 3M
    out = svc.score_snapshot(
        snapshot_day=DAY, price_at_snapshot=100.0, prices=prices,
        benchmark_prices=bench, quote_currency="USD", today=date(2026, 4, 10),
    )
    by = {h["horizon"]: h for h in out["horizons"]}
    assert by["3M"]["status"] == "matured"
    assert by["3M"]["benchmark_status"] == "ok"
    assert by["3M"]["excess_return"] == pytest.approx(
        by["3M"]["realized_return"] - by["3M"]["benchmark_return"], abs=1e-6
    )
    assert by["6M"]["status"] == "pending" and "realized_return" not in by["6M"]
    # Un precio posterior al cierre del 3M no cambia el 3M (sin lookahead).
    after = [PriceRow(day=date(2026, 4, 14) + timedelta(days=i), close=1.0) for i in range(30)]
    again = svc.score_snapshot(
        snapshot_day=DAY, price_at_snapshot=100.0, prices=prices + after,
        benchmark_prices=bench, quote_currency="USD", today=date(2026, 12, 31),
    )
    assert {h["horizon"]: h for h in again["horizons"]}["3M"] == by["3M"]


def test_sin_benchmark_fechado_exceso_nulo():
    prices = _series(DAY, 200, lambda i: 100 + i * 0.2)
    out = svc.score_snapshot(
        snapshot_day=DAY, price_at_snapshot=100.0, prices=prices,
        benchmark_prices=[], today=date(2026, 4, 10),
    )
    h3 = next(h for h in out["horizons"] if h["horizon"] == "3M")
    assert h3["status"] == "matured"
    assert h3["benchmark_status"] == "missing"
    assert h3["benchmark_return"] is None and h3["excess_return"] is None


def test_unidades_que_no_casan_y_sin_cierre_de_entrada_no_puntuan():
    prices = _series(DAY, 200, lambda i: 100.0)
    mismatch = svc.score_snapshot(
        snapshot_day=DAY, price_at_snapshot=1.0, prices=prices,
        benchmark_prices=[], today=date(2026, 12, 31),
    )
    assert mismatch["entry_status"] == "unit_mismatch"
    assert {h["status"] for h in mismatch["horizons"]} == {"unit_mismatch"}
    late = svc.score_snapshot(
        snapshot_day=DAY, price_at_snapshot=100.0,
        prices=_series(DAY + timedelta(days=20), 200, lambda i: 100.0),
        benchmark_prices=[], today=date(2026, 12, 31),
    )
    assert late["entry_status"] == "no_entry_price"
    early = svc.score_snapshot(
        snapshot_day=DAY, price_at_snapshot=100.0, prices=[],
        benchmark_prices=[], today=DAY,
    )
    assert early["entry_status"] == "pending"


def test_motor_expone_version_y_contexto_congelable():
    rec = _rec("ACME")
    assert rec.engine_version == ENGINE_VERSION
    assert rec.to_dict()["engine_version"] == ENGINE_VERSION
    assert (rec.thesis_version, rec.thesis_status, rec.price_as_of) == (
        3, "published", "2026-01-05",
    )
    assert _rec("ACME", fair=None).verdict == "sin_base"


# ------------------------------------------------------------------ foto diaria


def test_foto_diaria_idempotente_guarda_sin_base_y_no_reescribe(monkeypatch):
    init_db()
    suffix = uuid4().hex[:4].upper()
    tickers = [f"RH{suffix}A", f"RH{suffix}B"]
    with SessionLocal() as db:
        tenant_id = _tenant(db, "rh-foto")
        companies = [_company(db, t) for t in tickers]
        db.commit()
        ids = [c.id for c in companies]

    calls = []

    def fake_followed(db):
        return {
            tickers[0]: {"company": SimpleNamespace(id=ids[0], currency="USD"), "origin": "cartera"},
            tickers[1]: {"company": SimpleNamespace(id=ids[1], currency="EUR"), "origin": "watchlist"},
        }

    def fake_recommend(db, companies):
        calls.append(len(companies))
        return {tickers[0]: _rec(tickers[0]), tickers[1]: _rec(tickers[1], fair=None)}

    monkeypatch.setattr(svc, "followed_companies", fake_followed)
    monkeypatch.setattr(svc, "recommend_for_companies", fake_recommend)

    def run() -> dict:
        with SessionLocal() as db:
            db.info["tenant_id"] = tenant_id
            return svc.record_daily_snapshots(db, today=DAY)

    first = run()
    assert (first["created"], first["skipped_existing"], first["errors_count"]) == (2, 0, 0)
    second = run()
    assert (second["created"], second["skipped_existing"]) == (0, 2)
    assert calls == [2]  # el mismo día no se recalcula ni se reescribe

    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        rows = db.scalars(
            select(RecommendationSnapshot).where(
                RecommendationSnapshot.tenant_id == tenant_id
            ).order_by(RecommendationSnapshot.ticker)
        ).all()
    assert len(rows) == 2
    con_base, sin_base = rows
    assert con_base.origin == "cartera" and con_base.engine_version == ENGINE_VERSION
    assert con_base.thesis_version == 3 and float(con_base.fair_value) == 130.0
    assert float(con_base.price_at_snapshot) == 100.0
    assert {h["status"] for h in con_base.horizons} == {"pending"}
    # sin_base también se guarda: es el denominador honesto.
    assert sin_base.verdict == "sin_base" and sin_base.score is None
    assert sin_base.fair_value is None


def test_foto_sin_tenant_es_error_no_fila_huerfana():
    init_db()
    with SessionLocal() as db:
        with pytest.raises(ValueError, match="sin tenant"):
            svc.record_daily_snapshots(db, today=DAY)


# ------------------------------------------------------------------ relleno + agregados


def test_relleno_no_toca_la_senal_y_agrega_por_veredicto_y_cubo(monkeypatch):
    init_db()
    suffix = uuid4().hex[:4].upper()
    with SessionLocal() as db:
        tenant_id = _tenant(db, "rh-relleno")
        up = _company(db, f"RU{suffix}")
        down = _company(db, f"RD{suffix}")
        for company, fn in ((up, lambda i: 100 + i * 0.2), (down, lambda i: 100 - i * 0.1)):
            for row in _series(DAY, 200, fn):
                db.add(MarketPrice(
                    company_id=company.id, date=row.day,
                    close=Decimal(str(round(row.close, 4))), source="test",
                ))
        db.add_all([
            _snapshot(tenant_id, up, verdict="estudiar", score=82),
            _snapshot(tenant_id, down, verdict="sin_base", score=None),
        ])
        db.commit()

    monkeypatch.setattr(
        svc, "_load_benchmark",
        lambda db, start, end: _series(DAY, 200, lambda i: 500 + i * 0.5),
    )

    def score(today: date) -> dict:
        with SessionLocal() as db:
            db.info["tenant_id"] = tenant_id
            return svc.score_snapshots(db, today=today)

    # Antes del primer vencimiento: pending, fuera del denominador.
    assert score(date(2026, 2, 1))["updated"] == 2
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        payload = svc.recommendation_history(db)
    assert payload["status"] == "pending"
    assert payload["first_maturity_date"] == "2026-04-05"
    assert payload["by_verdict"]["estudiar"]["3M"]["samples"] == 0

    assert score(date(2026, 4, 10))["updated"] == 2
    assert score(date(2026, 4, 11))["unchanged"] == 2  # idempotente

    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        rows = db.scalars(
            select(RecommendationSnapshot).where(
                RecommendationSnapshot.tenant_id == tenant_id
            )
        ).all()
        payload = svc.recommendation_history(db)
    # La señal congelada no se reescribió al re-puntuar.
    assert {(r.verdict, r.score) for r in rows} == {("estudiar", 82), ("sin_base", None)}
    assert {r.outcome for r in rows} == {"measured"}
    assert all(r.counts_toward_hit_rate for r in rows)
    assert payload["status"] == "ready" and payload["snapshots"] == 2
    estudiar = payload["by_verdict"]["estudiar"]["3M"]
    assert estudiar["samples"] == 1 and estudiar["few_samples"] is True
    assert estudiar["distinct_companies"] == 1
    assert estudiar["excess_distinct_companies"] == 1
    assert estudiar["median_realized_return"] > 0
    assert estudiar["beat_benchmark_rate"] == 1.0
    # n=1 no prueba acierto: el IC95 de Wilson sigue siendo anchísimo.
    assert estudiar["beat_benchmark_rate_ci95"][0] < 0.25
    sin_base = payload["by_verdict"]["sin_base"]["3M"]
    assert sin_base["samples"] == 1 and sin_base["negative_rate"] == 1.0
    # Cubos: el 82 cae en 80+; sin_base (score nulo) no entra en ningún cubo.
    assert payload["by_score_bucket"]["80+"]["3M"]["samples"] == 1
    assert sum(
        payload["by_score_bucket"][b]["3M"]["samples"]
        for b in ("<40", "40-59", "60-79", "80+")
    ) == 1
    assert payload["by_verdict"]["vigilar"]["3M"]["samples"] == 0
    assert payload["engine_versions"] == [ENGINE_VERSION]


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

    def call(tenant: str, path: str):
        return signed_request(client, SECRET, f"{tenant}-{suffix}", f"user-{tenant}-{suffix}", "GET", path)

    def tenant_id(tenant: str) -> int:
        assert call(tenant, "/api/recommendations/history").status_code == 200
        with SessionLocal() as db:
            found = db.scalar(select(Tenant.id).where(Tenant.external_id == f"{tenant}-{suffix}"))
            assert found is not None
            return found

    return {"call": call, "tenant_id": tenant_id, "ticker": f"RH{suffix[:4].upper()}"}


def test_api_history_aislada_por_tenant_y_no_es_un_ticker(env):
    call, ticker = env["call"], env["ticker"]
    a, b = env["tenant_id"]("a"), env["tenant_id"]("b")
    matured = [
        {**h, "status": "matured", "realized_return": 0.2, "excess_return": 0.1}
        if h["horizon"] == "3M" else h
        for h in svc._initial_horizons(DAY)
    ]
    with SessionLocal() as db:
        company = _company(db, ticker)
        db.add(_snapshot(a, company, verdict="estudiar", score=82, horizons=matured,
                         outcome="measured", counts_toward_hit_rate=True))
        db.add(_snapshot(b, company, verdict="vigilar", score=55))
        db.commit()

    ra = call("a", "/api/recommendations/history")
    rb = call("b", "/api/recommendations/history")
    assert ra.status_code == 200 and rb.status_code == 200
    ja, jb = ra.json(), rb.json()
    assert ja["status"] == "ready" and ja["snapshots"] == 1
    assert ja["by_verdict"]["estudiar"]["3M"]["samples"] == 1
    assert ja["by_verdict"]["estudiar"]["3M"]["median_excess_return"] is None
    assert jb["status"] == "pending" and jb["snapshots"] == 1
    assert jb["by_verdict"]["estudiar"]["3M"]["samples"] == 0
    assert jb["first_maturity_date"] == "2026-04-05"


def test_api_history_sin_fotos_no_data(env):
    env["tenant_id"]("c")
    body = env["call"]("c", "/api/recommendations/history").json()
    assert body["status"] == "no_data" and body["snapshots"] == 0
    assert body["first_maturity_date"] is None
    assert set(body["by_verdict"]) == {"estudiar", "vigilar", "no_prioritaria", "sin_base"}

@pytest.mark.parametrize("currency, shift, adjusted, reason", [
    ("EUR", 0, False, "currency_mismatch"),
    (None, 0, False, "unknown_currency"),
    ("USD", 1, False, "missing"),
    ("USD", 0, True, "missing_adjustment"),
])
def test_excess_requires_same_currency_dates_and_basis(currency, shift, adjusted, reason):
    end = svc.add_months(DAY, 3)
    result = svc.score_snapshot(
        snapshot_day=DAY, price_at_snapshot=100, today=end + timedelta(days=1),
        quote_currency=currency,
        prices=[PriceRow(DAY, 100, adj_close=90 if adjusted else None),
                PriceRow(end, 120, adj_close=108 if adjusted else None)],
        benchmark_prices=[PriceRow(DAY, 500), PriceRow(end + timedelta(days=shift), 510)],
    )
    h = next(item for item in result["horizons"] if item["horizon"] == "3M")
    assert h["realized_return"] == pytest.approx(0.2)
    assert h["benchmark_status"] == reason
    assert h["excess_return"] is None


def test_cerebro_history_uses_session_and_horizon():
    from app.services.brain_data_tools import answer_data_question

    init_db()
    with SessionLocal() as db:
        owner = _tenant(db, "brain-owner")
        other = _tenant(db, "brain-other")
        company = _company(db, uuid4().hex[:8].upper())
        horizons = [dict(h, status="matured", realized_return=0.125) for h in svc._initial_horizons(DAY)]
        db.add(_snapshot(owner, company, verdict="estudiar", horizons=horizons))
        db.commit()
        db.info["tenant_id"] = owner
        answer = answer_data_question(db, "Resultados de mis recomendaciones a 6 meses")
        assert answer and "12,5 %" in answer.answer
        assert "6 meses" in answer.answer and "3 meses" not in answer.answer
        assert "Sin comparación" in answer.answer and "Muestra pequeña" in answer.answer
        assert answer.model == "deterministic"
        db.info["tenant_id"] = other
        other_answer = answer_data_question(db, "Historial de recomendaciones")
        assert other_answer and "no hay recomendaciones" in other_answer.answer
        assert "12,5" not in other_answer.answer


def test_score_snapshots_cuenta_fotos_unicas_sin_nameerror():
    """Regresión P1: score_snapshots devolvía len(seen_snapshots), variable
    que solo existía en recommendation_history: NameError al cerrar el
    relleno diario. Un duplicado empresa/día tampoco infla el conteo."""
    init_db()
    suffix = uuid4().hex[:4].upper()
    with SessionLocal() as db:
        tenant_id = _tenant(db, "rh-score-count")
        company = _company(db, f"RS{suffix}")
        other = _company(db, f"RS{suffix}X")
        db.add_all([
            _snapshot(tenant_id, company),
            # Duplicado histórico: mismo ticker y día, otro company_id.
            _snapshot(tenant_id, other, ticker=company.ticker),
        ])
        db.commit()
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        scored = svc.score_snapshots(db, today=DAY)
        payload = svc.recommendation_history(db)
    assert scored["snapshots"] == 1
    assert payload["snapshots"] == 1


def test_refresh_cuenta_solo_fotos_confirmadas_tras_fallo_de_empresa(monkeypatch):
    """Un fallo en flush revierte toda la empresa, pero no la siguiente."""
    init_db()
    suffix = uuid4().hex[:8].upper()
    with SessionLocal() as db:
        tenant_id = _tenant(db, "rh-rollback")
        broken = _company(db, f"RB{suffix}")
        healthy = _company(db, f"RH{suffix}")
        db.add_all([_snapshot(tenant_id, broken), _snapshot(tenant_id, healthy)])
        db.commit()
        broken_id, healthy_id = broken.id, healthy.id

    monkeypatch.setattr(svc, "followed_companies", lambda db: {})
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id

        @event.listens_for(db, "before_flush")
        def fail_one_company(session, *_):
            if any(
                isinstance(row, RecommendationSnapshot) and row.company_id == broken_id
                for row in session.dirty
            ):
                raise ValueError("fallo de prueba al guardar")

        result = svc.refresh_recommendation_history(db, today=DAY)
    scored = result["scored"]
    assert result["status"] == scored["status"] == "partial"
    assert scored["errors_count"] == 1
    assert scored["errors"][0]["company_id"] == broken_id
    assert (scored["snapshots"], scored["open"]) == (2, 2)
    assert (scored["updated"], scored["unchanged"]) == (1, 0)
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        rows = db.scalars(
            select(RecommendationSnapshot).where(RecommendationSnapshot.tenant_id == tenant_id)
        ).all()
        assert {row.company_id for row in rows if row.price_fingerprint} == {healthy_id}
        retry = svc.score_snapshots(db, today=DAY)
        assert (retry["updated"], retry["unchanged"], retry["errors_count"]) == (1, 1, 0)
