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
});
