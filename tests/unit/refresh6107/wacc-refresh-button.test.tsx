import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({
    refresh: vi.fn(), routerRefresh: vi.fn(), success: vi.fn(), error: vi.fn(),
}));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: m.routerRefresh }) }));
vi.mock('sonner', () => ({ toast: { success: (...a: unknown[]) => m.success(...a) } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: (...a: unknown[]) => m.error(...a) }));
vi.mock('@/lib/actions/research.actions', () => ({ refreshCompanyWacc: (...a: unknown[]) => m.refresh(...a) }));
import WaccRefreshButton from '@/components/research/WaccRefreshButton';

beforeEach(() => {
    Object.values(m).forEach((fn) => { fn.mockReset(); });
});

describe('WaccRefreshButton', () => {
    it('ok: llama a la acción con el ticker, avisa del éxito y refresca la ruta', async () => {
        m.refresh.mockResolvedValue(undefined);
        render(<WaccRefreshButton ticker="AAPL" />);
        const button = screen.getByRole('button', { name: 'Calcular WACC con fuentes' });
        expect(button).toBeEnabled();
        expect(button).toHaveAttribute('aria-busy', 'false');
        fireEvent.click(button);
        await waitFor(() => expect(m.routerRefresh).toHaveBeenCalledTimes(1));
        expect(m.refresh).toHaveBeenCalledWith('AAPL');
        expect(m.success).toHaveBeenCalledWith('WACC actualizado. Regenera la tesis para aplicarlo.');
        expect(m.error).not.toHaveBeenCalled();
    });

    it('error: enseña el error y NO dice éxito ni refresca', async () => {
        const failure = new Error('backend caído');
        m.refresh.mockImplementation(() => Promise.reject(failure));
        render(<WaccRefreshButton ticker="AAPL" />);
        fireEvent.click(screen.getByRole('button'));
        await waitFor(() => expect(m.error).toHaveBeenCalledWith(failure));
        expect(m.success).not.toHaveBeenCalled();
        expect(m.routerRefresh).not.toHaveBeenCalled();
        await waitFor(() => expect(screen.getByRole('button')).toBeEnabled());
    });

    it('pending: mientras calcula está deshabilitado, aria-busy y con la etiqueta «Calculando»', async () => {
        let resolve!: () => void;
        m.refresh.mockImplementation(() => new Promise<void>((r) => { resolve = r; }));
        render(<WaccRefreshButton ticker="AAPL" />);
        fireEvent.click(screen.getByRole('button'));
        const busy = await screen.findByRole('button', { name: 'Calculando WACC…' });
        expect(busy).toBeDisabled();
        expect(busy).toHaveAttribute('aria-busy', 'true');
        expect(busy.querySelector('svg')).toHaveClass('animate-spin');
        fireEvent.click(busy);
        expect(m.refresh).toHaveBeenCalledTimes(1);
        await act(async () => { resolve(); });
        const idle = await screen.findByRole('button', { name: 'Calcular WACC con fuentes' });
        expect(idle).toBeEnabled();
        expect(idle.querySelector('svg')).not.toHaveClass('animate-spin');
    });
});
