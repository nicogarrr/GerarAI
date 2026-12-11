"""SourceAuditor contract tests.

The auditor is the hard gate between evidence and publication: material
claims without sources, data conflicts, and missing calculation traces
must block, while weak-but-sourced claims only erode the coverage score.
"""

from app.services.source_auditor import SourceAuditor


def _claim(**overrides):
    base = {
        "claim": "Revenue grows 10 percent",
        "material": True,
        "source_id": 42,
        "confidence": 0.9,
    }
    base.update(overrides)
    return base


def test_clean_claims_with_trace_pass_at_full_coverage():
    result = SourceAuditor().audit([_claim()], {"engine": "dcf"})
    assert result.passed is True
    assert result.source_coverage_score == 100
    assert result.required_fixes == []
    assert result.as_dict()["passed"] is True


def test_material_claim_without_source_blocks():
    result = SourceAuditor().audit([_claim(source_id=None)], {"engine": "dcf"})
    assert result.passed is False
    assert result.unsupported_claims == ["Revenue grows 10 percent"]
    assert result.source_coverage_score == 0
    assert "Add source_id to every material claim." in result.required_fixes


def test_non_material_claim_without_source_does_not_block():
    result = SourceAuditor().audit(
        [_claim(material=False, source_id=None)], {"engine": "dcf"}
    )
    assert result.passed is True
    assert result.unsupported_claims == []
    # Non-material claims are excluded from the coverage denominator.
    assert result.source_coverage_score == 100


def test_low_confidence_erodes_score_but_does_not_block():
    claims = [_claim(confidence=0.4), _claim(claim="Second", confidence=0.5)]
    result = SourceAuditor().audit(claims, {"engine": "dcf"})
    assert result.passed is True
    assert result.weak_claims == ["Revenue grows 10 percent", "Second"]
    assert result.source_coverage_score == 100 - 2 * 5


def test_conflicts_block_and_require_resolution():
    result = SourceAuditor().audit([_claim(conflict=True)], {"engine": "dcf"})
    assert result.passed is False
    assert result.data_conflicts == ["Revenue grows 10 percent"]
    assert "Resolve data conflicts before saving final thesis." in result.required_fixes


def test_missing_trace_blocks_even_with_clean_claims():
    result = SourceAuditor().audit([_claim()], None)
    assert result.passed is False
    assert "No calculation trace -> no valuation." in result.required_fixes


def test_sec_fmp_reconciliation_flagged_when_one_side_missing():
    claims = [_claim(source_type="SEC")]
    result = SourceAuditor().audit(
        claims, {"engine": "dcf"}, requires_sec_fmp_reconciliation=True
    )
    assert any("SEC/FMP reconciliation missing" in item for item in result.weak_claims)
    both = SourceAuditor().audit(
        [_claim(source_type="SEC"), _claim(claim="F", source_type="FMP")],
        {"engine": "dcf"},
        requires_sec_fmp_reconciliation=True,
    )
    assert not any("SEC/FMP" in item for item in both.weak_claims)


def test_score_never_drops_below_zero():
    claims = [_claim(claim=f"c{i}", confidence=0.1) for i in range(30)]
    result = SourceAuditor().audit(claims, {"engine": "dcf"})
    assert result.source_coverage_score == 0


def _evidence(*ids, source_id=900, is_reported=True, subject="ACME", period="2025-12-31:FY"):
    """Mapa id -> evidencia como el que construye thesis_service desde la BD."""
    return {
        cid: {
            "source_id": source_id,
            "is_reported": is_reported,
            "subject": subject,
            "period": period,
        }
        for cid in ids
    }


def _derived_claim(**overrides):
    base = _claim(
        claim="La deuda neta es 600M",
        source_id=None,
        verification_state="derived",
        derived_from=[101, 102],
        subject="ACME",
        period="2025-12-31:FY",
    )
    base.update(overrides)
    return base


def test_derived_claim_with_verified_components_is_supported():
    """Claim derivado con componentes verificados (existen, reportados, con
    fuente, misma empresa y periodo) esta soportado sin source_id propio."""
    result = SourceAuditor().audit(
        [_derived_claim()], {"engine": "dcf"}, derived_evidence=_evidence(101, 102)
    )
    assert result.passed is True
    assert result.unsupported_claims == []
    assert result.source_coverage_score == 100


