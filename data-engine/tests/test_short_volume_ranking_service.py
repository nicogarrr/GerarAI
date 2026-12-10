"""Ranking volumen corto diario: tenant aislado, 0 prohibido, sin red.

Defensa de fronteras de autorizacion: el predicado de tenant es explicito
en el statement (defensa en profundidad sobre el loader criteria) y los
mutantes que lo quitan deben quedar en rojo.
"""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, ConnectorState, Tenant
from app.services.short_volume_ranking_service import (
    CONNECTOR,
    RANKING_METHOD,
    REASON_BAD_DATE,
    REASON_NO_PAYLOAD,
    REASON_NO_RATIO,
    REASON_NOT_FINRA,
    ShortVolumeRankingService,
    ranking_statement,
)

T1 = 1
T2 = 2
TODAY = date.today()
YESTERDAY = TODAY - timedelta(days=1)
OLD = TODAY - timedelta(days=10)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all([Tenant(id=T1, external_id="t1"), Tenant(id=T2, external_id="t2")])
        session.flush()
        session.info["tenant_id"] = T1
        yield session


def _company(db: Session, ticker: str) -> Company:
    company = Company(
        ticker=ticker,
        name=f"{ticker} Corp",
        exchange="NASDAQ",
        currency="USD",
        sector="Tech",
        industry="Tech",
        company_type="holding",
        valuation_model="unassigned",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _finra_payload(trade: date, short: int, total: int, markets: str = "B,Q,N") -> dict:
    return {
        "date": trade.isoformat(),
        "short_volume": short,
        "short_exempt_volume": 0,
        "total_volume": total,
        "short_volume_ratio": short / total if total else None,
        "markets": markets,
        "source": "FINRA",
        "kind": "OFICIAL",
    }


def _state(db: Session, company: Company, payload: dict | None, tenant: int | None = None) -> ConnectorState:
    row = ConnectorState(
        tenant_id=tenant if tenant is not None else db.info.get("tenant_id"),
        company_id=company.id,
        connector=CONNECTOR,
        feed_url="public-shorts",
        metadata_=payload or {},
        last_success_at=datetime.now(UTC),
    )
    db.add(row)
    db.commit()
    return row


def _ranked(payload: dict, ticker: str) -> dict:
    return next(row for row in payload["ranked"] if row["ticker"] == ticker)


def test_tenant_isolation_same_company_no_leak(db):
    company = _company(db, "AAA")
    _state(db, company, _finra_payload(YESTERDAY, 50, 100), tenant=T1)
    db.info["tenant_id"] = T2
    payload = ShortVolumeRankingService().ranking(db)
    assert payload["ranked"] == []
    assert payload["coverage"]["companies_ranked"] == 0
    # El hueco del otro tenant tampoco aparece en not_ranked.
    assert payload["not_ranked"] == []
    db.info["tenant_id"] = T1
    payload = ShortVolumeRankingService().ranking(db)
    assert [row["ticker"] for row in payload["ranked"]] == ["AAA"]


def test_statement_carries_explicit_tenant_predicate(db):
    """Cableado: quitar tenant_filters del statement tumbra este test."""
    compiled = str(ranking_statement(db).compile(compile_kwargs={"literal_binds": True}))
    # El WHERE, no la lista de columnas (tenant_id siempre sale en el SELECT).
    assert "connector_states.tenant_id =" in compiled


def test_zero_total_volume_is_never_a_zero_ratio(db):
    company = _company(db, "ZERO")
    _state(db, company, _finra_payload(YESTERDAY, 0, 0))
    payload = ShortVolumeRankingService().ranking(db)
    assert payload["ranked"] == []
    assert payload["not_ranked"] == [{"ticker": "ZERO", "reason": REASON_NO_RATIO}]
    assert payload["coverage"]["companies_not_ranked"] == 1


def test_non_finra_payload_is_not_mixed(db):
    company = _company(db, "SAN")
    _state(db, company, {"source": "CNMV", "holders": {"X": {"percent": 0.6}}})
    payload = ShortVolumeRankingService().ranking(db)
    assert payload["ranked"] == []
    assert payload["not_ranked"] == [{"ticker": "SAN", "reason": REASON_NOT_FINRA}]


def test_empty_payload_is_missing_never_zero(db):
    company = _company(db, "EMPTY")
    _state(db, company, None)
    payload = ShortVolumeRankingService().ranking(db)
    assert payload["ranked"] == []
    assert payload["not_ranked"] == [{"ticker": "EMPTY", "reason": REASON_NO_PAYLOAD}]


def test_future_or_invalid_trade_date_is_not_ranked(db):
    future = _company(db, "FUT")
    _state(db, future, _finra_payload(TODAY + timedelta(days=3), 10, 100))
    bad = _company(db, "BAD")
    _state(db, bad, {**_finra_payload(YESTERDAY, 10, 100), "date": "no-es-fecha"})
    payload = ShortVolumeRankingService().ranking(db)
    assert payload["ranked"] == []
    reasons = {row["ticker"]: row["reason"] for row in payload["not_ranked"]}
    assert reasons == {"FUT": REASON_BAD_DATE, "BAD": REASON_BAD_DATE}


def test_order_is_stable_with_declared_tiebreak(db):
    bbb = _company(db, "BBB")
    aaa = _company(db, "AAA")
    ccc = _company(db, "CCC")
    _state(db, bbb, _finra_payload(YESTERDAY, 40, 100))  # 0.40
    _state(db, aaa, _finra_payload(YESTERDAY, 40, 100))  # 0.40, gana por ticker
    _state(db, ccc, _finra_payload(YESTERDAY, 60, 100))  # 0.60, primero
    payload = ShortVolumeRankingService().ranking(db)
    assert [row["ticker"] for row in payload["ranked"]] == ["CCC", "AAA", "BBB"]
    assert payload["method"] == RANKING_METHOD
    assert payload["coverage"]["companies_ranked"] == 3


def test_stale_rows_rank_with_flag_and_dates_declared(db):
    fresh = _company(db, "NEW")
    old = _company(db, "OLD")
    _state(db, fresh, _finra_payload(YESTERDAY, 30, 100))
    _state(db, old, _finra_payload(OLD, 50, 100))
    payload = ShortVolumeRankingService().ranking(db)
    assert _ranked(payload, "OLD")["stale"] is True
    assert _ranked(payload, "NEW")["stale"] is False
    assert _ranked(payload, "OLD")["trade_date"] == OLD.isoformat()
    assert payload["coverage"]["trade_dates"] == sorted([YESTERDAY.isoformat(), OLD.isoformat()])


def test_read_path_never_calls_a_provider(db, monkeypatch):
    """La vista lee lo persistido: cualquier llamada a red rompe el test."""
    import app.services.connectors.short_interest as connector

    def _boom(*args, **kwargs):  # pragma: no cover - solo se ejecuta si hay fuga
        raise AssertionError("la vista de ranking no puede llamar a FINRA")

    monkeypatch.setattr(connector, "fetch_short_volume", _boom)
    monkeypatch.setattr(connector, "fetch_short_interest", _boom)
    company = _company(db, "NORED")
    _state(db, company, _finra_payload(YESTERDAY, 10, 100))
    payload = ShortVolumeRankingService().ranking(db)
    assert [row["ticker"] for row in payload["ranked"]] == ["NORED"]


def test_markets_declared_as_reported_not_summed(db):
    company = _company(db, "MKT")
    _state(db, company, _finra_payload(YESTERDAY, 10, 100, markets="Q"))
    payload = ShortVolumeRankingService().ranking(db)
    assert _ranked(payload, "MKT")["markets"] == "Q"
