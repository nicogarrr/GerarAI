"""Revisión programada de tesis: caducidad por tiempo, no por eventos."""
from datetime import UTC, date, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import (
    Company,
    EarningsDate,
    Position,
    ResearchReview,
    ThesisVersion,
    WatchItem,
)
from app.services.thesis_review_due_service import (
    cadence_months_for,
    due_thesis_reviews,
    merge_attention_items,
    review_due_status,
)

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
TABLES = [
    Company.__table__,
    EarningsDate.__table__,
    Position.__table__,
    ResearchReview.__table__,
    ThesisVersion.__table__,
    WatchItem.__table__,
]


def _engine():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=TABLES)
    return engine


def _company(db, *, cid=1, ticker="ASTS", company_type="standard"):
    company = Company(
        id=cid, ticker=ticker, name=ticker, exchange="NASDAQ",
        company_type=company_type, valuation_model="dcf",
    )
    db.add(company)
    return company


def _thesis(db, *, vid=1, company_id=1, version=1, status="published",
            created_at=datetime(2025, 11, 1, tzinfo=UTC)):
    db.add(ThesisVersion(
        id=vid, tenant_id=1, company_id=company_id, version=version,
        status=status, thesis_markdown="Tesis", executive_summary="Resumen",
        created_at=created_at,
    ))


def _earnings(db, *, ticker="ASTS", event_date):
    db.add(EarningsDate(
        ticker=ticker, event_date=event_date, source="manual",
        source_label="manual",
    ))


def _seed_watched(db, *, ticker="ASTS", company_id=1, company_type="standard"):
    _company(db, cid=company_id, ticker=ticker, company_type=company_type)
    db.add(WatchItem(tenant_id=1, symbol=ticker))
    db.flush()
    db.info["tenant_id"] = 1


# --- Regla pura ---------------------------------------------------------------

def test_review_due_status_boundaries():
    last = datetime(2025, 12, 7, tzinfo=UTC)
    # Un día antes de la cadencia (12 meses): aún no debe.
    assert review_due_status(last_reviewed_at=last, now=datetime(2026, 12, 6, tzinfo=UTC), cadence_months=12) is None
    # Justo en la cadencia: debe, severidad media (sin resultados, sin duplicar la cadencia).
    due = review_due_status(last_reviewed_at=last, now=datetime(2026, 12, 7, tzinfo=UTC), cadence_months=12)
    assert due is not None and due["severity"] == "medium" and due["score"] == 5
    assert due["due_since"] == datetime(2026, 12, 7, tzinfo=UTC)
    # Un mes vencida, sin resultados: sigue media.
    due = review_due_status(last_reviewed_at=last, now=datetime(2027, 1, 7, tzinfo=UTC), cadence_months=12)
    assert due["severity"] == "medium"
    # El doble de la cadencia sin resultados: alta por antigüedad.
    due = review_due_status(last_reviewed_at=last, now=datetime(2027, 12, 7, tzinfo=UTC), cadence_months=12)
    assert due["severity"] == "high" and due["score"] == 8
    # Un resultado posterior sin revisión: alta aunque solo lleve un mes vencida.
    due = review_due_status(
        last_reviewed_at=last, now=datetime(2027, 1, 7, tzinfo=UTC),
        cadence_months=12, earnings_since_review=1,
    )
    assert due["severity"] == "high"
    # Tesis recién publicada: no debe ni con resultados (aún no venció el plazo).
    assert review_due_status(
        last_reviewed_at=datetime(2026, 11, 1, tzinfo=UTC), now=NOW,
        cadence_months=12, earnings_since_review=2,
    ) is None


def test_cadence_months_for_fast_company_types():
    assert cadence_months_for("pre_revenue") == 6
    assert cadence_months_for("standard") == 12
    assert cadence_months_for(None) == 12


# --- Cálculo sobre la base de datos ------------------------------------------

def test_due_thesis_old_without_earnings_is_medium():
    engine = _engine()
    with Session(engine) as db:
        _seed_watched(db)
        _thesis(db, created_at=datetime(2025, 11, 1, tzinfo=UTC))
        db.flush()
        rows = due_thesis_reviews(db, now=NOW)
        assert len(rows) == 1
        row = rows[0]
        assert row["symbol"] == "ASTS" and row["severity"] == "medium"
        assert row["kind"] == "review_due" and row["count"] == 1
        assert row["earningsSinceReview"] == 0
        assert row["thesisVersionId"] == 1
        assert row["lastReviewedAt"].startswith("2025-11-01")
        assert "No es una invalidación" in row["summary"]
        assert "13 meses" in row["summary"]
    engine.dispose()


def test_due_thesis_with_earnings_since_review_is_high():
    engine = _engine()
    with Session(engine) as db:
        _seed_watched(db)
        _thesis(db, created_at=datetime(2025, 11, 1, tzinfo=UTC))
        # Dos resultados posteriores sin revisar; uno anterior a la tesis y
        # uno futuro no cuentan.
        _earnings(db, event_date=date(2025, 10, 15))
        _earnings(db, event_date=date(2026, 3, 15))
        _earnings(db, event_date=date(2026, 9, 1))
        _earnings(db, event_date=date(2027, 2, 1))
        db.flush()
        rows = due_thesis_reviews(db, now=NOW)
        assert len(rows) == 1
        row = rows[0]
        assert row["severity"] == "high" and row["score"] == 8
        assert row["earningsSinceReview"] == 2
        assert "2 resultados sin revisar" in row["summary"]
    engine.dispose()


