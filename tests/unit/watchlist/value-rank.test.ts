import { describe, expect, it } from 'vitest';
import { valueRankEvidenceParams, valueRankKey, valueRankSummary } from '@/lib/watchlist/value-rank';
import measured from '@/data-engine/app/data/value_rank_evidence.json';
import es from '@/lib/i18n/messages/es/watchlist.json';
import en from '@/lib/i18n/messages/en/watchlist.json';

describe('puesto relativo por valor justo (sustituye a infravalorada/sobrevalorada)', () => {
    it('quintil 1 es el 20 % más barato y 5 el más caro', () => {
        expect(valueRankKey({ quintile: 1, cheaper_than_pct: 92, peers: 300 })).toBe('watchlist.page.fairValue.rankQ1');
        expect(valueRankKey({ quintile: 5, cheaper_than_pct: 4, peers: 300 })).toBe('watchlist.page.fairValue.rankQ5');
        expect(valueRankKey(null)).toBeNull();
        expect(valueRankKey({ quintile: 0, cheaper_than_pct: 0, peers: 300 })).toBeNull();
    });

    it('el resumen cuenta los extremos y los comparables', () => {
        const ranks = [
            { quintile: 1, cheaper_than_pct: 90, peers: 310 },
            { quintile: 3, cheaper_than_pct: 50, peers: 310 },
            { quintile: 5, cheaper_than_pct: 10, peers: 310 },
            { quintile: 5, cheaper_than_pct: 2, peers: 310 },
            null,
        ];
        expect(valueRankSummary(ranks)).toEqual({ cheap: 1, dear: 2, peers: 310, ranked: 4 });
    });

    it('el resumen ya no dice infravaloradas ni sobrevaloradas', () => {
        expect(es.page.fairValue.summary).not.toMatch(/infravalorad|sobrevalorad/);
        expect(en.page.fairValue.summary).not.toMatch(/undervalued|overvalued/);
        // Reconciliación puesto/cobertura: valor justo en 28 de 55 y puesto
        // en 23 de 55 solo cuadran si se declaran las 5 sin puesto y por qué.
        for (const messages of [es, en]) {
            expect(messages.page.fairValue.rankScope).toContain('{ranked}');
            expect(messages.page.fairValue.rankScope).toContain('{total}');
            expect(messages.page.fairValue.summaryUnranked).toContain('{covered}');
            expect(messages.page.fairValue.summaryUnranked).toContain('{unranked}');
            expect(messages.page.fairValue.summaryUnranked).toContain('{total}');
        }
        expect(es.page.fairValue.summaryUnranked).toMatch(/no tienen puesto comparable/);
        expect(en.page.fairValue.summaryUnranked).toMatch(/no comparable rank/);
        for (const q of [1, 2, 3, 4, 5]) {
            const key = `rankQ${q}` as keyof typeof es.page.fairValue;
            expect(es.page.fairValue[key]).toBeTruthy();
            expect(en.page.fairValue[key]).toBeTruthy();
        }
    });

    it('el texto no lleva cifras de backtest fijas: las lee del artefacto medido', () => {
        // #4733 decía «+4 y +12 puntos» (medido con la banda por tamaño); con CAPM (#4729) es +0,4/+1,6.
        for (const messages of [es, en]) {
            for (const text of [messages.page.fairValue.rankTitle, messages.page.fairValue.rankEvidence]) {
                expect(text).not.toMatch(/[+−]\s?\d/);
                expect(text).not.toMatch(/\d+[.,]\d/);
                expect(text).not.toMatch(/20\d\d/);
            }
            expect(messages.page.fairValue.rankEvidence).toContain('{spreads}');
        }
    });

    it('los parámetros salen del artefacto medido (CAPM)', () => {
        const signed = (value: number) => new Intl.NumberFormat('es-ES', { minimumFractionDigits: 1, maximumFractionDigits: 1, signDisplay: 'exceptZero' }).format(value);
        const join = (parts: string[]) => new Intl.ListFormat('es', { style: 'long', type: 'conjunction' }).format(parts);
        const params = valueRankEvidenceParams(measured, signed, join);
        expect(measured.wacc_policy).toBe('capm_traceable');
        expect(params?.spreads).toBe('+0,4 (2015–2020) y +1,6 (2021–2026)');
        expect(params?.months).toBe(24);
        expect(params?.under).toBe(49);
        expect(valueRankEvidenceParams(null, signed, join)).toBeNull();
        expect(valueRankEvidenceParams({ ...measured, cheapest_vs_dearest_quintile_pts: [] }, signed, join)).toBeNull();
    });
});
