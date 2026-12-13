"""Tests de scripts/ops/install-vm-backup-scripts.sh (A19).

El instalador existe porque #8138 (ligera diaria + estricta semanal) se
fusiono sin llegar a la VM: el deploy no toca scripts del host. Estos
tests fijan el contrato: --check detecta drift sin escribir, --install
copia con rollback .bak-<fecha> y es idempotente.
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "ops" / "install-vm-backup-scripts.sh"


class InstallVmBackupScriptsTest(unittest.TestCase):
    def run_script(self, mode, tmp):
        env = {
            **os.environ,
            "PG_BACKUP_DEST": str(Path(tmp) / "cavaai-pgbackup.sh"),
            "VM_BACKUP_LIB_DIR": str(Path(tmp) / "lib"),
            "SKIP_UNIT_GUARD": "1",
        }
        return subprocess.run(
            ["bash", str(SCRIPT), mode],
            capture_output=True, text=True, env=env, timeout=30,
        )

    def test_check_detects_missing_without_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_script("--check", tmp)
            self.assertEqual(result.returncode, 1)
            self.assertIn("DRIFT", result.stdout)
            self.assertEqual(list(Path(tmp).rglob("*")), [])

    def test_install_then_check_clean_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = self.run_script("--install", tmp)
            self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
            self.assertTrue((Path(tmp) / "cavaai-pgbackup.sh").is_file())
            self.assertTrue((Path(tmp) / "lib" / "check-backup-freshness.sh").is_file())
            self.assertTrue((Path(tmp) / "lib" / "qdrant-snapshot.sh").is_file())
            for name in ("check-disk-space.sh", "check-scheduler-heartbeat.sh",
                         "prune-old-deploy-images.sh",
                         "prune-old-deploy-containers.sh"):
                self.assertTrue((Path(tmp) / "lib" / name).is_file(), name)
            check = self.run_script("--check", tmp)
            self.assertEqual(check.returncode, 0, check.stdout)
            again = self.run_script("--install", tmp)
            self.assertEqual(again.returncode, 0, again.stdout)
            self.assertEqual(list(Path(tmp).rglob("*.bak-*")), [])

    def test_install_keeps_rollback_of_drifted_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "cavaai-pgbackup.sh"
            dest.write_text("# version vieja de la VM\n")
            result = self.run_script("--install", tmp)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            backups = list(Path(tmp).glob("cavaai-pgbackup.sh.bak-*"))
            self.assertEqual(len(backups), 1)
            self.assertIn("version vieja", backups[0].read_text())
            self.assertNotIn("version vieja", dest.read_text())


if __name__ == "__main__":
    unittest.main()
