import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const refreshCompanyWacc = vi.hoisted(() => vi.fn());
const showErrorToast = vi.hoisted(() => vi.fn());
const toast = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn() }));

vi.mock('@/lib/actions/research.actions', () => ({ refreshCompanyWacc }));
vi.mock('@/lib/toast', () => ({ showErrorToast }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('sonner', () => ({ toast }));

import WaccRefreshButton from '@/components/research/WaccRefreshButton';

describe('WaccRefreshButton', () => {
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
        refreshCompanyWacc.mockRejectedValueOnce(new Error('Failed to fetch')).mockReturnValue(new Promise(() => {}));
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
    });
});
