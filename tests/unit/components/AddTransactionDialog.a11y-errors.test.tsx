import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const addTransaction = vi.fn();
vi.mock('@/lib/actions/portfolio.actions', () => ({ addTransaction: (...args: unknown[]) => addTransaction(...args) }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: vi.fn() }));
vi.mock('@/components/ui/dialog', () => ({
    DialogContent: ({ children }: { children: React.ReactNode }) => <div role="dialog">{children}</div>,
    DialogHeader: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
    DialogTitle: ({ children }: { children: React.ReactNode }) => <h2>{children}</h2>,
    DialogDescription: ({ children }: { children: React.ReactNode }) => <p>{children}</p>,
}));
// Buscador sin resultados (proveedor caído o ticker no cubierto): solo texto.
vi.mock('@/components/search/TickerSearchInput', () => ({
    TickerSearchInput: ({ id, value, onValueChange, invalid, describedBy }: { id?: string; value: string; onValueChange: (v: string) => void; invalid?: boolean; describedBy?: string }) => (
        <input id={id} aria-label="buscador" aria-invalid={invalid || undefined} aria-describedby={invalid ? describedBy : undefined} value={value} onChange={(e) => onValueChange(e.target.value)} />
    ),
}));
import { toast } from 'sonner';
import AddTransactionDialog from '@/components/portfolio/AddTransactionDialog';

function submitWithSymbol(quantity: string, price: string) {
    fireEvent.change(screen.getByLabelText('buscador'), { target: { value: 'sap.de' } });
    fireEvent.click(screen.getByRole('button', { name: 'Usar «SAP.DE» como símbolo' }));
    fireEvent.change(screen.getByLabelText('Cantidad'), { target: { value: quantity } });
    fireEvent.change(screen.getByLabelText('Precio (EUR)'), { target: { value: price } });
    fireEvent.submit(screen.getByLabelText('Cantidad').closest('form')!);
}

