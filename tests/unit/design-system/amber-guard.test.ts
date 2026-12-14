/**
 * Amarillo fuera de todas las pantallas (orden de Nicolás, 2026-12-14):
 * nada de avisos amarillos protagonistas. Un aviso no accionable es una
 * línea discreta en gris con el detalle tras la viñeta (i); solo un aviso
 * realmente accionable y urgente puede destacar, y compacto con acción.
 *
 * Este guard impide reintroducir el patrón:
 *  - ninguna clase amber-* / yellow-* en app, components ni lib;
 *  - ningún hex amarillo de aviso/gráfico en esas superficies;
 *  - el token warn y la escala amber/yellow de globals.css quedan neutros,
 *    como red de seguridad si una clase se cuela por otra vía;
 *  - Impuestos mantiene su aviso legal tras la (i) (FiscalNotice/InfoTip),
 *    sin bloque explicativo fijo en la vista.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

const ROOT = join(__dirname, '..', '..', '..');

function sourceFiles(dir: string): string[] {
    const out: string[] = [];
    for (const entry of readdirSync(dir)) {
        if (entry === 'node_modules' || entry.startsWith('.')) continue;
        const full = join(dir, entry);
        if (statSync(full).isDirectory()) out.push(...sourceFiles(full));
        else if (/\.(tsx|ts)$/.test(entry)) out.push(full);
    }
    return out;
}

const AMBER_CLASS = /\b(?:text|bg|border|fill|stroke|ring|accent|from|to|via|decoration|outline|divide|placeholder|caret|shadow)-(?:amber|yellow)-\d{2,3}\b/;
const AMBER_HEX = /#(?:f59e0b|fbbf24|fcd34d|fde68a|fef3c7|eab308|facc15|d97706|b45309|92400e|78350f|451a03)\b/i;

describe('amarillo fuera de todas las pantallas', () => {
    it.each(['app', 'components', 'lib'])('%s: sin clases amber/yellow ni hex amarillos', (dir) => {
        const offenders: string[] = [];
        for (const file of sourceFiles(join(ROOT, dir))) {
            const content = readFileSync(file, 'utf8');
            if (AMBER_CLASS.test(content) || AMBER_HEX.test(content)) {
                offenders.push(file.slice(ROOT.length + 1));
            }
        }
        expect(offenders).toEqual([]);
    });

    it('globals: warn y la escala amber/yellow son neutros', () => {
        const css = readFileSync(join(ROOT, 'app/globals.css'), 'utf8');
        expect(css).toContain('--color-warn: #a1a1aa;');
        expect(css).toContain('--color-amber-300: #d4d4d8;');
        expect(css).toContain('--color-yellow-400: #a1a1aa;');
        expect(css).not.toMatch(AMBER_HEX);
    });

    it('Impuestos: el aviso legal vive tras la (i), sin bloque fijo', () => {
        const notice = readFileSync(join(ROOT, 'components/taxes/FiscalNotice.tsx'), 'utf8');
        expect(notice).toContain('InfoTip');
        expect(notice).not.toMatch(AMBER_CLASS);
        const view = readFileSync(join(ROOT, 'app/(root)/taxes/page.tsx'), 'utf8');
        expect(view).toContain('FiscalNotice');
        expect(view).not.toMatch(AMBER_CLASS);
    });
});
