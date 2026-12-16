import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

import { FALLBACK as CHART_TOKEN_BASE } from '@/lib/charts/chart-colors';
import { NODE_TYPE_COLORS } from '@/lib/knowledge-graph/graph-model';

import { contrastRatio } from './contrast-helpers';
import { themeTokens } from './legible-text-guard';

// Contraste WCAG AA (4,5:1, texto pequeno) en la base de conocimiento.
// Auditoria: etiquetas grises pequenas e insignia morada por debajo de AA.
// - Las etiquetas de la biblioteca/grafo iban a text-xs (13 px) en
//   text-gray-500; suben a text-sm en text-gray-400 (tokens reales del
//   tema: gray-400=#d4d4d8, >10:1 sobre surface-1/2).
// - El morado de «principio» en el grafo era #8b5cf6: como texto (cifra por
//   tipo sobre la tarjeta Stat, surface-1) daba 4,49:1 y sobre surface-2
//   4,18:1. Ahora violet-300 (#c4b5fd), >9:1.
// - Insignias moradas de watchlist (resultados proximos, purple-300/90) y
//   cuellos (actividad insider, violet-300) suben a purple-200/violet-200
//   sin opacidad. Sin amarillo en ningun caso.

const KNOWLEDGE_FILES = [
    'app/(root)/knowledge/page.tsx',
    'app/(root)/knowledge-graph/page.tsx',
    ...readdirSync('components/knowledge')
        .filter((name) => name.endsWith('.tsx'))
        .map((name) => join('components/knowledge', name)),
];

describe('base de conocimiento: contraste AA', () => {
    it('ninguna etiqueta de biblioteca/grafo queda en text-xs + text-gray-500', () => {
        const offenders: string[] = [];
        for (const file of KNOWLEDGE_FILES) {
            const src = readFileSync(file, 'utf8');
            for (const match of src.matchAll(/className="([^"]*)"/g)) {
                const classes = match[1].split(/\s+/);
                if (classes.includes('text-xs') && classes.includes('text-gray-500')) {
                    offenders.push(`${file}: ${match[1]}`);
                }
            }
        }
        expect(offenders).toEqual([]);
    });

    it('la tinta de etiqueta (gray-400 real) supera 4,5:1 en surface-1 y surface-2', () => {
        const css = themeTokens();
        for (const bg of ['surface-1', 'surface-2']) {
            expect(contrastRatio(css['gray-400'], css[bg]), `gray-400 sobre ${bg}`).toBeGreaterThanOrEqual(4.5);
        }
        // DocumentFreshness (la linea «0 de 998 fragmentos buscables») usa esa tinta a text-sm.
        const src = readFileSync('components/knowledge/DocumentFreshness.tsx', 'utf8');
        expect(src).toContain('text-sm text-gray-400');
        expect(src).not.toContain('text-xs');
    });

    it('todos los colores de tipo del grafo (incl. el morado) superan 4,5:1 como texto', () => {
        // Los tipos son claves de token (chart-colors): se mide la base
        // documentada del token, que es lo que cae si el CSS no resuelve.
        const css = themeTokens();
        for (const [type, key] of Object.entries(NODE_TYPE_COLORS)) {
            const hex = CHART_TOKEN_BASE[key];
            for (const bg of ['surface-1', 'surface-2']) {
                expect(contrastRatio(hex, css[bg]), `${type} ${hex} sobre ${bg}`).toBeGreaterThanOrEqual(4.5);
            }
        }
        expect(CHART_TOKEN_BASE[NODE_TYPE_COLORS.principle]).toBe('#c4b5fd');
    });

    it('las insignias moradas usan tinta 200 sin opacidad y superan 4,5:1', () => {
        const css = themeTokens();
        // Hex de la escala Tailwind por defecto (purple-200/violet-200):
        // el tema solo redefine purple-500, no estos tonos.
        for (const hex of ['#e9d5ff', '#ddd6fe']) {
            expect(contrastRatio(hex, css['surface-2'])).toBeGreaterThanOrEqual(4.5);
        }
        const watchlist = readFileSync('app/(root)/watchlist/page.tsx', 'utf8');
        expect(watchlist).toContain('text-purple-200');
        expect(watchlist).not.toContain('text-purple-300/90');
        const cuellos = readFileSync('app/(root)/cuellos/page.tsx', 'utf8');
        expect(cuellos).toContain('text-violet-200');
        expect(cuellos).not.toContain('text-violet-300');
    });
});
