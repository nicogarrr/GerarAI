import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

import { contrastRatio } from './contrast-helpers';
import { themeTokens } from './legible-text-guard';

// A24-2 contraste: el P1 «text-xs text-gray-500 ~3,9:1» era falso con los
// tokens reales (gray-500=#a1a1aa -> 7,4:1 sobre surface-1, AA y AAA).
// Lo que SI fallaba: slate-500 (#64748b, 4,0:1) en el descargo del
// Cerebro y texto informativo a 11px. Este guard fija ambas cosas.
const read = (path: string) => readFileSync(path, 'utf8');

describe('A24-2: contraste AA con tokens reales', () => {
    it('gray-500 real cumple AA sobre todas las superficies', () => {
        const css = themeTokens();
        for (const bg of ['surface-0', 'surface-1', 'surface-2']) {
            expect(contrastRatio(css['gray-500'], css[bg]), bg).toBeGreaterThanOrEqual(4.5);
        }
        // El que fallaba, para que no vuelva como tinta de lectura:
        expect(contrastRatio('#64748b', css['surface-1'])).toBeLessThan(4.5);
    });

    it('sin slate-500 ni 11px en las superficies corregidas', () => {
        for (const path of [
            'components/brain/GlobalBrainPanel.tsx',
            'components/layout/BottomNav.tsx',
            'components/research/CompanyNovelties.tsx',
            'components/research/PriceEventsPanel.tsx',
            'components/research/TechnicalSignalsCard.tsx',
        ]) {
            const src = read(path);
            expect(src, path).not.toContain('text-slate-500');
            expect(src, path).not.toContain('text-[11px]');
        }
    });
});
