import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const updateTransaction = vi.fn();

vi.mock('@/lib/actions/portfolio.actions', () => ({
    updateTransaction: (...args: unknown[]) => updateTransaction(...args),
}));
vi.mock('@/lib/actions/finnhub.actions', () => ({
    searchStocksWithStatus: vi.fn(),
}));
vi.mock('next/navigation', () => ({
    useRouter: () => ({ refresh: vi.fn(), push: vi.fn(), replace: vi.fn() }),
}));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { toast } from 'sonner';
import { createTranslator } from '@/lib/i18n/translate';
import EditTransactionButton from '@/components/portfolio/EditTransactionButton';

const base = {
    _id: '7',
    symbol: 'SAN.MC',
    type: 'buy' as const,
    quantity: 10,
    price: 4,
    date: '2026-01-15',
    currency: 'EUR',
};

async function open(transaction: typeof base & { fees?: number }) {
    render(<EditTransactionButton transaction={transaction} userId="user-1" />);
    fireEvent.click(screen.getByRole('button', { name: /Editar transacción/ }));
    return screen.findByRole('dialog');
}

describe('EditTransactionDialog foco al abrir', () => {
    it('no autoenfoca Símbolo al abrir: el desplegable de sugerencias tapaba Moneda/Tipo/Cantidad/Precio', async () => {
        await open({ ...base });
        await waitFor(() => {
            expect(document.activeElement?.id).not.toBe('symbol');
        });
    });
});

describe('EditTransactionDialog símbolo inválido', () => {
    it('vaciar el símbolo marca el buscador, lo enlaza con su mensaje y le da el foco', async () => {
        const dialog = await open({ ...base });
        const input = dialog.querySelector<HTMLInputElement>('#symbol')!;
        fireEvent.change(input, { target: { value: '' } });
        await act(async () => {
            fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar cambios' }).closest('form')!);
        });
        await waitFor(() => expect(input).toHaveAttribute('aria-invalid', 'true'));
        const message = document.getElementById(input.getAttribute('aria-describedby')!);
        expect(message).toHaveAttribute('role', 'alert');
        expect(input).toHaveFocus();
    });
});

describe('EditTransactionDialog símbolo inválido con otro #symbol en la página', () => {
    it('el foco va al buscador de su propio formulario', async () => {
        const decoy = document.createElement('input');
        decoy.id = 'symbol';
        document.body.prepend(decoy);
        try {
            const dialog = await open({ ...base });
            const own = dialog.querySelector<HTMLInputElement>('#symbol')!;
            fireEvent.change(own, { target: { value: '' } });
            await act(async () => {
                fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar cambios' }).closest('form')!);
            });
            await waitFor(() => expect(own).toHaveFocus());
            expect(decoy).not.toHaveFocus();
        } finally {
            decoy.remove();
        }
    });
});

