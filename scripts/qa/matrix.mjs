import { execFileSync } from 'node:child_process';
import { mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import ts from 'typescript';

const METHODS = ['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'TRACE'];
export const LANGUAGES = ['es', 'en'];
export const WIDTHS = [320, 1200];
// Prioridades privadas que no pudieron medirse en el primer informe. Se declaran
// por plantilla, no por URL interpolada, y se quedan not-run sin sesión/fixture.
const PRIVATE_QA_PRIORITY = ['/propicks/estrategias', '/propicks', '/research/[ticker]/tesis', '/research/assistant', '/research/news'];
export const rowId = (...parts) => parts.join(':');

export function localOrigin(raw) {
  const url = new URL(raw);
  if (url.protocol !== 'http:' || url.hostname !== '127.0.0.1' || !url.port || url.username || url.password || url.pathname !== '/' || url.search || url.hash) {
    throw new Error('Solo se admiten servicios HTTP de prueba en 127.0.0.1 con puerto explícito');
  }
  return url;
}

// Aprovisiona un índice temporal con el índice real, incorpora el worktree
// versionado y emite el árbol efectivo sin cambiar el índice del usuario.
export function sourceIdentity(root) {
  const options = { cwd:root, encoding:'utf8', env:process.env };
  const git = (...args) => execFileSync('git', args, options).trim();
  const baseSha = git('rev-parse', 'HEAD');
  const indexedTree = git('write-tree');
  if (git('ls-files', '--others', '--exclude-standard')) {
    throw new Error('Archivos sin versionar: añade los del candidato al índice antes de medir');
  }
  const dir = mkdtempSync(join(tmpdir(), 'gerarai-qa-index-'));
  try {
    options.env = { ...process.env, GIT_INDEX_FILE: join(dir, 'index') };
    git('read-tree', indexedTree);
    git('add', '-u', '--', '.');
    return {baseSha, sourceTree: git('write-tree')};
  } finally {
    rmSync(dir, {recursive:true, force:true});
  }
}

export function assertPerimeter(response, marker) {
  if (marker && response.headers.get('x-gerarai-qa-proxy') !== marker) {
    throw new Error('El servicio no confirmó que la corrida pase por su Caddy local');
  }
  return marker ? 'caddy' : 'next-direct';
}

export const appliesToPerimeter = (fixture, perimeter) => !fixture.requiresCaddy || perimeter === 'caddy';

function* walk(root, parts = []) {
  for (const entry of readdirSync(join(root, ...parts), { withFileTypes: true })) {
    if (entry.isDirectory() && !entry.name.startsWith('_')) yield* walk(root, [...parts, entry.name]);
    if (entry.isFile() && /^(page|route)\.[jt]sx?$/.test(entry.name)) yield [...parts, entry.name];
  }
}

// No se cuentan HEAD/OPTIONS implícitos ni se despliegan a mano los comodines.
export function methodsIn(source) {
  const ast = ts.createSourceFile('route.ts', source, ts.ScriptTarget.Latest, true);
  const names = new Set();
  for (const node of ast.statements) {
    if (ts.isExportDeclaration(node) && !node.isTypeOnly && node.exportClause && ts.isNamedExports(node.exportClause)) {
      for (const element of node.exportClause.elements) if (!element.isTypeOnly) names.add(element.name.text);
    }
    if (!node.modifiers?.some(m => m.kind === ts.SyntaxKind.ExportKeyword)) continue;
    if (ts.isFunctionDeclaration(node)) names.add(node.name?.text);
    if (ts.isVariableStatement(node)) {
      for (const declaration of node.declarationList.declarations) {
        if (ts.isIdentifier(declaration.name)) names.add(declaration.name.text);
      }
    }
  }
  return METHODS.filter(method => names.has(method));
}

export function inventory(root, api = JSON.parse(readFileSync(join(root, 'data-engine/openapi.json'), 'utf8'))) {
  if (!api?.paths || typeof api.paths !== 'object' || Array.isArray(api.paths)) throw new Error('OpenAPI sin paths');
  const rows = new Map();
  const exclusions = [];
  const add = (id, spec, source) => {
    if (rows.has(id)) rows.get(id).sources.push(source);
    else rows.set(id, { id, ...spec, sources: [source] });
  };
  for (const parts of walk(join(root, 'app'))) {
    const source = ['app', ...parts].join('/');
    const segments = parts.slice(0, -1);
    if (segments.some(segment => segment.startsWith('@') || /^\(\.{1,3}\)/.test(segment))) {
      exclusions.push({source, reason: 'slot o intercepción; no es una URL directa'});
      continue;
    }
    const path = '/' + segments.filter(segment => !/^\([^()]+\)$/.test(segment)).join('/');
    if (parts.at(-1).startsWith('page.')) {
      for (const lang of LANGUAGES) for (const width of WIDTHS) {
        add(rowId('page', path, lang, width), { kind: 'page', path, lang, width }, source);
      }
    } else {
      const methods = methodsIn(readFileSync(join(root, source), 'utf8'));
      if (!methods.length) throw new Error(`Handler sin método explícito reconocible: ${source}`);
      for (const method of methods) add(rowId('next', method, path), { kind: 'next', path, method }, source);
    }
  }
  for (const [path, item] of Object.entries(api.paths)) {
    for (const method of METHODS) if (Object.hasOwn(item, method.toLowerCase())) {
      add(rowId('api', method, path), { kind: 'api', path, method }, 'data-engine/openapi.json');
    }
  }
  return {
    rows: [...rows.values()].sort((a,b) => a.id < b.id ? -1 : a.id > b.id ? 1 : 0),
    exclusions: exclusions.sort((a,b) => a.source < b.source ? -1 : a.source > b.source ? 1 : 0),
  };
}

// Una fixture registrada no cuenta como prueba. Solo cuenta el resultado de esta corrida.
export function reconcile(rows, fixtures = new Map(), results = new Map()) {
  const ids = new Set(rows.map(row => row.id));
  for (const id of fixtures.keys()) if (!ids.has(id)) throw new Error(`Fixture huérfana: ${id}`);
  for (const [id, result] of results) {
    if (!fixtures.has(id) || !['pass', 'fail'].includes(result.status)) throw new Error(`Resultado sin fixture válida: ${id}`);
  }
  const annotated = rows.map(row => ({...row, status: 'not-run', ...(fixtures.has(row.id) ? { fixture: fixtures.get(row.id).name } : {}), ...results.get(row.id)}));
  const rank = row => row.status === 'not-run' ? (row.fixture ? 1 : 0) : row.status === 'fail' ? 2 : 3;
  const priority = row => {
    const index = row.kind === 'page' ? PRIVATE_QA_PRIORITY.indexOf(row.path) : -1;
    return index === -1 ? Number.MAX_SAFE_INTEGER : index;
  };
  return annotated.sort((a,b) => rank(a) - rank(b) || priority(a) - priority(b));
}
