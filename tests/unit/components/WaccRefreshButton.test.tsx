import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const refreshCompanyWacc = vi.hoisted(() => vi.fn());
const toast = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn() }));

vi.mock('@/lib/actions/research.actions', () => ({ refreshCompanyWacc }));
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
});
