import { render, fireEvent, screen, waitFor, cleanup } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

vi.mock('@/lib/actions/portfolio.actions', () => ({
    simulatePortfolioWhatIfScenario: vi.fn(),
}));

import { simulatePortfolioWhatIfScenario } from '@/lib/actions/portfolio.actions';
import WhatIfScenarioPanel from '@/components/portfolio/WhatIfScenarioPanel';

const simulate = vi.mocked(simulatePortfolioWhatIfScenario);
const HOLDINGS = [
    { symbol: 'AAPL', quantity: 10, currentPrice: 190, nativeCurrency: 'USD' },
    { symbol: 'SAN', quantity: 200, currentPrice: 4, nativeCurrency: 'EUR' },
];

beforeEach(() => {
    vi.clearAllMocks();
    window.matchMedia = ((query: string) => ({
        matches: true,
        media: query,
        addEventListener: () => {},
        removeEventListener: () => {},
        addListener: () => {},
        removeListener: () => {},
        dispatchEvent: () => false,
        onchange: null,
    })) as typeof window.matchMedia;
});
afterEach(cleanup);

describe('WhatIfScenarioPanel', () => {
    it('choque de divisa: muestra atribución, cobertura y sin datos sin inventar cero', async () => {
        simulate.mockResolvedValue({
            as_of: '2026-12-12',
            kind: 'currency',
            base_currency: 'EUR',
            shock_pct: -10,
            shock_pp: null,
            currency: 'USD',
            subject_ticker: null,
            not_persisted: true,
            base_total_known_base: 4000,
            estimable_value_base: 4000,
            total_impact_base: -300,
            total_impact_pct: -0.075,
            scenario_total_estimable_base: 3700,
            coverage: {
                estimable_value_base: 4000,
                known_value_base: 4000,
                pct_of_known_value: 1,
                estimable_positions: 2,
                total_positions: 3,
                sin_datos: ['SINFX'],
                complete: false,
            },
            reconciliation: {
                sum_contributions_base: -300,
                total_impact_base: -300,
                difference_base: 0,
            },
            contributions: [
                {
                    ticker: 'AAPL', currency: 'USD', value_base: 3000, weight: 0.75,
                    impact_base: -300, impact_pct_of_portfolio: -0.075,
                    scenario_value_base: 2700, estimable: true, label: 'INFERIDO', reason: null,
                },
                {
                    ticker: 'SINFX', currency: 'GBP', value_base: null, weight: null,
                    impact_base: null, impact_pct_of_portfolio: null,
                    scenario_value_base: null, estimable: false, label: 'SIN_DATOS',
                    reason: 'sin_valor_en_divisa_base',
                },
            ],
            assumptions: ['La divisa USD se mueve un -10 % frente a EUR.'],
            limitations: [],
        } as never);
        render(<WhatIfScenarioPanel holdings={HOLDINGS} />);
        fireEvent.click(screen.getByRole('button'));
        await waitFor(() => expect(simulate).toHaveBeenCalledWith({
            kind: 'currency', shockPct: -10, currency: 'USD', shockPp: null,
        }));
        expect(await screen.findByText(/AAPL/)).toBeTruthy();
        expect(screen.getAllByText(/SINFX/)[0]).toBeTruthy();
        expect(screen.getByText(/La divisa USD se mueve/)).toBeTruthy();
    });

    it('cambiar el choque tras probar marca el resultado caducado', async () => {
        simulate.mockResolvedValue({
            as_of: '2026-12-12', kind: 'currency', base_currency: 'EUR',
            shock_pct: -10, shock_pp: null, currency: 'USD', subject_ticker: null,
            not_persisted: true, base_total_known_base: 4000, estimable_value_base: 4000,
            total_impact_base: -300, total_impact_pct: -0.075, scenario_total_estimable_base: 3700,
            coverage: { estimable_value_base: 4000, known_value_base: 4000, pct_of_known_value: 1, estimable_positions: 2, total_positions: 2, sin_datos: [], complete: true },
            reconciliation: { sum_contributions_base: -300, total_impact_base: -300, difference_base: 0 },
            contributions: [], assumptions: [], limitations: [],
        } as never);
        render(<WhatIfScenarioPanel holdings={HOLDINGS} />);
        fireEvent.click(screen.getByRole('button'));
        await waitFor(() => expect(simulate).toHaveBeenCalled());
        expect(await screen.findByText(/Cobertura estimable/)).toBeTruthy();
        expect(screen.queryByText(/valores anteriores/)).toBeNull();
        fireEvent.change(screen.getByRole('textbox'), { target: { value: '-20' } });
        expect(screen.getByText(/valores anteriores/)).toBeTruthy();
    });

    it('sin posiciones no renderiza el panel', () => {
        const { container } = render(<WhatIfScenarioPanel holdings={[]} />);
        expect(container.firstChild).toBeNull();
    });
});
