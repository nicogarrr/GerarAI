import { readFileSync } from 'node:fs';
import path from 'node:path';

import { describe, expect, it } from 'vitest';

// Orden de Nicolás (2026-12-12): fuera el texto pequeño que no sirve para
// nada en Inicio y Descubrir. Lo que queda se lee: cuerpo >= 14 px
// (text-sm), sin kickers decorativos ni microcopy duplicada. Este guard
// fija el suelo para que el texto de 12 px no vuelva por la puerta de
// atrás en estas dos pantallas (la tira de Mercado de Inicio es de otro
// frente y no entra aquí).
const FILES = [
    'app/(root)/discover/page.tsx',
    'components/PersonalizedOverview.tsx',
    'components/discover/DiscoverIdeasBlock.tsx',
    'components/discover/DiscoverMarketBlock.tsx',
    'components/discover/DiscoverRecommendations.tsx',
    'components/discover/DiscoverWeekBlock.tsx',
] as const;

const REMOVED_MICROCOPY = [
    'discover.kicker',
    'discover.ideas.explain',
    'discover.ideas.followHint',
    'home.overview.kicker',
    'home.changes.subtitle',
    'home.steps.subtitle',
    'home.portfolio.weightsNote',
    'home.fair.inferred',
] as const;

describe('diseño Inicio + Descubrir: sin texto pequeño inútil', () => {
    it.each(FILES)('%s no usa texto por debajo de 14 px', (file) => {
        const source = readFileSync(path.join(process.cwd(), file), 'utf8');
        expect(source).not.toMatch(/\btext-xs\b/);
        expect(source).not.toMatch(/text-\[(?:10|11|12|13)px\]/);
    });

    it('la microcopy retirada no vuelve a pintarse', () => {
        const all = FILES.map((file) => readFileSync(path.join(process.cwd(), file), 'utf8')).join('\n');
        for (const key of REMOVED_MICROCOPY) {
            expect(all).not.toContain(`'${key}'`);
        }
    });
});
