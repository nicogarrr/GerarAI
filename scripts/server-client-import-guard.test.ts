import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, isAbsolute, join, relative, resolve } from 'node:path';
import ts from 'typescript';

/**
 * Un server component no puede LLAMAR funciones exportadas por un módulo
 * 'use client' (React #441, "No se pudo completar la operación"): solo puede
 * renderizar sus componentes (export default o PascalCase) o importar tipos.
 * Los helpers puros van a lib/ sin 'use client'.
 */
const ROOTS = ['app', 'components', 'hooks', 'lib'];
const isClient = (src: string) => /^\s*(?:\/\*[\s\S]*?\*\/\s*|\/\/.*\n\s*)*['"]use client['"]/.test(src);
const isServer = (src: string) => /^\s*(?:\/\*[\s\S]*?\*\/\s*|\/\/.*\n\s*)*['"]use server['"]/.test(src);

function walk(dir: string, out: string[] = []): string[] {
    for (const name of readdirSync(dir)) {
        const full = join(dir, name);
        if (statSync(full).isDirectory()) walk(full, out);
        else if (/\.[cm]?[jt]sx?$/.test(name) && !/\.(?:test|spec|d)\./.test(name)) out.push(full);
    }
    return out;
}

function resolveModule(from: string, spec: string): string | null {
    const base = spec.startsWith('@/') ? resolve(spec.slice(2)) : spec.startsWith('.') ? resolve(dirname(from), spec) : null;
    if (!base) return null;
    const extensions = ['.tsx', '.ts', '.jsx', '.js', '.mts', '.mjs', '.cts', '.cjs'];
    for (const candidate of [base, ...extensions.map((ext) => `${base}${ext}`), ...extensions.map((ext) => join(base, `index${ext}`))]) {
        if (existsSync(candidate) && statSync(candidate).isFile()) return candidate;
    }
    return null;
}

function clientOnly(files: ReadonlyMap<string, string>, imports: ReadonlyMap<string, ReadonlySet<string>>) {
    // Un hijo sin directiva vive en el grafo cliente si todos sus importadores
    // ya están en él. Un importador server, una entrada Next, un fichero sin
    // padres o un ciclo sin prueba mantienen el guard activo.
    const client = new Set([...files].filter(([, src]) => isClient(src)).map(([file]) => file));
    let changed = true;
    while (changed) {
        changed = false;
        for (const [file, src] of files) {
            if (!file.startsWith('components/') || client.has(file) || isServer(src)) continue;
            const parents = imports.get(file);
            if (parents?.size && [...parents].every((parent) => client.has(parent))) {
                client.add(file);
                changed = true;
            }
        }
    }
    return client;
}

function localImports(src: string) {
    // Type-only edges are intentionally conservative. The TypeScript scanner
    // also sees re-exports and literal import()/require() references.
    return ts.preProcessFile(src, true, true).importedFiles.map(({ fileName }) => fileName);
}

const rel = (file: string) => (isAbsolute(file) ? relative(process.cwd(), file) : file).replaceAll('\\', '/');

// El Sankey usa el contexto i18n cliente, pero no es una frontera propia.
const financeView = 'components/plan/PersonalFinanceView.tsx';
const financeSankey = 'components/plan/PersonalFinanceSankey.tsx';
function assertFinanceSankeyBoundary(files: ReadonlyMap<string, string>, importers: ReadonlyMap<string, ReadonlySet<string>>) {
    assert.ok(isClient(files.get(financeView) ?? ''), 'PersonalFinanceView mantiene su frontera cliente');
    assert.deepEqual([...importers.get(financeSankey) ?? []].sort(), [financeView],
        'PersonalFinanceSankey solo se importa desde PersonalFinanceView');
}

describe('server components no importan funciones de módulos use client', () => {
    it('solo hereda cliente si todos los caminos tienen un límite cliente', () => {
        const client = 'components/Client.tsx';
        const child = 'components/Child.tsx';
        const grandchild = 'components/Grandchild.tsx';
        const server = 'app/page.tsx';
        const orphan = 'components/Orphan.tsx';
        const files = new Map([[client, "'use client'"], [child, ''], [grandchild, ''], [server, ''], [orphan, '']]);
        const graph = new Map([[child, new Set([client])], [grandchild, new Set([child])]]);
        assert.deepEqual([...clientOnly(files, graph)], [client, child, grandchild]);
        graph.get(grandchild)?.add(server);
        assert.deepEqual([...clientOnly(files, graph)], [client, child]);
        assert.deepEqual(localImports("export { x } from './a'; const b = import('./b'); const c = require('./c');"), ['./a', './b', './c']);
    });

    it('solo componentes (default o PascalCase) o tipos', () => {
        const files = new Map(ROOTS.flatMap((root) => walk(root)).map((file) => [rel(file), readFileSync(file, 'utf8')]));
        const importers = new Map<string, Set<string>>();
        for (const [file, src] of files) {
            for (const spec of localImports(src)) {
                const target = resolveModule(file, spec);
                if (!target) continue;
                const key = rel(target);
                if (!importers.has(key)) importers.set(key, new Set());
                importers.get(key)!.add(file);
            }
        }
        assertFinanceSankeyBoundary(files, importers);
        const clients = clientOnly(files, importers);
        const violations: string[] = [];
        for (const [file, src] of files) {
            if (!(file.startsWith('app/') || file.startsWith('components/')) || clients.has(file)) continue;
            for (const match of src.matchAll(/import\s+(?!type\b)([^;]*?)\s+from\s+['"]([^'"]+)['"]/g)) {
                const target = resolveModule(file, match[2]);
                if (!target || !isClient(readFileSync(target, 'utf8'))) continue;
                const named = /\{([^}]*)\}/.exec(match[1])?.[1] ?? '';
                for (const raw of named.split(',')) {
                    const item = raw.trim();
                    if (!item || item.startsWith('type ')) continue;
                    const name = item.split(/\s+as\s+/)[0].trim();
                    if (!/^[A-Z]/.test(name)) violations.push(`${file}: ${name} desde ${match[2]}`);
                }
            }
        }
        assert.deepEqual(violations, []);
    });
});

describe('memo-pages es módulo de servidor', () => {
    it('no es use client y parte el memo por ## ', async () => {
        const src = readFileSync('lib/research/memo-pages.ts', 'utf8');
        assert.ok(!isClient(src));
        // @ts-expect-error TS5097: extensión explícita para node --experimental-strip-types.
        const { splitMemoPages } = await import('../lib/research/memo-pages.ts');
        const pages = splitMemoPages('# Titulo\n\n## 1. Uno\ntexto\n\n## 2. Dos\notro');
        // El paginador numera las opciones; el titulo llega sin numeracion
        // propia (antes se duplicaba: "1. 1. Uno").
        assert.deepEqual(pages.map((p: { title: string }) => p.title), ['Uno', 'Dos']);
    });
});
