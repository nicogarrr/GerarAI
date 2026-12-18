/**
 * Compatibilidad @ui-sdk 0.1.0-beta.24 (subida desde beta.13).
 *
 * `@ui-sdk/react` exige `@ui-sdk/core` de su misma linea beta como peer,
 * asi que core y react suben siempre juntos: este guard fija la pareja en
 * package.json y en el lockfile, y comprueba que cada import de
 * components/liquid-glass sigue existiendo (subpath y named export) en el
 * paquete instalado. Si una beta futura elimina o renombra un export, este
 * test lo caza antes de que lo haga el typecheck de toda la app.
 */
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

const ROOT = join(__dirname, '..', '..', '..');
const VERSION = '0.1.0-beta.24';

interface LockEntry {
    version?: string;
    peerDependencies?: Record<string, string>;
}

const readJson = <T>(path: string): T =>
    JSON.parse(readFileSync(join(ROOT, path), 'utf8')) as T;

const tsxFiles = (dir: string): string[] =>
    readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
        const path = join(dir, entry.name);
        if (entry.isDirectory()) return tsxFiles(path);
        return entry.name.endsWith('.tsx') ? [path] : [];
    });

describe('@ui-sdk beta.24: pareja core/react y exports usados', () => {
    it('package.json y package-lock.json fijan core y react en beta.24', () => {
        const pkg = readJson<{ dependencies: Record<string, string> }>('package.json');
        expect(pkg.dependencies['@ui-sdk/core']).toBe(`^${VERSION}`);
        expect(pkg.dependencies['@ui-sdk/react']).toBe(`^${VERSION}`);

        const lock = readJson<{ packages: Record<string, LockEntry> }>('package-lock.json');
        expect(lock.packages['node_modules/@ui-sdk/core']?.version).toBe(VERSION);
        const react = lock.packages['node_modules/@ui-sdk/react'];
        expect(react?.version).toBe(VERSION);
        expect(react?.peerDependencies?.['@ui-sdk/core']).toBe(`^${VERSION}`);
    });

    it('cada import de liquid-glass existe en el @ui-sdk/react instalado', () => {
        const installed = readJson<{ version: string; exports: Record<string, unknown> }>(
            'node_modules/@ui-sdk/react/package.json',
        );
        expect(installed.version).toBe(VERSION);

        const files = tsxFiles(join(ROOT, 'components', 'liquid-glass'));
        expect(files.length).toBeGreaterThan(0);

        let imports = 0;
        for (const file of files) {
            const source = readFileSync(file, 'utf8');
            const pattern =
                /(?:import|export)\s+(?:type\s+)?\{([^}]+)\}\s+from\s+'@ui-sdk\/react\/([\w-]+)'/g;
            for (const match of source.matchAll(pattern)) {
                const [, names, subpath] = match;
                expect(
                    installed.exports[`./${subpath}`],
                    `${file}: subpath @ui-sdk/react/${subpath}`,
                ).toBeDefined();
                const types = readFileSync(
                    join(ROOT, 'node_modules', '@ui-sdk', 'react', 'dist', `${subpath}.d.ts`),
                    'utf8',
                );
                for (const raw of names.split(',')) {
                    const name = raw.trim().replace(/^type\s+/, '').split(/\s+as\s+/)[0].trim();
                    if (!name) continue;
                    imports += 1;
                    expect(
                        new RegExp(`\\b${name}\\b`).test(types),
                        `${file}: ${name} en @ui-sdk/react/${subpath}`,
                    ).toBe(true);
                }
            }
        }
        // Hoy son decenas de named imports en 16 ficheros; si esto cae a
        // cero, el guard dejo de mirar donde debe.
        expect(imports).toBeGreaterThan(40);
    });
});
