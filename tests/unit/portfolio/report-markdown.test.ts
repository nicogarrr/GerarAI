import { describe, expect, it } from 'vitest';
import { buildPortfolioReportMarkdown } from '@/lib/portfolio/report-markdown';
import type { PortfolioHolding, PortfolioSummary, PortfolioTearsheet } from '@/lib/actions/portfolio.actions';

const holding = (over: Partial<PortfolioHolding> = {}): PortfolioHolding => ({
    symbol: 'AAPL', quantity: 10, avgPrice: 100, currentPrice: 150, valuationHold: null, value: 1500, cost: 1000, gain: 500, gainPercent: 50,
    nativeCurrency: 'USD', baseCurrency: 'EUR', fxMissing: false, nativeGain: 500, nativeCost: 1000, valueMissing: false,
    firstBuyDate: null, holdingDays: null, fiscalBucket: null, ...over,
});
const summary = (over: Partial<PortfolioSummary> = {}): PortfolioSummary => ({
    totalValue: 2500, totalCost: 1000, totalGain: 500, totalGainPercent: 50, totalsExcluded: 0, holdings: [holding()],
    equityValue: 1500, cash: 1000, baseCurrency: 'EUR', status: 'ok', missingFx: [], valuationHold: [], ...over,
});
const tearsheet = (n: number): PortfolioTearsheet => ({
    status: 'ok', exposure: null, qualification: null, trace: {} as never,
    metrics: { status: 'ok', n_observations: n, periods_per_year: 252, best_day: 0.02, worst_day: -0.03, cumulative_return: 0.1234, sharpe: 1.5, sortino: 2, max_drawdown: -0.0876, win_rate: 0.55 },
});
const at = new Date('2026-12-05T12:00:00Z');
const build = (s = summary(), t: PortfolioTearsheet | null = null) => buildPortfolioReportMarkdown(s, t, at);

