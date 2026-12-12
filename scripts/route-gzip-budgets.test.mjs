/**
 * Guard de presupuestos gzip por ruta (ver scripts/check-route-gzip-budgets.mjs).
 *
 * Las pruebas del parser corren siempre (un parser que devuelve 0 B daría
 * verde a todo: le pasaba a measure-client-bundle.mjs con el formato de
 * manifest de Next 16). La medición real solo corre si hay un build de
 * producción (`.next/BUILD_ID`); sin build se marca como omitida aquí,
 * porque el bundle de guards corre antes de compilar. Donde sí se ejecuta
 * siempre es en el paso post-build de CI: check-bundle-budget.mjs importa
 * measure/check de este módulo y es fail-closed (A18, 12-dic-2026; antes
 * el presupuesto nunca se había ejecutado en CI). El pin de cableado de
 * abajo impide que eso se deshaga en silencio.
 */
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { test } from 'node:test';

import {
  KB,
  ROUTE_GZIP_BUDGETS_KB,
  check,
  discoverRoutes,
  entryChunksFromManifest,
  gzipBytes,
  measure,
  measureAllRoutes,
} from './check-route-gzip-budgets.mjs';

const manifest = (entries) =>
  'globalThis.__RSC_MANIFEST = globalThis.__RSC_MANIFEST || {};\n' +
  `globalThis.__RSC_MANIFEST["/(root)/inicio/page"] = {"moduleLoading":{"prefix":""},"clientModules":{"x":{"id":1,"name":"*","chunks":["/_next/static/chunks/a.js"],"async":false}},"entryJSFiles":${JSON.stringify(entries)},"entryCSSFiles":{}};`;

test('el parser lee los chunks de primera carga de la página, no los de otra entrada', () => {
  const raw = manifest({
    '[project]/app/layout': ['static/chunks/a.js'],
    '[project]/app/(root)/inicio/page': ['static/chunks/a.js', 'static/chunks/b.js'],
    '[project]/app/(root)/error': ['static/chunks/z.js'],
  });
  assert.deepEqual(entryChunksFromManifest(raw, '(root)/inicio'), ['static/chunks/a.js', 'static/chunks/b.js']);
  assert.deepEqual(entryChunksFromManifest(raw, '(root)/portfolio'), []);
  assert.deepEqual(entryChunksFromManifest('sin manifest', '(root)/inicio'), []);
});

test('la portada (ruta de grupo sin segmento) usa la clave del grupo', () => {
  const raw = manifest({ '[project]/app/(public)/page': ['static/chunks/p.js'] });
  assert.deepEqual(entryChunksFromManifest(raw, '(public)'), ['static/chunks/p.js']);
});

test('check falla cerrado: ruta por encima del presupuesto o ruta que falta', () => {
  const sizes = { framework: 100 * KB, '(root)/inicio': 300 * KB };
  const { failures } = check({ sizes, missing: ['(root)/portfolio: no hay manifest'] }, { framework: 120, '(root)/inicio': 250 });
  assert.equal(failures.length, 2);
  assert.match(failures[0], /portfolio/);
  assert.match(failures[1], /inicio: 300\.0 KB gzip > presupuesto 250 KB/);
  assert.deepEqual(check({ sizes, missing: [] }, { framework: 120, '(root)/inicio': 300 }).failures, []);
});

test('gzip nivel 6 comprime de verdad (los presupuestos son bytes comprimidos)', () => {
  const raw = Buffer.from('export const x = 1;\n'.repeat(500));
  assert.ok(gzipBytes(raw) < raw.length / 10);
});

test('presupuestos declarados para las rutas clave', () => {
  for (const route of ['framework', '(root)/inicio', '(root)/portfolio', '(root)/research/[ticker]', '(root)/watchlist']) {
    assert.ok(ROUTE_GZIP_BUDGETS_KB[route] > 0, `falta presupuesto para ${route}`);
  }
});

const nextDir = path.resolve('.next');
const hasBuild = existsSync(path.join(nextDir, 'BUILD_ID'));

