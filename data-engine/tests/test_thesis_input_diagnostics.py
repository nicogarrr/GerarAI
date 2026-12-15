from unittest import TestCase

from app.services.thesis_input_diagnostics import missing_input_diagnostics


FIELD = "normalized_fcf_or_fcf_margin"
BASIS = {"insufficient_signature": {"missing_inputs": [FIELD]}}
NO_SOURCES = {"fcf_margin_target_diagnostic": "no_citable_sources"}


class TestMissingInputDiagnostics(TestCase):
    def test_receipt_contains_only_a_known_reason_for_a_still_missing_field(self):
        for reason in ("no_citable_sources", "internal_attempt_limit", "check_unavailable"):
            with self.subTest(reason=reason):
                prep = {"fcf_margin_target_diagnostic": reason, "fcf_margin_target": {"private_excerpt": "synthetic", "value": 0.4}}
                self.assertEqual(missing_input_diagnostics("insufficient_data", BASIS, prep), {FIELD: reason})

    def test_legacy_unknown_resolved_or_nonqualifying_data_has_no_diagnostic(self):
        cases = (
            ("insufficient_data", BASIS, None),
            ("insufficient_data", BASIS, {"fcf_margin_target": "omitido:sin_fuentes"}),
            ("insufficient_data", BASIS, {"fcf_margin_target_diagnostic": "error:private source text"}),
            ("insufficient_data", BASIS, {"fcf_margin_target_diagnostic": {"reason": "no_citable_sources"}}),
            ("insufficient_data", None, NO_SOURCES),
            ("insufficient_data", {"insufficient_signature": {"missing_inputs": FIELD}}, NO_SOURCES),
            ("insufficient_data", {"insufficient_signature": {"missing_inputs": ["non_negative_fcf_margin"]}}, NO_SOURCES),
            ("insufficient_data", {"insufficient_signature": {"missing_inputs": []}}, NO_SOURCES),
            ("published", BASIS, NO_SOURCES),
            ("quema_de_caja", BASIS, NO_SOURCES),
        )
        for index, (status, basis, preparation) in enumerate(cases):
            with self.subTest(case=index):
                self.assertEqual(missing_input_diagnostics(status, basis, preparation), {})
