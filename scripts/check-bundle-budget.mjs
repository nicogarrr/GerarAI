/**
 * T2: frontend bundle budget — fail CI on runaway JS growth.
 *
 * Ceilings are intentionally generous at introduction (they catch accidents,
 * not force optimization): any single chunk > 600 kB uncompressed or total
 * .next/static chunks > 12 MB fails the build. Tighten deliberately later.
 *
 * A18 (12-dic-2026): este paso de CI (`.github/workflows/ci.yml`, tras
 * `npm run build`) también ejecuta los presupuestos gzip por ruta de
 * check-route-gzip-budgets.mjs. Antes ese presupuesto solo corría dentro
 * del bundle de guards, que CI ejecuta ANTES de compilar, así que la
 * medición real se omitía siempre en CI (skipped sin .next/BUILD_ID) y
 * nunca había protegido main. Aquí, con el build ya hecho, es fail-closed:
 * ruta que falta o que pasa su presupuesto rompe el paso. En local:
 * `npm run build && npm run check:bundle-budget` (o `check:route-gzip`
 * para solo las rutas).
 */
import { fileURLToPath } from 'node:url';
import { join, resolve } from 'node:path';
import { existsSync, readdirSync, statSync } from 'node:fs';

import { check as checkRouteGzip, measure as measureRouteGzip, measureAllRoutes } from './check-route-gzip-budgets.mjs';

const NEXT_DIR = resolve(fileURLToPath(new URL('../.next', import.meta.url)));
const STATIC_DIR = join(NEXT_DIR, 'static');
if (!existsSync(join(NEXT_DIR, 'BUILD_ID'))) {
  console.error('FAIL: bundle-budget: no hay build de producción (.next/BUILD_ID); este paso va tras `npm run build`');
  process.exit(1);
}
const MAX_SINGLE_BYTES = 600 * 1024;
const MAX_TOTAL_BYTES = 12 * 1024 * 1024;

function* walk(dir) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) yield* walk(path);
    else if (entry.name.endsWith('.js')) yield path;
  }
}

let total = 0;
const offenders = [];
const files = [];
for (const path of walk(STATIC_DIR)) {
  const size = statSync(path).size;
  total += size;
  files.push([size, path]);
  if (size > MAX_SINGLE_BYTES) offenders.push([size, path]);
}

files.sort((a, b) => b[0] - a[0]);
console.log(`bundle-budget: ${files.length} chunks, total ${(total / 1024 / 1024).toFixed(2)} MB`);
console.log('top 5 chunks:');
for (const [size, path] of files.slice(0, 5)) {
  console.log(`  ${(size / 1024).toFixed(0)} kB  ${path.replace(STATIC_DIR, '')}`);
}

let failed = false;
if (offenders.length > 0) {
  failed = true;
  console.error(`FAIL: ${offenders.length} chunk(s) over ${MAX_SINGLE_BYTES / 1024} kB:`);
  for (const [size, path] of offenders) {
    console.error(`  ${(size / 1024).toFixed(0)} kB  ${path.replace(STATIC_DIR, '')}`);
  }
}
if (total > MAX_TOTAL_BYTES) {
  failed = true;
  console.error(`FAIL: total ${(total / 1024 / 1024).toFixed(2)} MB over ${MAX_TOTAL_BYTES / 1024 / 1024} MB budget`);
}
// Presupuestos gzip por ruta (primera carga), con el build ya en disco.
{
  const { rows, failures } = checkRouteGzip(measureRouteGzip(NEXT_DIR));
  for (const { route, kb, budgetKb, ok } of rows) {
    console.log(`${ok ? 'ok  ' : 'FAIL'} ${kb.toFixed(1).padStart(7)} KB gzip / ${String(budgetKb).padStart(4)} KB  ${route}`);
  }
  if (failures.length > 0) {
    failed = true;
    console.error(`FAIL: route-gzip-budgets: ${failures.length} fallo(s):`);
    for (const failure of failures) console.error(`  - ${failure}`);
  }
}
// Todas las rutas del build, no solo las 8 con presupuesto: el top sin
// techo es el dato para fijar presupuestos nuevos medidos (informativo,
// no falla; el trinquete sigue siendo ROUTE_GZIP_BUDGETS_KB).
{
  const all = measureAllRoutes(NEXT_DIR);
  const unbudgeted = all.filter((row) => !row.budgeted);
  console.log(`route-gzip: ${all.length} rutas con pagina en el build, ${unbudgeted.length} sin presupuesto; top 10 sin techo:`);
  for (const row of unbudgeted.slice(0, 10)) {
    console.log(`  ${row.kb.toFixed(1).padStart(7)} KB gzip  ${row.route || '(raiz)'}${row.missingChunks ? ` (${row.missingChunks} chunk(s) ausentes)` : ''}`);
  }
}
process.exit(failed ? 1 : 0);
