import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from compare_expert_pair import keyed, pair  # noqa: E402


def fixture():
    cases = {"a": {"q": "fixture", "category": "multi_evidence", "ticker": "AAA"}}
    request = {"question": "fixture", "scope": "portfolio", "ticker": "AAA", "page": None,
               "history": [], "lang": "es"}
    off = {"a": {"request": request, "status": 200, "model": "single", "usage": [],
                 "latency_s": 1, "llm_requests_constructed": 1}}
    on = {"a": {**off["a"], "model": "expert_team", "llm_requests_constructed": 3}}
    goff = {"a": {"checks": {"hechos": False}, "route": "/base"}}
    gon = {"a": {"checks": {"hechos": True, "latencia": False}, "route": "expert_team"}}
    return cases, off, on, goff, gon


class ExpertPairTests(unittest.TestCase):
    def test_paired_delta_excludes_latency(self):
        result = pair(*fixture())
        self.assertEqual(result["net_quality_pass_delta"], 1)
        self.assertEqual(result["team_returned_on_multi_evidence"], 1)
        self.assertEqual(result["on"]["requests_constructed"], 3)
        self.assertEqual(result["off"]["non_team_request_count_distribution"], {1: 1})

    def test_incomplete_and_mismatched_requests_stop(self):
        cases, off, on, goff, gon = fixture()
        with self.assertRaisesRegex(ValueError, "partial"):
            pair(cases, {}, on, goff, gon)
        on["a"]["request"] = {**on["a"]["request"], "ticker": "BBB"}
        with self.assertRaisesRegex(ValueError, "requests differ"):
            pair(cases, off, on, goff, gon)

    def test_duplicate_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            keyed([{"id": "a"}, {"id": "a"}])

    def test_off_arm_returning_team_fails_closed(self):
        cases, off, on, goff, gon = fixture()
        off["a"]["model"] = "expert_team"
        with self.assertRaisesRegex(ValueError, "off arm returned expert_team"):
            pair(cases, off, on, goff, gon)
