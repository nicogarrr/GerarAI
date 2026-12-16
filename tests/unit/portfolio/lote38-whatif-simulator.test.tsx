import { render, fireEvent, screen, waitFor, cleanup, within } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

vi.mock('@/lib/actions/portfolio.actions', () => ({ simulatePortfolioWhatIf: vi.fn() }));

import { simulatePortfolioWhatIf } from '@/lib/actions/portfolio.actions';
import WhatIfSimulator from '@/components/portfolio/WhatIfSimulator';

const simulate = vi.mocked(simulatePortfolioWhatIf);

const HOLDINGS = [
    { symbol: 'AAPL', name: 'Apple', quantity: 10, currentPrice: 190, nativeCurrency: 'USD' },
    { symbol: 'SAN', quantity: 200, currentPrice: 4, nativeCurrency: 'EUR' },
];

function resultFixture(overrides: Record<string, unknown> = {}) {
    const block = {
        total_value_base: 1000,
        concentration: { top_1: 0.5, top_5: 0.9, herfindahl: 0.3 },
        dividend: { annual_gross_base: 20, sin_datos: [] as string[] },
        valuation_sin_datos: [] as string[],
    };
    return {
        base_currency: 'EUR',
        current: block,
        hypothetical: {
            ...block,
            total_value_base: 800,
            valuation_sin_datos: [] as string[],
            concentration: { ...block.concentration },
            dividend: { ...block.dividend },
            ...(overrides.hypothetical as object | undefined),
        },
        ...overrides,
    } as never;
}

beforeEach(() => {
    vi.clearAllMocks();
    window.matchMedia = ((query: string) => ({ matches: true, media: query, addEventListener: () => {}, removeEventListener: () => {}, addListener: () => {}, removeListener: () => {}, dispatchEvent: () => false, onchange: null })) as typeof window.matchMedia;
});
afterEach(cleanup);

function renderSimulator() {
    render(<WhatIfSimulator holdings={HOLDINGS} />);
    const qty = screen.getAllByRole('textbox')[0];
    const price = screen.getAllByRole('textbox')[1];
    const button = screen.getByRole('button', { name: /Simular/ });
    return { qty, price, button };
}

