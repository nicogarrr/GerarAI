/**
 * Resumen fijo de cartera (auditoría UX-6 + auditoría 5 §5): valor total,
 * rentabilidad, mayor peso y riesgo visibles encima de las pestañas.
 *
 * - Con base de coste: las cuatro cifras se pintan (el riesgo, caída
 *   máxima del tearsheet, solo con historial suficiente).
 * - Sin base de coste: la rentabilidad es N/D, no 0.
 * - Con historial insuficiente (n < 30): el riesgo es N/D con el motivo.
 * - Sin posiciones: valor N/D y mayor peso «Sin posiciones».
 */
import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const { translate } = vi.hoisted(() => ({
    translate: (key: string, params?: Record<string, unknown>) =>
        params ? `${key} ${JSON.stringify(params)}` : key,
}));
vi.mock('@/lib/i18n/client', () => ({
    useT: () => translate,
    useFormat: () => ({
        formatMoney: (v: number, c: string) => `M(${v},${c})`,
        formatPercent: (v: number | null) => `P(${v})`,
        formatDate: (d: string) => `D(${d})`,
    }),
}));

import PortfolioAtAGlance from '@/components/portfolio/PortfolioAtAGlance';
import type { PortfolioSummary, PortfolioTearsheet } from '@/lib/actions/portfolio.actions';

function summary(over: Record<string, unknown> = {}): PortfolioSummary {
    return {
        totalValue: 16000,
        totalCost: 8000,
        totalGain: 2000,
        totalGainPercent: 25,
        equityValue: 15800,
        cash: 200,
        baseCurrency: 'EUR',
        status: 'ok',
        missingFx: [],
        valuationHold: [],
        holdings: [
            { symbol: 'A', quantity: 10, avgPrice: 800, cost: 8000, value: 10000, gain: 2000, gainPercent: 25, nativeCurrency: 'EUR', baseCurrency: 'EUR', fxMissing: false, valueMissing: false, firstBuyDate: null, holdingDays: null, fiscalBucket: null },
            { symbol: 'B', quantity: 5, avgPrice: 1000, cost: 5000, value: 5800, gain: 800, gainPercent: 16, nativeCurrency: 'EUR', baseCurrency: 'EUR', fxMissing: false, valueMissing: false, firstBuyDate: null, holdingDays: null, fiscalBucket: null },
        ],
        ...over,
    } as unknown as PortfolioSummary;
}

function tearsheet(n: number, snapshots: number | null = n): PortfolioTearsheet {
    return {
        metrics: { n_observations: n, sharpe: 1.23, max_drawdown: -0.1346, win_rate: 0.5647, cumulative_return: 0.42, best_day: 0.05, worst_day: -0.04 },
        exposure: null,
        trace: { n_snapshots: snapshots },
    } as unknown as PortfolioTearsheet;
}

const stream = <T,>(value: T) => Promise.resolve({ value, error: null as string | null });

