"""Black-box checks: synthetic stdin, no Docker, Git, credentials or network needed."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "ops" / "frontend_preflight.py"
FIXTURE = (HERE / "fixtures" / "frontend-preflight.json").read_bytes()


def invoke(raw, *options):
    return subprocess.run([sys.executable, "-B", "-S", str(SCRIPT), *options],
                          input=raw, capture_output=True, timeout=10)


class TestFrontendPlan(unittest.TestCase):
    def test_exact_floor_default_is_only_a_plan(self):
        default = invoke(FIXTURE)
        self.assertEqual(default.returncode, 0, default.stderr)
        self.assertEqual(default.stdout, invoke(FIXTURE, "--plan").stdout)
        result = json.loads(default.stdout)
        self.assertIs(result["deploy"], False)
        self.assertEqual(result["mode"], "plan")
        self.assertEqual(result["scope"], "frontend-oracle")
        self.assertEqual(result["project"], "live-main-aaaaaaaa")
        self.assertEqual(result["blockers"], [])

    def check_change(self, path, value, blocker=None):
        data = json.loads(FIXTURE)
        obj = data
        *parents, key = path.split(".")
        for parent in parents:
            obj = obj[parent]
        obj[key] = value
        run = invoke(json.dumps(data).encode())
        self.assertEqual(run.returncode, 1 if blocker else 2, (run.stdout, run.stderr))
        if blocker:
            report = json.loads(run.stdout)
            self.assertIs(report["deploy"], False)
            self.assertIn(blocker, report["blockers"])

    def test_fails_closed(self):
        for case in (
            ("target_sha", "main"), ("target_sha", "a" * 8), ("target_sha", "0" * 40),
            ("target_sha", "b" * 8 + "a" * 32, "same_release_or_short_sha_collision"),
            ("free_bytes", 46 * 1024**3 - 1, "insufficient_space"),
            ("peak_extra_bytes", None, "unknown_peak"), ("peak_extra_bytes", 0),
            ("active_deploys", False), ("active_deploys", 1, "no_exclusive_window"),
            ("exclusive_window", False, "no_exclusive_window"),
            ("readiness", "degraded", "baseline_degraded"),
            ("readiness", "unavailable", "baseline_unavailable"),
            ("live.binding", "0.0.0.0:3300:3000", "unexpected_live_topology"),
            ("live.network", "other", "unexpected_live_topology"),
            ("live.memory_bytes", 2 * 1024**3, "unexpected_live_topology"),
            ("live.name", "gerarai-front-frontend-oracle-1", "unexpected_live_topology"),
            ("rollback", None, "rollback_unverified"),
            ("rollback.restore_verified", False, "rollback_unverified"),
            ("rollback.config_recoverable", False, "rollback_unverified"),
            ("rollback.container_id", "e" * 64, "rollback_unverified"),
            ("rollback.image_id", "sha256:" + "e" * 64, "rollback_unverified"),
            ("rollback.bundle_sha", "e" * 40, "rollback_unverified"),
            ("candidate", None, "missing_candidate"),
            ("candidate.platform", "linux/amd64", "candidate_identity_mismatch"),
            ("candidate.image_id", "sha256:1234"),
            ("candidate.expected_image_id", "sha256:" + "e" * 64, "candidate_identity_mismatch"),
            ("candidate.tag", "cavaai-frontend:latest", "candidate_identity_mismatch"),
            ("candidate.bundle_sha", "d" * 40, "candidate_smoke_failed"),
            ("candidate.sign_in_http", 502, "candidate_smoke_failed"),
            ("candidate.healthy", "true", "candidate_smoke_failed"),
        ):
            with self.subTest(case=case):
                self.check_change(*case)

    def test_collects_independent_blockers(self):
        data = json.loads(FIXTURE)
        data.update(active_deploys=1, free_bytes=44 * 1024**3, peak_extra_bytes=None,
                    readiness="degraded", candidate=None, rollback=None)
        result = invoke(json.dumps(data).encode(), "--plan")
        self.assertEqual(result.returncode, 1)
        self.assertCountEqual(json.loads(result.stdout)["blockers"], [
            "no_exclusive_window", "unknown_peak", "insufficient_space",
            "baseline_degraded", "rollback_unverified", "missing_candidate",
        ])

    def test_refuses_untrusted_inputs_without_echoing_them(self):
        for raw, args in (
            (FIXTURE, ["--apply"]), (FIXTURE, ["--plan", "secret-marker"]),
            (b'{"secret-marker": true}', []), (b'{"secret-marker":', []),
            (b'{"active_deploys":1,' + FIXTURE[1:], []), (b"[]", []),
            (b"\xff", []), (b" " * 16384 + FIXTURE, []),
        ):
            with self.subTest(args=args, size=len(raw)):
                result = invoke(raw, *args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")
                self.assertNotIn(b"secret-marker", result.stderr)
                self.assertNotIn(b"Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