describe('WhatIfSimulator (lote 38)', () => {
    it('sin cartera ofrece volver a la cartera y no simula', () => {
        render(<WhatIfSimulator holdings={[]} />);
        expect(screen.getByRole('link')).toHaveAttribute('href', '/portfolio');
        expect(screen.queryByRole('button')).toBeNull();
    });

    it('cantidad no numerica o no positiva -> error inline sin llamar al simulador', () => {
        const { qty, button } = renderSimulator();
        fireEvent.change(qty, { target: { value: 'abc' } });
        fireEvent.click(button);
        expect(screen.getByRole('alert')).toBeTruthy();
        expect(simulate).not.toHaveBeenCalled();
    });

    it.each(['0', '-3'])('cantidad numerica %s (cero o negativa) -> error inline sin llamar al simulador', (value) => {
        const { qty, button } = renderSimulator();
        fireEvent.change(qty, { target: { value } });
        fireEvent.click(button);
        expect(screen.getByRole('alert')).toBeTruthy();
        expect(simulate).not.toHaveBeenCalled();
    });

    it('enfoca el primer error, también al reintentar, y retira el aviso al editar', () => {
        const { qty, price, button } = renderSimulator();
        expect(price).toHaveAccessibleName('Precio por acción (Opcional)');
        expect(price).toHaveAccessibleDescription(/la venta reescala/);
        fireEvent.change(qty, { target: { value: '0' } });
        fireEvent.change(price, { target: { value: '-3' } });
        for (let attempt = 0; attempt < 2; attempt++) {
            button.focus();
            fireEvent.click(button);
            expect(qty).toHaveFocus();
            expect(qty).toHaveAttribute('aria-invalid', 'true');
            expect(qty).toHaveAccessibleDescription(/cantidad positiva/);
            expect(price).not.toHaveAttribute('aria-invalid');
        }
        fireEvent.change(qty, { target: { value: '1' } });
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(qty).not.toHaveAttribute('aria-invalid');
        expect(qty).not.toHaveAttribute('aria-describedby');
        fireEvent.click(button);
        expect(price).toHaveFocus();
        expect(price).toHaveAttribute('aria-invalid', 'true');
        expect(price).toHaveAccessibleDescription(/precio positivo/);
        fireEvent.change(price, { target: { value: '' } });
        expect(price).toHaveAccessibleDescription(/la venta reescala/);
        expect(price).not.toHaveAttribute('aria-invalid');
        expect(simulate).not.toHaveBeenCalled();
    });

    it('precio negativo -> error inline sin llamar al simulador', () => {
        const { qty, price, button } = renderSimulator();
        fireEvent.change(qty, { target: { value: '5' } });
        fireEvent.change(price, { target: { value: '-3' } });
        fireEvent.click(button);
        expect(screen.getByRole('alert')).toBeTruthy();
        expect(simulate).not.toHaveBeenCalled();
    });

    it('acepta decimales con coma y precio vacio = null; pinta la tabla de resultados', async () => {
        simulate.mockResolvedValue(resultFixture());
        const { qty, price, button } = renderSimulator();
        fireEvent.change(qty, { target: { value: '2,5' } });
        fireEvent.change(price, { target: { value: '   ' } });
        fireEvent.click(button);
        await waitFor(() => expect(screen.getByRole('table')).toBeTruthy());
        expect(simulate).toHaveBeenCalledWith({ ticker: 'AAPL', action: 'sell', quantity: 2.5, price: null });
        expect(button).not.toBeDisabled();
    });

    it('cambiar a aportar y de ticker cambia los argumentos de la simulacion', async () => {
        simulate.mockResolvedValue(resultFixture());
        const { qty, button } = renderSimulator();
        const [tickerSelect, actionSelect] = screen.getAllByRole('combobox');
        fireEvent.change(tickerSelect, { target: { value: 'SAN' } });
        fireEvent.change(actionSelect, { target: { value: 'contribute' } });
        fireEvent.change(qty, { target: { value: '100' } });
        fireEvent.click(button);
        await waitFor(() => expect(simulate).toHaveBeenCalledWith({ ticker: 'SAN', action: 'contribute', quantity: 100, price: null }));
    });

    it('avisa de las posiciones sin datos de valoracion y de dividendo', async () => {
        simulate.mockResolvedValue(resultFixture({ hypothetical: { valuation_sin_datos: ['SAN'], dividend: { annual_gross_base: 20, sin_datos: ['AAPL'] }, concentration: { top_1: 0.5, top_5: 0.9, herfindahl: 0.3 } } }));
        const { qty, button } = renderSimulator();
        fireEvent.change(qty, { target: { value: '1' } });
        fireEvent.click(button);
        await waitFor(() => expect(screen.getByRole('table')).toBeTruthy());
        expect(screen.getByText(/\(SAN\)/)).toBeTruthy();
        expect(screen.getByText(/Sin historial de dividendos.*\(AAPL\)/)).toBeTruthy();
    });

    it('cambiar un valor tras simular marca el resultado caducado', async () => {
        simulate.mockResolvedValue(resultFixture());
        const { qty, button } = renderSimulator();
        fireEvent.change(qty, { target: { value: '1' } });
        fireEvent.click(button);
        await waitFor(() => expect(screen.getByRole('table')).toBeTruthy());
        expect(screen.queryByText(/valores anteriores/)).toBeNull();
        fireEvent.change(qty, { target: { value: '2' } });
        expect(screen.getByText(/valores anteriores/)).toBeTruthy();
        // El resultado sigue visible para comparar, pero ya no pasa por nuevo.
        expect(screen.getByRole('table')).toBeTruthy();
    });

    it('un fallo del simulador se ve en linea y deja el boton reutilizable', async () => {
        simulate.mockRejectedValue(new Error('motor caido'));
        const { qty, button } = renderSimulator();
        fireEvent.change(qty, { target: { value: '1' } });
        fireEvent.click(button);
        await waitFor(() => expect(screen.getByRole('alert')).toBeTruthy());
        expect(button).not.toBeDisabled();
        expect(qty).not.toHaveAttribute('aria-invalid');
        expect(qty).not.toHaveFocus();
    });
});

it.each(['0x10', '1e1', '1,0000001', '10.01'])('no envía una venta de %s para diez títulos', (value) => {
    const { qty, button } = renderSimulator();
    fireEvent.change(qty, { target: { value } });
    fireEvent.click(button);
    expect(simulate).not.toHaveBeenCalled();
    expect(screen.getByRole('alert')).toBeVisible();
    expect(qty).toHaveFocus();
    expect(qty).toHaveAttribute('aria-invalid', 'true');
});

