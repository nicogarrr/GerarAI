"""Behavior tests: injected command failures must never become verified backups."""
import gzip
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parent / 'ops' / 'pg-daily-backup.sh'
MOCK = '''#!/usr/bin/env python3
import os,sys
from pathlib import Path
args=sys.argv[1:]; mode=os.environ.get('MOCK_MODE','ok')
with open(os.environ['CALLS'],'a') as f: f.write(repr(args)+'\\n')
joined=' '.join(args)
if args[0]=='run': print('container');sys.exit(0)
if args[0]=='rm': sys.exit(1 if mode=='cleanup' else 0)
if 'pg_isready' in args: sys.exit(1 if mode=='ready' else 0)
if 'pg_database_size' in joined: print('10');sys.exit(0)
if 'pg_dump' in joined:
 print('CREATE TABLE example (id int);')
 print('-- PostgreSQL database dump complete')
 sys.exit(1 if mode=='dump' else 0)
if 'count(*)' in joined:
 print('0' if mode=='count' and 'cavaai-postgres' not in args else '1');sys.exit(0)
if 'psql' in args:
 sys.stdin.read()
 if mode=='restore': print('ERROR: invalid SQL',file=sys.stderr);sys.exit(1)
 sys.exit(0)
sys.exit(2)
'''


