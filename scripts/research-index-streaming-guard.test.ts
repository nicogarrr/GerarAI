import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// Perf (31-oct-2026, medido en prod a 390px): /research tardaba 3,6 s de LCP
// (5,8 s con redirección del assistant) porque la página entera esperaba al
// dashboard y a los snapshots antes de pintar cabecera y Panel.
const src = readFileSync('app/(root)/research/page.tsx', 'utf8');

test('la página no espera datos: el índice va en una sección async hija', () => {
  const page = src.slice(src.indexOf('export default async function ResearchPage'));
  assert.ok(!page.includes('getResearchDashboard('), 'la página no espera el dashboard');
  assert.ok(!page.includes('await getResearchCompanySnapshots('), 'la página no espera los snapshots');
  const section = src.slice(src.indexOf('async function ResearchIndexSection'));
  // Forma vigente: un reintento en servidor antes de declarar el motor caído.
  assert.match(section, /await ssr\.measure\('dashboard', \(\) =>\s*retryOnceOnUnavailable\(getResearchDashboard, isBackendUnavailableError\)/);
  assert.match(section, /ssr\.measure\('snapshots-classify', async \(\) =>/);
  assert.match(section, /await ssr\.measure\('snapshots-visible', \(\) => loadSnapshots\(/);
  assert.match(src.slice(src.indexOf('async function loadSnapshots')), /readSnapshotBatches\(unique, SNAPSHOT_BATCH_SIZE, fetchInBatches,/);
});

test('cabecera y Panel fuera de Suspense con skeleton de tarjetas', () => {
  const page = src.slice(src.indexOf('export default async function ResearchPage'));
  assert.ok(page.indexOf('<PageHeader') < page.indexOf('<Suspense'), 'PageHeader antes del Suspense');
  // Forma vigente: el skeleton recibe el traductor.
  assert.match(page, /skeleton=\{<ResearchIndexSkeleton t=\{t\} \/>\}/);
  assert.match(page, /<ResearchIndexSection query=\{query\} requestedPage=\{requestedPage\} scope=\{scope\} sort=\{sort\} \/>/);
  assert.ok(page.indexOf("title={t('research.registryTitle')}") < page.indexOf('<Suspense'), 'Panel antes del Suspense');
});

test('BackendOffline sigue inline dentro de la sección', () => {
  const section = src.slice(src.indexOf('async function ResearchIndexSection'));
  assert.match(section, /if \(isBackendUnavailableError\(error\)\)/);
  assert.match(section, /<BackendOffline/);
});

test('el lote de precios datados se lanza antes de esperar los snapshots (sin cascada)', () => {
  const section = src.slice(src.indexOf('async function ResearchIndexSection'));
  const dated = section.indexOf('const datedPromise: Promise<DatedMap> = sliceTickers.length');
  const snapshots = section.indexOf("await ssr.measure('snapshots-visible', () => loadSnapshots(snapshotsToRead))");
  assert.ok(dated > -1 && snapshots > -1, 'ambos puntos existen');
  assert.ok(dated < snapshots, 'fetchDatedChanges en vuelo ANTES del await de snapshots: 12,6 s + 7,3 s serie');
  assert.ok(section.indexOf('const sliceTickers =') < dated, 'depende solo de los tickers de la página');
  assert.match(section, /<PricedCompanyGrid datedPromise=\{datedPromise\}/);
});
