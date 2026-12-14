"""Behavior tests: garage-backup.sh es fail-closed y nunca marca sin verificar.

Run from repo root:
    python -m unittest scripts.test_garage_backup -v
"""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parent / 'ops' / 'garage-backup.sh'

# Python falso: simula `python -m scripts.backup.backup_minio` creando el
# artefacto y el fragmento que el wrapper verifica. El modo llega por entorno.
FAKE_PYTHON = '''#!/usr/bin/env python3
import hashlib, io, json, os, sys, tarfile
from pathlib import Path

args = sys.argv[1:]
if args[:2] != ["-m", "scripts.backup.backup_minio"]:
    # La verificacion del wrapper es un heredoc: se ejecuta con el python real.
    os.execv(sys.executable, [sys.executable] + args)
mode = os.environ.get("FAKE_MODE", "ok")
if mode == "fail":
    print("fallo simulado", file=sys.stderr); raise SystemExit(1)
dest = Path(args[args.index("--out") + 1])
assert "--secret-key" not in args, "el secreto no debe viajar por argv"
assert "--no-enable-versioning" in args
archive = dest / "minio" / "objects.tar.gz"
archive.parent.mkdir(parents=True, exist_ok=True)
buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w:gz") as tar:
    data = b"objeto"
    info = tarfile.TarInfo("tenant/doc.pdf"); info.size = len(data)
    tar.addfile(info, io.BytesIO(data))
payload = buf.getvalue()
archive.write_bytes(payload)
digest = hashlib.sha256(payload).hexdigest()
if mode == "bad-sha":
    digest = "0" * 64
fragment = {
    "artifacts": [{"pillar": "minio", "path": "minio/objects.tar.gz",
                   "sha256": digest, "bytes": len(payload)}],
    "minio": {"object_count": 1},
}
(dest / "fragment.json").write_text(json.dumps(fragment))
'''


class GarageBackupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / 'garage'
        self.fake = self.root / 'fake-python'
        self.fake.write_text(FAKE_PYTHON)
        self.fake.chmod(0o755)

    def run_case(self, **env_over):
        env = dict(os.environ,
                   OUT_DIR=str(self.out), PYTHON_BIN=str(self.fake),
                   GARAGE_ENDPOINT='127.0.0.1:3900',
                   GARAGE_ACCESS_KEY='GKtest', GARAGE_SECRET_KEY='secreto-test')
        env.update(env_over)
        return subprocess.run(['bash', str(SCRIPT)], env=env,
                              capture_output=True, text=True)

    def markers(self):
        return sorted(self.out.glob('garage-*.verified')) if self.out.exists() else []

    def test_backup_verificado_deja_marca(self):
        r = self.run_case()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(self.markers()), 1)
        dest = Path(str(self.markers()[0])[:-len('.verified')])
        self.assertTrue((dest / 'minio' / 'objects.tar.gz').is_file())

    def test_sin_credenciales_no_arranca(self):
        r = self.run_case(GARAGE_ACCESS_KEY='', GARAGE_SECRET_KEY='',
                          OBJECT_STORAGE_ACCESS_KEY='', OBJECT_STORAGE_SECRET_KEY='')
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(self.markers(), [])

    def test_sin_endpoint_no_adivina(self):
        r = self.run_case(GARAGE_ENDPOINT='', OBJECT_STORAGE_ENDPOINT='')
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(self.markers(), [])

    def test_fallo_de_copia_no_deja_marca_ni_destino(self):
        r = self.run_case(FAKE_MODE='fail')
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.markers(), [])
        self.assertEqual(list(self.out.glob('garage-*')), [])

    def test_sha_que_no_coincide_no_marca(self):
        r = self.run_case(FAKE_MODE='bad-sha')
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.markers(), [])
        self.assertEqual(list(self.out.glob('garage-*')), [])

    def test_retencion_solo_borra_verificados(self):
        self.out.mkdir(parents=True)
        for i in range(3):
            old = self.out / f'garage-2026010{i}T000000'
            old.mkdir()
            (old / 'x').write_text('x')
            Path(str(old) + '.verified').write_text('ok')
        sin_marca = self.out / 'garage-20250101T000000'
        sin_marca.mkdir()
        r = self.run_case(KEEP='2')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(self.markers()), 2)
        self.assertTrue(sin_marca.is_dir(), 'sin marca no se toca')


if __name__ == '__main__':
    unittest.main()