def test_due_thesis_fresh_is_not_due_even_with_earnings():
    engine = _engine()
    with Session(engine) as db:
        _seed_watched(db)
        _thesis(db, created_at=datetime(2026, 11, 1, tzinfo=UTC))
        _earnings(db, event_date=date(2026, 11, 20))
        db.flush()
        assert due_thesis_reviews(db, now=NOW) == []
    engine.dispose()


def test_due_thesis_new_version_resets_the_clock():
    engine = _engine()
    with Session(engine) as db:
        _seed_watched(db)
        _thesis(db, vid=1, version=1, created_at=datetime(2024, 1, 1, tzinfo=UTC))
        _thesis(db, vid=2, version=2, created_at=datetime(2026, 11, 1, tzinfo=UTC))
        db.flush()
        assert due_thesis_reviews(db, now=NOW) == []
    engine.dispose()


def test_due_thesis_draft_only_and_unwatched_are_excluded():
    engine = _engine()
    with Session(engine) as db:
        # Solo borrador: no hay tesis publicada que caduque.
        _seed_watched(db, ticker="ASTS", company_id=1)
        _thesis(db, vid=1, company_id=1, status="draft", created_at=datetime(2024, 1, 1, tzinfo=UTC))
        # Publicada y caducada, pero ni seguida ni en cartera.
        _company(db, cid=2, ticker="NVDA")
        _thesis(db, vid=2, company_id=2, created_at=datetime(2024, 1, 1, tzinfo=UTC))
        db.flush()
        assert due_thesis_reviews(db, now=NOW) == []
        # En cartera sí cuenta aunque no esté seguida.
        db.add(Position(tenant_id=1, company_id=2, quantity=2))
        db.flush()
        rows = due_thesis_reviews(db, now=NOW)
        assert [row["symbol"] for row in rows] == ["NVDA"]
    engine.dispose()


def test_due_thesis_open_review_is_not_duplicated():
    engine = _engine()
    with Session(engine) as db:
        _seed_watched(db)
        _thesis(db, created_at=datetime(2025, 11, 1, tzinfo=UTC))
        db.add(ResearchReview(
            tenant_id=1, company_id=1, status="open",
            review_type="thesis", title="Revisión en curso",
        ))
        db.flush()
        assert due_thesis_reviews(db, now=NOW) == []
        # Resuelta: la caducidad vuelve a aparecer (nada la está revisando).
        db.query(ResearchReview).update({"status": "resolved"})
        db.flush()
        assert len(due_thesis_reviews(db, now=NOW)) == 1
    engine.dispose()


def test_due_thesis_fast_cadence_for_pre_revenue():
    engine = _engine()
    with Session(engine) as db:
        _seed_watched(db, ticker="ASTS", company_id=1, company_type="pre_revenue")
        _seed_watched(db, ticker="NVDA", company_id=2, company_type="standard")
        # 7 meses: vencida con cadencia de 6, vigente con cadencia de 12.
        _thesis(db, vid=1, company_id=1, created_at=datetime(2026, 5, 1, tzinfo=UTC))
        _thesis(db, vid=2, company_id=2, created_at=datetime(2026, 5, 1, tzinfo=UTC))
        db.flush()
        assert [row["symbol"] for row in due_thesis_reviews(db, now=NOW)] == ["ASTS"]
    engine.dispose()


def test_due_thesis_most_overdue_first_within_severity():
    engine = _engine()
    with Session(engine) as db:
        _seed_watched(db, ticker="ASTS", company_id=1)
        _seed_watched(db, ticker="NVDA", company_id=2)
        _thesis(db, vid=1, company_id=1, created_at=datetime(2025, 11, 1, tzinfo=UTC))
        _thesis(db, vid=2, company_id=2, created_at=datetime(2025, 1, 1, tzinfo=UTC))
        db.flush()
        # Misma severidad (media): la más vencida (NVDA) primero.
        assert [row["symbol"] for row in due_thesis_reviews(db, now=NOW)] == ["NVDA", "ASTS"]
    engine.dispose()


# --- Mezcla en /inicio ---------------------------------------------------------

def test_merge_attention_items_one_per_company_change_wins():
    change = {
        "id": 10, "symbol": "ASTS", "summary": "Cambio", "direction": "negative",
        "createdAt": "2026-12-01T00:00:00+00:00", "severity": "high", "score": 9, "count": 3,
    }
    due_same = {
        "id": 5, "symbol": "ASTS", "summary": "Debida", "direction": "neutral",
        "createdAt": "2026-11-01T00:00:00+00:00", "severity": "medium", "score": 5,
        "count": 1, "kind": "review_due",
    }
    due_other = {
        "id": 6, "symbol": "NVDA", "summary": "Debida", "direction": "neutral",
        "createdAt": "2026-10-01T00:00:00+00:00", "severity": "medium", "score": 5,
        "count": 1, "kind": "review_due",
    }
    merged = merge_attention_items([change], [due_same, due_other])
    # ASTS aparece una sola vez (el cambio); NVDA conserva su caducidad.
    assert [item["symbol"] for item in merged] == ["ASTS", "NVDA"]
    assert "kind" not in merged[0]  # cambio pendiente, sin kind (por defecto "change")
    assert merged[1]["kind"] == "review_due"
    # Severidad antes que recencia: una debida alta precede a un cambio medio.
    medium_change = {**change, "severity": "medium", "score": 5}
    high_due = {**due_other, "severity": "high", "score": 8}
    assert [item["symbol"] for item in merge_attention_items([medium_change], [high_due])] == ["NVDA", "ASTS"]
