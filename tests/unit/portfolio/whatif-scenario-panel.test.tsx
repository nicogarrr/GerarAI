import { render, fireEvent, screen, waitFor, cleanup, within } from '@testing-library/react';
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
    simulate.mockReset();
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
    // Contrato actual: total nulo. Los payloads anteriores podían traer el
    // subtotal como total aunque indicaran posiciones sin valorar.
    it.each([null, -300])('cobertura parcial: no rotula un subtotal como impacto total (recibido: %s)', async (total) => {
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
            total_impact_base: total,
            total_impact_pct: total === null ? null : -0.075,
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
                total_impact_base: total,
                difference_base: total === null ? null : 0,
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
        render(<WhatIfScenarioPanel holdings={HOLDINGS} baseCurrency="EUR" />);
        fireEvent.click(screen.getByRole('button'));
        await waitFor(() => expect(simulate).toHaveBeenCalledWith({
            kind: 'currency', shockPct: -10, currency: 'USD', shockPp: null,
        }));
        expect(await screen.findByText(/AAPL/)).toBeTruthy();
        expect(screen.getAllByText(/SINFX/)[0]).toBeTruthy();
        expect(screen.getByText(/La divisa USD se mueve/)).toBeTruthy();
        // Un subtotal estimable NO es el impacto total de una cartera incompleta.
        expect(screen.getByText('Impacto total estimado').nextElementSibling).toHaveTextContent('Sin datos');
        expect(screen.getByText(/Impacto parcial/)).toHaveTextContent(/300/);
        expect(screen.queryByText(/Cuadre:/)).not.toBeInTheDocument();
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
        render(<WhatIfScenarioPanel holdings={HOLDINGS} baseCurrency="EUR" />);
        fireEvent.click(screen.getByRole('button'));
        await waitFor(() => expect(simulate).toHaveBeenCalled());
        expect(await screen.findByText(/Cobertura estimable/)).toBeTruthy();
        expect(screen.getByText('Impacto total estimado').nextElementSibling).toHaveTextContent(/300/);
        expect(screen.getByText(/Cuadre:/)).toHaveTextContent(/300/);
        expect(screen.queryByText(/Impacto parcial/)).not.toBeInTheDocument();
        expect(screen.queryByText(/valores anteriores/)).toBeNull();
        fireEvent.change(screen.getByRole('textbox'), { target: { value: '-20' } });
        expect(screen.getByText(/valores anteriores/)).toBeTruthy();
    });

    it('sin posiciones no renderiza el panel', () => {
        const { container } = render(<WhatIfScenarioPanel holdings={[]} baseCurrency="EUR" />);
        expect(container.firstChild).toBeNull();
    });
});

describe('escenarios: divisa base, intervalos y precisión', () => {
    it('usa la base real y agrupa libras y peniques como una sola exposición', () => {
        const holdings = [
            ...HOLDINGS,
            ...['GBP', 'GBp', 'GBX'].map((nativeCurrency, i) => ({ ...HOLDINGS[0], symbol: 'L' + i, nativeCurrency })),
        ];
        render(<WhatIfScenarioPanel holdings={holdings} baseCurrency="usd" />);
        const currency = screen.getByRole('combobox', { name: /Divisa que se mueve/ });
        expect(currency).toHaveValue('EUR');
        expect(within(currency).getAllByRole('option').map((option) => option.textContent)).toEqual(['EUR', 'GBP']);
    });

    it('si solo existe la base, no propone depreciarla frente a sí misma', () => {
        render(<WhatIfScenarioPanel holdings={[HOLDINGS[1]]} baseCurrency="EUR" />);
        expect(screen.getByRole('combobox')).toHaveValue('concentration');
        expect(screen.getByRole('option', { name: 'Divisa' })).toBeDisabled();
        expect(screen.getByRole('textbox')).toHaveValue('-30');
    });

    it.each([
        ['currency', '0'], ['currency', '-100'], ['currency', '201'], ['currency', '0x10'], ['currency', '1e2'],
        ['currency', '1,12345'], ['concentration', '-100'], ['concentration', '0'],
        ['concentration', '1'], ['rates', '10.01'], ['rates', '-11'], ['rates', '0'],
    ])('no envía %s con choque %s fuera del contrato', (kind, shock) => {
        simulate.mockRejectedValueOnce(new Error('unexpected'));
        render(<WhatIfScenarioPanel holdings={HOLDINGS} baseCurrency="EUR" />);
        fireEvent.change(screen.getAllByRole('combobox')[0], { target: { value: kind } });
        fireEvent.change(screen.getByRole('textbox'), { target: { value: shock } });
        fireEvent.click(screen.getByRole('button'));
        expect(simulate).not.toHaveBeenCalled();
        expect(screen.getByRole('alert')).toHaveTextContent(/4 decimales/);
        const input = screen.getByRole('textbox');
        expect(input).toHaveFocus();
        expect(input).toHaveAttribute('aria-invalid', 'true');
        expect(input).toHaveAccessibleDescription(/4 decimales/);
        fireEvent.change(input, { target: { value: '-1' } });
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(input).not.toHaveAttribute('aria-invalid');
        expect(input).not.toHaveAccessibleDescription(/4 decimales/);
    });

    it.each([
        ['currency', '+200'], ['currency', '-99,9999'], ['concentration', '-0.0001'],
        ['rates', '-10'], ['rates', '+10'],
    ])('envía %s con choque %s en su unidad correcta', async (kind, shock) => {
        simulate.mockRejectedValue(new Error('sin servicio'));
        render(<WhatIfScenarioPanel holdings={HOLDINGS} baseCurrency="USD" />);
        fireEvent.change(screen.getAllByRole('combobox')[0], { target: { value: kind } });
        fireEvent.change(screen.getByRole('textbox'), { target: { value: shock } });
        fireEvent.click(screen.getByRole('button'));
        const value = Number(shock.replace(',', '.'));
        expect(simulate).toHaveBeenCalledWith({
            kind, currency: kind === 'currency' ? 'EUR' : null,
            shockPct: kind === 'rates' ? null : value,
            shockPp: kind === 'rates' ? value : null,
        });
        expect(await screen.findByRole('alert')).toHaveTextContent(/No se pudo simular/);
        expect(screen.getByRole('button')).toBeEnabled();
        expect(screen.getByRole('textbox')).not.toHaveAttribute('aria-invalid');
        expect(screen.getByRole('textbox')).not.toHaveFocus();
    });
});
