/**
 * Guard del propio check-i18n: el ratchet de español escrito a mano no
 * cuenta logs de console.*, trozos de código capturados por la heurística
 * de literales ni el correo interno de soporte en inglés.
 *
 * Por qué: en main 7585c067 el gate marcaba como copy de interfaz
 * `console.error('RankingStream error:', e)` (app/(root)/recomendaciones),
 * un trozo de código entre dos backticks sin pareja
 * (lib/diferenciadores/cartera.ts, con `&&`), una anotación de tipo
 * (`error: string`, lib/research/community-thesis-input.ts) y el cuerpo
 * en inglés del correo al buzón de soporte (lib/support/feedback.ts,
 * marcado por la palabra inglesa "no"). Cada caso lleva su control
 * negativo: el mismo texto como copy real sigue fallando.
 *
 * Ejecución: node --experimental-strip-types --test scripts/check-i18n-hardcoded-false-positives.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { compactEnglish } from './i18n-compact-en.mjs';

const CHECKER = resolve('scripts/check-i18n.mjs');

const ES = { ok: 'Hola' };
const EN = { ok: 'Hello' };

function runFixture(files: Record<string, string>): { status: number | null; out: string } {
    const root = mkdtempSync(join(tmpdir(), 'check-i18n-fp-'));
    try {
        for (const dir of ['app', 'components', 'hooks', 'lib/i18n/messages/es', 'lib/i18n/messages/en', 'scripts']) {
            mkdirSync(join(root, dir), { recursive: true });
        }
        writeFileSync(join(root, 'lib/i18n/messages/es/demo.json'), JSON.stringify(ES));
        writeFileSync(join(root, 'lib/i18n/messages/en/demo.json'), JSON.stringify(EN));
        writeFileSync(join(root, 'scripts/i18n-hardcoded-baseline.json'), '{}\n');
        writeFileSync(join(root, 'lib/i18n/messages/en.compact.json'), compactEnglish(join(root, 'lib/i18n/messages')));
        for (const [name, content] of Object.entries(files)) {
            mkdirSync(join(root, dirname(name)), { recursive: true });
            writeFileSync(join(root, name), content);
        }
        const r = spawnSync(process.execPath, [CHECKER], { cwd: root, encoding: 'utf8' });
        return { status: r.status, out: `${r.stdout}\n${r.stderr}` };
    } finally {
        rmSync(root, { recursive: true, force: true });
    }
}

const OK_USE = "export const a = t('demo.ok');\n";

describe('check-i18n: logs de console.* no son copy de interfaz', () => {
    it('console.error con texto en español no cuenta contra el techo', () => {
        const r = runFixture({
            'app/page.tsx': `${OK_USE}export const f = (e: unknown) => console.error('Error de la carga de datos:', e);\n`,
        });
        assert.equal(r.status, 0, r.out);
    });

    it('el mismo texto como constante pintable sí falla', () => {
        const r = runFixture({
            'app/page.tsx': `${OK_USE}export const aviso = 'Error de la carga de datos:';\n`,
        });
        assert.notEqual(r.status, 0, r.out);
        assert.match(r.out, /app\/page\.tsx: 1 trozos/);
    });
});

describe('check-i18n: código capturado por la heurística no es copy', () => {
    it('un trozo con && o anotación de tipo no cuenta', () => {
        const r = runFixture({
            'lib/codigo.ts': `${OK_USE}export const s = 'm.fecha.startsWith(mes) && Number.isFinite(m.importe) de la casa';\nexport const u = 'error: string de la casa';\n`,
        });
        assert.equal(r.status, 0, r.out);
    });

    it('sin esas marcas de código, el texto en español sí falla', () => {
        const r = runFixture({
            'lib/codigo.ts': `${OK_USE}export const s = 'texto de la casa';\n`,
        });
        assert.notEqual(r.status, 0, r.out);
        assert.match(r.out, /lib\/codigo\.ts: 1 trozos/);
    });
});

describe('check-i18n: correo interno de soporte en inglés', () => {
    const BODY = "export const body = (email: string) => `User: ${email} (no session)`;\n";
    it('lib/support/feedback.ts está exento con motivo', () => {
        const r = runFixture({ 'lib/support/feedback.ts': `${OK_USE}${BODY}` });
        assert.equal(r.status, 0, r.out);
    });

    it('el mismo cuerpo en otro módulo sí falla', () => {
        const r = runFixture({ 'lib/otro-correo.ts': `${OK_USE}${BODY}` });
        assert.notEqual(r.status, 0, r.out);
        assert.match(r.out, /lib\/otro-correo\.ts: 1 trozos/);
    });
});
