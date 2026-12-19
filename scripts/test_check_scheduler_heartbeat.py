"""Behavior tests: check-scheduler-heartbeat alerta solo con latido medido.

El `docker` real se sustituye por un doble en PATH que sirve, por job, el
contenido de un fichero del directorio MOCK_DIR (o nada si no existe: job
sin latido). Asi cada caso controla la edad exacta del latido.

Run from repo root:
    python -m unittest scripts.test_check_scheduler_heartbeat -v
"""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / 'ops' / 'check-scheduler-heartbeat.sh'

FAKE_DOCKER = """#!/usr/bin/env bash
key="${@: -1}"
printf '%s\\n' "$key" >> "$MOCK_READS"
[ "${MOCK_REDIS_DOWN:-0}" = "1" ] && exit 1
job="${key##*:}"
f="${MOCK_DIR}/${job}"
[ -f "${f}" ] && cat "${f}"
exit 0
"""

JOBS = ("source_health_watchdog", "queue_watchdog",
        "db_connection_watchdog", "source_freshness_watchdog")


ALERT_JOB = 'alert_rule_evaluation'
FIXED_NOW = datetime(2026, 12, 19, 20, 0, tzinfo=timezone.utc)
FAKE_DATE = """#!/usr/bin/env bash
if [ "$#" -eq 1 ] && [ "$1" = '+%s' ]; then
    printf '%s\\n' "$MOCK_NOW"
else
    exec "$REAL_DATE" "$@"
fi
"""


class SchedulerHeartbeatTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.beats = self.root / 'beats'
        self.beats.mkdir()
        docker = self.bin / 'docker'
        docker.write_text(FAKE_DOCKER)
        docker.chmod(0o755)
        fixed_date = self.bin / 'date'
        fixed_date.write_text(FAKE_DATE)
        fixed_date.chmod(0o755)
        self.reads = self.root / 'reads'

    def _beat(self, job: str, age_seconds: float | None, *, raw: str | None = None):
        if raw is None:
            ts = time.strftime('%Y-%m-%dT%H:%M:%S+00:00',
                               time.gmtime(FIXED_NOW.timestamp() - age_seconds))
            raw = ts
        (self.beats / job).write_text(raw)

    def _fresh_all(self):
        for job in JOBS:
            self._beat(job, 60)

    def run_case(self, *args, redis_down: bool = False):
        env = dict(os.environ,
                   PATH=f"{self.bin}:{os.environ['PATH']}",
                   MOCK_DIR=str(self.beats),
                   MOCK_READS=str(self.reads),
                   DOCKER_BIN=str(self.bin / 'docker'),
                   MOCK_NOW=str(int(FIXED_NOW.timestamp())),
                   REAL_DATE=shutil.which('date') or '/usr/bin/date',
                   MOCK_REDIS_DOWN='1' if redis_down else '0')
        return subprocess.run(['bash', str(SCRIPT), *args], env=env,
                              capture_output=True, text=True)

    def test_todo_fresco_es_ok(self):
        self._fresh_all()
        r = self.run_case()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for job in JOBS:
            self.assertIn(f'OK {job}', r.stdout)
        self.assertIn('4 jobs con latido fresco', r.stdout)

    def test_sin_latido_alerta_nombrando_el_job(self):
        self._fresh_all()
        (self.beats / 'queue_watchdog').unlink()
        r = self.run_case()
        self.assertEqual(r.returncode, 1)
        self.assertIn('ALERTA queue_watchdog: sin latido', r.stdout)
        self.assertIn('OK source_health_watchdog', r.stdout)  # el resto sigue OK

    def test_latido_viejo_alerta_con_edad_medida(self):
        self._fresh_all()
        self._beat('db_connection_watchdog', 5000)  # margen 1200
        r = self.run_case()
        self.assertEqual(r.returncode, 1)
        self.assertIn('ALERTA db_connection_watchdog', r.stdout)
        self.assertIn('margen 1200s', r.stdout)

    def test_latido_ilegible_alerta(self):
        self._fresh_all()
        self._beat('source_freshness_watchdog', None, raw='no-es-una-fecha')
        r = self.run_case()
        self.assertEqual(r.returncode, 1)
        self.assertIn('ALERTA source_freshness_watchdog: latido ilegible', r.stdout)

    def test_redis_caido_alerta_no_verificable(self):
        self._fresh_all()
        r = self.run_case(redis_down=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn('no se pudo leer Redis', r.stdout)

    def test_nombre_o_margen_invalido_es_error_de_uso(self):
        r = self.run_case('job malo:1200')
        self.assertEqual(r.returncode, 2)
        r = self.run_case('queue_watchdog:abc')
        self.assertEqual(r.returncode, 2)

    def test_argumentos_sustituyen_la_lista_por_defecto(self):
        # Solo se vigila lo pedido: sin ficheros del resto, un job fresco
        # pasado por argumento basta para OK.
        self._beat('market_refresh', 100)
        r = self.run_case('market_refresh:900')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('1 jobs con latido fresco', r.stdout)

    def test_alert_dispatch_ignores_fresh_reminder_and_checks_own_beat(self):
        self._beat('macro_event_reminders', 5)
        cases = (
            (None, 'unknown', None),
            (901, 'stale', 901),
            (900, 'ok', 900),
            (20, 'ok', 20),
            (-61, 'stale', -61),
        )
        for age, state, reported_age in cases:
            with self.subTest(age=age):
                if age is not None:
                    self._beat(ALERT_JOB, age)
                self.reads.unlink(missing_ok=True)
                r = self.run_case('--alert-evaluation-status')
                self.assertEqual(r.returncode, int(state != 'ok'), r.stdout + r.stderr)
                self.assertEqual(json.loads(r.stdout), {
                    'job': ALERT_JOB, 'stage': 'scheduler_dispatch', 'state': state,
                    'age_seconds': reported_age, 'max_age_seconds': 900,
                })
                self.assertEqual(self.reads.read_text().splitlines(), [f'scheduler:heartbeat:{ALERT_JOB}'])

    def test_alert_dispatch_missing_or_invalid_evidence_is_unknown(self):
        self._beat(ALERT_JOB, None, raw='TEXT_THAT_MUST_NOT_LEAK')
        r = self.run_case('--alert-evaluation-status')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout)['state'], 'unknown')
        self.assertNotIn('TEXT_THAT_MUST_NOT_LEAK', r.stdout + r.stderr)
        self._beat(ALERT_JOB, 20)
        r = self.run_case('--alert-evaluation-status', redis_down=True)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout)['state'], 'unknown')

    def test_alert_dispatch_rejects_extra_arguments_without_reading(self):
        r = self.run_case('--alert-evaluation-status', 'macro_event_reminders:300')
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertFalse(self.reads.exists())


if __name__ == '__main__':
    unittest.main()
