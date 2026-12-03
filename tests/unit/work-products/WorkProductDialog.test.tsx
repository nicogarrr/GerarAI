import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

const h = vi.hoisted(() => ({ generate: vi.fn(), showError: vi.fn(), success: vi.fn() }));
vi.mock('@/lib/actions/work-products.actions', () => ({ generateWorkProduct: h.generate }));
vi.mock('@/lib/toast', () => ({ showErrorToast: h.showError }));
vi.mock('sonner', () => ({ toast: { success: h.success } }));
vi.mock('@/components/search/TickerSearchInput', () => ({
    TickerSearchInput: (props: { id?: string; value: string; onValueChange: (v: string) => void; onSelect?: (stock: { symbol: string; name: string }) => void }) => (
        <>
            <input id={props.id} value={props.value} onChange={(e) => props.onValueChange(e.target.value)} />
            <button type="button" onClick={() => props.onSelect?.({ symbol: 'AAPL', name: 'Apple' })}>Elegir sugerencia</button>
        </>
    ),
}));
import { Dialog } from '@/components/ui/dialog';
import WorkProductDialog from '@/components/work-products/WorkProductDialog';

function setup() {
    render(<Dialog open><WorkProductDialog /></Dialog>);
}
function generate() {
    fireEvent.click(screen.getByRole('button', { name: 'Generar documento' }));
}

describe('WorkProductDialog: fallo de generación', () => {
    beforeEach(() => vi.clearAllMocks());

    it('fallo genérico: alerta persistente con foco, sin toast', async () => {
        h.generate.mockRejectedValue(new Error('boom'));
        setup();
        generate();
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('boom');
        expect(alert).toHaveAttribute('tabindex', '-1');
        expect(document.activeElement).toBe(alert);
        expect(h.showError).not.toHaveBeenCalled();
        expect(h.success).not.toHaveBeenCalled();
    });

    it.each([['Failed to fetch'], ['Failed to find Server Action']])('fallo accionable (%s): alerta y un toast con Reintentar funcional', async (message) => {
        h.generate.mockRejectedValueOnce(new Error(message)).mockResolvedValue({ markdown: 'doc' });
        setup();
        generate();
        await screen.findByRole('alert');
        await waitFor(() => expect(h.showError).toHaveBeenCalledTimes(1));
        const retry = h.showError.mock.calls[0][1].onRetry as () => void;
        await retry();
        await waitFor(() => expect(h.generate).toHaveBeenCalledTimes(2));
        await waitFor(() => expect(h.success).toHaveBeenCalled());
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('excepción duplicada (causa informativa): alerta y un único toast', async () => {
        h.generate.mockRejectedValue(new Error('Alert already exists'));
        setup();
        generate();
        await screen.findByRole('alert');
        await waitFor(() => expect(h.showError).toHaveBeenCalledTimes(1));
    });

    it('Reintentar genera con los valores actuales, no los del render que falló', async () => {
        h.generate.mockRejectedValueOnce(new Error('Failed to fetch')).mockResolvedValue({ markdown: 'doc' });
        setup();
        generate();
        await screen.findByRole('alert');
        await waitFor(() => expect(h.showError).toHaveBeenCalledTimes(1));
        fireEvent.change(screen.getByLabelText(/Ticker/), { target: { value: 'AAPL' } });
        fireEvent.change(screen.getByLabelText('Años de histórico'), { target: { value: '5' } });
        const retry = h.showError.mock.calls[0][1].onRetry as () => void;
        await retry();
        await waitFor(() => expect(h.generate).toHaveBeenCalledTimes(2));
        expect(h.generate.mock.calls[1][0]).toMatchObject({ ticker: 'AAPL', years: 5 });
    });

    it('Reintentar con una generación en curso no duplica el envío', async () => {
        let resolveSecond!: (v: unknown) => void;
        h.generate.mockRejectedValueOnce(new Error('Failed to fetch')).mockReturnValueOnce(new Promise((r) => { resolveSecond = r as (v: unknown) => void; }));
        setup();
        generate();
        await screen.findByRole('alert');
        await waitFor(() => expect(h.showError).toHaveBeenCalledTimes(1));
        generate();
        await waitFor(() => expect(h.generate).toHaveBeenCalledTimes(2));
        const retry = h.showError.mock.calls[0][1].onRetry as () => void;
        await retry();
        expect(h.generate).toHaveBeenCalledTimes(2);
        resolveSecond({ markdown: 'doc' });
    });

    it.each([['Ticker', 'AAPL'], ['Años de histórico', '5']])('la alerta se limpia al editar %s', async (label, value) => {
        h.generate.mockRejectedValue(new Error('boom'));
        setup();
        generate();
        await screen.findByRole('alert');
        fireEvent.change(screen.getByLabelText(label === 'Ticker' ? /Ticker/ : label), { target: { value } });
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('la alerta se limpia al cambiar el tipo de documento', async () => {
        h.generate.mockRejectedValue(new Error('boom'));
        setup();
        generate();
        await screen.findByRole('alert');
        fireEvent.keyDown(screen.getByRole('combobox', { name: 'Tipo de documento' }), { key: 'ArrowDown' });
        fireEvent.click(await screen.findByRole('option', { name: 'Tesis completa' }));
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('elegir una sugerencia limpia la alerta y Reintentar usa ese ticker', async () => {
        h.generate.mockRejectedValueOnce(new Error('Failed to fetch')).mockResolvedValue({ markdown: 'doc' });
        setup();
        generate();
        await screen.findByRole('alert');
        await waitFor(() => expect(h.showError).toHaveBeenCalledTimes(1));
        fireEvent.click(screen.getByRole('button', { name: 'Elegir sugerencia' }));
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        const retry = h.showError.mock.calls[0][1].onRetry as () => void;
        await retry();
        await waitFor(() => expect(h.generate).toHaveBeenCalledTimes(2));
        expect(h.generate.mock.calls[1][0]).toMatchObject({ ticker: 'AAPL' });
    });

    it('éxito: sin alerta y con toast de confirmación', async () => {
        h.generate.mockResolvedValue({ markdown: 'doc' });
        setup();
        generate();
        await waitFor(() => expect(h.success).toHaveBeenCalled());
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });
});
