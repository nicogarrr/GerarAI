import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from compare_expert_pair import keyed, pair  # noqa: E402
from eval_cerebro_bench import cmd_run, missing_required_facts  # noqa: E402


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

    def test_fixture_rejects_missing_or_nonfinite_gold_facts(self):
        cases = [{"id": "a", "expect": {"facts": ["missing", "nan", "bool", "zero"]}}]
        self.assertEqual(missing_required_facts(cases, {"nan": float("nan"), "bool": True, "zero": 0}),
                         {"a": ["missing", "nan", "bool"]})

    def test_missing_fixture_facts_stop_runner_before_chat(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = SimpleNamespace(call=AsyncMock())
            args = SimpleNamespace(cases="unused", only="", out=tmp, tenant="fixture", user="fixture",
                                   require_fixture_facts=True)
            with patch("eval_cerebro_bench._install_capture"), patch("eval_cerebro_bench._Client", return_value=client), \
                 patch("eval_cerebro_bench.load_cases", return_value=[{"id": "a", "expect": {"facts": ["missing"]}}]), \
                 patch("eval_cerebro_bench.snapshot", new=AsyncMock(return_value={"facts": {}})):
                self.assertEqual(asyncio.run(cmd_run(args)), 3)
            client.call.assert_not_awaited()
            self.assertEqual(json.loads((Path(tmp) / "run.json").read_text())["stopped"], "missing_fixture_facts")

    def test_each_arm_is_validated_before_any_grading(self):
        import contextlib
        import io

        import compare_expert_pair
        case = {"id": "a", "q": "q", "expect": {"facts": ["val.X.base"]}}
        with tempfile.TemporaryDirectory() as tmp:
            for arm, value in (("off", 1.5), ("on", True)):
                d = Path(tmp) / arm
                d.mkdir()
                (d / "snapshot.json").write_text(json.dumps({"facts": {"val.X.base": value}, "values": [], "texts": []}))
            err = io.StringIO()
            with patch("sys.argv", ["compare_expert_pair.py", f"{tmp}/off", f"{tmp}/on"]), \
                 patch.object(compare_expert_pair, "load_cases", return_value=[case]), \
                 patch.object(compare_expert_pair, "grade_dir") as grade, \
                 contextlib.redirect_stderr(err):
                with self.assertRaises(SystemExit) as ctx:
                    compare_expert_pair.main()
            self.assertEqual(ctx.exception.code, 2)
            self.assertIn("on: evidence snapshot lacks required fixture facts", err.getvalue())
            grade.assert_not_called()

    def test_compare_main_blocks_incomplete_snapshots(self):
        import contextlib
        import io

        import compare_expert_pair
        with tempfile.TemporaryDirectory() as tmp:
            for arm in ("off", "on"):
                d = Path(tmp) / arm
                d.mkdir()
                (d / "snapshot.json").write_text(json.dumps({"facts": {}, "values": [], "texts": []}))
            err = io.StringIO()
            with patch("sys.argv", ["compare_expert_pair.py", f"{tmp}/off", f"{tmp}/on"]), \
                 contextlib.redirect_stderr(err):
                with self.assertRaises(SystemExit) as ctx:
                    compare_expert_pair.main()
            self.assertEqual(ctx.exception.code, 2)
            self.assertIn("lacks required fixture facts", err.getvalue())