describe('EditTransactionDialog rechazo del ledger', () => {
    beforeEach(() => updateTransaction.mockReset());

    it('un rechazo conocido se queda como alerta en el diálogo, no se pierde en un toast', async () => {
        updateTransaction.mockResolvedValueOnce({ success: false, error: 'No puedes vender más de lo que tienes.' });
        const dialog = await open({ ...base });
        await act(async () => {
            fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar cambios' }).closest('form')!);
        });
        expect(await within(dialog).findByRole('alert')).toHaveTextContent('No puedes vender más de lo que tienes.');
        expect(toast.error).not.toHaveBeenCalled();
        expect(dialog).toBeInTheDocument();
    });

    it('un rechazo sin motivo usa el mensaje genérico traducido', async () => {
        updateTransaction.mockResolvedValueOnce({ success: false });
        const dialog = await open({ ...base });
        await act(async () => {
            fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar cambios' }).closest('form')!);
        });
        const alert = await within(dialog).findByRole('alert');
        expect(alert).toHaveTextContent(createTranslator('es')('portfolio.editTransaction.toastError'));
        expect(alert.textContent!.trim().length).toBeGreaterThan(5);
    });

    it('el foco pasa al aviso del rechazo', async () => {
        updateTransaction.mockResolvedValueOnce({ success: false, error: 'Rechazado por el ledger.' });
        const dialog = await open({ ...base });
        await act(async () => {
            fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar cambios' }).closest('form')!);
        });
        expect(await within(dialog).findByRole('alert')).toHaveFocus();
    });

    it('mientras se reintenta el aviso anterior desaparece', async () => {
        let finish!: (value: unknown) => void;
        updateTransaction.mockResolvedValueOnce({ success: false, error: 'Rechazado por el ledger.' }).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
        const dialog = await open({ ...base });
        const submit = async () => act(async () => { fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar cambios' }).closest('form')!); });
        await submit();
        await within(dialog).findByRole('alert');
        await submit();
        expect(within(dialog).queryByRole('alert')).toBeNull();
        await act(async () => { finish(undefined); });
    });

    it('el aviso se limpia al reintentar y al reabrir', async () => {
        updateTransaction.mockResolvedValueOnce({ success: false, error: 'Rechazado por el ledger.' }).mockResolvedValueOnce({ success: false, error: 'Otro motivo.' });
        let dialog = await open({ ...base });
        const submit = async () => act(async () => { fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar cambios' }).closest('form')!); });
        await submit();
        expect(await within(dialog).findByRole('alert')).toHaveTextContent('Rechazado por el ledger.');
        await submit();
        expect(within(dialog).getAllByRole('alert')).toHaveLength(1);
        expect(within(dialog).getByRole('alert')).toHaveTextContent('Otro motivo.');
        fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar' }));
        await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
        fireEvent.click(screen.getByRole('button', { name: /Editar transacción/ }));
        dialog = await screen.findByRole('dialog');
        expect(within(dialog).queryByRole('alert')).toBeNull();
    });
});

describe('EditTransactionDialog comisiones', () => {
    beforeEach(() => updateTransaction.mockReset().mockResolvedValue(undefined));

    it('precarga la comisión registrada y la reenvía editada', async () => {
        const dialog = await open({ ...base, fees: 2.5 });
        const input = within(dialog).getByLabelText(/^Comisiones/) as HTMLInputElement;
        expect(input.value).toBe('2,5');
        fireEvent.change(input, { target: { value: '3' } });
        await act(async () => {
            fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar cambios' }).closest('form')!);
        });
        expect(updateTransaction).toHaveBeenCalledTimes(1);
        expect(updateTransaction.mock.calls[0][9]).toBe(3);
    });

    it('guardar sin tocar la comisión conserva la existente (no la pone a 0)', async () => {
        const dialog = await open({ ...base, fees: 2.5 });
        await act(async () => {
            fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar cambios' }).closest('form')!);
        });
        expect(updateTransaction.mock.calls[0][9]).toBe(2.5);
    });

    it('precarga cantidad/precio fraccionados en gramática es-ES y el guardar sin tocar conserva el valor', async () => {
        const dialog = await open({ ...base, quantity: 6.0572, price: 150.5 });
        expect((within(dialog).getByLabelText('Cantidad') as HTMLInputElement).value).toBe('6,0572');
        expect((within(dialog).getByLabelText(/^Precio/) as HTMLInputElement).value).toBe('150,5');
        await act(async () => {
            fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar cambios' }).closest('form')!);
        });
        expect(updateTransaction).toHaveBeenCalledTimes(1);
        expect(updateTransaction.mock.calls[0][4]).toBeCloseTo(6.0572, 10);
        expect(updateTransaction.mock.calls[0][5]).toBeCloseTo(150.5, 10);
    });

    it('fila sin dato de comisión: el campo va vacío y guardar sin tocarlo OMITE fees (no borra la registrada)', async () => {
        const dialog = await open(base);
        const input = within(dialog).getByLabelText(/^Comisiones/) as HTMLInputElement;
        expect(input.value).toBe('');
        await act(async () => {
            fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar cambios' }).closest('form')!);
        });
        expect(updateTransaction).toHaveBeenCalledTimes(1);
        expect(updateTransaction.mock.calls[0]).toHaveLength(10);
        expect(updateTransaction.mock.calls[0][9]).toBeUndefined();
    });

    it('fila sin dato de comisión: si el usuario teclea una, se envía', async () => {
        const dialog = await open(base);
        fireEvent.change(within(dialog).getByLabelText(/^Comisiones/), { target: { value: '4' } });
        await act(async () => {
            fireEvent.submit(within(dialog).getByRole('button', { name: 'Guardar cambios' }).closest('form')!);
        });
        expect(updateTransaction.mock.calls[0][9]).toBe(4);
    });
});
