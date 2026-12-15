// @vitest-environment node
/**
 * Auditoría 4f486e06 del buscador universal: duplicados (misma empresa o
 * misma sección/destino), relevancia de Tesis/Diario/Notas, y recientes sin
 * title-case que rompa el ticker dentro del nombre.
 */
import { describe, expect, it } from 'vitest';

import {
    mergeNavGroups,
    navExactMatch,
    navItemMatchesSearch,
    orderNavGroupsExactFirst,
} from '@/lib/search/nav-search';
import { dedupeStocksBySymbol } from '@/lib/search/rank-search-results';
import { restoreTickerCaseInName } from '@/lib/search/recent-stocks';

const item = (href: string) => ({ item: { href } });

describe('duplicados de sección/destino', () => {
    it('el mismo href no sale en dos secciones ni dos veces en una', () => {
        const merged = mergeNavGroups([
            { sectionTitle: 'Análisis', items: [item('/knowledge'), item('/knowledge'), item('/research')] },
            { sectionTitle: 'Principal', items: [item('/knowledge'), item('/inicio')] },
            { sectionTitle: 'principal', items: [item('/comunidad')] },
        ]);
        expect(merged.map((g) => g.sectionTitle)).toEqual(['Análisis', 'Principal']);
        expect(merged[0].items.map(({ item: i }) => i.href)).toEqual(['/knowledge', '/research']);
        expect(merged[1].items.map(({ item: i }) => i.href)).toEqual(['/inicio', '/comunidad']);
    });

    it('un grupo que queda vacío tras deduplicar desaparece', () => {
        const merged = mergeNavGroups([
            { sectionTitle: 'Principal', items: [item('/inicio')] },
            { sectionTitle: 'Sistema', items: [item('/inicio')] },
        ]);
        expect(merged.map((g) => g.sectionTitle)).toEqual(['Principal']);
    });
});

describe('relevancia Tesis/Diario/Notas', () => {
    it('«notas» casa exacto con el alias Nota personal (plural) y «diarios» con Diario', () => {
        expect(navExactMatch(['Biblioteca', 'Tesis', 'Nota personal'], 'notas')).toBe(true);
        expect(navExactMatch(['Biblioteca', 'Tesis', 'Nota personal'], 'tesis')).toBe(true);
        expect(navExactMatch(['Laboratorio', 'Diario de decisiones e historial verificable'], 'diarios')).toBe(true);
        expect(navItemMatchesSearch(['Biblioteca', 'Nota personal'], 'notas')).toBe(true);
        expect(navExactMatch(['Library', 'Thesis', 'Personal note'], 'notes')).toBe(true);
    });

    it('el grupo y el destino exactos abren la lista de rutas', () => {
        const groups = [
            { sectionTitle: 'Señales', items: [item('/watchlist'), item('/alerts')] },
            { sectionTitle: 'Análisis', items: [item('/research'), item('/knowledge')] },
        ];
        const ordered = orderNavGroupsExactFirst(groups, '/knowledge');
        expect(ordered.map((g) => g.sectionTitle)).toEqual(['Análisis', 'Señales']);
        expect(ordered[0].items.map(({ item: i }) => i.href)).toEqual(['/knowledge', '/research']);
        expect(orderNavGroupsExactFirst(groups, undefined)).toEqual(groups);
    });
});

describe('duplicados de empresa', () => {
    it('una fila por símbolo, sin importar capitalización; sin símbolo fuera', () => {
        const rows = [
            { symbol: 'AAPL', name: 'Apple Inc' },
            { symbol: 'aapl', name: 'Apple Inc (duplicada)' },
            { symbol: ' MSFT ', name: 'Microsoft Corp' },
            { symbol: '', name: 'Sin símbolo' },
        ];
        expect(dedupeStocksBySymbol(rows).map((r) => r.name)).toEqual(['Apple Inc', 'Microsoft Corp']);
    });
});

describe('recientes: el title-case no rompe el ticker', () => {
    it('restaura el ticker dentro del nombre formateado', () => {
        expect(restoreTickerCaseInName('Aapl Inc', 'AAPL')).toBe('AAPL Inc');
        expect(restoreTickerCaseInName('Nvda Corporation', 'NVDA')).toBe('NVDA Corporation');
        expect(restoreTickerCaseInName('Itx.mc Holdings', 'ITX.MC')).toBe('ITX.MC Holdings');
        expect(restoreTickerCaseInName('aapl', 'AAPL')).toBe('AAPL');
    });

    it('no toca palabras que solo contienen el ticker', () => {
        expect(restoreTickerCaseInName('Sanofi', 'SAN')).toBe('Sanofi');
        expect(restoreTickerCaseInName('Banco Santander', 'SAN')).toBe('Banco Santander');
    });
});
