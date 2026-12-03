import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

const addTransaction = vi.fn();
const refresh = vi.fn();
const searchStocksWithStatus = vi.fn();
const toastSuccess = vi.fn();

vi.mock('@/lib/actions/portfolio.actions', () => ({
    addTransaction: (...args: unknown[]) => addTransaction(...args),
}));
vi.mock('@/lib/actions/finnhub.actions', () => ({
    searchStocksWithStatus: (q: string) => searchStocksWithStatus(q),
}));
vi.mock('next/navigation', () => ({
    useRouter: () => ({ refresh, push: vi.fn(), replace: vi.fn() }),
}));
vi.mock('sonner', () => ({
    toast: { success: (...args: unknown[]) => toastSuccess(...args), error: vi.fn() },
}));

import AddTransactionButton from '@/components/portfolio/AddTransactionButton';

async function flush(ms = 0) {
    await act(async () => {
        await vi.advanceTimersByTimeAsync(ms);
    });
}

async function openDialog() {
    render(<AddTransactionButton userId="user-1" />);
    fireEvent.click(screen.getByRole('button', { name: /Añadir inversión/ }));
    // El contenido del diálogo llega en chunk diferido (next/dynamic): se
    // resuelve en microtareas, sin tocar los timers fake del debounce.
    // La primera carga real del chunk puede tardar algo de tiempo real
    // (transform del módulo en vitest); cada vuelta cede al event loop.
    for (let i = 0; i < 50 && !screen.queryByRole('dialog'); i++) await flush(100);
    return screen.getByRole('dialog');
}

async function pickTicker(dialog: HTMLElement, query: string, symbol: string) {
    const input = within(dialog).getByLabelText('Buscar acción');
    act(() => input.focus());
    fireEvent.change(input, { target: { value: query } });
    await flush(300);
    await flush();
    fireEvent.click(screen.getByRole('option', { name: new RegExp(symbol.replace('.', '\\.')) }));
}

