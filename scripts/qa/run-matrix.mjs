import { existsSync, readFileSync } from 'node:fs';
import { parseArgs } from 'node:util';
import { chromium } from 'playwright';
import { fixtures } from './fixtures.mjs';
import { appliesToPerimeter, assertPerimeter, inventory, localOrigin, reconcile, sourceIdentity } from './matrix.mjs';


const { values: args } = parseArgs({ options: { frontend: {type:'string'}, backend: {type:'string'}, 'dist-dir': {type:'string', default:'.next'}, 'dev-smoke': {type:'boolean'}, 'case-prefix': {type:'string'} } });
const { baseSha, sourceTree } = sourceIdentity(process.cwd());
const front = args.frontend ? localOrigin(args.frontend) : null;
const back = args.backend ? localOrigin(args.backend) : null;
const buildFile = `${args['dist-dir']}/BUILD_ID`;
if (front && !args['dev-smoke'] && !existsSync(buildFile)) throw new Error('Falta un build local: npm run build con APP_BUILD_SHA del checkout');
const buildId = front && !args['dev-smoke'] ? readFileSync(buildFile, 'utf8').trim() : null;
if (buildId && sourceTree !== process.env.GERARAI_QA_BUILD_TREE) throw new Error('El árbol del build local no coincide con el árbol a probar');
const marker = process.env.GERARAI_QA_PROXY_MARKER;
let perimeter = null;
const source = inventory(process.cwd());
const cases = fixtures();
const matches = id => !args['case-prefix'] || id.startsWith(args['case-prefix']);
if (args['case-prefix'] && ![...cases.keys()].some(matches)) throw new Error('El prefijo no selecciona ninguna fixture');
const results = new Map();
const context = {front, back, sha: args['dev-smoke'] ? null : baseSha, browser: null};
const runBeforePages = source.rows.find(row => row.id === 'next:GET:/api/health');
if (front) {
  // Si el proceso no está sirviendo el build anunciado, ninguna página vale.
  const health = await cases.get(runBeforePages.id).run(context);
  perimeter = assertPerimeter(health, marker);
  if (matches(runBeforePages.id)) results.set(runBeforePages.id, {status:'pass'});
  if ([...cases.keys()].some(id => id.startsWith('page:') && matches(id) && appliesToPerimeter(cases.get(id), perimeter))) context.browser = await chromium.launch();
}
try {
  for (const row of reconcile(source.rows, cases)) {
    if (results.has(row.id)) continue;
    const fixture = cases.get(row.id);
    if (!fixture || !appliesToPerimeter(fixture,perimeter) || !matches(row.id) || !(row.kind === 'api' ? back : front)) continue;
    try {
      await fixture.run(context);
      results.set(row.id, {status:'pass'});
    } catch (error) {
      results.set(row.id, {status:'fail', detail: String(error?.message ?? error).split('\n')[0].slice(0, 180)});
    }
  }
} finally {
  await context.browser?.close();
}
const rows = reconcile(source.rows, cases, results);
const counts = Object.fromEntries(['page','next','api'].map(kind => {
  const group = rows.filter(row => row.kind === kind);
  return [kind, Object.fromEntries(['not-run','pass','fail'].map(state => [state, group.filter(row => row.status === state).length]))];
}));
if (sourceIdentity(process.cwd()).sourceTree !== sourceTree) throw new Error('El árbol cambió durante la corrida local');
console.log(JSON.stringify({baseSha, sourceTree, perimeter, run: args['dev-smoke'] ? 'dev-smoke' : front ? 'built-frontend' : back ? 'backend-only' : 'inventory-only', frontendBuildId:buildId, casePrefix:args['case-prefix'] ?? null, counts, exclusions:source.exclusions, rows}, null, 2));
process.exitCode = [...results.values()].some(result => result.status === 'fail') ? 1 : 0;
