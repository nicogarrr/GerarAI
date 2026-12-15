import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const refresh = vi.hoisted(() => vi.fn());
const savePortfolioCash = vi.hoisted(() => vi.fn());
const getPortfolioCashBalances = vi.hoisted(() => vi.fn());
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));

vi.mock('@/lib/actions/portfolio.actions', () => ({ savePortfolioCash, getPortfolioCashBalances }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh }) }));
vi.mock('sonner', () => ({ toast }));

import CashBalanceDialog from '@/components/portfolio/CashBalanceDialog';
beforeEach(() => { refresh.mockReset(); savePortfolioCash.mockReset(); getPortfolioCashBalances.mockReset().mockResolvedValue([]); toast.success.mockReset(); toast.error.mockReset(); });

describe('CashBalanceDialog', () => {
    it('guarda el saldo con coma decimal y la divisa elegida', async () => {
        savePortfolioCash.mockResolvedValue({ ok: true, currency: 'EUR', balance: 2500.5 });
        render(<CashBalanceDialog baseCurrency="EUR" />);

        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        fireEvent.change(await screen.findByLabelText(/saldo total/i), { target: { value: '2500,50' } });
        fireEvent.click(screen.getByRole('button', { name: /guardar saldo/i }));

        await waitFor(() => expect(savePortfolioCash).toHaveBeenCalledWith(expect.objectContaining({
            currency: 'EUR',
            balance: 2500.5,
        })));
        expect(toast.success).toHaveBeenCalled();
        await waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
        await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        expect(await screen.findByLabelText(/saldo total/i)).toHaveValue('');
    });

    it('precarga el saldo actual y suma sin borrar el existente', async () => {
        getPortfolioCashBalances.mockResolvedValue([{ currency: 'EUR', balance: 1000, as_of: '2026-11-30' }]);
        savePortfolioCash.mockResolvedValue({ ok: true, currency: 'EUR', balance: 1250 });
        render(<CashBalanceDialog baseCurrency="EUR" />);

        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        expect(await screen.findByText(/Saldo actual:/)).toBeInTheDocument();
        await waitFor(() => expect(screen.getByLabelText(/saldo total/i)).toHaveValue('1000'));
        fireEvent.change(screen.getByLabelText(/operación/i), { target: { value: 'add' } });
        fireEvent.change(screen.getByLabelText(/importe a sumar/i), { target: { value: '250' } });
        fireEvent.click(screen.getByRole('button', { name: /guardar saldo/i }));

        await waitFor(() => expect(savePortfolioCash).toHaveBeenCalledWith(expect.objectContaining({
            currency: 'EUR',
            balance: 1250,
        })));
    });

    it('no llama al servidor con un saldo inválido', async () => {
        render(<CashBalanceDialog baseCurrency="EUR" />);
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        fireEvent.change(await screen.findByLabelText(/saldo total/i), { target: { value: 'mañana' } });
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
        fireEvent.change(await screen.findByLabelText(/saldo total/i), { target: { value: '20' } });
        fireEvent.click(screen.getByRole('button', { name: /guardar saldo/i }));
        expect(await screen.findByRole('alert')).toHaveTextContent('No se puede guardar esta divisa');
        expect(screen.getByRole('dialog')).toBeInTheDocument();
        expect(toast.success).not.toHaveBeenCalled();
        expect(screen.getByRole('button', { name: /guardar saldo/i })).toBeEnabled();
    });
    it.each(['USD', ''])('divisa inicial usa base %s o EUR si vacía; cancelar cierra sin guardar', async (baseCurrency) => {
        render(<CashBalanceDialog baseCurrency={baseCurrency} />);
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        expect(await screen.findByLabelText('Divisa')).toHaveValue(baseCurrency || 'EUR');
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

it('guarda la divisa y la fecha elegidas, no las iniciales', async () => {
    savePortfolioCash.mockResolvedValue({ ok: true, currency: 'CHF', balance: 125.5 });
    render(<CashBalanceDialog baseCurrency="EUR" />);
    fireEvent.click(screen.getByRole('button', { name: /caja/i }));
    fireEvent.change(await screen.findByLabelText('Divisa'), { target: { value: 'CHF' } });
    await waitFor(() => expect(screen.getByRole('button', { name: /guardar saldo/i })).toBeEnabled());
    fireEvent.change(screen.getByLabelText(/saldo total/i), { target: { value: '125,50' } });
    fireEvent.change(document.getElementById('cash-date')!, { target: { value: '2026-10-15' } });
    fireEvent.click(screen.getByRole('button', { name: /guardar saldo/i }));
    await waitFor(() => expect(savePortfolioCash).toHaveBeenCalledWith({ currency: 'CHF', balance: 125.5, asOf: '2026-10-15' }));
});

describe('CashBalanceDialog: fijar, cargar y sumar desde cero', () => {
    it('fijar sobre una fila agregada con saldo 1000 guarda lo tecleado, no la suma', async () => {
        getPortfolioCashBalances.mockResolvedValue([{ currency: 'EUR', balance: 1000, as_of: '2026-11-30' }]);
        savePortfolioCash.mockResolvedValue({ ok: true, currency: 'EUR', balance: 250 });
        render(<CashBalanceDialog baseCurrency="EUR" />);
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        await waitFor(() => expect(screen.getByLabelText(/saldo total/i)).toHaveValue('1000'));
        expect(screen.getByLabelText(/operación/i)).toHaveValue('set');
        fireEvent.change(screen.getByLabelText(/saldo total/i), { target: { value: '250' } });
        fireEvent.click(screen.getByRole('button', { name: /guardar saldo/i }));
        await waitFor(() => expect(savePortfolioCash).toHaveBeenCalledWith({ currency: 'EUR', balance: 250, asOf: '2026-11-30' }));
    });

    it('guardar está deshabilitado mientras se carga el saldo previo', async () => {
        let resolve!: (rows: Array<{ currency: string; balance: number }>) => void;
        getPortfolioCashBalances.mockImplementation(() => new Promise((r) => { resolve = r; }));
        render(<CashBalanceDialog baseCurrency="EUR" />);
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        const save = await screen.findByRole('button', { name: /guardar saldo/i });
        expect(save).toBeDisabled();
        fireEvent.change(screen.getByLabelText(/saldo total/i), { target: { value: '20' } });
        fireEvent.click(save);
        expect(savePortfolioCash).not.toHaveBeenCalled();
        await act(async () => { resolve([{ currency: 'EUR', balance: 1000 }]); });
        await waitFor(() => expect(save).toBeEnabled());
        expect(screen.getByLabelText(/saldo total/i)).toHaveValue('1000');
    });

    it('sumar en una divisa sin fila parte de cero, no de uno', async () => {
        getPortfolioCashBalances.mockResolvedValue([]);
        savePortfolioCash.mockResolvedValue({ ok: true, currency: 'EUR', balance: 25 });
        render(<CashBalanceDialog baseCurrency="EUR" />);
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        await waitFor(() => expect(screen.getByRole('button', { name: /guardar saldo/i })).toBeEnabled());
        fireEvent.change(screen.getByLabelText(/operación/i), { target: { value: 'add' } });
        fireEvent.change(screen.getByLabelText(/importe a sumar/i), { target: { value: '25' } });
        fireEvent.click(screen.getByRole('button', { name: /guardar saldo/i }));
        await waitFor(() => expect(savePortfolioCash).toHaveBeenCalledWith(expect.objectContaining({ currency: 'EUR', balance: 25 })));
    });
});

describe('CashBalanceDialog: fecha futura y carga fallida', () => {
    it('fecha futura no llama al servidor y avisa en el campo', async () => {
        render(<CashBalanceDialog baseCurrency="EUR" />);
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        fireEvent.change(await screen.findByLabelText(/saldo total/i), { target: { value: '20' } });
        fireEvent.change(document.getElementById('cash-date')!, { target: { value: '2999-01-01' } });
        fireEvent.click(screen.getByRole('button', { name: /guardar saldo/i }));
        expect(await screen.findByRole('alert')).toHaveTextContent(/no puede ser futura/i);
        expect(document.getElementById('cash-date')).toHaveAttribute('aria-invalid', 'true');
        expect(savePortfolioCash).not.toHaveBeenCalled();
    });

    it('si la carga del saldo falla, «Sumar» queda deshabilitado (no parte de cero)', async () => {
        getPortfolioCashBalances.mockRejectedValue(new Error('caído'));
        render(<CashBalanceDialog baseCurrency="EUR" />);
        fireEvent.click(screen.getByRole('button', { name: /caja/i }));
        expect(await screen.findByRole('alert')).toBeInTheDocument();
        const addOption = screen.getByRole('option', { name: /sumar importe/i }) as HTMLOptionElement;
        expect(addOption.disabled).toBe(true);
        expect(screen.getByLabelText(/operación/i)).toHaveValue('set');
    });
});
