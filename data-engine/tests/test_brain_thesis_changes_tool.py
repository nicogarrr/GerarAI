"""Cerebro: cambios de tesis viva con cita, supuesto, importe/peso y decisión."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    Claim,
    ClaimEvidence,
    Company,
    Position,
    ResearchAlert,
    ResearchReview,
    ThesisChange,
    ThesisVersion,
)
from app.services.brain_thesis_changes_tool import (
    answer_thesis_changes_question,
    thesis_changes_context,
)

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        msft = Company(
            ticker="MSFT", name="Microsoft", exchange="NASDAQ", currency="USD",
            company_type="operating", valuation_model="dcf",
        )
        other = Company(
            ticker="AAPL", name="Apple", exchange="NASDAQ", currency="USD",
            company_type="operating", valuation_model="dcf",
        )
        session.add_all([msft, other])
        session.flush()
        version = ThesisVersion(
            tenant_id=1, company_id=msft.id, version=3, status="published",
            thesis_markdown="tesis", executive_summary="resumen", rating="hold",
        )
        claim = Claim(
            tenant_id=1, company_id=msft.id,
            statement="Azure crece por encima del 25 % anual", status="contradicted",
        )
        session.add_all([version, claim])
        session.flush()
        change = ThesisChange(
            tenant_id=1, company_id=msft.id, to_version_id=version.id,
            change_type="claim_contradiction", impact_direction="negative",
            materiality_score=8, summary="Azure creció menos de lo supuesto",
            affected_claim_ids=[claim.id], affected_metrics=["azure_growth"],
            requires_review=True, created_at=NOW,
        )
        duplicate = ThesisChange(
            tenant_id=1, company_id=msft.id, change_type="claim_contradiction",
            impact_direction="negative", materiality_score=8,
            summary="Azure creció menos de lo supuesto",
            affected_claim_ids=[claim.id], affected_metrics=[],
            requires_review=True, created_at=NOW - timedelta(minutes=5),
        )
        session.add_all([change, duplicate])
        session.flush()
        session.add(
            ClaimEvidence(
                tenant_id=1, claim_id=claim.id, evidence_type="contradicts",
                quote="Azure revenue grew 21% year over year", summary="Azure 21%",
                source_url="https://example.com/10q", created_at=NOW,
            )
        )
        review = ResearchReview(
            tenant_id=1, company_id=msft.id, review_type="claim_contradiction",
            status="open", title="Revisión", summary="Azure", thesis_change_id=change.id,
        )
        session.add(review)
        session.flush()
        session.add(
            ResearchAlert(
                tenant_id=1, company_id=msft.id, review_id=review.id, severity="high",
                status="acknowledged", alert_type="claim_contradiction", title="Aviso",
                message="Azure", fingerprint="fp-azure-1",
                acknowledged_at=NOW + timedelta(hours=2),
            )
        )
        session.add_all(
            [
                Position(
                    tenant_id=1, company_id=msft.id, quantity=10, currency="EUR",
                    base_currency="EUR", market_value_base=4000, as_of=date(2026, 12, 9),
                ),
                Position(
                    tenant_id=1, company_id=other.id, quantity=5, currency="EUR",
                    base_currency="EUR", market_value_base=6000, as_of=date(2026, 12, 9),
                ),
            ]
        )
        session.commit()
        yield session, msft


def test_contexto_completo_con_dedup_y_decision(db) -> None:
    session, msft = db
    ctx = thesis_changes_context(session, 1, msft)
    assert ctx["status"] == "ok"
    assert len(ctx["changes"]) == 1  # duplicado por ingesta múltiple fuera
    change = ctx["changes"][0]
    assert change["evidence"][0]["quote"] == "Azure revenue grew 21% year over year"
    assert change["evidence"][0]["assumption"].startswith("Azure crece")
    assert change["evidence"][0]["evidence_fingerprint"]
    assert change["published_version"]["version"] == 3
    assert change["decision"]["decision"] == "mantener_tesis"
    assert change["decision"]["alert_fingerprint"] == "fp-azure-1"
    assert ctx["holding"]["value"] == 4000
    assert ctx["holding"]["weight_pct"] == 40.0


def test_otro_tenant_sin_cambios(db) -> None:
    session, msft = db
    ctx = thesis_changes_context(session, 2, msft)
    assert ctx["status"] == "sin_cambios" and ctx["changes"] == []
    assert ctx["holding"]["held"] is False


def test_chat_responde_cita_supuesto_importe_y_decision(db) -> None:
    session, msft = db
    answer = answer_thesis_changes_question(
        session, "¿Qué cambió en mi tesis de MSFT y qué decidí?", 1, msft
    )
    assert answer is not None
    assert "Cita exacta: «Azure revenue grew 21% year over year»" in answer.answer
    assert "Supuesto afectado: Azure crece" in answer.answer
    assert "40,0 % de tu cartera" in answer.answer
    assert "Decisión guardada: mantener la tesis" in answer.answer
    assert "Versión publicada: v3" in answer.answer
    assert answer.sources and answer.sources[0]["url"] == "https://example.com/10q"


def test_sin_empresa_o_otra_pregunta_no_roba(db) -> None:
    session, msft = db
    assert answer_thesis_changes_question(session, "¿Qué cambió en mi tesis?", 1, None) is None
    assert answer_thesis_changes_question(session, "precio de MSFT", 1, msft) is None


def test_peso_incluye_cortos_en_base_bruta_como_cartera(db) -> None:
    """El libro era solo largos: un corto propio no constaba y el peso
    rivalia con Cartera. Con corto -1000 en MSFT: valor 3000 sobre
    bruto 11000 = 27,27 % (antes: 4000/10000 = 40 %)."""
    session, msft = db
    session.add(
        Position(
            tenant_id=1, company_id=msft.id, quantity=-2, currency="EUR",
            base_currency="EUR", market_value_base=-1000, as_of=date(2026, 12, 9),
        )
    )
    session.commit()
    ctx = thesis_changes_context(session, 1, msft)
    assert ctx["holding"]["held"] is True
    assert ctx["holding"]["value"] == 3000
    assert ctx["holding"]["weight_pct"] == 27.27
