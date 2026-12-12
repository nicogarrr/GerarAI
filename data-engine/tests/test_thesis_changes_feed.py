"""«Qué ha cambiado»: sin spam de despachos, sin tarjetas sin relación, sin duplicados."""
from types import SimpleNamespace

from app.api.routes.memory import _visible_thesis_changes


def change(summary, *, claims=None, metrics=None):
    return SimpleNamespace(
        summary=summary,
        affected_claim_ids=claims or [],
        affected_metrics=metrics or [],
    )


def test_law_firm_solicitation_hidden():
    rows = [
        change("Rosen Law Firm reminds investors who lost money of the lead plaintiff deadline in the securities class action.", metrics=["regulatory_risk"]),
        change("MSFT cuts guidance after earnings miss.", metrics=["guidance"]),
    ]
    visible = _visible_thesis_changes(rows, 50)
    assert len(visible) == 1 and "guidance" in visible[0].summary


def test_no_reliable_relation_hidden():
    rows = [
        change("No structural thesis node matched with sufficient confidence. Reese Witherspoon vende su marca.", metrics=["regulatory_risk"]),
        change("No stored thesis is available for semantic impact mapping. Morgan Stanley sube.", metrics=["guidance"]),
        change("Sin relacion con nada persistido.", claims=[], metrics=[]),
        change("MSFT wins major contract.", claims=[12]),
    ]
    visible = _visible_thesis_changes(rows, 50)
    assert len(visible) == 1 and "contract" in visible[0].summary


def test_duplicate_summaries_shown_once():
    rows = [
        change("MSFT cuts guidance after earnings miss!", metrics=["guidance"]),
        change("msft cuts guidance after earnings miss.", metrics=["guidance"]),
        change("MSFT wins major customer contract.", metrics=["backlog_conversion"]),
    ]
    visible = _visible_thesis_changes(rows, 50)
    assert len(visible) == 2
    assert "cuts" in visible[0].summary  # se conserva la más reciente (primera)


def test_limit_applies_after_filtering():
    rows = [
        change("Rosen Law Firm reminds investors who lost money of the lead plaintiff deadline."),
        change("Cambio real uno.", metrics=["guidance"]),
        change("Cambio real dos.", metrics=["guidance"]),
    ]
    visible = _visible_thesis_changes(rows, 2)
    assert len(visible) == 2


def test_claims_or_metrics_any_relation_counts():
    rows = [change("Solo métricas.", metrics=["guidance"]), change("Solo afirmaciones.", claims=[5])]
    assert len(_visible_thesis_changes(rows, 50)) == 2


def test_earnings_update_without_claims_stays_visible():
    row = change("POOL 2026 Q3: el dato no basta para cambiar la tesis.")
    row.change_type = "earnings_update"
    assert _visible_thesis_changes([row], 50) == [row]
def test_change_evidence_exact_quote_and_source(db=None):
    """claim_supported sin alerta: la tarjeta recibe cita exacta y fuente."""
    from datetime import UTC, datetime, timedelta
    from decimal import Decimal

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.api.routes.memory import _change_evidence
    from app.models.entities import Base, Claim, ClaimEvidence, Company, ThesisChange

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        company = Company(ticker="POOL", name="Pool", exchange="NASDAQ", currency="USD",
                          sector="Industrials", industry="Distribution", company_type="holding",
                          valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[])
        session.add(company); session.flush()
        claim = Claim(company_id=company.id, statement="Services revenue will grow double digits",
                      status="supported", confidence=Decimal("0.8"), materiality_score=7)
        session.add(claim); session.flush()
        now = datetime.now(UTC)
        session.add(ClaimEvidence(
            claim_id=claim.id, evidence_type="supports",
            summary="match", quote="Services revenue grew 14% in the quarter.",
            source_url="https://www.sec.gov/Archives/edgar/data/1/0001/pool.htm",
            confidence=Decimal("0.9"), created_at=now, updated_at=now))
        # Evidencia vieja de otro suceso: no debe adjuntarse.
        session.add(ClaimEvidence(
            claim_id=claim.id, evidence_type="supports", summary="old",
            quote="Old quote from last year.", source_url="https://example.com/old",
            confidence=Decimal("0.9"), created_at=now - timedelta(days=90),
            updated_at=now - timedelta(days=90)))
        change = ThesisChange(company_id=company.id, change_type="claim_supported",
                              impact_direction="positive", materiality_score=7,
                              summary="Afirmacion respaldada", affected_claim_ids=[claim.id],
                              affected_metrics=[], requires_review=False,
                              created_at=now, updated_at=now)
        session.add(change); session.flush()
        out = _change_evidence(session, [change])
        assert out[change.id][0]["quote"] == "Services revenue grew 14% in the quarter."
        assert out[change.id][0]["source_url"].endswith("pool.htm")
        assert out[change.id][0]["claim_statement"].startswith("Services revenue will")
        # Sin ventana temporal no se inventa enlace.
        change.created_at = now + timedelta(days=30)
        assert _change_evidence(session, [change]) == {}