describe('informe de cartera (markdown)', () => {
    it('muestra las cifras reales del resumen y la fecha de generación', () => {
        const md = build();
        expect(md).toContain('# Informe de cartera');
        expect(md).toContain('5 de diciembre de 2026');
        expect(md).toMatch(/Valor total \| 2\.500,00\s?€/);
        expect(md).toMatch(/Caja \| 1\.000,00\s?€/);
        expect(md).toMatch(/Rentabilidad \| \+50,00\s?%/);
        const cells = md.split('\n').find((l) => l.startsWith('| AAPL'))!.split('|').map((c) => c.trim());
        expect(cells.slice(3, 6)).toEqual(['100,00', '150,00', 'USD']);
        expect(cells[6]).toMatch(/^1\.500,00\s?€$/);
        expect(cells[7]).toMatch(/^500,00\s?€$/);
        expect(cells[8]).toMatch(/^\+50,00\s?%$/);
    });
    it('con posiciones pero ninguna con coste valorado, la rentabilidad es N/D (no 0 %)', () => {
        const md = build(summary({ totalCost: null, totalGain: null, totalGainPercent: null, totalsExcluded: 1 }));
        expect(md).toMatch(/Rentabilidad \| N\/D/);
        expect(md).toMatch(/Ganancia\/pérdida \| N\/D/);
    });
    it('G/P es N/D si el coste es 0 aunque el % sea finito (condición cost > 0 aislada)', () => {
        const md = build(summary({ holdings: [holding({ cost: 0, gain: 500, gainPercent: 50 })] }));
        const cells = md.split('\n').find((l) => l.startsWith('| AAPL'))!.split('|').map((c) => c.trim());
        expect(cells.slice(7, 9)).toEqual(['N/D', 'N/D']);
    });
    it('G/P es N/D si el % no es finito aunque el coste sea > 0 (condición isFinite aislada)', () => {
        for (const bad of [Number.NaN, Number.POSITIVE_INFINITY]) {
            const md = build(summary({ holdings: [holding({ cost: 1000, gain: 500, gainPercent: bad })] }));
            const cells = md.split('\n').find((l) => l.startsWith('| AAPL'))!.split('|').map((c) => c.trim());
            expect(cells.slice(7, 9)).toEqual(['N/D', 'N/D']);
        }
    });
    it('un tearsheet que no está ok no se usa aunque traiga métricas', () => {
        const t = { ...tearsheet(60), status: 'insufficient_data' as const };
        const md = build(summary(), t);
        expect(md).toContain('Historial insuficiente');
        expect(md).not.toContain('Sharpe |');
    });
    it('una posición sin cotización muestra N/D, nunca un precio o G/P inventados, y dice por qué', () => {
        const md = build(summary({ holdings: [holding({ currentPrice: null, quoteMissing: true, gain: null, gainPercent: null, value: null, valueMissing: true })] }));
        const row = md.split('\n').find((l) => l.startsWith('| AAPL'))!;
        expect(row.split('|').map((c) => c.trim()).slice(4, 5)).toEqual(['N/D']);
        expect(row.split('|').map((c) => c.trim()).slice(6, 9)).toEqual(['N/D', 'N/D', 'N/D']);
        expect(row).toContain('Sin cotización actual');
    });
    it('coste medio ausente (null) es N/D en el PDF, nunca 0,00', () => {
        const md = build(summary({ holdings: [holding({ avgPrice: null, cost: null, gain: null, gainPercent: null })] }));
        const cells = md.split('\n').find((l) => l.startsWith('| AAPL'))!.split('|').map((c) => c.trim());
        expect(cells[3]).toBe('N/D');
        expect(cells.slice(7, 9)).toEqual(['N/D', 'N/D']);
        expect(md.split('\n').find((l) => l.startsWith('| AAPL'))).not.toContain('| 0,00 |');
    });
    it('no publica coste medio ni G/P como verificados durante la revisión del coste', () => {
        const md = build(summary({
            holdings: [holding({ costReviewMessage: 'Divisa del coste pendiente de conciliación' })],
            totalCost: null, totalGain: null, totalGainPercent: null, totalsExcluded: 1,
        }));
        const row = md.split('\n').find((line) => line.startsWith('| AAPL'))!;
        const cells = row.split('|').map((c) => c.trim());
        expect(cells[3]).toBe('N/D');
        expect(cells[4]).toBe('150,00');
        expect(cells[6]).toMatch(/^1\.500,00\s?€$/);
        expect(cells.slice(7, 9)).toEqual(['N/D', 'N/D']);
        expect(cells[9]).toBe('Coste pendiente de revisión');
    });
    it('una marca de última venta no anuncia G/P estimada si el coste está en revisión', () => {
        const row = build(summary({ holdings: [holding({
            quoteMissing: true, pnlBasis: 'last_sell', costReviewMessage: 'Coste pendiente',
        })] })).split('\n').find((line) => line.startsWith('| AAPL'))!;
        const cells = row.split('|').map((c) => c.trim());
        expect(cells.slice(7, 10)).toEqual(['N/D', 'N/D', 'Coste pendiente de revisión']);
    });
    it('sin tipo de cambio la G/P es N/D aunque el número exista', () => {
        const row = build(summary({ holdings: [holding({ fxMissing: true })] })).split('\n').find((l) => l.startsWith('| AAPL'))!;
        const cells = row.split('|').map((c) => c.trim());
        expect(cells[7]).toBe('N/D');
        expect(cells[8]).toBe('N/D');
        expect(row).toContain('Sin tipo de cambio');
    });
    it('con precio de la última venta la G/P se muestra pero queda marcada como estimada', () => {
        const row = build(summary({ holdings: [holding({ quoteMissing: true, pnlBasis: 'last_sell' })] })).split('\n').find((l) => l.startsWith('| AAPL'))!;
        expect(row).toContain('G/P estimada');
        expect(row).not.toMatch(/\| N\/D \| N\/D \|/);
    });
    it('una valoración en suspensión no pone valor y lo lista con su motivo', () => {
        const md = build(summary({
            holdings: [holding({ valuationHold: { reason: 'split sin precio verificado', effectiveDate: '2026-11-01' } })],
            valuationHold: [{ ticker: 'AAPL', reason: 'split sin precio verificado', effective_date: '2026-11-01' }],
        }));
        expect(md).toContain('## Valoraciones en suspensión');
        expect(md).toContain('- AAPL: split sin precio verificado');
        const hold = md.split('\n').find((l) => l.startsWith('| AAPL'))!;
        expect(hold).toContain('Valoración en suspensión');
        // value=1500 existe en el dato, pero en suspensión no se muestra como valor.
        expect(hold.split('|').map((c) => c.trim())[6]).toBe('N/D');
    });
    it('declara las posiciones excluidas de los totales y un resumen incompleto', () => {
        const md = build(summary({ totalsExcluded: 2, status: 'incomplete_fx' }));
        expect(md).toContain('2 posición(es) quedan fuera de coste, ganancia y rentabilidad');
        expect(md).toContain('El resumen es incompleto');
    });
    it('una cartera vacía no inventa coste ni rentabilidad', () => {
        const md = build(summary({ holdings: [], totalCost: null, totalGain: null, totalGainPercent: null }));
        expect(md).toContain('No hay posiciones abiertas.');
        expect(md).toMatch(/Rentabilidad \| N\/D/);
        expect(md).toMatch(/Coste \(posiciones valoradas\) \| N\/D/);
    });
    it('lista los tipos de cambio con su fecha y a qué se aplican', () => {
        const md = build(summary({ fxRates: [{ currency: 'USD', rate: 0.92, as_of: '2026-12-04', scope: 'positions' }] }));
        expect(md).toContain('## Tipos de cambio usados');
        expect(md).toMatch(/\| USD \| 0,92 \| 4 dic 2026 \| posiciones \|/);
    });
    it('sin tearsheet o con pocas sesiones, el riesgo es «historial insuficiente» y no hay Sharpe', () => {
        for (const t of [null, tearsheet(29)]) {
            const md = build(summary(), t);
            expect(md).toContain('Historial insuficiente');
            expect(md).not.toContain('Sharpe |');
        }
        expect(build(summary(), tearsheet(2))).toContain('2 sesiones');
    });
    it('con 30 sesiones o más muestra Sharpe, caída máxima y acierto', () => {
        const md = build(summary(), tearsheet(30));
        expect(md).not.toContain('Historial insuficiente');
        expect(md).toMatch(/Sharpe \| 1,5/);
        expect(md).toMatch(/Caída máxima \| -8,76\s?%/);
        expect(md).toMatch(/Acierto \(días en positivo\) \| 55,00\s?%/);
    });
    it('un símbolo con barra vertical no rompe la tabla', () => {
        const row = build(summary({ holdings: [holding({ symbol: 'A|B' })] })).split('\n').find((l) => l.startsWith('| A/B'))!;
        expect(row.split('|').length).toBe(11);
    });
});

describe('informe de cartera: idioma y PDF real', () => {
    it('en inglés usa el vocabulario inglés y N/A, sin restos en castellano', () => {
        const md = buildPortfolioReportMarkdown(summary({ holdings: [holding({ currentPrice: null, quoteMissing: true })] }), null, at, 'en');
        expect(md).toContain('# Portfolio report');
        expect(md).toContain('No current quote');
        expect(md).toContain('N/A');
        expect(md).not.toMatch(/Informe|Posiciones|Sin cotización|N\/D/);
    });
    it('las celdas de tabla no llevan espacio duro: el PDF no parte «+50,00 %» ni «1.500,00 €» en dos líneas', () => {
        const md = build(summary({ fxRates: [{ currency: 'USD', rate: 0.92, as_of: '2026-12-04', scope: 'positions' }] }), tearsheet(30));
        const tableLines = md.split('\n').filter((l) => l.startsWith('|'));
        expect(tableLines.length).toBeGreaterThan(10);
        expect(tableLines.join('\n')).not.toContain('\u00a0');
        expect(md).toContain('+50,00%');
    });
});
