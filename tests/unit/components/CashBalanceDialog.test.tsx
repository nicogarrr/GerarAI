import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const savePortfolioCash = vi.hoisted(() => vi.fn());
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));

vi.mock('@/lib/actions/portfolio.actions', () => ({ savePortfolioCash }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('sonner', () => ({ toast }));

import CashBalanceDialog from '@/components/portfolio/CashBalanceDialog';
beforeEach(() => { savePortfolioCash.mockReset(); toast.success.mockReset(); toast.error.mockReset(); });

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

describe('CashBalanceDialog: errores y cierre', () => {
    it('error del servidor permanece visible sin cerrar ni celebrar', async () => {
        savePortfolioCash.mockResolvedValue({ ok: false, message: 'No se puede guardar esta divisa' });
        render(<CashBalanceDialog baseCurrency="USD" />);
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        fireEvent.change(await screen.findByLabelText(/saldo disponible/i), { target: { value: '20' } });
        fireEvent.click(screen.getByRole('button', { name: /guardar saldo/i }));
        expect(await screen.findByRole('alert')).toHaveTextContent('No se puede guardar esta divisa');
        expect(screen.getByRole('dialog')).toBeInTheDocument();
        expect(toast.success).not.toHaveBeenCalled();
        expect(screen.getByRole('button', { name: /guardar saldo/i })).toBeEnabled();
    });
    it.each(['USD', ''])('divisa inicial usa base %s o EUR si vacía; cancelar cierra sin guardar', async (baseCurrency) => {
        render(<CashBalanceDialog baseCurrency={baseCurrency} />);
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        expect(await screen.findByRole('combobox')).toHaveValue(baseCurrency || 'EUR');
        fireEvent.click(screen.getByRole('button', { name: /cancelar/i }));
        await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
        expect(savePortfolioCash).not.toHaveBeenCalled();
    });
    it('cerrar con Escape no guarda', async () => {
        render(<CashBalanceDialog baseCurrency="EUR" />);
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        await screen.findByRole('dialog');
        fireEvent.keyDown(document, { key: 'Escape' });
        await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
        expect(savePortfolioCash).not.toHaveBeenCalled();
    });
});