describe('Nueva inversión: errores accesibles', () => {
    it('marca el campo inválido, lo enlaza con su mensaje y le da el foco', async () => {
        addTransaction.mockReset();
        render(<AddTransactionDialog userId="u" onClose={vi.fn()} />);
        submitWithSymbol('0', '10');
        const quantity = screen.getByLabelText('Cantidad');
        await waitFor(() => expect(quantity).toHaveAttribute('aria-invalid', 'true'));
        const message = document.getElementById(quantity.getAttribute('aria-describedby')!);
        expect(message).toHaveTextContent('Introduce una cantidad mayor que 0.');
        expect(quantity).toHaveFocus();
        expect(screen.getByLabelText('Precio (EUR)')).not.toHaveAttribute('aria-invalid');
        expect(addTransaction).not.toHaveBeenCalled();
    });

    it('con varios errores el foco va al primero en orden de pantalla', async () => {
        render(<AddTransactionDialog userId="u" onClose={vi.fn()} />);
        submitWithSymbol('2', 'abc');
        const price = screen.getByLabelText('Precio (EUR)');
        await waitFor(() => expect(price).toHaveAttribute('aria-invalid', 'true'));
        expect(price).toHaveFocus();
    });

    it('con cantidad y precio inválidos a la vez el foco va a cantidad', async () => {
        render(<AddTransactionDialog userId="u" onClose={vi.fn()} />);
        submitWithSymbol('0', 'abc');
        const quantity = screen.getByLabelText('Cantidad');
        await waitFor(() => expect(quantity).toHaveAttribute('aria-invalid', 'true'));
        expect(screen.getByLabelText('Precio (EUR)')).toHaveAttribute('aria-invalid', 'true');
        expect(quantity).toHaveFocus();
    });

    it('sin símbolo no se mueve el foco ni se marcan campos válidos', async () => {
        addTransaction.mockReset();
        render(<AddTransactionDialog userId="u" onClose={vi.fn()} />);
        fireEvent.change(screen.getByLabelText('Cantidad'), { target: { value: '0' } });
        fireEvent.change(screen.getByLabelText('Precio (USD)'), { target: { value: '10' } });
        fireEvent.submit(screen.getByLabelText('Cantidad').closest('form')!);
        await screen.findByText('Busca y selecciona una acción de la lista.');
        expect(screen.getByLabelText('Cantidad')).not.toHaveFocus();
        expect(screen.getByLabelText('Precio (USD)')).not.toHaveAttribute('aria-invalid');
        expect(addTransaction).not.toHaveBeenCalled();
    });

    it('la etiqueta «Tipo de operación» apunta a un control real', () => {
        render(<AddTransactionDialog userId="u" onClose={vi.fn()} />);
        expect(screen.getByLabelText('Tipo de operación')).toBeInTheDocument();
    });

    it('sin símbolo: el buscador queda inválido, enlazado con su mensaje y con el foco', async () => {
        addTransaction.mockReset();
        render(<AddTransactionDialog userId="u" onClose={vi.fn()} />);
        fireEvent.change(screen.getByLabelText('Cantidad'), { target: { value: '1' } });
        fireEvent.change(screen.getByLabelText(/^Precio/), { target: { value: '10' } });
        fireEvent.submit(screen.getByLabelText('Cantidad').closest('form')!);
        const search = screen.getByLabelText('buscador');
        await waitFor(() => expect(search).toHaveAttribute('aria-invalid', 'true'));
        const message = document.getElementById(search.getAttribute('aria-describedby')!);
        expect(message).toHaveAttribute('role', 'alert');
        expect(message?.textContent?.length).toBeGreaterThan(3);
        expect(search).toHaveFocus();
        expect(addTransaction).not.toHaveBeenCalled();
    });

    it('con símbolo válido y otro campo inválido el foco no va al buscador', async () => {
        addTransaction.mockReset();
        render(<AddTransactionDialog userId="u" onClose={vi.fn()} />);
        submitWithSymbol('0', '10');
        await waitFor(() => expect(screen.getByLabelText('Cantidad')).toHaveFocus());
        expect(screen.getByLabelText('buscador')).not.toHaveAttribute('aria-invalid', 'true');
    });

    it('un rechazo del ledger se queda como alerta junto a los botones y se limpia al reintentar', async () => {
        addTransaction.mockReset().mockResolvedValueOnce({ success: false, error: 'No puedes vender más de lo que tienes.' }).mockResolvedValueOnce({ success: false, error: 'Otro motivo.' });
        render(<AddTransactionDialog userId="u" onClose={vi.fn()} />);
        submitWithSymbol('1', '10');
        expect(await screen.findByText('No puedes vender más de lo que tienes.')).toHaveAttribute('role', 'alert');
        expect(toast.error).not.toHaveBeenCalled();
        fireEvent.submit(screen.getByLabelText('Cantidad').closest('form')!);
        expect(await screen.findByText('Otro motivo.')).toHaveAttribute('role', 'alert');
        expect(screen.queryByText('No puedes vender más de lo que tienes.')).toBeNull();
    });

    it('reutiliza la clave del intento al reintentar y la cambia si se corrige la operación', async () => {
        addTransaction.mockReset().mockResolvedValue({ success: false, error: 'Pendiente.' });
        render(<AddTransactionDialog userId="u" onClose={vi.fn()} />);
        submitWithSymbol('1', '10');
        await screen.findByText('Pendiente.');
        const key = addTransaction.mock.calls[0][9];
        expect(key).toMatch(/^[\da-f-]{36}$/i);
        const quantity = screen.getByLabelText('Cantidad');
        const form = quantity.closest('form')!;
        fireEvent.submit(form);
        await screen.findByText('Pendiente.');
        expect(addTransaction.mock.calls[1][9]).toBe(key);
        fireEvent.change(quantity, { target: { value: '2' } });
        fireEvent.submit(form);
        await screen.findByText('Pendiente.');
        expect(addTransaction.mock.calls[2][9]).toMatch(/^[\da-f-]{36}$/i);
        expect(addTransaction.mock.calls[2][9]).not.toBe(key);
    });

    it('mientras se reintenta el aviso del ledger anterior desaparece', async () => {
        let finish!: (value: unknown) => void;
        addTransaction.mockReset().mockResolvedValueOnce({ success: false, error: 'Rechazado por el ledger.' }).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
        render(<AddTransactionDialog userId="u" onClose={vi.fn()} />);
        submitWithSymbol('1', '10');
        await screen.findByText('Rechazado por el ledger.');
        fireEvent.submit(screen.getByLabelText('Cantidad').closest('form')!);
        await waitFor(() => expect(screen.queryByText('Rechazado por el ledger.')).toBeNull());
        await act(async () => { finish(undefined); });
    });

    it('el foco pasa al aviso del rechazo del ledger', async () => {
        addTransaction.mockReset().mockResolvedValueOnce({ success: false, error: 'No puedes vender más de lo que tienes.' });
        render(<AddTransactionDialog userId="u" onClose={vi.fn()} />);
        submitWithSymbol('1', '10');
        expect(await screen.findByText('No puedes vender más de lo que tienes.')).toHaveFocus();
    });
});
