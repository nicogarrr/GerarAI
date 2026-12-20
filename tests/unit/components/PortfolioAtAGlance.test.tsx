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
import { act, render, screen } from '@testing-library/react';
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
        performance: { mwrr_xirr: 0.123, twrr_cumulative: 0.1, twrr_annualized: 0.1, timing_effect: 0.023, start_date: '2025-01-01', end_date: '2026-01-01', days: 365, reason: null },
        exposure: null,
        trace: { n_snapshots: snapshots },
    } as unknown as PortfolioTearsheet;
}

const stream = <T,>(value: T) => Promise.resolve({ value, error: null as string | null });

describe('PortfolioAtAGlance', () => {
    it.each(['incomplete_fx', 'incomplete_valuation'])('muestra el subtotal sin asignar concentración completa (%s)', async (status) => {
        const partial = summary({ totalValue: 3124, equityValue: 1050, cash: 2074, status });
        await act(async () => render(<PortfolioAtAGlance summary={partial} tearsheet={stream(tearsheet(0))} />));
        expect(screen.getByRole('heading', { name: 'portfolio.summary.valuedSubtotal' })).toBeInTheDocument();
        expect(screen.getByText('M(3124,EUR)')).toBeInTheDocument();
        expect(screen.getByText('portfolio.summary.valuedSubtotalNote')).toBeInTheDocument();
        expect(screen.getByText('portfolio.glance.weightUnavailable')).toBeInTheDocument();
        expect(screen.queryByTestId('portfolio-concentration-alert')).not.toBeInTheDocument();
    });

    it('pinta valor, rentabilidad titular MWRR/XIRR con periodo, ganancia sobre coste etiquetada, mayor peso y riesgo', async () => {
        await act(async () => {
            render(<PortfolioAtAGlance summary={summary()} tearsheet={stream(tearsheet(30, 30))} />);
        });
        await act(async () => {});
        expect(screen.getByText('M(16000,EUR)')).toBeInTheDocument();
        // Titular única: MWRR/XIRR (0,123), no la ganancia sobre coste (25).
        expect(screen.getByTestId('portfolio-headline-return')).toHaveTextContent('P(0.123)');
        expect(screen.getByTestId('portfolio-headline-return-period')).toHaveTextContent('D(2025-01-01)');
        expect(screen.getByTestId('portfolio-headline-return-period')).toHaveTextContent('D(2026-01-01)');
        // La ganancia sobre coste va etiquetada como tal, en la sublínea.
        expect(screen.getByTestId('portfolio-gain-on-cost')).toHaveTextContent(/gainOnCostLine/);
        expect(screen.getByTestId('portfolio-gain-on-cost')).toHaveTextContent(/P\(25\)/);
        expect(screen.queryByText('P(25)')).not.toBeInTheDocument();
        // Mayor peso: A vale 10000 de 15800 en posiciones (63,29 %).
        expect(screen.getByText(/A · P\(63\.291/)).toBeInTheDocument();
        expect(screen.getByText('P(-0.1346)')).toBeInTheDocument();
        expect(screen.getByText(/portfolio.tearsheetExtra.returnMany/)).toBeInTheDocument();
    });

    it('sin base de coste el titular XIRR se mantiene y la ganancia sobre coste declara su motivo, sin 0 ni N/D', async () => {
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
        // El XIRR no depende de la base de coste de las posiciones actuales.
        expect(screen.getByTestId('portfolio-headline-return')).toHaveTextContent('P(0.123)');
        expect(screen.getByTestId('portfolio-return-nodata-reason')).toHaveTextContent('portfolio.summary.noDataShort');
        expect(screen.queryByText('common.na')).not.toBeInTheDocument();
        expect(screen.queryByText('P(0)')).not.toBeInTheDocument();
    });

    it.each([[2, 2], [30, 2], [30, 29], [30, null]])('oculta la caída con %i retornos e instantáneas %s', async (returns, snapshots) => {
        await act(async () => {
            render(<PortfolioAtAGlance summary={summary()} tearsheet={stream(tearsheet(returns, snapshots))} />);
        });
        await act(async () => {});
        expect(screen.queryByText('P(-0.1346)')).not.toBeInTheDocument();
        // Motivo corto visible junto al valor; el conteo largo de
        // sesiones vive tras la (i) (movil 360-390: en media tarjeta
        // envolvia en muchas lineas y dejaba hueco en la vecina).
        expect(screen.getByText('portfolio.glance.riskInsufficient')).toBeInTheDocument();
        expect(screen.queryByText(new RegExp(snapshots === null ? 'portfolio.tearsheetExtra.snapshotCountUnavailable' : 'portfolio.tearsheetExtra.insufficientNote'))).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: /portfolio\.glance\.risk/ })).toBeInTheDocument();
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
        // Sin ganancia calculable se dice el motivo junto a la sublínea de
        // ganancia sobre coste; el titular XIRR no depende de la base de coste.
        expect(screen.getByTestId('portfolio-return-nodata-reason')).toHaveTextContent('portfolio.summary.noDataShort');
        expect(screen.getByRole('link', { name: 'home.portfolio.noCostBasisAction' })).toHaveAttribute('href', '/portfolio?anadir=1');
    });

    it('la foto se fecha desde quality cuando el resumen no trae fechas (IAW-04, misma derivación que Inicio)', async () => {
        const undated = summary({
            cashAsOf: null, positionsAsOf: null,
            quality: { position_dates: ['2026-12-14'], cash_dates: ['2026-11-30'], cash_native: { EUR: 1000 } },
        });
        await act(async () => {
            render(<PortfolioAtAGlance summary={undated} tearsheet={stream(tearsheet(100))} />);
        });
        await act(async () => {});
        expect(screen.getByTestId('portfolio-cash-positions-as-of')).toHaveTextContent('D(2026-11-30)');
        expect(screen.getByTestId('portfolio-cash-positions-as-of')).toHaveTextContent('D(2026-12-14)');
    });

    it('avisa del desfase de caja con posiciones mezcladas: manda la posición más reciente, no el corte declarado', async () => {
        // Caja del vie 11 dic, posiciones del 15 y el 17: el corte
        // declarado (data_as_of) es el 15 (2 días hábiles, sin aviso),
        // pero contra la posición más reciente son 4 hábiles y la caja
        // ya queda fuera de la foto diaria, como dice la frescura.
        const mixed = summary({
            cashAsOf: '2026-12-11', positionsAsOf: '2026-12-15',
            quality: { position_dates: ['2026-12-15', '2026-12-17'], cash_dates: ['2026-12-11'], cash_native: { EUR: 200 } },
        });
        await act(async () => {
            render(<PortfolioAtAGlance summary={mixed} tearsheet={stream(tearsheet(100))} />);
        });
        await act(async () => {});
        expect(screen.getByTestId('portfolio-net-worth-lag')).toHaveTextContent('portfolio.summary.cashLagShort {"days":6}');
    });

    it('no avisa si la caja está dentro del arrastre hábil aunque el corte declarado sea antiguo', async () => {
        const carried = summary({
            cashAsOf: '2026-12-11', positionsAsOf: '2026-12-14',
            quality: { position_dates: ['2026-12-14', '2026-12-16'], cash_dates: ['2026-12-11'], cash_native: { EUR: 200 } },
        });
        await act(async () => {
            render(<PortfolioAtAGlance summary={carried} tearsheet={stream(tearsheet(100))} />);
        });
        await act(async () => {});
        expect(screen.queryByTestId('portfolio-net-worth-lag')).not.toBeInTheDocument();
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

describe('PortfolioAtAGlance: ganancia sobre coste sin porcentaje', () => {
    it('con ganancia pero sin % enseña la ganancia, no el motivo de coste ausente', async () => {
        await act(async () => {
            render(<PortfolioAtAGlance summary={summary({ totalGainPercent: null })} tearsheet={stream(tearsheet(30, 30))} />);
        });
        await act(async () => {});
        expect(screen.getByTestId('portfolio-gain-on-cost')).toHaveTextContent(/gainOnCostAmountLine/);
        expect(screen.getByTestId('portfolio-gain-on-cost')).toHaveTextContent(/M\(2000,EUR\)/);
        expect(screen.queryByText(/noDataMissingCost/)).not.toBeInTheDocument();
    });

    it('reconcilia posiciones + efectivo − deuda = patrimonio y alerta de concentración sobre el neto', async () => {
        const leveraged = summary({
            totalValue: 5743, equityValue: 9930, cash: -4187, cashAssets: 0, marginDebt: 4187,
            holdings: [
                { symbol: 'ASTS', quantity: 10, avgPrice: 100, cost: 1000, value: 6077, gain: 0, gainPercent: 0, nativeCurrency: 'EUR', baseCurrency: 'EUR', fxMissing: false, valueMissing: false, firstBuyDate: null, holdingDays: null, fiscalBucket: null },
                { symbol: 'B', quantity: 5, avgPrice: 100, cost: 500, value: 3853, gain: 0, gainPercent: 0, nativeCurrency: 'EUR', baseCurrency: 'EUR', fxMissing: false, valueMissing: false, firstBuyDate: null, holdingDays: null, fiscalBucket: null },
            ],
        });
        await act(async () => {
            render(<PortfolioAtAGlance summary={leveraged} tearsheet={stream(tearsheet(30, 30))} />);
        });
        await act(async () => {});
        const breakdown = screen.getByTestId('portfolio-net-worth-breakdown');
        expect(breakdown).toHaveTextContent(/portfolio.summary.reconciliationWithDebt/);
        expect(breakdown).toHaveTextContent(/M\(9930,EUR\).*M\(0,EUR\).*M\(4187,EUR\).*M\(5743,EUR\)/);
        expect(screen.queryByTestId('portfolio-reconciliation-mismatch')).not.toBeInTheDocument();
        const alert = screen.getByTestId('portfolio-concentration-alert');
        expect(alert).toHaveTextContent(/portfolio.glance.concentrationAlert/);
        expect(alert).toHaveTextContent(/ASTS/);
        // 6077/5743 = 105,8 % del patrimonio neto, no solo el 61,2 % de posiciones.
        expect(alert).toHaveTextContent(/P\(105\.8/);
    });

    it('declara la diferencia si posiciones + efectivo − deuda no reproduce el patrimonio', async () => {
        await act(async () => {
            render(<PortfolioAtAGlance summary={summary({ totalValue: 15000 })} tearsheet={stream(tearsheet(30, 30))} />);
        });
        await act(async () => {});
        expect(screen.getByTestId('portfolio-reconciliation-mismatch')).toHaveTextContent(/portfolio.summary.reconciliationMismatch/);
    });
});
