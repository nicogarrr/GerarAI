import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

// A16 accesibilidad (H7 de A15): ningún campo puede apagar el anillo global
// de foco con `focus:outline-none` dejando solo un cambio de borde de 1px.
// El patrón de la app (components/ui/input.tsx) es anillo de 2px al
// focus-visible; los campos artesanales deben usar el mismo.

function tsxFiles(dir: string): string[] {
    return readdirSync(dir).flatMap((name) => {
        const path = join(dir, name);
        if (path.includes('liquid-glass')) return [];
        return statSync(path).isDirectory() ? tsxFiles(path) : path.endsWith('.tsx') ? [path] : [];
    });
}

describe('A16: anillo de foco en campos artesanales', () => {
    it('ningún .tsx de app/ ni components/ usa focus:outline-none sin anillo', () => {
        // focus:outline-none solo se tolera en destinos de foco programático
        // (tabIndex={-1}: títulos/contenedores que reciben el foco por código,
        // no controles). En un campo apaga el anillo y es regresión.
        const offenders = [...tsxFiles('app'), ...tsxFiles('components')].flatMap((path) =>
            readFileSync(path, 'utf8')
                .split('\n')
                .filter((line) => line.includes('focus:outline-none') && !line.includes('tabIndex={-1}'))
                .map((line) => `${path}: ${line.trim().slice(0, 120)}`),
        );
        expect(offenders).toEqual([]);
    });

    it('los 12 campos de A15 H7 llevan el anillo focus-visible de Input', () => {
        const files = [
            'app/(root)/knowledge/page.tsx',
            'app/(root)/research/page.tsx',
            'components/proPicks/DcaBacktestPanel.tsx',
            'components/research/ThesisCommunityCard.tsx',
            'components/settings/UsernameForm.tsx',
        ];
        const rings = files.reduce(
            (total, path) => total + (readFileSync(path, 'utf8').match(/focus-visible:ring-2 focus-visible:ring-ring/g) ?? []).length,
            0,
        );
        expect(rings).toBeGreaterThanOrEqual(12);
    });
});