it('permite aportar más de lo que se tiene y no redondea un precio de más de seis decimales', async () => {
    simulate.mockResolvedValue(resultFixture());
    const { qty, price, button } = renderSimulator();
    fireEvent.change(screen.getAllByRole('combobox')[1], { target: { value: 'contribute' } });
    fireEvent.change(qty, { target: { value: '10,000001' } });
    fireEvent.change(price, { target: { value: '1.0000001' } });
    fireEvent.click(button);
    expect(simulate).not.toHaveBeenCalled();
    expect(screen.getByRole('alert')).toHaveTextContent(/6 decimales/);
    fireEvent.change(price, { target: { value: '1,000001' } });
    fireEvent.click(button);
    expect(await screen.findByRole('table')).toBeVisible();
    expect(simulate).toHaveBeenCalledWith({ ticker: 'AAPL', action: 'contribute', quantity: 10.000001, price: 1.000001 });
});

it('delega al motor la venta si existen varios lotes del mismo ticker', async () => {
    simulate.mockResolvedValue(resultFixture());
    render(<WhatIfSimulator holdings={[HOLDINGS[0], { ...HOLDINGS[0], quantity: 20 }]} />);
    fireEvent.change(screen.getAllByRole('textbox')[0], { target: { value: '12' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simular' }));
    expect(await screen.findByRole('table')).toBeVisible();
    expect(simulate).toHaveBeenCalledWith({ ticker: 'AAPL', action: 'sell', quantity: 12, price: null });

});
it('explica la diferencia frente al total canónico de Inicio con sus fechas', async () => {
        simulate.mockResolvedValue(resultFixture());
        render(
            <WhatIfSimulator
                holdings={HOLDINGS}
                canonicalBase={{
                    totalValue: 1030.38, baseCurrency: 'EUR', cash: -100,
                    cashAsOf: '2026-12-11', positionsAsOf: '2026-12-14',
                }}
            />,
        );
        fireEvent.change(screen.getAllByRole('textbox')[0], { target: { value: '1' } });
        fireEvent.click(screen.getByRole('button', { name: 'Simular' }));
        const base = await screen.findByTestId('whatif-canonical-base');
        expect(base).toHaveTextContent(/Total canónico de Inicio\/Cartera/);
        expect(base).toHaveTextContent(/Fecha más antigua de cada foto: caja .* · posiciones /);
        expect(base).toHaveTextContent(/la foto cambió entre cargar la página y simular/);
    });

it('no propone vender toda la posición: cantidad vacía, nombre junto al ticker y atajos %', () => {
    const { qty } = renderSimulator();
    // Antes venía precargada la posición entera («vender 279 acciones»).
    expect(qty).toHaveValue('');
    expect(screen.getByText(/Tienes 10 acciones de Apple \(AAPL\)/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Vender el 50 %' }));
    expect(qty).toHaveValue('5');
    expect(screen.getByText(/Serían unas 5 acciones/)).toBeTruthy();
});

it('oculta caja y total falsamente completos e identifica las divisas que faltan', async () => {
    const data = (positions_value_base: number, cash_sin_datos: string[]) => ({
        total_value_base: positions_value_base + 25,
        positions_value_base,
        cash_value_base: 25,
        cash_sin_datos,
        valuation_sin_datos: [],
        missing_fx: [],
        dividend: { annual_gross_base: 20, sin_datos: [] },
        concentration: { top_1: 0.5, top_5: 1, herfindahl: 0.5 },
    });
    simulate.mockResolvedValue(resultFixture({
        current: data(1000, ['USD']),
        hypothetical: data(900, ['USD', 'modificacion_sin_precio']),
    }));
    render(<WhatIfSimulator holdings={HOLDINGS} canonicalBase={{ totalValue: 1025, baseCurrency: 'EUR', cash: 25 }} />);
    fireEvent.change(screen.getAllByRole('textbox')[0], { target: { value: '1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simular' }));
    const table = await screen.findByRole('table');
    const total = within(table).getByRole('row', { name: /Valor total/ });
    const efectivo = within(table).getByRole('row', { name: /Efectivo/ });
    expect(within(total).getAllByText('Sin datos')).toHaveLength(2);
    expect(within(efectivo).getAllByText('Sin datos')).toHaveLength(2);
    expect(within(table).getByRole('row', { name: /Posiciones que sí se pudieron valorar/ })).toHaveTextContent(/900/);
    const warning = screen.getByRole('status', { name: 'Sin datos' });
    expect(warning).toHaveTextContent(/tipo de cambio para el saldo en USD/);
    expect(warning).toHaveTextContent(/no se pudo calcular el efectivo de alguna operación/i);
    expect(warning).not.toHaveTextContent('modificacion_sin_precio');
    expect(screen.queryByTestId('whatif-canonical-base')).toBeNull();
});
