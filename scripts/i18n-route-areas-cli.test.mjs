import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { test } from 'node:test';

test('el check compara el mapa con el árbol sin crearlo ni sobrescribirlo', (t) => {
  const cwd = mkdtempSync(join(tmpdir(), 'i18n-route-areas-'));
  t.after(() => rmSync(cwd, { force: true, recursive: true }));
  for (const dir of ['app/example', 'lib/i18n/messages/es', 'scripts']) {
    mkdirSync(join(cwd, dir), { recursive: true });
  }
  const cli = join(cwd, 'scripts/i18n-route-areas.mjs');
  copyFileSync(resolve('scripts/i18n-route-areas.mjs'), cli);
  const map = join(cwd, 'lib/i18n/route-areas.generated.ts');
  const run = (...args) => spawnSync(process.execPath, [cli, ...args], { cwd, encoding: 'utf8' });
  const check = () => run('--check');
  assert.equal(check().status, 1);
  assert.equal(existsSync(map), false);
  const generated = run();
  assert.equal(generated.status, 0, generated.stderr);
  const original = readFileSync(map);
  assert.equal(check().status, 0);

  writeFileSync(join(cwd, 'app/example/page.tsx'), 'export default function Page() { return null; }');
  const stale = check();
  assert.equal(stale.status, 1);
  assert.match(stale.stderr, /route-areas\.generated\.ts/);
  assert.deepEqual(readFileSync(map), original);
  assert.equal(run('--chek').status, 1);
  assert.deepEqual(readFileSync(map), original);
  assert.equal(run().status, 0);
  assert.equal(check().status, 0);
});
