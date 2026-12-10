import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.services import retrieval_diagnostics as diagnostics


class RetrievalDiagnosticsTests(unittest.TestCase):
    def test_scores_are_known_finite_and_partitioned(self):
        passages = [
            SimpleNamespace(origin="knowledge_rag_v2", scores={"dense": 0.5, "rrf": float("nan"), "text": "private"}),
            SimpleNamespace(origin="knowledge_rag_v2", scores={"dense": 0.6}),
            SimpleNamespace(origin="legacy_vector", scores={"dense": 0.1, "rrf": True}),
            SimpleNamespace(origin="untrusted", scores={"dense": 100}),
        ]
        self.assertEqual(diagnostics.score_ranges(passages), {
            "knowledge_rag_v2": {"dense": (0.5, 0.6)}, "legacy_vector": {"dense": (0.1, 0.1)},
        })

    def test_only_known_surface_and_outcome_can_reach_logs(self):
        with patch.object(diagnostics, "_enabled", return_value=True), self.assertLogs(diagnostics.logger) as cap:
            diagnostics.log_route_outcome("guide", "abstained", 0)
            diagnostics.log_route_outcome("guide", "untrusted-data", 0)
            diagnostics.log_route_outcome("untrusted-data", "sources", 1)
        self.assertEqual(len(cap.output), 1)
        self.assertIn("surface=guide outcome=abstained selected=0", cap.output[0])

    def test_disabled_diagnostics_do_not_read_candidates(self):
        with patch.object(diagnostics, "_enabled", return_value=False):
            diagnostics.log_unified_stages(None, None, 0)

    def test_diagnostics_flag_is_off_by_default(self):
        from app.core.config import Settings
        assert Settings.model_fields["retrieval_diagnostics_enabled"].default is False
