import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';

vi.mock('@/lib/actions/portfolio.actions', () => ({ getPortfolioWealth: vi.fn() }));

import PortfolioWealth from '@/components/portfolio/PortfolioWealth';
import type { PortfolioWealth as PortfolioWealthData } from '@/lib/actions/portfolio.actions';

// Regresión producción 2026-12-14: el backend manda los *_pct en tanto por
// ciento y la vista los formateaba como ratio, multiplicando por 100 otra
// vez (liquidez 351 %, mayor peso 9614,9 %, bróker 10000 %).
const data = {
    as_of: '2026-12-14',
    base_currency: 'EUR',
    label: 'OFICIAL',
    disclaimer: '',
    wealth: {
        complete: true,
        equity_base: 9600,
        cash_assets_base: 200,
        margin_debt_base: 4000,
        net_worth_base: 5700,
        liquidity_pct: 3.51,
        cash_as_of_oldest: '2026-11-30',
        positions_as_of_oldest: '2026-12-14',
        positions_count: 7,
        brokers_count: 1,
        multi_broker_tickers: [],
        concentration: {
            hhi: 0.4,
            effective_positions: 2.5,
            top_1_weight_pct: 57.5,
            top_5_weight_pct: 91.6,
        },
        by_broker: [{ label: 'ibkr', value_base: 5700, weight_pct: 100 }],
        by_currency: [],
        by_sector: [],
        note: '',
    },
    consolidated_positions: [],
    excluded_positions: [],
    rebalance: { status: 'sin_objetivos', trades: [] },
    income_forecast: { scenarios: {}, cash_without_known_rate: [], note: '' },
    decisions: { items: [], by_currency: [] },
} as unknown as PortfolioWealthData;

describe('PortfolioWealth: porcentajes en tanto por ciento, sin ×100', () => {
    it('pinta liquidez, mayor peso, top5 y bróker tal cual vienen', () => {
        render(<PortfolioWealth initial={data} />);
        expect(screen.getByText('3,5 %')).toBeInTheDocument();
        expect(screen.getByText('57,5 %')).toBeInTheDocument();
        expect(screen.getByText('91,6 %')).toBeInTheDocument();
        expect(screen.getByText(/100,0 %/)).toBeInTheDocument();
        expect(screen.queryByText(/351|9614|10000/)).not.toBeInTheDocument();
        // Denominadores rotulados y caja desactualizada declarada.
        expect(screen.getByText(/Liquidez \(sobre activos brutos\)/)).toBeInTheDocument();
        expect(screen.getByText(/Mayor peso entre posiciones/)).toBeInTheDocument();
        expect(screen.getByTestId('wealth-cash-positions-as-of')).toBeInTheDocument();
    });

    it('declara la mezcla por rangos aunque coincida la foto más antigua', () => {
        // Caja 02/12 y 15/12, posiciones 02/12: comparar solo los
        // mínimos (02/12 = 02/12) escondía que el total mezcla fechas.
        const mixed = {
            ...data,
            wealth: {
                ...data.wealth,
                cash_as_of_oldest: '2026-12-02',
                cash_as_of_newest: '2026-12-15',
                positions_as_of_oldest: '2026-12-02',
                positions_as_of_newest: '2026-12-02',
            },
        } as unknown as PortfolioWealthData;
        render(<PortfolioWealth initial={mixed} />);
        const line = screen.getByTestId('wealth-cash-positions-as-of');
        expect(line).toBeInTheDocument();
        expect(line.textContent).toContain('–');
        expect(line.textContent).toMatch(/no es un corte único/);
    });
});

it('respeta decimales según el idioma y no envía importes inválidos como cero', async () => {
    const { fireEvent, waitFor } = await import('@testing-library/react');
    const { getPortfolioWealth } = await import('@/lib/actions/portfolio.actions');
    vi.mocked(getPortfolioWealth).mockResolvedValue(data);
    vi.mocked(getPortfolioWealth).mockClear();
    render(<PortfolioWealth initial={data} />);
    const fixed = screen.getByLabelText('Comisión fija');
    fireEvent.change(fixed, { target: { value: 'abc' } });
    fireEvent.click(screen.getByRole('button', { name: 'Recalcular' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/Comisión fija/);
    expect(getPortfolioWealth).not.toHaveBeenCalled();
    fireEvent.change(fixed, { target: { value: '1,5' } });
    fireEvent.click(screen.getByRole('button', { name: 'Recalcular' }));
    await waitFor(() => expect(getPortfolioWealth).toHaveBeenCalledWith({
        feeFixedBase: 1.5, feeBps: 0, minTradeBase: 0, cashReservePct: 0,
    }));
});