class BackupTests(unittest.TestCase):
    def run_case(self, mode='ok', keep='1', free='100000', verify='full', seed_retention=False,
                 seed_orphan=False):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        binpath = root / 'bin'
        binpath.mkdir()
        for name, content in {
            'docker': MOCK,
            'df': '#!/bin/sh\nprintf "Filesystem MB Used Available Capacity Mounted\\nmock 100000 0 ' + free + ' 0 /\\n"\n',
            'sleep': '#!/bin/sh\nexit 0\n',
        }.items():
            path = binpath / name
            path.write_text(content)
            path.chmod(0o755)
        backup = root / 'backup'
        backup.mkdir()
        for name in ['pg-daily-20000101.sql.gz', 'pg-daily-20000102.sql.gz']:
            (backup / name).write_bytes(gzip.compress(b'old'))
            (backup / (name + '.verified')).write_text('strict_restore=ok\n')
        (backup / 'pg-daily-unverified.sql.gz').write_bytes(b'leave me')
        if seed_orphan:
            # Marcador huerfano "del futuro": sin dump, con su sha256.
            # Sin poda seria el newest_strict protegido y la rotacion
            # con keep=1 borraria el dump bueno recien verificado.
            (backup / 'pg-daily-99990101T000000-1.sql.gz.verified').write_text(
                'strict_restore=ok\n')
            (backup / 'pg-daily-99990101T000000-1.sql.gz.sha256').write_text('x')
        if seed_retention:
            import time
            old = time.time() - 30 * 86400
            for day in ('01', '02', '03', '04'):
                f = backup / f'pg-daily-202611{day}T050000-1.sql.gz'
                f.write_bytes(b'unverified old')
                (backup / (f.name + '.sha256')).write_text('x')
                os.utime(f, (old, old))
            (backup / 'pg-daily.log').write_bytes(b'x' * 4096)
        env = dict(os.environ, PATH=str(binpath)+':'+os.environ['PATH'],
                   BACKUP_DIR=str(backup), LOCKFILE=str(root / 'lock'),
                   BACKUP_KEEP=keep, BACKUP_VERIFY=verify, MOCK_MODE=mode,
                   CALLS=str(root / 'calls'),
                   BACKUP_LOG_MAX_BYTES='1024')
        result = subprocess.run(['bash', str(SCRIPT)], env=env, capture_output=True, text=True)
        calls = (root / 'calls').read_text() if (root / 'calls').exists() else ''
        return result, backup, calls

    def test_success_strict_portable_and_rotation(self):
        result, backup, calls = self.run_case()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--no-owner --no-privileges', calls)
        self.assertIn('ON_ERROR_STOP=1', calls)
        self.assertIn('--single-transaction', calls)
        self.assertIn("'pg_isready', '-h', '127.0.0.1'", calls)
        self.assertIn("'--network', 'none'", calls)
        self.assertEqual(len(list(backup.glob('*.verified'))), 1)
        self.assertTrue((backup / 'pg-daily-unverified.sql.gz').exists())
        self.assertEqual(len(list(backup.glob('*.sha256'))), 1)

    def test_failures_retain_previous_and_no_success_marker(self):
        for mode in ['restore', 'dump', 'ready', 'count', 'cleanup']:
            with self.subTest(mode=mode):
                result, backup, calls = self.run_case(mode)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(len(list(backup.glob('*.verified'))), 2)
                self.assertNotIn('OK ', (backup / 'pg-daily.log').read_text())
                self.assertEqual(list(backup.glob('*.part')), [])
                if mode not in ['dump']:
                    self.assertIn("'rm', '-fv'", calls)

    def test_insufficient_disk_never_dumps(self):
        result, backup, calls = self.run_case(free='100')
        self.assertEqual(result.returncode, 3)
        self.assertNotIn('pg_dump', calls)
        self.assertEqual(len(list(backup.glob('*.verified'))), 2)

    def test_light_verification_skips_restore_container(self):
        result, backup, calls = self.run_case(verify='light')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("'run'", calls)
        self.assertEqual(len(list(backup.glob('*.verified-light'))), 1)
        # Rotation with keep=1 keeps the new light dump; the newest strict
        # dump is protected even though it falls past KEEP.
        self.assertEqual(len(list(backup.glob('*.verified'))), 1)
        self.assertIn('light verification', (backup / 'pg-daily.log').read_text())

    def test_full_without_headroom_defers_to_light(self):
        # DB mock is 10 MB: full needs 10+16384 MB free; 9000 only fits light.
        result, backup, calls = self.run_case(verify='full', free='9000')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(list(backup.glob('*.verified-light'))), 1)
        self.assertIn('VERIFY_FULL_DEFERRED', (backup / 'pg-daily.log').read_text())

    def test_unverified_retention_and_log_bound(self):
        result, backup, calls = self.run_case(seed_retention=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        remaining = sorted(p.name for p in backup.glob('pg-daily-202611*.sql.gz'))
        # Newest 2 unverified kept as failure evidence; older-than-14d
        # beyond that removed with their sha256. The untimestamped
        # legacy file is never touched.
        self.assertEqual(remaining, ['pg-daily-20261103T050000-1.sql.gz',
                                     'pg-daily-20261104T050000-1.sql.gz'])
        self.assertEqual(len(list(backup.glob('pg-daily-202611*.sha256'))), 2)
        self.assertTrue((backup / 'pg-daily-unverified.sql.gz').exists())
        # Oversized log rotated to a single .1 generation.
        self.assertTrue((backup / 'pg-daily.log.1').exists())
        log = backup / 'pg-daily.log'
        self.assertTrue(not log.exists() or log.stat().st_size < 4096)

    def test_orphan_marker_pruned_and_real_dump_survives_rotation(self):
        result, backup, calls = self.run_case(seed_orphan=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(
            (backup / 'pg-daily-99990101T000000-1.sql.gz.verified').exists())
        self.assertFalse(
            (backup / 'pg-daily-99990101T000000-1.sql.gz.sha256').exists())
        # keep=1: queda solo el dump recien verificado, con su marca.
        verified = list(backup.glob('*.verified'))
        self.assertEqual(len(verified), 1)
        self.assertTrue(Path(str(verified[0]).removesuffix('.verified')).exists())
        self.assertIn('orphan marker removed',
                      (backup / 'pg-daily.log').read_text())

    def test_invalid_retention_stops_early(self):
        result, _, calls = self.run_case(keep='0')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(calls, '')


if __name__ == '__main__':
    unittest.main()