def test_derived_claim_without_components_still_blocks():
    """Sin derived_from (o vacio), un claim derivado sin fuente sigue bloqueando:
    no se puede trazar de donde salio la cifra."""
    claim = _derived_claim(derived_from=None)
    result = SourceAuditor().audit([claim], {"engine": "dcf"}, derived_evidence=_evidence(101, 102))
    assert result.passed is False
    assert result.unsupported_claims == ["La deuda neta es 600M"]
    empty = _derived_claim(derived_from=[])
    result2 = SourceAuditor().audit([empty], {"engine": "dcf"}, derived_evidence=_evidence(101, 102))
    assert result2.passed is False
    assert result2.unsupported_claims == ["La deuda neta es 600M"]


def test_derived_claim_with_unknown_ids_blocks():
    """Repro A5: derived_from=[999999, 888888] (ids que no estan en el mapa)
    no soporta nada. Falla cerrado tambien sin mapa de evidencia."""
    claim = _derived_claim(derived_from=[999999, 888888])
    no_map = SourceAuditor().audit([claim], {"engine": "dcf"})
    assert no_map.passed is False
    assert no_map.unsupported_claims == ["La deuda neta es 600M"]
    with_map = SourceAuditor().audit([claim], {"engine": "dcf"}, derived_evidence=_evidence(101, 102))
    assert with_map.passed is False
    assert with_map.unsupported_claims == ["La deuda neta es 600M"]


def test_derived_claim_with_sourceless_component_blocks():
    """Repro A5: componente existente pero sin source_id propio no respalda."""
    evidence = _evidence(101, source_id=None)
    evidence.update(_evidence(102))
    result = SourceAuditor().audit([_derived_claim()], {"engine": "dcf"}, derived_evidence=evidence)
    assert result.passed is False
    assert result.unsupported_claims == ["La deuda neta es 600M"]


def test_derived_claim_with_foreign_or_other_period_component_blocks():
    """Componente de otra empresa u otro periodo no respalda al derivado."""
    other_company = SourceAuditor().audit(
        [_derived_claim()],
        {"engine": "dcf"},
        derived_evidence=_evidence(101, 102, subject="OTRA"),
    )
    assert other_company.passed is False
    other_period = SourceAuditor().audit(
        [_derived_claim()],
        {"engine": "dcf"},
        derived_evidence=_evidence(101, 102, period="2024-12-31:FY"),
    )
    assert other_period.passed is False


def test_derived_claim_with_unreported_component_blocks():
    """Reserva A1: componente con source_id pero is_reported=False NO respalda
    al derivado: una cifra derivada no puede apoyarse en otra derivada."""
    result = SourceAuditor().audit(
        [_derived_claim()],
        {"engine": "dcf"},
        derived_evidence=_evidence(101, 102, is_reported=False),
    )
    assert result.passed is False
    assert result.unsupported_claims == ["La deuda neta es 600M"]


def test_derived_claim_with_same_close_different_period_label_is_supported():
    """Mismo cierre con otra etiqueta («2025-12-31» frente a «2025-12-31:FY»)
    respalda al derivado: el snapshot ya empareja asi los hechos del mismo
    cierre (`_same_balance_instant`) y el auditor no debe ser mas estricto
    que el. Sin esto, componentes del mismo filing con distinto sufijo
    dejaban la claim derivada sin derived_from y la tesis bloqueada."""
    result = SourceAuditor().audit(
        [_derived_claim()],
        {"engine": "dcf"},
        derived_evidence=_evidence(101, 102, period="2025-12-31"),
    )
    assert result.passed is True
    assert result.unsupported_claims == []


def test_derived_claim_with_different_close_still_blocks():
    """Otro cierre (aunque sea del mismo ejercicio) sigue bloqueando."""
    result = SourceAuditor().audit(
        [_derived_claim()],
        {"engine": "dcf"},
        derived_evidence=_evidence(101, 102, period="2025-06-30:FY"),
    )
    assert result.passed is False
    assert result.unsupported_claims == ["La deuda neta es 600M"]


def test_derived_claim_with_fiscal_year_label_does_not_match_a_date():
    """«FY2025» no se empareja con una fecha: el ejercicio fiscal no es el ano
    natural (NVDA FY2026 cierra en enero de 2026)."""
    result = SourceAuditor().audit(
        [_derived_claim(period="FY2025")],
        {"engine": "dcf"},
        derived_evidence=_evidence(101, 102, period="2025-12-31:FY"),
    )
    assert result.passed is False
    assert result.unsupported_claims == ["La deuda neta es 600M"]
