import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const savePortfolioCash = vi.hoisted(() => vi.fn());
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));

vi.mock('@/lib/actions/portfolio.actions', () => ({ savePortfolioCash }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('sonner', () => ({ toast }));

import CashBalanceDialog from '@/components/portfolio/CashBalanceDialog';

describe('CashBalanceDialog', () => {
    it('guarda el saldo con coma decimal y la divisa elegida', async () => {
        savePortfolioCash.mockResolvedValue({ ok: true, currency: 'EUR', balance: 2500.5 });
        render(<CashBalanceDialog baseCurrency="EUR" />);

        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        fireEvent.change(await screen.findByLabelText(/saldo disponible/i), { target: { value: '2500,50' } });
        fireEvent.click(screen.getByRole('button', { name: /guardar saldo/i }));

        await waitFor(() => expect(savePortfolioCash).toHaveBeenCalledWith(expect.objectContaining({
            currency: 'EUR',
            balance: 2500.5,
        })));
        expect(toast.success).toHaveBeenCalled();
    });

    it('no llama al servidor con un saldo inválido', async () => {
        render(<CashBalanceDialog baseCurrency="EUR" />);
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        fireEvent.change(await screen.findByLabelText(/saldo disponible/i), { target: { value: 'mañana' } });
        fireEvent.click(screen.getByRole('button', { name: /guardar saldo/i }));

        await waitFor(() => expect(screen.getByRole('alert')).toBeInTheDocument());
        expect(savePortfolioCash).not.toHaveBeenCalled();
    });
});
