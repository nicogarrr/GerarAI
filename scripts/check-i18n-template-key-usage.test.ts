/**
 * Guard del propio check-i18n: el ratchet de huérfanas solo cuenta una clave
 * dinámica cuando la plantilla es el argumento real de t(), y app/api/ y
 * lib/better-auth/ tienen techo por fichero en vez de exclusión de directorio.
 *
 * Por qué: el escaneo de plantillas aceptaba cualquier backtick con forma de
 * clave en el texto bruto. Un comentario con `t(`demo.a.${x}`)` (o una
 * plantilla que nunca se pasa a t()) marcaba la clave como usada y una
 * huérfana real pasaba el gate (fixture sintético del auditor, 2026-12-15).
 * Y la exclusión de directorio dejaba entrar copy visible nueva sin techo.
 *
 * Ejecución: node --experimental-strip-types --test scripts/check-i18n-template-key-usage.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { compactEnglish } from './i18n-compact-en.mjs';

const CHECKER = resolve('scripts/check-i18n.mjs');

const ES = { ok: 'Hola', slots: { alpha: { nombre: 'Alfa' } } };
const EN = { ok: 'Hello', slots: { alpha: { nombre: 'Alpha' } } };

function runFixture(files: Record<string, string>, baseline: Record<string, number> = {}): { status: number | null; out: string } {
    const root = mkdtempSync(join(tmpdir(), 'check-i18n-tpl-'));
    try {
        for (const dir of ['app/api/demo', 'components', 'hooks', 'lib/i18n/messages/es', 'lib/i18n/messages/en', 'scripts']) {
            mkdirSync(join(root, dir), { recursive: true });
        }
        writeFileSync(join(root, 'lib/i18n/messages/es/demo.json'), JSON.stringify(ES));
        writeFileSync(join(root, 'lib/i18n/messages/en/demo.json'), JSON.stringify(EN));
        writeFileSync(join(root, 'scripts/i18n-hardcoded-baseline.json'), `${JSON.stringify(baseline)}\n`);
        writeFileSync(join(root, 'lib/i18n/messages/en.compact.json'), compactEnglish(join(root, 'lib/i18n/messages')));
        for (const [name, content] of Object.entries(files)) writeFileSync(join(root, name), content);
        const r = spawnSync(process.execPath, [CHECKER], { cwd: root, encoding: 'utf8' });
        return { status: r.status, out: `${r.stdout}\n${r.stderr}` };
    } finally {
        rmSync(root, { recursive: true, force: true });
    }
}

const OK_USE = "export const a = t('demo.ok');\n";

describe('check-i18n: plantillas dinámicas solo cuentan dentro de t()', () => {
    it('un comentario con una plantilla con forma de clave NO marca la clave como usada', () => {
        const r = runFixture({ 'app/page.tsx': `${OK_USE}// Antes: t(\`demo.slots.\${modo}.nombre\`)\n` });
        assert.notEqual(r.status, 0, r.out);
        assert.match(r.out, /sin uso NUEVA[\s\S]*demo\.slots\.alpha\.nombre/);
    });

    it('una plantilla que nunca llega a t() tampoco marca la clave como usada', () => {
        const r = runFixture({ 'app/page.tsx': `${OK_USE}const etiqueta = \`demo.slots.\${modo}.nombre\`;\nexport const b = etiqueta;\n` });
        assert.notEqual(r.status, 0, r.out);
        assert.match(r.out, /sin uso NUEVA[\s\S]*demo\.slots\.alpha\.nombre/);
    });

    it('t(`demo.slots.${modo}.nombre`) real sí marca la clave como usada', () => {
        const r = runFixture({ 'app/page.tsx': `${OK_USE}export const c = t(\`demo.slots.\${modo}.nombre\`);\n` });
        assert.equal(r.status, 0, r.out);
        assert.match(r.out, /i18n ok:/);
    });
});

describe('check-i18n: app/api/ y lib/better-auth/ con techo por fichero, sin exclusión de directorio', () => {
    const OK_PAGE = `${OK_USE}export const c = t(\`demo.slots.\${modo}.nombre\`);\n`;
const API_FILE = "export const r = () => Response.json({ error: 'Ruta de API no encontrada.' });\n";
    it('un route handler nuevo con español escrito a mano y sin techo falla', () => {
        const r = runFixture({ 'app/page.tsx': OK_PAGE, 'app/api/demo/route.ts': API_FILE });
        assert.notEqual(r.status, 0, r.out);
        assert.match(r.out, /app\/api\/demo\/route\.ts: 1 trozos/);
    });

    it('el mismo route handler con su techo en baseline pasa', () => {
        const r = runFixture({ 'app/page.tsx': OK_PAGE, 'app/api/demo/route.ts': API_FILE }, { 'app/api/demo/route.ts': 1 });
        assert.equal(r.status, 0, r.out);
        assert.match(r.out, /i18n ok:/);
    });
});
