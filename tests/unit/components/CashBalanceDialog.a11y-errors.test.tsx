import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const savePortfolioCash = vi.hoisted(() => vi.fn());
const getPortfolioCashBalances = vi.hoisted(() => vi.fn());
vi.mock('@/lib/actions/portfolio.actions', () => ({ savePortfolioCash, getPortfolioCashBalances }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import CashBalanceDialog from '@/components/portfolio/CashBalanceDialog';

beforeEach(() => { savePortfolioCash.mockReset(); getPortfolioCashBalances.mockReset().mockResolvedValue([]); });

describe('Saldo de caja: errores accesibles', () => {
    it('un importe inválido marca el campo, lo enlaza con el mensaje y le da el foco', async () => {
        render(<CashBalanceDialog baseCurrency="EUR" />);
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        const amount = await screen.findByLabelText(/saldo total/i);
        fireEvent.change(amount, { target: { value: 'mañana' } });
        fireEvent.click(screen.getByRole('button', { name: /guardar saldo/i }));
        await waitFor(() => expect(amount).toHaveAttribute('aria-invalid', 'true'));
        expect(document.getElementById(amount.getAttribute('aria-describedby')!)).toBe(screen.getByRole('alert'));
        expect(amount).toHaveFocus();
        expect(savePortfolioCash).not.toHaveBeenCalled();
        fireEvent.change(amount, { target: { value: '10' } });
        expect(amount).not.toHaveAttribute('aria-invalid');
    });

    it('un rechazo del servidor no marca el importe como inválido', async () => {
        savePortfolioCash.mockResolvedValue({ ok: false, message: 'No se pudo guardar.' });
        render(<CashBalanceDialog baseCurrency="EUR" />);
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        const amount = await screen.findByLabelText(/saldo total/i);
        fireEvent.change(amount, { target: { value: '10' } });
        fireEvent.click(screen.getByRole('button', { name: /guardar saldo/i }));
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo guardar.');
        expect(amount).not.toHaveAttribute('aria-invalid');
    });

    it('si falla la carga del saldo ofrece Reintentar y vuelve a pedirlo', async () => {
        getPortfolioCashBalances.mockRejectedValueOnce(new Error('x')).mockResolvedValue([{ currency: 'EUR', balance: 1000, as_of: '2026-11-30' }]);
        render(<CashBalanceDialog baseCurrency="EUR" />);
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        fireEvent.click(await screen.findByRole('button', { name: 'Reintentar' }));
        expect(await screen.findByText(/Saldo actual:/)).toBeInTheDocument();
        expect(getPortfolioCashBalances).toHaveBeenCalledTimes(2);
        expect(screen.queryByRole('button', { name: 'Reintentar' })).toBeNull();
    });

    it('un error de guardado no ofrece Reintentar', async () => {
        savePortfolioCash.mockResolvedValue({ ok: false, message: 'No se pudo guardar.' });
        render(<CashBalanceDialog baseCurrency="EUR" />);
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        fireEvent.change(await screen.findByLabelText(/saldo total/i), { target: { value: '10' } });
        fireEvent.click(screen.getByRole('button', { name: /guardar saldo/i }));
        await screen.findByRole('alert');
        expect(screen.queryByRole('button', { name: 'Reintentar' })).toBeNull();
    });

    it('tras un reintento correcto, un error de guardado posterior no arrastra el Reintentar', async () => {
        getPortfolioCashBalances.mockRejectedValueOnce(new Error('x')).mockResolvedValue([]);
        savePortfolioCash.mockResolvedValue({ ok: false, message: 'No se pudo guardar.' });
        render(<CashBalanceDialog baseCurrency="EUR" />);
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        fireEvent.click(await screen.findByRole('button', { name: 'Reintentar' }));
        await waitFor(() => expect(getPortfolioCashBalances).toHaveBeenCalledTimes(2));
        fireEvent.change(await screen.findByLabelText(/saldo total/i), { target: { value: '10' } });
        fireEvent.click(screen.getByRole('button', { name: /guardar saldo/i }));
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo guardar.');
        expect(screen.queryByRole('button', { name: 'Reintentar' })).toBeNull();
    });

    it('cerrar con Cancelar y reabrir no deja aria-invalid ni describedby huérfano', async () => {
        render(<CashBalanceDialog baseCurrency="EUR" />);
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        fireEvent.change(await screen.findByLabelText(/saldo total/i), { target: { value: 'mañana' } });
        fireEvent.click(screen.getByRole('button', { name: /guardar saldo/i }));
        await screen.findByRole('alert');
        fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }));
        await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        const amount = await screen.findByLabelText(/saldo total/i);
        expect(amount).not.toHaveAttribute('aria-invalid');
        expect(amount).not.toHaveAttribute('aria-describedby');
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('Escape y reabrir no deja aria-invalid ni alerta huérfana', async () => {
        render(<CashBalanceDialog baseCurrency="EUR" />);
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        fireEvent.change(await screen.findByLabelText(/saldo total/i), { target: { value: 'mañana' } });
        fireEvent.click(screen.getByRole('button', { name: /guardar saldo/i }));
        await screen.findByRole('alert');
        fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
        await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        const amount = await screen.findByLabelText(/saldo total/i);
        expect(amount).not.toHaveAttribute('aria-invalid');
        expect(amount).not.toHaveAttribute('aria-describedby');
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it.each([['fuera de rango', '100000000000000000'], ['más de dos decimales', '10,1234']])(
        'un importe %s se avisa en el campo sin llamar al servidor',
        async (_label, value) => {
            render(<CashBalanceDialog baseCurrency="EUR" />);
            fireEvent.click(screen.getByRole('button', { name: /caja/i }));
            const amount = await screen.findByLabelText(/saldo total/i);
            fireEvent.change(amount, { target: { value } });
            fireEvent.click(screen.getByRole('button', { name: /guardar saldo/i }));
            await waitFor(() => expect(amount).toHaveAttribute('aria-invalid', 'true'));
            expect(screen.getByRole('alert')).toHaveTextContent('Escribe un saldo válido');
            expect(amount).toHaveFocus();
            expect(savePortfolioCash).not.toHaveBeenCalled();
        },
    );

    it.each([['negativo (margen)', '-500', -500], ['dos decimales', '1234,56', 1234.56]])(
        'un saldo %s sigue siendo válido y se envía',
        async (_label, value, expected) => {
            savePortfolioCash.mockResolvedValue({ ok: true, currency: 'EUR', balance: expected });
            render(<CashBalanceDialog baseCurrency="EUR" />);
            fireEvent.click(screen.getByRole('button', { name: /caja/i }));
            fireEvent.change(await screen.findByLabelText(/saldo total/i), { target: { value } });
            fireEvent.click(screen.getByRole('button', { name: /guardar saldo/i }));
            await waitFor(() => expect(savePortfolioCash).toHaveBeenCalledWith(expect.objectContaining({ balance: expected })));
        },
    );

    it('sumar un importe que deja el total fuera de rango se avisa en el campo', async () => {
        getPortfolioCashBalances.mockResolvedValue([{ currency: 'EUR', balance: 9000000000000000, as_of: null }]);
        render(<CashBalanceDialog baseCurrency="EUR" />);
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        await screen.findByRole('dialog');
        await waitFor(() => expect(getPortfolioCashBalances).toHaveBeenCalled());
        const mode = document.getElementById('cash-mode') as HTMLSelectElement;
        await waitFor(() => expect(screen.getByLabelText(/saldo total/i)).toHaveValue('9000000000000000'));
        fireEvent.change(mode, { target: { value: 'add' } });
        fireEvent.change(await screen.findByLabelText(/importe a sumar/i), { target: { value: '2000000000000000' } });
        fireEvent.click(screen.getByRole('button', { name: /guardar saldo/i }));
        await waitFor(() => expect(screen.getByLabelText(/importe a sumar/i)).toHaveAttribute('aria-invalid', 'true'));
        expect(savePortfolioCash).not.toHaveBeenCalled();
    });

    it.each([[0.1, '0,2', 0.3], [1234.56, '0,07', 1234.63], [100.1, '200,2', 300.3], [1000.01, '2000,02', 3000.03]])(
        'sumar %s + %s envía el total redondeado a céntimos (%s), no ruido de coma flotante',
        async (current, add, expected) => {
            getPortfolioCashBalances.mockResolvedValue([{ currency: 'EUR', balance: current, as_of: null }]);
            savePortfolioCash.mockResolvedValue({ ok: true, currency: 'EUR', balance: expected });
            render(<CashBalanceDialog baseCurrency="EUR" />);
            fireEvent.click(screen.getByRole('button', { name: /caja/i }));
            await screen.findByRole('dialog');
            await waitFor(() => expect(screen.getByLabelText(/saldo total/i)).not.toHaveValue(''));
            fireEvent.change(document.getElementById('cash-mode') as HTMLSelectElement, { target: { value: 'add' } });
            fireEvent.change(await screen.findByLabelText(/importe a sumar/i), { target: { value: add } });
            fireEvent.click(screen.getByRole('button', { name: /guardar saldo/i }));
            await waitFor(() => expect(savePortfolioCash).toHaveBeenCalledOnce());
            expect(savePortfolioCash.mock.calls[0][0].balance).toBe(expected);
        },
    );
});
