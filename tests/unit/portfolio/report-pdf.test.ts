// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { buildPortfolioReportMarkdown } from '@/lib/portfolio/report-markdown';
import { buildMemoPdf } from '@/lib/thesis/memo-pdf';

describe('informe de cartera: PDF real', () => {
    it('se maqueta como PDF válido con título, también con muchas posiciones (varias páginas)', async () => {
        const holdings = Array.from({ length: 120 }, (_, i) => ({
            symbol: `T${i}`, quantity: 1, avgPrice: 10, currentPrice: 11, valuationHold: null, value: 11, cost: 10, gain: 1, gainPercent: 10,
            nativeCurrency: 'USD', baseCurrency: 'EUR', fxMissing: false, nativeGain: 1, nativeCost: 10, valueMissing: false,
            firstBuyDate: null, holdingDays: null, fiscalBucket: null,
        }));
        const md = buildPortfolioReportMarkdown({
            totalValue: 1320, totalCost: 1200, totalGain: 120, totalGainPercent: 10, holdings, equityValue: 1320, cash: 0,
            baseCurrency: 'EUR', status: 'ok', missingFx: [], valuationHold: [],
        } as never, null, new Date('2026-12-05T12:00:00Z'));
        const pdf = await buildMemoPdf(md);
        const raw = pdf.toString('latin1');
        expect(raw.startsWith('%PDF-')).toBe(true);
        expect(raw).toContain('%%EOF');
        expect(raw).toContain('/Title');
        expect((raw.match(/\/Type \/Page(?!s)\b/g) ?? []).length).toBeGreaterThan(1);
    });
});
