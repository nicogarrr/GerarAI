/**
 * Guard del propio check-i18n: los ficheros *.generated.ts no se escanean.
 *
 * Por qué: lib/research/openapi.generated.ts son 40k líneas / 1,3 MB de
 * tipos generados sin copy ni t(); el gate lo leía en cada pasada (claves,
 * inglés, huérfanas, legacy y texto a mano) y hasta tenía techo en el
 * baseline de texto en español. El control de abajo prueba que el mismo
 * contenido en un fichero NO generado sigue fallando: el salto es solo
 * para generados, no un agujero en el gate.
 *
 * Ejecución: node --experimental-strip-types --test scripts/check-i18n-generated-skip.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { compactEnglish } from './i18n-compact-en.mjs';

const CHECKER = resolve('scripts/check-i18n.mjs');
const ES = { ok: 'Hola', viaGen: 'Desde el mapa generado' };
const EN = { ok: 'Hello', viaGen: 'From the generated map' };
// Etiqueta en inglés + español a mano: fallos si el fichero se escanea
// como copy, ninguno si es generado. La clave viaGen solo aparece como
// literal en este fichero: si el salto tambien lo quitara de la pasada de
// claves usadas, viaGen saldria huerfana nueva y el gate fallaria igual
// (es lo que pasa con glossary-keys.generated.ts en el repo real).
const BAD = "export const k = 'demo.viaGen';\nexport const b = 'Close';\nexport const c = 'texto en español escrito a mano';\n";

function runFixture(extraFile: string): { status: number | null; out: string } {
    const root = mkdtempSync(join(tmpdir(), 'check-i18n-gen-'));
    try {
        for (const dir of ['app', 'components', 'hooks', 'lib/i18n/messages/es', 'lib/i18n/messages/en', 'scripts']) {
            mkdirSync(join(root, dir), { recursive: true });
        }
        writeFileSync(join(root, 'lib/i18n/messages/es/demo.json'), JSON.stringify(ES));
        writeFileSync(join(root, 'lib/i18n/messages/en/demo.json'), JSON.stringify(EN));
        writeFileSync(join(root, 'scripts/i18n-hardcoded-baseline.json'), '{}\n');
        // El gate exige el compacto EN fresco (#8238): se genera del fixture,
        // nunca a mano, igual que en el repo real.
        writeFileSync(join(root, 'lib/i18n/messages/en.compact.json'), compactEnglish(join(root, 'lib/i18n/messages')));
        writeFileSync(join(root, 'app/page.tsx'), "export const p = t('demo.ok');\n");
        writeFileSync(join(root, extraFile), BAD);
        const r = spawnSync(process.execPath, [CHECKER], { cwd: root, encoding: 'utf8' });
        return { status: r.status, out: `${r.stdout}\n${r.stderr}` };
    } finally {
        rmSync(root, { recursive: true, force: true });
    }
}

describe('check-i18n: ficheros generados fuera del escaneo', () => {
    it('un *.generated.ts con inglés y español a mano NO hunde el gate, y su literal marca la clave como usada', () => {
        const r = runFixture('lib/api.generated.ts');
        assert.equal(r.status, 0, r.out);
        assert.match(r.out, /i18n ok:/);
    });

    it('control: el mismo contenido sin .generated sigue fallando', () => {
        const r = runFixture('lib/api.ts');
        assert.notEqual(r.status, 0, r.out);
        assert.match(r.out, /Close|escrito a mano/);
    });
});
