"""Tests de scripts/ops/prune-old-deploy-images.sh (fiabilidad r18).

Contrato: dry-run por defecto; conserva las KEEP mas recientes por repo,
la imagen de :prod y cualquier imagen en uso por un contenedor; solo
borra tags main-<sha> viejos de backend/frontend. Docker simulado.
"""

import os
import stat
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "ops" / "prune-old-deploy-images.sh"

FAKE_DOCKER = """#!/usr/bin/env bash
case "$1" in
  images) printf '%s\\n' \\
    "cavaai-backend:main-cccc3333 cccc33333333" \\
    "cavaai-backend:prod cccc33333333" \\
    "cavaai-backend:main-bbbb2222 bbbb22222222" \\
    "cavaai-backend:main-aaaa1111 aaaa11111111" \\
    "cavaai-backend:main-99990000 999900000000" \\
    "cavaai-frontend:main-cccc3333 ffff33333333" \\
    "python:3.12 pppp33333333" ;;
  ps) echo cont1 ;;
  inspect) echo "sha256:999900000000ffffffffffffffffffffffffffffffffffffffffffffffffffff" ;;
  image)
    # docker image inspect <ref> --format ...
    case "$3" in
      cavaai-backend:prod) echo "sha256:cccc33333333ffffffffffffffffffffffffffffffffffffffffffffffffffff" ;;
      cavaai-frontend:prod) echo "sha256:ffff33333333ffffffffffffffffffffffffffffffffffffffffffffffffffff" ;;
      *) echo "OLD" ;;
    esac ;;
  rmi) echo "$2" >> "$RM_LOG" ;;
esac
"""


class PruneOldDeployImagesTest(unittest.TestCase):
    def run_script(self, args, tmp):
        old = (datetime.now(timezone.utc) - timedelta(hours=200)).isoformat()
        fake = Path(tmp) / "docker"
        fake.write_text(FAKE_DOCKER.replace("OLD", old))
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        env = {**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}",
               "RM_LOG": str(Path(tmp) / "rm.log")}
        return subprocess.run(["bash", str(SCRIPT), *args],
                              capture_output=True, text=True, env=env, timeout=30)

    def test_dry_run_keeps_newest_prod_and_in_use(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_script([], tmp)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            # KEEP=2: cccc y bbbb se conservan; aaaa es candidata;
            # 9999 esta en uso por un contenedor y se salta.
            self.assertIn("candidata cavaai-backend:main-aaaa1111", result.stdout)
            self.assertNotIn("candidata cavaai-backend:main-bbbb2222", result.stdout)
            self.assertNotIn("candidata cavaai-backend:main-99990000", result.stdout)
            self.assertNotIn("python", result.stdout)
            self.assertFalse((Path(tmp) / "rm.log").exists())

    def test_apply_removes_only_the_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_script(["--apply"], tmp)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            removed = (Path(tmp) / "rm.log").read_text().split()
            self.assertEqual(removed, ["cavaai-backend:main-aaaa1111"])


if __name__ == "__main__":
    unittest.main()
