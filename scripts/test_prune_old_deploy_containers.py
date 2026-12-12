"""Tests de scripts/ops/prune-old-deploy-containers.sh (A19).

Contrato: dry-run por defecto; solo borra contenedores -old<timestamp>
parados hace mas de MIN_AGE_H; nunca toca running ni nombres ajenos al
patron del deploy. Docker se simula con un ejecutable en PATH.
"""

import os
import stat
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "ops" / "prune-old-deploy-containers.sh"

FAKE_DOCKER = """#!/usr/bin/env bash
case "$1" in
  ps) printf '%s\\n' cavaai-backend cavaai-backend-old20261201T1011 \\
        cavaai-worker-old20261212T1011 cavaai-redis-old20261201T1011 \\
        contenedor-manual ;;
  inspect)
    case "$2" in
      cavaai-backend) echo "/cavaai-backend running OLD" ;;
      cavaai-backend-old20261201T1011) echo "/$2 exited OLD" ;;
      cavaai-worker-old20261212T1011) echo "/$2 exited RECENT" ;;
      cavaai-redis-old20261201T1011) echo "/$2 running OLD" ;;
      *) echo "/$2 exited OLD" ;;
    esac ;;
  rm) echo "$2" >> "$RM_LOG" ;;
esac
"""


class PruneOldDeployContainersTest(unittest.TestCase):
    def run_script(self, args, tmp):
        old = (datetime.now(timezone.utc) - timedelta(hours=200)).isoformat()
        recent = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        fake = Path(tmp) / "docker"
        fake.write_text(FAKE_DOCKER.replace("OLD", old).replace("RECENT", recent))
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        env = {**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}",
               "RM_LOG": str(Path(tmp) / "rm.log")}
        return subprocess.run(["bash", str(SCRIPT), *args],
                              capture_output=True, text=True, env=env, timeout=30)

    def test_dry_run_lists_only_old_stopped_and_removes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_script([], tmp)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("candidato cavaai-backend-old20261201T1011", result.stdout)
            self.assertNotIn("cavaai-worker-old20261212T1011", result.stdout)
            self.assertNotIn("cavaai-redis-old20261201T1011", result.stdout)
            self.assertFalse((Path(tmp) / "rm.log").exists())

    def test_apply_removes_only_the_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_script(["--apply"], tmp)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            removed = (Path(tmp) / "rm.log").read_text().split()
            self.assertEqual(removed, ["cavaai-backend-old20261201T1011"])


if __name__ == "__main__":
    unittest.main()
