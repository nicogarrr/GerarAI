import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import test from 'node:test';
import { fixtures } from './fixtures.mjs';
import { appliesToPerimeter, assertPerimeter, inventory, localOrigin, methodsIn, reconcile, sourceIdentity } from './matrix.mjs';

const put = (root, path, text = '') => {
  const file = join(root, path);
  mkdirSync(dirname(file), { recursive:true });
  writeFileSync(file, text);
};

test('métodos explícitos por AST, incluidos alias, no comentarios ni tipos', () => {
  assert.deepEqual(methodsIn(`// export function HEAD() {}
    export const GET = get;
    export { erase as DELETE, type Type as POST };
    export { forward as PATCH } from './proxy';
    const TRACE = secret;
    export async function PUT() {}
  `), ['GET','PUT','PATCH','DELETE']);
});

test('inventario de grupos, anchos, i18n, comodines, aliases y OpenAPI', t => {
  const root = mkdtempSync(join(tmpdir(), 'qa-inventory-'));
  t.after(() => rmSync(root, { recursive:true, force:true }));
  put(root, 'app/(group)/d/[id]/page.tsx');
  put(root, 'app/d/[id]/page.tsx');
  put(root, 'app/_internal/page.tsx');
  put(root, 'app/@parallel/test/page.tsx');
  put(root, 'app/(.)intercept/page.tsx');
  put(root, 'app/api/[[...proxy]]/route.ts', 'export { handler as GET, handler as POST }');
  const {rows,exclusions} = inventory(root, {paths:{'/v/{id}': {summary:'not an op',parameters:[],get:{},delete:{}}}});
  assert.equal(rows.length, 8);
  const pages = rows.filter(r => r.kind === 'page');
  assert.deepEqual(pages.map(r => r.id), ['page:/d/[id]:en:1200','page:/d/[id]:en:320','page:/d/[id]:es:1200','page:/d/[id]:es:320']);
  assert.ok(pages.every(r => r.sources.length === 2));
  assert.deepEqual(rows.filter(r => r.kind === 'next').map(r=>r.id), ['next:GET:/api/[[...proxy]]','next:POST:/api/[[...proxy]]']);
  assert.deepEqual(rows.filter(r => r.kind === 'api').map(r=>r.id), ['api:DELETE:/v/{id}','api:GET:/v/{id}']);
  assert.equal(exclusions.length, 2);
});

test('una fixture no ejecutada es pendiente y va antes de las aprobadas o rojas', () => {
  const rows = ['pass','gap','ready','fail'].map(id=>({id}));
  const cases = new Map(['pass','ready','fail'].map(id=>[id, {name:id}]));
  const result = new Map([['pass',{status:'pass'}],['fail',{status:'fail'}]]);
  assert.deepEqual(reconcile(rows,cases,result).map(r=>[r.id,r.status]), [['gap','not-run'],['ready','not-run'],['fail','fail'],['pass','pass']]);
  assert.throws(()=>reconcile(rows,cases,new Map([['gap',{status:'pass'}]])),/sin fixture/);
  assert.throws(()=>reconcile(rows,new Map([['obsolete',{name:'X'}]])),/huérfana/);
});

test('todas las fixtures versionadas tienen su fila; no se imputan verde sin corrida', () => {
  const {rows} = inventory(process.cwd());
  const cases = fixtures();
  const report = reconcile(rows,cases);
  assert.equal(report.filter(row=>row.fixture).length, cases.size);
  assert.ok(report.every(row=>row.status==='not-run'));
});

test('el runner de fixtures nunca acepta un origen remoto ni una URL con credenciales', () => {
  assert.equal(localOrigin('http://127.0.0.1:4801').origin, 'http://127.0.0.1:4801');
  for (const url of ['https://example.invalid:4801', 'http://127.0.0.1.example.invalid:4801', 'http://127.0.0.1:4801/path', 'http://user@127.0.0.1:4801', 'http://127.0.0.1']) {
    assert.throws(() => localOrigin(url), /Solo se admiten/);
  }
});

test('las ocho celdas del 404 compartido solo se ejecutan por Caddy verificado', () => {
  const cases = fixtures();
  const qualified = [...cases].filter(([,fixture]) => fixture.requiresCaddy);
  assert.equal(qualified.length, 8);
  assert.ok(qualified.every(([id]) => /^page:\/[lt]\//.test(id)));
  const direct = assertPerimeter(new Response(), undefined);
  const marker = 'fixture-marker';
  const proxy = assertPerimeter(new Response(null, {headers:{'x-gerarai-qa-proxy':marker}}), marker);
  assert.equal(direct, 'next-direct');
  assert.equal(proxy, 'caddy');
  assert.throws(() => assertPerimeter(new Response(), marker), /no confirmó/);
  assert.ok(qualified.every(([,fixture]) => !appliesToPerimeter(fixture, direct) && appliesToPerimeter(fixture, proxy)));
});

test('el recibo distingue SHA de base, árbol efectivo e índice sin mutarlo', t => {
  const root = mkdtempSync(join(tmpdir(), 'qa-source-tree-'));
  t.after(() => rmSync(root, {recursive:true, force:true}));
  const git = (...args) => execFileSync('git', args, {cwd:root,encoding:'utf8'}).trim();
  git('init','-q');
  put(root, 'tracked.txt', 'original');
  git('add','tracked.txt');
  git('-c','user.name=QA fixture','-c','user.email=qa@example.invalid','commit','-qm','base fixture');
  const baseSha = git('rev-parse','HEAD');
  const baseTree = git('write-tree');
  assert.deepEqual(sourceIdentity(root), {baseSha,sourceTree:baseTree});
  put(root,'candidate.txt','new file');
  assert.throws(() => sourceIdentity(root), /Archivos sin versionar/);
  git('add','candidate.txt');
  const stagedTree = git('write-tree');
  assert.notEqual(stagedTree,baseTree);
  assert.deepEqual(sourceIdentity(root), {baseSha,sourceTree:stagedTree});
  put(root,'tracked.txt','working copy');
  assert.notEqual(sourceIdentity(root).sourceTree,stagedTree);
  assert.equal(git('write-tree'),stagedTree);
});
