"""Behavior tests: check-backup-freshness alerta solo con lo medido y nunca toca nada.

Run from repo root:
    python -m unittest scripts.test_check_backup_freshness -v
"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parent / 'ops' / 'check-backup-freshness.sh'

HORA = 3600
NOW = 1800000000
FIXED_DATE = """#!/bin/sh
[ "$#" -eq 1 ] && [ "$1" = +%s ] || exit 2
printf '%s\\n' "$BACKUP_TEST_NOW"
"""


class FreshnessTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pg = self.root / 'pg'
        self.mongo = self.root / 'mongo'
        self.garage = self.root / 'garage'
        self.qdrant = self.root / 'qdrant'
        self.drills = self.root / 'drills'
        self.bin = self.root / 'bin'
        for d in (self.pg, self.mongo, self.garage, self.qdrant, self.drills, self.bin):
            d.mkdir()
        date = self.bin / 'date'
        date.write_text(FIXED_DATE)
        date.chmod(0o755)

    def _touch(self, path: Path, age_hours: float):
        # La marca .verified de pg lleva strict_restore=ok; el resto, relleno.
        path.write_bytes(b'strict_restore=ok\n' if path.name.endswith('.verified')
                         else b'artefacto')
        viejo = NOW - age_hours * HORA
        os.utime(path, (viejo, viejo))

    def run_case(self, **env_over):
        env = dict(os.environ,
                   PG_DIR=str(self.pg), MONGO_DIR=str(self.mongo),
                   GARAGE_DIR=str(self.garage), QDRANT_DIR=str(self.qdrant),
                   RESTORE_DRILL_DIR=str(self.drills))
        env.update(env_over)
        env.update(PATH=f'{self.bin}:{os.environ["PATH"]}', BACKUP_TEST_NOW=str(NOW))
        return subprocess.run(['bash', str(SCRIPT)], env=env,
                              capture_output=True, text=True)

    def _touch_pg(self, marker_name: str, age_hours: float):
        # Marca valida = marca + dump no vacio al lado.
        self._touch(self.pg / marker_name.removesuffix('.verified-light')
                    .removesuffix('.verified'), age_hours)
        self._touch(self.pg / marker_name, age_hours)

    def _fresh_set(self):
        self._touch_pg('pg-daily-20261118T020000-1.sql.gz.verified', 5)
        self._touch(self.mongo / 'mongo-20261118-040000.archive.gz.age', 4)
        self._touch(self.garage / 'garage-20261118.tar.gz', 3)
        self._touch(self.qdrant / 'knowledge_rag_v2-20261118.snapshot', 2)
        for pilar in ('mongo', 'garage', 'qdrant'):
            self._touch(self.drills / f'{pilar}-restore-20261118.verified', 24)

    def test_todo_fresco_es_ok(self):
        self._fresh_set()
        r = self.run_case()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('OK postgres', r.stdout)
        self.assertIn('OK mongo', r.stdout)
        self.assertIn('OK garage', r.stdout)
        self.assertIn('OK qdrant', r.stdout)

    def test_qdrant_viejo_alerta(self):
        self._fresh_set()
        self._touch(self.qdrant / 'knowledge_rag_v2-20261118.snapshot', 50)
        r = self.run_case()
        self.assertEqual(r.returncode, 1)
        self.assertIn('ALERTA qdrant', r.stdout)

    def test_qdrant_off_explicito_no_alerta(self):
        self._fresh_set()
        r = self.run_case(QDRANT_CHECK='off')
        self.assertEqual(r.returncode, 0)
        self.assertIn('QDRANT_CHECK=off', r.stdout)

    def test_pg_viejo_alerta_con_edad_medida(self):
        self._fresh_set()
        self._touch(self.pg / 'pg-daily-20261118T020000-1.sql.gz.verified', 49)
        r = self.run_case()
        self.assertEqual(r.returncode, 1)
        self.assertIn('ALERTA postgres', r.stdout)
        self.assertIn('49 h', r.stdout)
        self.assertIn('OK mongo', r.stdout)

    def test_dump_pg_sin_marca_verified_no_cuenta(self):
        # Un dump reciente SIN restaurar no es un backup: solo cuenta .verified.
        self._touch(self.pg / 'pg-daily-20261118T020000-1.sql.gz', 1)
        self._touch(self.mongo / 'mongo-20261118-040000.archive.gz.age', 4)
        self._touch(self.garage / 'garage-20261118.tar.gz', 3)
        r = self.run_case()
        self.assertEqual(r.returncode, 1)
        self.assertIn('ALERTA postgres', r.stdout)
        self.assertIn('ningun artefacto', r.stdout)

    def test_light_reciente_no_tapa_estricta_vieja(self):
        # Verificacion ligera diaria fresca, pero la ultima restauracion
        # estricta tiene 9 dias: postgres OK, postgres-full ALERTA.
        self._fresh_set()
        self._touch_pg('pg-daily-20261118T020000-1.sql.gz.verified', 216)
        self._touch_pg('pg-daily-20261125T020000-1.sql.gz.verified-light', 5)
        r = self.run_case()
        self.assertEqual(r.returncode, 1)
        self.assertIn('OK postgres:', r.stdout)
        self.assertIn('ALERTA postgres-full', r.stdout)

    def test_directorio_mongo_inexistente_alerta(self):
        self._fresh_set()
        r = self.run_case(MONGO_DIR=str(self.root / 'no-existe'))
        self.assertEqual(r.returncode, 1)
        self.assertIn('ALERTA mongo', r.stdout)

    def test_garage_sin_configurar_alerta(self):
        # El backup de Garage vive solo en la VM: sin GARAGE_DIR queda sin
        # vigilar y eso es exactamente lo que hay que avisar.
        self._touch_pg('pg-daily-20261118T020000-1.sql.gz.verified', 5)
        self._touch(self.mongo / 'mongo-20261118-040000.archive.gz.age', 4)
        env = dict(os.environ, PG_DIR=str(self.pg), MONGO_DIR=str(self.mongo),
                   QDRANT_DIR=str(self.qdrant))
        env.pop('GARAGE_DIR', None)
        r = subprocess.run(['bash', str(SCRIPT)], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn('ALERTA garage', r.stdout)
        self.assertIn('GARAGE_DIR', r.stdout)

    def test_garage_off_explicito_no_alerta(self):
        self._fresh_set()
        r = self.run_case(GARAGE_CHECK='off')
        self.assertEqual(r.returncode, 0)
        self.assertIn('GARAGE_CHECK=off', r.stdout)

    def test_umbral_configurable(self):
        self._fresh_set()
        self._touch(self.mongo / 'mongo-20261118-040000.archive.gz.age', 30)
        r = self.run_case(MONGO_MAX_AGE_H='48')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.run_case(MONGO_MAX_AGE_H='24')
        self.assertEqual(r.returncode, 1)
        self.assertIn('ALERTA mongo', r.stdout)

    def test_mongo_semanal_por_defecto_acepta_5_dias_y_alerta_tras_8(self):
        self._fresh_set()
        self._touch(self.mongo / 'mongo-20261118-040000.archive.gz.age', 120)
        r = self.run_case()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('OK mongo', r.stdout)
        self._touch(self.mongo / 'mongo-20261118-040000.archive.gz.age', 200)
        r = self.run_case()
        self.assertEqual(r.returncode, 1)
        self.assertIn('ALERTA mongo', r.stdout)

    def test_umbral_no_numerico_es_uso_incorrecto(self):
        r = self.run_case(PG_MAX_AGE_H='abc')
        self.assertEqual(r.returncode, 2)
        self.assertIn('PG_MAX_AGE_H', r.stdout)

    def test_solo_lectura(self):
        # El chequeo no crea, borra ni modifica nada.
        self._fresh_set()
        antes = {p: (p.stat().st_mtime_ns, p.read_bytes()) for d in
                 (self.pg, self.mongo, self.garage, self.qdrant, self.drills) for p in d.iterdir()}
        r = self.run_case()
        self.assertEqual(r.returncode, 0)
        despues = {p: (p.stat().st_mtime_ns, p.read_bytes()) for d in
                   (self.pg, self.mongo, self.garage, self.qdrant, self.drills) for p in d.iterdir()}
        self.assertEqual(antes, despues)

    def test_marcador_pg_huerfano_no_es_backup(self):
        # Marca fresca pero dump borrado: antes daba OK postgres y
        # OK postgres-full sobre un backup inexistente.
        self._fresh_set()
        (self.pg / 'pg-daily-20261118T020000-1.sql.gz').unlink()
        r = self.run_case()
        self.assertEqual(r.returncode, 1)
        self.assertIn('ALERTA postgres:', r.stdout)
        self.assertIn('huerfano', r.stdout)
        self.assertIn('ALERTA postgres-full', r.stdout)

    def test_dump_pg_vacio_no_cuenta_aunque_haya_marca(self):
        self._fresh_set()
        dump = self.pg / 'pg-daily-20261118T020000-1.sql.gz'
        dump.write_bytes(b'')
        viejo = NOW - 5 * HORA
        os.utime(dump, (viejo, viejo))
        r = self.run_case()
        self.assertEqual(r.returncode, 1)
        self.assertIn('ALERTA postgres:', r.stdout)

    def test_huerfano_reciente_no_tapa_valido_anterior(self):
        # El huerfano es el candidato mas nuevo; se salta y cuenta el
        # valido de hace 5 h, sin falso rojo ni falso verde.
        self._fresh_set()
        self._touch(self.pg / 'pg-daily-20261119T020000-1.sql.gz.verified', 1)
        r = self.run_case()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('OK postgres:', r.stdout)
        self.assertIn('OK postgres-full', r.stdout)

    def test_artefacto_vacio_no_cuenta(self):
        # Snapshot de Qdrant de 0 bytes recien creado (proceso muerto a
        # medias): frescura por mtime sola daba OK.
        self._fresh_set()
        snap = self.qdrant / 'knowledge_rag_v2-20261118.snapshot'
        snap.write_bytes(b'')
        r = self.run_case()
        self.assertEqual(r.returncode, 1)
        self.assertIn('ALERTA qdrant', r.stdout)
        self.assertIn('vacio', r.stdout)

    def test_drill_de_restauracion_viejo_alerta(self):
        # Artefacto fresco no basta: sin drill trimestral verificado de
        # mongo, la restauracion es una esperanza, no una prueba.
        self._fresh_set()
        self._touch(self.drills / 'mongo-restore-20261118.verified', 24 * 100)
        r = self.run_case()
        self.assertEqual(r.returncode, 1)
        self.assertIn('ALERTA restore-mongo', r.stdout)
        self.assertIn('OK mongo:', r.stdout)

    def test_drill_sin_configurar_alerta_y_off_explicito_no(self):
        self._fresh_set()
        env = dict(os.environ, PG_DIR=str(self.pg), MONGO_DIR=str(self.mongo),
                   GARAGE_DIR=str(self.garage), QDRANT_DIR=str(self.qdrant))
        env.pop('RESTORE_DRILL_DIR', None)
        r = subprocess.run(['bash', str(SCRIPT)], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn('ALERTA restore-drill', r.stdout)
        r = self.run_case(RESTORE_DRILL_CHECK='off')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('RESTORE_DRILL_CHECK=off', r.stdout)

    def test_futuro_no_tapa_ultima_restauracion_estricta_valida(self):
        self._fresh_set()
        self._touch_pg('pg-daily-20261119T020000-1.sql.gz.verified', -2)
        r = self.run_case()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('OK postgres: 5 h ', r.stdout)
        self.assertIn('OK postgres-full: 5 h ', r.stdout)

    def test_estricta_futura_no_tapa_estricta_caducada_ni_pasa_sola(self):
        self._fresh_set()
        self._touch_pg('pg-daily-20261118T020000-1.sql.gz.verified', 216)
        self._touch_pg('pg-daily-20261119T020000-1.sql.gz.verified', -2)
        self._touch_pg('pg-daily-20261125T020000-1.sql.gz.verified-light', 5)
        r = self.run_case()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('OK postgres: 5 h ', r.stdout)
        self.assertIn('ALERTA postgres-full:', r.stdout)
        self.assertIn('216 h', r.stdout)
        (self.pg / 'pg-daily-20261118T020000-1.sql.gz.verified').unlink()
        r = self.run_case()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('ALERTA postgres-full:', r.stdout)
        self.assertIn('futuro', r.stdout)

    def test_drill_futuro_se_omite_y_respeta_la_tolerancia(self):
        self._fresh_set()
        newer = self.drills / 'mongo-restore-future.verified'
        self._touch(newer, -2)
        r = self.run_case()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('OK restore-mongo: 24 h ', r.stdout)
        (self.drills / 'mongo-restore-20261118.verified').unlink()
        for shift, expected in ((60, 0), (61, 1)):
            with self.subTest(shift=shift):
                os.utime(newer, (NOW + shift, NOW + shift))
                r = self.run_case()
                self.assertEqual(r.returncode, expected, r.stdout + r.stderr)
                self.assertIn('OK restore-mongo:' if expected == 0 else 'ALERTA restore-mongo:', r.stdout)
                if expected:
                    self.assertIn('futuro', r.stdout)


if __name__ == '__main__':
    unittest.main()
