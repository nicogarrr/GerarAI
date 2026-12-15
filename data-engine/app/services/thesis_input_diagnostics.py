"""Closed diagnostic for the optional FCF estimate, never a valuation input."""

_FCF_FIELD = "normalized_fcf_or_fcf_margin"
_KNOWN_REASONS = frozenset({"no_citable_sources", "internal_attempt_limit", "check_unavailable"})


def missing_input_diagnostics(thesis_status, valuation_basis, preparation):
    """Use only the final thesis snapshot; absence of evidence means no diagnostic."""
    if thesis_status != "insufficient_data" or not isinstance(valuation_basis, dict) or not isinstance(preparation, dict):
        return {}
    signature = valuation_basis.get("insufficient_signature")
    missing = signature.get("missing_inputs") if isinstance(signature, dict) else None
    if not isinstance(missing, list) or _FCF_FIELD not in missing:
        return {}
    reason = preparation.get("fcf_margin_target_diagnostic")
    if not isinstance(reason, str) or reason not in _KNOWN_REASONS:
        return {}
    return {_FCF_FIELD: reason}
