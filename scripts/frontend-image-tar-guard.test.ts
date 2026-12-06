import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

// node-tar < 8.0 tiene 25+ CVEs (CVE-2026-140229..140252). Ni la imagen base
// node ni ningun npm publicado traen tar 8 (npm 12.2.3 empaqueta 7.5.22), y
// next/dist/compiled/tar es una copia compilada dentro de next. El runtime
// standalone solo ejecuta `node server.js`, asi que el stage final elimina
// npm y esa copia en vez de distribuirlas.
const dockerfile = readFileSync('Dockerfile', 'utf8');
const runner = dockerfile.slice(dockerfile.indexOf('FROM base AS runner'));

test('el stage runner elimina npm (y con el su tar empaquetado) de la imagen final', () => {
  assert.match(runner, /rm -rf [^\n]*\/usr\/local\/lib\/node_modules\/npm/);
  assert.match(runner, /\/usr\/local\/bin\/npm /);
  assert.match(runner, /\/usr\/local\/bin\/npx/);
});

test('el stage runner elimina next/dist/compiled/tar despues de copiar el standalone', () => {
  const copy = runner.indexOf('/app/.next/standalone');
  const del = runner.indexOf("-path '*/next/dist/compiled/tar'");
  assert.ok(copy >= 0 && del > copy, 'la limpieza debe ir despues del COPY del standalone');
});

test('la limpieza va antes de USER nextjs (necesita root) y el arranque sigue siendo node server.js', () => {
  assert.ok(runner.indexOf('rm -rf') < runner.indexOf('USER nextjs'));
  assert.match(runner, /CMD \["node", "server\.js"\]/);
  assert.doesNotMatch(runner, /^(CMD|ENTRYPOINT)\b.*\b(npm|npx|yarn)\b/m);
});

test('el healthcheck del compose no depende de npm', () => {
  const compose = readFileSync('docker-compose.frontend.yml', 'utf8');
  assert.doesNotMatch(compose, /npm|npx/);
});
