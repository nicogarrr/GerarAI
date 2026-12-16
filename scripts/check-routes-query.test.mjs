import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { spawnSync } from 'node:child_process';
import test from 'node:test';

const checker = resolve('scripts/check-routes.mjs');
function check(href) {
  const root = mkdtempSync(join(tmpdir(), 'routes-query-'));
  const put = (name, content = '') => {
    const full = join(root, name);
    mkdirSync(full.slice(0, full.lastIndexOf('/')), { recursive: true });
    writeFileSync(full, content);
  };
  try {
    put('lib/constants.ts', 'export const NAV_ITEMS = [];');
    // check-routes.mjs lee los redirects legacy de lib/routing; sin el
    // fichero en el fixture el checker muere con ENOENT (Ola0 G2).
    put('lib/routing/legacy-redirects.ts', 'export const LEGACY_REDIRECTS = {};');
    // Y escanea data-engine/app/services (URLs del cerebro).
    put('data-engine/app/services/.keep', '');
    put('app/metodologia/page.tsx');
    put('app/research/[ticker]/tesis/page.tsx');
    put('app/research/[ticker]/foro/page.tsx');
    put('app/api/thesis/[ticker]/pdf/route.ts');
    put('components/Links.tsx', `const links = <><a href="/metodologia"/><a href={\`${href}\`}/></>;`);
    return spawnSync(process.execPath, [checker], { cwd: root, encoding: 'utf8' });
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
}

for (const href of [
  '/api/thesis/${encoded}/pdf',
  '/api/thesis/${encoded}/pdf?draft=1',
  '/api/thesis/${encoded}/pdf#download',
  '/api/thesis/${encoded}/pdf?draft=1#download',
]) {
  test(`existing PDF proxy resolves: ${href}`, () => {
    const result = check(href);
    assert.equal(result.status, 0, result.stderr);
    assert.match(result.stdout, /1 \/api hrefs resolve/);
  });
}
// Una interpolación que ocupa el segmento entero es comodín, también cuando
// el segmento de la página es literal (tesis/foro): ThesisSocialInbox enlaza
// /research/${ticker}/${route} con route='tesis'|'foro' y el checker lo
// rechazaba porque el segmento quedaba '*route' y solo casaba con [param].
for (const href of [
  '/research/${encoded}/${route}',
  '/research/${encodeURIComponent(ticker)}/${route}',
  '/research/${encoded}/tesis',
]) {
  test(`dynamic segment over literal page resolves: ${href}`, () => {
    const result = check(href);
    assert.equal(result.status, 0, result.stderr);
  });
}
for (const href of ['/research/${encoded}/no-existe', '/research/${encoded}/tesis-${suffix}']) {
  test(`missing page still fails: ${href}`, () => {
    const result = check(href);
    assert.equal(result.status, 1);
    assert.match(result.stderr, /no page route/);
  });
}
for (const href of ['/api/thesis/${encoded}/missing?draft=1', '/api/missing?draft=1#download']) {
  test(`missing proxy still fails: ${href}`, () => {
    const result = check(href);
    assert.equal(result.status, 1);
    assert.match(result.stderr, /no app\/api proxy/);
  });
}
