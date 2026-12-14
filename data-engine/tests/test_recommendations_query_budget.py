"""Presupuesto SQL de la ruta real, sin tiempos frágiles ni red externa."""

from datetime import UTC, date, datetime, timedelta

import fakeredis
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import recommendations
from app.core import cache
from app.core.database import Base, get_db
from app.models import (
    Company,
    EarningsDate,
    InsiderTransaction,
    MarketPrice,
    NewsEvent,
    ResearchAlert,
    SavedScreen,
    SavedScreenMatch,
    Tenant,
    ThesisVersion,
)
from app.services import recommendation_engine

TICKERS = [f"QX{i:02}" for i in range(60)]


@pytest.fixture()
def route(monkeypatch):
    monkeypatch.setattr(recommendation_engine, "_vector_chat_enabled", lambda: False)
    redis = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(cache, "_redis_client", lambda: redis)
    engine = create_engine(
        "sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    maker = sessionmaker(bind=engine, expire_on_commit=False)
    with maker() as db:
        db.add_all([Tenant(id=i, external_id=f"fixture-{i}", name=f"Fixture {i}") for i in (1, 2)])
        db.add_all(
            [
                Company(
                    id=i + 1,
                    ticker=t,
                    name=t,
                    exchange="TEST",
                    currency="EUR",
                    company_type="listed",
                    valuation_model="dcf",
                )
                for i, t in enumerate(TICKERS)
            ]
        )
        for i, days in enumerate((0, 90, 91)):
            db.add(
                EarningsDate(
                    ticker=TICKERS[i],
                    event_date=date.today() + timedelta(days=days),
                    source="test",
                    source_label="TEST",
                )
            )
        # Precios para TODO el universo: en frio el lote debe leerlos en
        # una consulta (get_prices_batch), no una por empresa.
        for i in range(60):
            db.add(MarketPrice(company_id=i + 1, date=date.today() - timedelta(days=1),
                               close=10 + i, quote_currency="EUR", source="test"))
            db.add(MarketPrice(company_id=i + 1, date=date.today(),
                               close=20 + i, quote_currency="EUR", source="test"))
        db.commit()

    now = datetime.now(UTC)
    for tenant in (1, 2):
        with maker() as db:
            db.info["tenant_id"] = tenant
            prefix = f"Tenant{tenant}"
            screen = SavedScreen(name=f"{prefix} screen")
            db.add(screen)
            db.flush()
            db.add(
                SavedScreenMatch(
                    company_id=1,
                    saved_screen_id=screen.id,
                    first_matched_at=now,
                    last_matched_at=now,
                )
            )
            for i, status in enumerate(("triggered", "active", "firing", "resolved")):
                db.add(
                    ResearchAlert(
                        company_id=i + 1,
                        status=status,
                        title=f"{prefix} alert {i}",
                        alert_type="price",
                        message="test",
                        fingerprint=f"{prefix} alert-{i}",
                    )
                )
            for i, (ticker, code, derivative) in enumerate(
                [
                    (TICKERS[0], "a" if tenant == 1 else "D", False),
                    (TICKERS[1], "A", True),
                ]
            ):
                db.add(
                    InsiderTransaction(
                        fingerprint=f"{prefix}-fp-{i}",
                        filing_id=f"{prefix}-filing-{i}",
                        accession_number=f"{prefix}-acc-{i}",
                        form="4",
                        issuer_ticker=ticker,
                        acquired_disposed=code,
                        is_derivative=derivative,
                    )
                )
            for i in range(8):
                # Igual fecha: desempate por id; el otro tenant tiene fechas más nuevas.
                db.add(
                    NewsEvent(
                        company_id=1,
                        title=f"{prefix} news {i}",
                        source="test",
                        date=now - timedelta(days=2 - tenant),
                    )
                )
            for version, status in ((1, "published"), (2, "draft" if tenant == 1 else "published")):
                db.add(
                    ThesisVersion(
                        company_id=1,
                        version=version,
                        status=status,
                        thesis_markdown="test",
                        executive_summary="test",
                        rating="watch",
                        data_confidence_score=0,
                        source_coverage_score=0,
                        red_team_score=0,
                        valuation_risk_score=0,
                    )
                )
            db.commit()

    tenant_id = [1]
    sql = []

    @event.listens_for(engine, "before_cursor_execute")
    def record(conn, cursor, statement, params, context, many):
        sql.append(statement)

    def scoped_session():
        with maker() as db:
            db.info["tenant_id"] = tenant_id[0]
            yield db

    app = FastAPI()
    app.include_router(recommendations.router, prefix="/api/recommendations")
    app.dependency_overrides[get_db] = scoped_session
    with TestClient(app) as client:
        yield client, tenant_id, sql, maker
    engine.dispose()


def _batch(client, tickers):
    result = client.get("/api/recommendations", params={"tickers": ",".join(tickers)})
    assert result.status_code == 200
    return result.json()["items"]


@pytest.mark.parametrize("size", [48, 60])
def test_query_budget_and_wire_parity(route, size):
    client, tenant, statements, _ = route
    wanted = TICKERS[:size]
    for current in (1, 2):
        tenant[0] = current
        statements.clear()
        cold = _batch(client, wanted)
        # Frio incluido: precios en lote (1 consulta), sin N+1 por empresa.
        assert len(statements) <= 32, len(statements)
        statements.clear()
        actual = _batch(client, wanted)
        assert len(actual) == size
        assert actual == cold
        # Solo los emisores con pantallas/alertas/calendario necesitan detalle.
        assert len(statements) <= 32, len(statements)
        assert not any(q.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")) for q in statements)
        assert f"Tenant{3 - current}" not in str(actual)
        for ticker in [*wanted[:4], wanted[-1]]:
            individual = client.get(f"/api/recommendations/{ticker}")
            assert individual.status_code == 200
            assert actual[ticker] == individual.json()


def test_evidence_keeps_latest_draft_top_five_ties_and_unknown(route):
    from app.services.recommendation_batch_reads import batch_reads

    _, _, _, maker = route
    with maker() as db:
        db.info["tenant_id"] = 1
        data = batch_reads(db, [1, 2, 3], TICKERS[:3])
        assert data["latest_theses"][1].status == "draft"
        assert [row.title for row in data["latest_news"][1]] == [f"Tenant1 news {i}" for i in range(7, 2, -1)]
        assert data["insider_counts"] == {"QX00": (1, 0), "QX01": (0, 0)}
        assert set(data["earnings_by_ticker"]) == {"QX00", "QX01"}
        assert data["screen_matches"] == {1: ["Tenant1 screen"]}
        assert data["entry_alerts"] == {
            1: ["Tenant1 alert 0"], 2: ["Tenant1 alert 1"], 3: ["Tenant1 alert 2"],
        }


def test_empty_and_failed_preload_use_the_original_path(route, monkeypatch):
    from app.services import recommendation_batch_reads as reads

    client, _, sql, _ = route
    assert _batch(client, ["UNKNOWN"]) == {}
    assert len(sql) == 1
    reference = _batch(client, TICKERS[:4])

    def no_batch(*args):
        raise RuntimeError("fixture sin precálculo")

    monkeypatch.setattr(reads, "_news", no_batch)
    monkeypatch.setattr(reads, "_theses", no_batch)
    assert _batch(client, TICKERS[:4]) == reference