describe('AddTransactionButton (Nueva inversión)', () => {
    beforeAll(async () => {
        // Calienta el chunk diferido del diálogo (next/dynamic) en tiempo real,
        // antes de que los tests activen los timers fake: la primera resolución
        // del import dinámico tarda tiempo real (transform del módulo en vitest).
        await import('@/components/portfolio/AddTransactionDialog');
    });

    beforeEach(() => {
        vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
        addTransaction.mockReset().mockResolvedValue(undefined);
        searchStocksWithStatus.mockReset();
        refresh.mockReset();
        toastSuccess.mockReset();
    });
    afterEach(() => {
        vi.useRealTimers();
    });

    it('Cancelar tras un error y volver a abrir no deja errores viejos ni campos marcados', async () => {
        let dialog = await openDialog();
        fireEvent.change(within(dialog).getByLabelText('Cantidad'), { target: { value: '0' } });
        fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar inversión' }).closest('form')!);
        await flush();
        expect(within(dialog).getAllByRole('alert').length).toBeGreaterThan(0);
        fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar' }));
        await flush();
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /Añadir inversión/ }));
        await flush();
        dialog = screen.getByRole('dialog');
        expect(within(dialog).queryAllByRole('alert')).toHaveLength(0);
        expect(within(dialog).getByLabelText('Cantidad')).not.toHaveAttribute('aria-invalid', 'true');
        // Lo escrito se conserva (comportamiento previsto de useLazyDialog).
        expect(within(dialog).getByLabelText('Cantidad')).toHaveValue('0');
    });

    it('tras Cancelar y reabrir se conserva el símbolo elegido y el buscador, sin avisos', async () => {
        searchStocksWithStatus.mockResolvedValue({
            status: 'ok',
            stocks: [{ symbol: 'SAN.MC', name: 'Banco Santander SA', exchange: 'BME', type: 'Common Stock', isInWatchlist: false }],
        });
        let dialog = await openDialog();
        await pickTicker(dialog, 'santander', 'SAN.MC');
        fireEvent.change(within(dialog).getByLabelText('Cantidad'), { target: { value: '0' } });
        fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar inversión' }).closest('form')!);
        await flush();
        expect(within(dialog).getAllByRole('alert').length).toBeGreaterThan(0);
        fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar' }));
        await flush(300);
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /Añadir inversión/ }));
        await flush();
        // El desplegable de sugerencias también es un role=dialog: se toma el del formulario.
        dialog = screen.getAllByRole('dialog').find((d) => d.querySelector('form'))!;
        expect(within(dialog).getByLabelText('Buscar acción')).toHaveValue('SAN.MC');
        expect(within(dialog).getByText('SAN.MC')).toBeInTheDocument();
        expect(within(dialog).getByText('Precio (EUR)')).toBeInTheDocument();
        expect(within(dialog).queryAllByRole('alert')).toHaveLength(0);
    });

    it('un rechazo del ledger no reaparece al cancelar y reabrir', async () => {
        addTransaction.mockResolvedValueOnce({ success: false, error: 'No puedes vender más de lo que tienes.' });
        searchStocksWithStatus.mockResolvedValue({
            status: 'ok',
            stocks: [{ symbol: 'SAN.MC', name: 'Banco Santander SA', exchange: 'BME', type: 'Common Stock', isInWatchlist: false }],
        });
        let dialog = await openDialog();
        await pickTicker(dialog, 'santander', 'SAN.MC');
        fireEvent.change(within(dialog).getByLabelText('Cantidad'), { target: { value: '1' } });
        fireEvent.change(within(dialog).getByLabelText(/^Precio/), { target: { value: '4' } });
        fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar inversión' }).closest('form')!);
        await flush();
        expect(within(dialog).getByText('No puedes vender más de lo que tienes.')).toBeInTheDocument();
        fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar' }));
        await flush(300);
        fireEvent.click(screen.getByRole('button', { name: /Añadir inversión/ }));
        await flush();
        dialog = screen.getAllByRole('dialog').find((d) => d.querySelector('form'))!;
        expect(within(dialog).queryByText('No puedes vender más de lo que tienes.')).toBeNull();
    });

    it('cerrar con Esc tras un error tampoco deja los avisos al reabrir', async () => {
        let dialog = await openDialog();
        fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar inversión' }).closest('form')!);
        await flush();
        expect(within(dialog).getAllByRole('alert').length).toBeGreaterThan(0);
        fireEvent.keyDown(dialog, { key: 'Escape' });
        await flush();
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /Añadir inversión/ }));
        await flush();
        dialog = screen.getByRole('dialog');
        expect(within(dialog).queryAllByRole('alert')).toHaveLength(0);
    });

    it('cerrar clicando fuera (overlay) limpia los avisos y conserva el borrador al reabrir', async () => {
        let dialog = await openDialog();
        fireEvent.change(within(dialog).getByLabelText('Cantidad'), { target: { value: '3' } });
        fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar inversión' }).closest('form')!);
        await flush();
        expect(within(dialog).getAllByRole('alert').length).toBeGreaterThan(0);
        // Radix cierra el diálogo al pulsar fuera del contenido (overlay).
        const overlay = document.querySelector('[data-slot="dialog-overlay"]')!;
        fireEvent.pointerDown(overlay);
        fireEvent.click(overlay);
        await flush();
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /Añadir inversión/ }));
        await flush();
        dialog = screen.getByRole('dialog');
        expect(within(dialog).queryAllByRole('alert')).toHaveLength(0);
        expect(within(dialog).getByLabelText('Cantidad')).toHaveValue('3');
    });

    it('ningún submit falla en silencio: sin símbolo y con cantidad 0 se explica cada campo y no se llama al backend', async () => {
        const dialog = await openDialog();
        fireEvent.change(within(dialog).getByLabelText('Cantidad'), { target: { value: '0' } });
        fireEvent.change(within(dialog).getByLabelText(/^Precio/), { target: { value: '10' } });
        // submit directo: simula un navegador que no aplica `required`/`min`.
        fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar inversión' }).closest('form')!);
        await flush();
        const alerts = within(dialog).getAllByRole('alert').map((a) => a.textContent);
        expect(alerts).toContain('Busca y selecciona una acción de la lista.');
        expect(alerts).toContain('Introduce una cantidad mayor que 0.');
        expect(alerts).not.toContain('Introduce un precio válido (0 o mayor).');
        expect(addTransaction).not.toHaveBeenCalled();
    });

    it('cantidad, precio y comisión aceptan coma decimal (teclado decimal, sin type=number)', async () => {
        // Un input type=number rechaza la coma al teclear en es-ES: el campo
        // queda vacío y el placeholder («150,00») invitaba a usarla. Texto con
        // inputMode=decimal deja escribir «32,5» y parseLocalizedNumber lo lee.
        const dialog = await openDialog();
        for (const label of ['Cantidad', /^Precio/, /^Comisiones/]) {
            const input = within(dialog).getByLabelText(label);
            expect(input).toHaveAttribute('type', 'text');
            expect(input).toHaveAttribute('inputmode', 'decimal');
        }
    });

    it('el formulario no usa validación nativa (los errores salen en español bajo cada campo)', async () => {
        // Sin noValidate, un required vacío abre la burbuja nativa del navegador
        // («Please fill out this field.») y los mensajes en español de
        // validateTransactionForm nunca llegan a pintarse.
        const dialog = await openDialog();
        expect(within(dialog).getByRole('button', { name: 'Guardar inversión' }).closest('form')).toHaveAttribute('novalidate');
    });

    it('un ticker de Madrid (SAN.MC) fija la divisa en EUR y la operación se envía con los valores tecleados', async () => {
        searchStocksWithStatus.mockResolvedValue({
            status: 'ok',
            stocks: [{ symbol: 'SAN.MC', name: 'Banco Santander SA', exchange: 'BME', type: 'Common Stock', isInWatchlist: false }],
        });
        const dialog = await openDialog();
        await pickTicker(dialog, 'santander', 'SAN.MC');
        expect(within(dialog).getByText('Precio (EUR)')).toBeInTheDocument();

        fireEvent.change(within(dialog).getByLabelText('Cantidad'), { target: { value: '12.5' } });
        fireEvent.change(within(dialog).getByLabelText(/^Precio/), { target: { value: '4.1234' } });
        fireEvent.change(within(dialog).getByLabelText('Fecha'), { target: { value: '2026-01-15' } });
        fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar inversión' }).closest('form')!);
        await flush();

        expect(addTransaction).toHaveBeenCalledTimes(1);
        const [userId, symbol, type, quantity, price, date, notes, currency] = addTransaction.mock.calls[0];
        expect({ userId, symbol, type, quantity, price, notes, currency }).toEqual({
            userId: 'user-1',
            symbol: 'SAN.MC',
            type: 'buy',
            quantity: 12.5,
            price: 4.1234,
            notes: undefined,
            currency: 'EUR',
        });
        expect((date as Date).toISOString().slice(0, 10)).toBe('2026-01-15');
        expect(toastSuccess).toHaveBeenCalledWith('Transacción registrada');
        expect(refresh).toHaveBeenCalled();
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });

    it('la comisión tecleada se envía y una negativa se rechaza antes del backend', async () => {
        searchStocksWithStatus.mockResolvedValue({
            status: 'ok',
            stocks: [{ symbol: 'SAN.MC', name: 'Banco Santander SA', exchange: 'BME', type: 'Common Stock', isInWatchlist: false }],
        });
        const dialog = await openDialog();
        await pickTicker(dialog, 'santander', 'SAN.MC');
        fireEvent.change(within(dialog).getByLabelText('Cantidad'), { target: { value: '10' } });
        fireEvent.change(within(dialog).getByLabelText(/^Precio/), { target: { value: '4' } });
        fireEvent.change(within(dialog).getByLabelText('Fecha'), { target: { value: '2026-01-15' } });
        const form = within(dialog).getByRole('button', { name: 'Guardar inversión' }).closest('form')!;

        fireEvent.change(within(dialog).getByLabelText(/^Comisiones/), { target: { value: '-1' } });
        fireEvent.submit(form);
        await flush();
        expect(addTransaction).not.toHaveBeenCalled();
        expect(within(dialog).getByRole('alert')).toHaveTextContent('comisión válida');

        fireEvent.change(within(dialog).getByLabelText(/^Comisiones/), { target: { value: '1.25' } });
        fireEvent.submit(form);
        await flush();
        expect(addTransaction).toHaveBeenCalledTimes(1);
        expect(addTransaction.mock.calls[0][8]).toBe(1.25);
    });

    it('sin comisión se envía 0 (campo opcional)', async () => {
        searchStocksWithStatus.mockResolvedValue({
            status: 'ok',
            stocks: [{ symbol: 'SAN.MC', name: 'Banco Santander SA', exchange: 'BME', type: 'Common Stock', isInWatchlist: false }],
        });
        const dialog = await openDialog();
        await pickTicker(dialog, 'santander', 'SAN.MC');
        fireEvent.change(within(dialog).getByLabelText('Cantidad'), { target: { value: '10' } });
        fireEvent.change(within(dialog).getByLabelText(/^Precio/), { target: { value: '4' } });
        fireEvent.change(within(dialog).getByLabelText('Fecha'), { target: { value: '2026-01-15' } });
        fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar inversión' }).closest('form')!);
        await flush();
        expect(addTransaction.mock.calls[0][8]).toBe(0);
    });

    it('una fecha futura se rechaza antes de llegar al backend', async () => {
        searchStocksWithStatus.mockResolvedValue({
            status: 'ok',
            stocks: [{ symbol: 'AAPL', name: 'Apple Inc', exchange: 'NASDAQ', type: 'Common Stock', isInWatchlist: false }],
        });
        const dialog = await openDialog();
        await pickTicker(dialog, 'AAPL', 'AAPL');
        fireEvent.change(within(dialog).getByLabelText('Cantidad'), { target: { value: '1' } });
        fireEvent.change(within(dialog).getByLabelText(/^Precio/), { target: { value: '200' } });
        fireEvent.change(within(dialog).getByLabelText('Fecha'), { target: { value: '2999-01-01' } });
        fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar inversión' }).closest('form')!);
        await flush();
        expect(within(dialog).getByRole('alert')).toHaveTextContent('La fecha no puede ser futura.');
        expect(addTransaction).not.toHaveBeenCalled();
    });

    it('si el backend falla, el error se enseña y el diálogo sigue abierto con los datos', async () => {
        addTransaction.mockRejectedValueOnce(new Error('Backend caído'));
        searchStocksWithStatus.mockResolvedValue({
            status: 'ok',
            stocks: [{ symbol: 'AAPL', name: 'Apple Inc', exchange: 'NASDAQ', type: 'Common Stock', isInWatchlist: false }],
        });
        const dialog = await openDialog();
        await pickTicker(dialog, 'AAPL', 'AAPL');
        fireEvent.change(within(dialog).getByLabelText('Cantidad'), { target: { value: '3' } });
        fireEvent.change(within(dialog).getByLabelText(/^Precio/), { target: { value: '150' } });
        fireEvent.change(within(dialog).getByLabelText('Fecha'), { target: { value: '2026-01-15' } });
        fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar inversión' }).closest('form')!);
        await flush();
        expect(addTransaction).toHaveBeenCalledTimes(1);
        expect(toastSuccess).not.toHaveBeenCalled();
        expect(screen.getByRole('dialog')).toBeInTheDocument();
        expect(within(dialog).getByLabelText('Cantidad')).toHaveValue('3');
        expect(within(dialog).getByRole('button', { name: 'Guardar inversión' })).toBeEnabled();
    });
});
