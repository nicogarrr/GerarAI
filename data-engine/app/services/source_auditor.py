import re
from dataclasses import dataclass, field


_PERIOD_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


@dataclass
class AuditResult:
    passed: bool
    source_coverage_score: int
    unsupported_claims: list[str] = field(default_factory=list)
    weak_claims: list[str] = field(default_factory=list)
    data_conflicts: list[str] = field(default_factory=list)
    required_fixes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "passed": self.passed,
            "source_coverage_score": self.source_coverage_score,
            "unsupported_claims": self.unsupported_claims,
            "weak_claims": self.weak_claims,
            "data_conflicts": self.data_conflicts,
            "required_fixes": self.required_fixes,
        }


class SourceAuditor:
    """Hard gate for material claims and valuation traces."""

    @staticmethod
    def _same_period(a: str | None, b: str | None) -> bool:
        """Mismo cierre aunque la etiqueta del periodo difiera en el sufijo.

        «2025-12-31:FY» y «2025-12-31» son el mismo cierre (el snapshot ya
        los empareja asi en `_same_balance_instant`); «2024-12-31:FY» no lo
        es. Sin fecha en la etiqueta solo vale la igualdad exacta: «FY2025»
        no se empareja con una fecha (el ejercicio fiscal no es el año
        natural: NVDA FY2026 cierra en enero de 2026).
        """
        if a == b:
            return True
        if not a or not b:
            return False
        ma = _PERIOD_DATE.match(str(a).upper())
        mb = _PERIOD_DATE.match(str(b).upper())
        if ma and mb:
            return ma.group(1) == mb.group(1)
        return False

    @staticmethod
    def _component_ok(evidence: dict | None, subject: str, period: str) -> bool:
        """Un componente respalda al derivado solo si la evidencia dice que
        existe, es un hecho reportado con fuente propia y pertenece a la
        misma empresa y periodo que la afirmacion derivada."""
        if evidence is None:
            return False
        if not evidence.get("source_id") or not evidence.get("is_reported", True):
            return False
        return evidence.get("subject") == subject and SourceAuditor._same_period(
            evidence.get("period"), period
        )

    @staticmethod
    def _is_supported(claim: dict, derived_evidence: dict[int, dict] | None) -> bool:
        """Una afirmacion material esta soportada si tiene fuente propia
        (source_id) o si es un dato derivado cuyos componentes (hechos
        reportados con fuente) quedan trazados en derived_from Y verificados
        contra el mapa de evidencia. Falla cerrado: sin mapa, con ids
        ausentes o con componentes sin fuente, el derivado no soporta."""
        if claim.get("source_id"):
            return True
        if claim.get("verification_state") != "derived":
            return False
        components = claim.get("derived_from")
        if not components or derived_evidence is None:
            return False
        return all(
            SourceAuditor._component_ok(derived_evidence.get(cid), claim.get("subject"), claim.get("period"))
            for cid in components
        )

    def audit(
        self,
        claims: list[dict],
        calculation_trace: dict | None,
        requires_sec_fmp_reconciliation: bool = False,
        derived_evidence: dict[int, dict] | None = None,
    ) -> AuditResult:
        unsupported = []
        weak = []
        conflicts = []
        fixes = []

        for claim in claims:
            text = claim.get("claim", "")
            if claim.get("material", True) and not self._is_supported(claim, derived_evidence):
                unsupported.append(text)
            if claim.get("confidence", 1) < 0.65:
                weak.append(text)
            if claim.get("conflict"):
                conflicts.append(text)

        if calculation_trace is None or not calculation_trace:
            fixes.append("No calculation trace -> no valuation.")

        if requires_sec_fmp_reconciliation:
            sec_seen = any(claim.get("source_type") == "SEC" for claim in claims)
            fmp_seen = any(claim.get("source_type") == "FMP" for claim in claims)
            if not (sec_seen and fmp_seen):
                weak.append("SEC/FMP reconciliation missing for reported financial facts.")

        material_count = max(len([claim for claim in claims if claim.get("material", True)]), 1)
        covered_count = material_count - len(unsupported)
        source_coverage_score = max(0, round(100 * covered_count / material_count) - len(weak) * 5)
        passed = not unsupported and not conflicts and not fixes

        if unsupported:
            fixes.append("Add source_id to every material claim.")
        if conflicts:
            fixes.append("Resolve data conflicts before saving final thesis.")

        return AuditResult(
            passed=passed,
            source_coverage_score=source_coverage_score,
            unsupported_claims=unsupported,
            weak_claims=weak,
            data_conflicts=conflicts,
            required_fixes=fixes,
        )

