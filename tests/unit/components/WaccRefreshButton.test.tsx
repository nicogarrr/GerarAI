import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const refreshCompanyWacc = vi.hoisted(() => vi.fn());
const showErrorToast = vi.hoisted(() => vi.fn());
const toast = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn() }));

vi.mock('@/lib/actions/research.actions', () => ({ refreshCompanyWacc }));
vi.mock('@/lib/toast', () => ({ showErrorToast }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('sonner', () => ({ toast }));

import WaccRefreshButton from '@/components/research/WaccRefreshButton';

describe('WaccRefreshButton', () => {
    beforeEach(() => {
        vi.clearAllMocks();
    });

    it('no celebra un 200 si el backend sigue sin beta o capitalización', async () => {
        refreshCompanyWacc.mockResolvedValue({ missing: ['beta'], riskFreeUnavailableForCurrency: null });
        render(<WaccRefreshButton ticker="AAPL" />);

        fireEvent.click(screen.getByRole('button', { name: /calcular wacc/i }));

        await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(/beta/i));
        expect(toast.warning).toHaveBeenCalledWith(expect.stringContaining('beta'));
        expect(toast.success).not.toHaveBeenCalled();
    });

    it('celebra solo cuando no falta ningún input', async () => {
        refreshCompanyWacc.mockResolvedValue({ missing: [], riskFreeUnavailableForCurrency: null });
        render(<WaccRefreshButton ticker="AAPL" />);

        fireEvent.click(screen.getByRole('button', { name: /calcular wacc/i }));

        await waitFor(() => expect(toast.success).toHaveBeenCalled());
        expect(screen.queryByRole('status')).not.toBeInTheDocument();
        expect(toast.warning).not.toHaveBeenCalled();
    });

    it('fallo de red: el Reintentar del toast recalcula el WACC', async () => {
        refreshCompanyWacc.mockRejectedValueOnce(new Error('Failed to fetch')).mockResolvedValue({ missing: [], riskFreeUnavailableForCurrency: null });
        render(<WaccRefreshButton ticker="AAPL" />);

        fireEvent.click(screen.getByRole('button', { name: /calcular wacc/i }));
        await waitFor(() => expect(showErrorToast).toHaveBeenCalledTimes(1));
        const retry = showErrorToast.mock.calls[0][1].onRetry as () => void;
        retry();

        await waitFor(() => expect(toast.success).toHaveBeenCalled());
        expect(refreshCompanyWacc).toHaveBeenCalledTimes(2);
        expect(refreshCompanyWacc.mock.calls[1]).toEqual(['AAPL']);
    });

    it('Reintentar con un cálculo en curso no duplica el envío', async () => {
        let release: (value: unknown) => void = () => {};
        refreshCompanyWacc.mockRejectedValueOnce(new Error('Failed to fetch'))
            .mockReturnValue(new Promise((r) => { release = r as (value: unknown) => void; }));
        render(<WaccRefreshButton ticker="AAPL" />);

        fireEvent.click(screen.getByRole('button', { name: /calcular wacc/i }));
        await waitFor(() => expect(showErrorToast).toHaveBeenCalledTimes(1));
        fireEvent.click(screen.getByRole('button', { name: /calcular wacc/i }));
        await waitFor(() => expect(refreshCompanyWacc).toHaveBeenCalledTimes(2));
        const retry = showErrorToast.mock.calls[0][1].onRetry as () => void;
        retry();

        await new Promise((r) => setTimeout(r, 0));
        expect(refreshCompanyWacc).toHaveBeenCalledTimes(2);
        expect(toast.success).not.toHaveBeenCalled();
        // No dejar la transición colgada: una promesa sin resolver fuga al
        // siguiente test (cola de act de React 19) y bloquea sus transiciones.
        release({ missing: [], riskFreeUnavailableForCurrency: null });
        await waitFor(() => expect(toast.success).toHaveBeenCalled());
    });

    it('el Reintentar pasa por startTransition: el botón queda ocupado durante el reintento', async () => {
        // Mutante superviviente de #6603: onRetry sin startTransition => pending
        // no se activa en el reintento y la guarda de busy no existe por esa vía.
        let release: (value: unknown) => void = () => {};
        refreshCompanyWacc.mockRejectedValueOnce(new Error('Failed to fetch'))
            .mockReturnValueOnce(new Promise((r) => { release = r as (value: unknown) => void; }));
        render(<WaccRefreshButton ticker="AAPL" />);

        fireEvent.click(screen.getByRole('button', { name: /calcular wacc/i }));
        await waitFor(() => expect(showErrorToast).toHaveBeenCalledTimes(1));
        const retry = showErrorToast.mock.calls[0][1].onRetry as () => void;
        retry();

        const busy = await screen.findByRole('button', { name: /calculando wacc/i });
        expect(busy).toBeDisabled();
        expect(busy).toHaveAttribute('aria-busy', 'true');
        release({ missing: [], riskFreeUnavailableForCurrency: null });
        await waitFor(() => expect(toast.success).toHaveBeenCalled());
    });
});
