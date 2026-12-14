import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { test } from 'node:test';

function fixture(t) {
  const cwd = mkdtempSync(join(tmpdir(), 'i18n compact-'));
  t.after(() => rmSync(cwd, { force: true, recursive: true }));
  const root = join(cwd, 'lib/i18n/messages');
  for (const dir of ['es', 'en']) mkdirSync(join(root, dir), { recursive: true });
  mkdirSync(join(cwd, 'scripts'));
  const cli = join(cwd, 'scripts/i18n-compact-en.mjs');
  copyFileSync(resolve('scripts/i18n-compact-en.mjs'), cli);
  const write = (name, data) => writeFileSync(join(root, name + '.json'), JSON.stringify(data));
  // Las áreas se crean al revés. No ordenar las hojas EN: las posiciones
  // las determina la estructura de las claves ES.
  write('es/z', { ok: 'Vale' });
  write('en/z', { ok: 'OK' });
  write('es/a', { z: 'Zeta', group: { a: 'Hola {name}' } });
  write('en/a', { group: { a: 'Hello {name}' }, z: 'Zed' });
  return {
    cwd,
    file: join(root, 'en.compact.json'),
    write,
    run: (...args) => spawnSync(process.execPath, [cli, ...args], { cwd, encoding: 'utf8' }),
  };
}

test('la CLI genera siempre los mismos bytes, con las posiciones del castellano', (t) => {
  const { file, run } = fixture(t);
  const missing = run('--check');
  assert.equal(missing.status, 1, missing.stderr);
  assert.match(missing.stderr, /falta el archivo/);
  assert.equal(existsSync(file), false);
  for (let i = 0; i < 2; i++) {
    assert.equal(run().status, 0);
    assert.equal(readFileSync(file, 'utf8'), '{\n"a":["Zed","Hello {name}"],\n"z":["OK"]\n}\n');
    const current = run('--check');
    assert.equal(current.status, 0, current.stderr);
  }
});

test('--check detecta tanto un cambio de texto como una hoja añadida, sin reescribir', (t) => {
  const { cwd, file, run, write } = fixture(t);
  assert.equal(run().status, 0);
  const before = readFileSync(file, 'utf8');
  write('en/a', { group: { a: 'Hi {name}' }, z: 'Zed' });
  write('es/z', { ok: 'Vale', cancel: 'Cancelar' });
  write('en/z', { ok: 'OK', cancel: 'Cancel' });
  const drift = run('--check');
  assert.equal(drift.status, 1, drift.stderr);
  assert.match(drift.stderr, /^i18n: .*áreas: a, z/m);
  const gate = spawnSync(process.execPath, [resolve('scripts/check-i18n.mjs')], { cwd, encoding: 'utf8' });
  assert.equal(gate.status, 1, gate.stderr);
  // Node puede emitir avisos con el PID; comparar solo el diagnóstico.
  const diagnostic = (stderr) => stderr.split('\n').find(line => line.startsWith('i18n:'));
  assert.equal(diagnostic(gate.stderr), diagnostic(drift.stderr));
  assert.equal(readFileSync(file, 'utf8'), before);
  assert.equal(run().status, 0);
  assert.equal(run('--check').status, 0);
});

test('la validación no acepta JSON roto, formato distinto ni opciones desconocidas', (t) => {
  const { file, run } = fixture(t);
  for (const [content, reason] of [
    ['{', /JSON no válido/],
    ['null', /JSON no válido/],
    ['{"a":["Zed","Hello {name}"],"z":["OK"]}', /formato u orden/],
  ]) {
    writeFileSync(file, content);
    const check = run('--check');
    assert.equal(check.status, 1, check.stderr);
    assert.match(check.stderr, reason);
    assert.equal(run('--chek').status, 2);
    assert.equal(readFileSync(file, 'utf8'), content);
  }
});
