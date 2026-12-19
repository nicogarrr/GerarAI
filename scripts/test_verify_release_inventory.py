"""Fixtures offline; no Docker, sockets ni servicios de producción."""
from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.ops import verify_release_inventory as verifier

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "ops" / "verify_release_inventory.py"


def artifact(seed: str, revision: str = "b") -> dict:
    return {"kind": "image_id", "digest": "sha256:" + seed * 64, "revision": revision * 40}


def receipt() -> dict:
    return {
        "schema_version": 1,
        "services": {name: artifact("a") for name in sorted(verifier.REQUIRED_SERVICES)},
        "rollback": {"frontend-oracle": artifact("c", "d"), "backend": artifact("e", "d")},
    }


def declared_application_services(path: Path) -> set[str]:
    # Guard sobre la estructura versionada del Compose: solo hijos de
    # services, sin ejecutar docker compose ni interpolar el entorno.
    service_block = path.read_text().split("\nservices:\n", 1)[1]
    end = re.search(r"(?m)^[a-z][a-z0-9_-]*:", service_block)
    if end:
        service_block = service_block[:end.start()]
    names = re.findall(r"(?m)^  ([a-z][a-z0-9-]*):\s*$", service_block)
    return {n for n in names if n in {"frontend-oracle", "backend", "scheduler", "worker"}
            or n.startswith("worker-")}


class VerifyReleaseInventoryTest(unittest.TestCase):
    def test_app_floor_matches_current_compose_without_running_it(self):
        names = declared_application_services(ROOT / "docker-compose.prod.yml")
        names |= declared_application_services(ROOT / "docker-compose.frontend.yml")
        self.assertIn("scheduler", names)
        self.assertIn("backend", names)
        self.assertIn("frontend-oracle", names)
        self.assertIn("worker-alerts", names)
        self.assertEqual(names, verifier.REQUIRED_SERVICES)

    def test_complete_matching_inventory(self):
        expected = receipt()
        code, result = verifier.compare(expected, copy.deepcopy(expected))
        self.assertEqual((code, result), (0, {"status": "identity_verified", "issues": []}))

    def test_worker_old_missing_or_unattested_with_front_and_backend_unchanged(self):
        expected = receipt()
        for scenario in ("old_digest", "missing_worker", "null_digest_evidence"):
            with self.subTest(scenario=scenario):
                observed = copy.deepcopy(expected)
                if scenario == "old_digest":
                    observed["services"]["worker-alerts"] = artifact("f")
                elif scenario == "missing_worker":
                    observed["services"].pop("worker-alerts")
                else:
                    observed["services"]["worker-alerts"] = None
                code, result = verifier.compare(expected, observed)
                self.assertEqual(code, 1)
                self.assertEqual(result["status"], "not_verified")
                self.assertEqual(result["issues"], [{
                    "section": "services", "service": "worker-alerts",
                    "code": "different_digest" if scenario == "old_digest" else "missing_artifact",
                }])

    def test_both_sides_cannot_omit_scheduler_and_pass(self):
        expected = receipt()
        expected["services"].pop("scheduler")
        code, result = verifier.compare(expected, copy.deepcopy(expected))
        self.assertEqual(code, 2)
        self.assertEqual(result["issues"], [{"code": "invalid_expected_receipt"}])

    def test_equal_markers_cannot_hide_kind_revision_or_rollback_differences(self):
        expected = receipt()
        observed = copy.deepcopy(expected)
        observed["services"]["frontend-oracle"]["kind"] = "manifest_digest"
        observed["services"]["backend"]["revision"] = "d" * 40
        observed["rollback"]["backend"] = None
        code, result = verifier.compare(expected, observed)
        self.assertEqual(code, 1)
        self.assertEqual({item["code"] for item in result["issues"]}, {
            "different_digest_kind", "different_revision", "missing_artifact",
        })

    def test_extra_names_do_not_leak_even_when_they_are_valid_slugs(self):
        expected = receipt()
        observed = copy.deepcopy(expected)
        marker = "private-marker"
        observed["services"][marker] = artifact("c")
        code, result = verifier.compare(expected, observed)
        self.assertEqual(code, 1)
        self.assertEqual(result["issues"], [{"section": "services", "code": "unexpected_entries", "count": 1}])
        self.assertNotIn(marker, json.dumps(result))

    def test_invalid_inventory_does_not_echo_input(self):
        expected = receipt()
        marker = "PRIVATE_VALUE"
        observed = copy.deepcopy(expected)
        observed["services"]["backend"]["unexpected"] = marker
        code, result = verifier.compare(expected, observed)
        self.assertEqual(code, 2)
        self.assertNotIn(marker, json.dumps(result))
        self.assertEqual(result["issues"], [{"code": "invalid_observed_receipt"}])

    def test_cli_matching_receipts_and_duplicate_key_fail_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            expected = Path(folder) / "expected.json"
            observed = Path(folder) / "receipt-path-do-not-print.json"
            expected.write_text(json.dumps(receipt()))
            observed.write_text(expected.read_text())
            proc = subprocess.run([sys.executable, str(SCRIPT), str(expected), str(observed)],
                                  capture_output=True, check=False, text=True, timeout=5)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["status"], "identity_verified")
            observed.write_text('{"PRIVATE_DUPLICATE":1,"PRIVATE_DUPLICATE":2}')
            proc = subprocess.run([sys.executable, str(SCRIPT), str(expected), str(observed)],
                                  capture_output=True, check=False, text=True, timeout=5)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(json.loads(proc.stdout)["issues"], [{"code": "unreadable_observed_receipt"}])
            self.assertEqual(proc.stderr, "")
            self.assertNotIn("PRIVATE_DUPLICATE", proc.stdout)
            self.assertNotIn(observed.name, proc.stdout)


if __name__ == "__main__":
    unittest.main()