describe('PortfolioAtAGlance', () => {
    it('con base de coste pinta valor, rentabilidad, mayor peso y riesgo', async () => {
        await act(async () => {
            render(<PortfolioAtAGlance summary={summary()} tearsheet={stream(tearsheet(30, 30))} />);
        });
        await act(async () => {});
        expect(screen.getByText('M(16000,EUR)')).toBeInTheDocument();
        expect(screen.getByText('P(25)')).toBeInTheDocument();
        // Mayor peso: A vale 10000 de 15800 en posiciones (63,29 %).
        expect(screen.getByText(/A · P\(63\.291/)).toBeInTheDocument();
        expect(screen.getByText('P(-0.1346)')).toBeInTheDocument();
        expect(screen.getByText(/portfolio.tearsheetExtra.returnMany/)).toBeInTheDocument();
    });

    it('sin base de coste la rentabilidad es hueco discreto, no 0 ni N/D', async () => {
        const noCost = summary({
            holdings: [
                { symbol: 'A', quantity: 10, avgPrice: 0, cost: 0, value: 10000, gain: 0, gainPercent: 0, nativeCurrency: 'EUR', baseCurrency: 'EUR', fxMissing: false, valueMissing: false, firstBuyDate: null, holdingDays: null, fiscalBucket: null },
            ],
            totalCost: 0, totalGain: 0, totalGainPercent: 0,
        });
        await act(async () => {
            render(<PortfolioAtAGlance summary={noCost} tearsheet={stream(tearsheet(100))} />);
        });
        await act(async () => {});
        expect(screen.getByText('M(16000,EUR)')).toBeInTheDocument();
        expect(screen.getAllByText('—').length).toBeGreaterThanOrEqual(1);
        expect(screen.queryByText('common.na')).not.toBeInTheDocument();
        expect(screen.queryByText('P(0)')).not.toBeInTheDocument();
    });

    it.each([[2, 2], [30, 2], [30, 29], [30, null]])('oculta la caída con %i retornos e instantáneas %s', async (returns, snapshots) => {
        await act(async () => {
            render(<PortfolioAtAGlance summary={summary()} tearsheet={stream(tearsheet(returns, snapshots))} />);
        });
        await act(async () => {});
        expect(screen.queryByText('P(-0.1346)')).not.toBeInTheDocument();
        expect(screen.getByText(new RegExp(snapshots === null ? 'portfolio.tearsheetExtra.snapshotCountUnavailable' : 'portfolio.tearsheetExtra.insufficientNote'))).toBeInTheDocument();
    });

    it('distingue un fallo de carga de un historial insuficiente', async () => {
        await act(async () => {
            render(<PortfolioAtAGlance summary={summary()} tearsheet={Promise.resolve({ value: null, error: 'diagnóstico interno' })} />);
        });
        expect(screen.getByText('portfolio.glance.riskUnavailable')).toBeInTheDocument();
        expect(screen.queryByText('portfolio.glance.riskInsufficient')).not.toBeInTheDocument();
        expect(screen.queryByText('diagnóstico interno')).not.toBeInTheDocument();
    });

    it('declara la caja desactualizada junto al total y el motivo del N/D', async () => {
        const stale = summary({
            cashAsOf: '2026-11-30', positionsAsOf: '2026-12-14',
            holdings: [
                { symbol: 'A', quantity: 10, avgPrice: 0, cost: null, value: 10000, gain: null, gainPercent: null, nativeCurrency: 'EUR', baseCurrency: 'EUR', fxMissing: false, valueMissing: false, firstBuyDate: null, holdingDays: null, fiscalBucket: null },
            ],
            totalCost: null, totalGain: null, totalGainPercent: null,
        });
        await act(async () => {
            render(<PortfolioAtAGlance summary={stale} tearsheet={stream(tearsheet(100))} />);
        });
        await act(async () => {});
        expect(screen.getByTestId('portfolio-cash-positions-as-of')).toHaveTextContent('D(2026-11-30)');
        expect(screen.getByTestId('portfolio-cash-positions-as-of')).toHaveTextContent('D(2026-12-14)');
        // El motivo del «—» de rendimiento vive tras la (i), no como texto
        // suelto bajo la cifra.
        expect(screen.queryByText('portfolio.summary.noDataMissingCost')).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /ui\.infoTip.*portfolio\.summary\.returnTitle/ }));
        expect(await screen.findByText('portfolio.summary.noDataMissingCost')).toBeInTheDocument();
    });

    it('sin posiciones el valor es hueco discreto y no hay mayor peso', async () => {
        const empty = summary({ holdings: [], totalValue: 0, totalCost: 0, totalGain: 0, totalGainPercent: 0, equityValue: 0, cash: 0 });
        await act(async () => {
            render(<PortfolioAtAGlance summary={empty} tearsheet={stream(null)} />);
        });
        await act(async () => {});
        expect(screen.getByText('portfolio.glance.empty')).toBeInTheDocument();
    });
});

describe('PortfolioAtAGlance: rendimiento sin porcentaje', () => {
    it('con ganancia pero sin % enseña la ganancia, no el motivo de coste ausente', async () => {
        await act(async () => {
            render(<PortfolioAtAGlance summary={summary({ totalGainPercent: null })} tearsheet={stream(tearsheet(30, 30))} />);
        });
        await act(async () => {});
        expect(screen.getByText('M(2000,EUR)')).toBeInTheDocument();
        expect(screen.queryByText(/noDataMissingCost/)).not.toBeInTheDocument();
    });
});