test('el JS de primera carga de cada ruta clave cabe en su presupuesto gzip', { skip: hasBuild ? false : 'sin build de producción (npm run build)' }, () => {
  const measured = measure(nextDir);
  const { rows, failures } = check(measured);
  assert.deepEqual(failures, [], rows.map((r) => `${r.route} ${r.kb.toFixed(1)}/${r.budgetKb} KB`).join('\n'));
  assert.equal(rows.length, Object.keys(ROUTE_GZIP_BUDGETS_KB).length);
});

test('cableado: el paso post-build de CI ejecuta el presupuesto gzip (fail-closed)', () => {
  const bundleBudget = readFileSync('scripts/check-bundle-budget.mjs', 'utf8');
  assert.match(bundleBudget, /from '\.\/check-route-gzip-budgets\.mjs'/);
  assert.match(bundleBudget, /checkRouteGzip\(measureRouteGzip\(NEXT_DIR\)\)/);
  const ci = readFileSync('.github/workflows/ci.yml', 'utf8');
  const buildAt = ci.indexOf('run: npm run build');
  const budgetAt = ci.indexOf('run: node scripts/check-bundle-budget.mjs');
  assert.ok(buildAt >= 0 && budgetAt > buildAt, 'check-bundle-budget debe correr tras npm run build en CI');
  const pkg = JSON.parse(readFileSync('package.json', 'utf8'));
  assert.equal(pkg.scripts['check:route-gzip'], 'node scripts/check-route-gzip-budgets.mjs');
  assert.equal(pkg.scripts['check:bundle-budget'], 'node scripts/check-bundle-budget.mjs');
});

test('discoverRoutes + measureAllRoutes: todas las rutas del build, ordenadas, con marca de presupuesto', () => {
  const nextDir = mkdtempSync(path.join(tmpdir(), 'route-gzip-'));
  try {
    // Chunks: grande (poco comprimible) y pequeno.
    mkdirSync(path.join(nextDir, 'static/chunks'), { recursive: true });
    writeFileSync(path.join(nextDir, 'static/chunks/grande.js'), Array.from({ length: 4000 }, (_, i) => `export const v${i} = ${i * 7919};`).join('\n'));
    writeFileSync(path.join(nextDir, 'static/chunks/pequeno.js'), 'export const x = 1;\n');
    const page = (route, chunks) => {
      const dir = path.join(nextDir, 'server/app', route);
      mkdirSync(dir, { recursive: true });
      const key = `[project]/app/${route ? `${route}/` : ''}page`;
      writeFileSync(path.join(dir, 'page_client-reference-manifest.js'),
        `globalThis.__RSC_MANIFEST["/${route}/page"] = {"entryJSFiles":${JSON.stringify({ [key]: chunks })}};`);
    };
    page('(root)/inicio', ['static/chunks/pequeno.js']); // con presupuesto
    page('(root)/discover', ['static/chunks/grande.js', 'static/chunks/pequeno.js']); // sin presupuesto, la pesada
    page('(root)/portfolio/what-if', ['static/chunks/pequeno.js', 'static/chunks/ausente.js']);
    assert.deepEqual(discoverRoutes(nextDir), ['(root)/discover', '(root)/inicio', '(root)/portfolio/what-if']);
    const rows = measureAllRoutes(nextDir);
    assert.equal(rows.length, 3);
    assert.equal(rows[0].route, '(root)/discover');
    assert.equal(rows[0].budgeted, false);
    assert.ok(rows[0].kb > rows[1].kb, 'orden descendente por gzip');
    const inicio = rows.find((row) => row.route === '(root)/inicio');
    assert.equal(inicio.budgeted, true);
    const whatIf = rows.find((row) => row.route === '(root)/portfolio/what-if');
    assert.equal(whatIf.missingChunks, 1, 'chunk ausente se cuenta, no se inventa su peso');
  } finally {
    rmSync(nextDir, { recursive: true, force: true });
  }
});

test('cableado: el paso post-build imprime el top de rutas sin presupuesto', () => {
  const bundleBudget = readFileSync('scripts/check-bundle-budget.mjs', 'utf8');
  assert.match(bundleBudget, /measureAllRoutes\(NEXT_DIR\)/);
  assert.match(bundleBudget, /sin presupuesto/);
});
