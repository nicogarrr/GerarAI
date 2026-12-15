import { describe, it, expect } from 'vitest';
import { render } from '@testing-library/react';

import PortfolioTearsheet from '@/components/portfolio/PortfolioTearsheet';

const base: any = {
    status: 'ok', exposure: null, qualification: null, trace: { n_snapshots: 40 },
    metrics: { sharpe: 1, max_drawdown: -0.01, win_rate: 0.5, n_observations: 40, cumulative_return: 0.3, best_day: 0.01, worst_day: -0.01 },
};

describe('PortfolioTearsheet TWRR frente a MWRR/XIRR', () => {
    it('pinta TWRR, MWRR y efecto timing con signo', () => {
        const tearsheet = {
            ...base,
            performance: {
                status: 'ok', reason: null, start_date: '2025-01-01', end_date: '2026-01-01',
                days: 365, base_currency: 'EUR', twrr_cumulative: 0.3, twrr_annualized: 0.3,
                mwrr_xirr: 0.42, timing_effect: 0.12, net_external_flow_base: 1000,
                method: 'twrr_chain_vs_xirr_snapshot_flows_v1',
            },
        };
        const { getByTestId } = render(<PortfolioTearsheet tearsheet={tearsheet} />);
        const row = getByTestId('tearsheet-performance');
        expect(row.textContent).toContain('TWRR anualizada (gestión)');
        expect(row.textContent).not.toContain('TWRR del tramo');
        expect(row.textContent).toContain('MWRR/XIRR');
        expect(row.textContent).toContain('30,00');
        expect(row.textContent).toContain('42,00');
        expect(row.textContent).toContain('12,00');
    });

    it('sin MWRR ni timing no hay cajas N/D: celda TWRR y motivo honesto del XIRR', () => {
        const tearsheet = {
            ...base,
            performance: {
                status: 'ok', reason: 'tramo_corto_sin_anualizar', start_date: '2026-12-01', end_date: '2026-12-03',
                days: 2, base_currency: 'EUR', twrr_cumulative: 0.0802, twrr_annualized: null,
                mwrr_xirr: null, timing_effect: null, net_external_flow_base: 0,
                method: 'twrr_chain_vs_xirr_snapshot_flows_v1',
            },
        };
        const { getByTestId, queryByText } = render(<PortfolioTearsheet tearsheet={tearsheet} />);
        const row = getByTestId('tearsheet-performance');
        // Sin anualizada la celda dice retorno del tramo, nunca «anualizada».
        expect(row.textContent).toContain('TWRR del tramo (gestión)');
        expect(row.textContent).not.toContain('TWRR anualizada');
        expect(row.textContent).toContain('+8,02');
        expect(row.textContent).toContain('MWRR/XIRR no calculable todavía');
        expect(row.textContent).toContain('MWRR/XIRR (tu dinero) no calculable todavía');
        expect(row.textContent).toContain('sin anualizar');
        expect(queryByText('N/D')).toBeNull();
    });

    it('sin bloque performance declara TWRR/XIRR no calculables, no silencio', () => {
        const { getByTestId } = render(<PortfolioTearsheet tearsheet={base} />);
        expect(getByTestId('tearsheet-performance-missing').textContent).toContain('no calculable todavía');
    });

    it('XIRR calculable se pinta aunque el TWRR sea nulo, con su tramo fechado', () => {
        const tearsheet = {
            ...base,
            performance: {
                status: 'ok', reason: 'sin_tramo_continuo', start_date: '2025-01-01', end_date: '2026-01-01',
                days: 365, base_currency: 'EUR', twrr_cumulative: null, twrr_annualized: null,
                mwrr_xirr: 0.42, timing_effect: null, net_external_flow_base: 1000,
                method: 'twrr_chain_vs_xirr_snapshot_flows_v1',
            },
        };
        const { getByTestId } = render(<PortfolioTearsheet tearsheet={tearsheet} />);
        const row = getByTestId('tearsheet-performance');
        expect(row.textContent).toContain('42,00');
        expect(row.textContent).toContain('TWRR (gestión) no calculable todavía');
        expect(getByTestId('tearsheet-performance-period').textContent).toContain('365 días');
    });
});
