import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({
    quotes: vi.fn(), all: vi.fn(), routerRefresh: vi.fn(), success: vi.fn(), warning: vi.fn(), error: vi.fn(),
}));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: m.routerRefresh }) }));
vi.mock('sonner', () => ({ toast: { success: (...a: unknown[]) => m.success(...a), warning: (...a: unknown[]) => m.warning(...a) } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: (...a: unknown[]) => m.error(...a) }));
vi.mock('@/lib/actions/portfolio.actions', () => ({
    refreshPortfolioQuotes: (...a: unknown[]) => m.quotes(...a),
    updateAllPortfolioPrices: (...a: unknown[]) => m.all(...a),
}));
import RefreshPortfolioButton from '@/components/portfolio/RefreshPortfolioButton';

beforeEach(() => {
    Object.values(m).forEach((fn) => { fn.mockReset(); });
});
afterEach(() => { vi.useRealTimers(); });

const click = () => fireEvent.click(screen.getByRole('button'));

describe('RefreshPortfolioButton', () => {
    it('ok: refresca solo cotizaciones de posiciones, avisa éxito y refresca la ruta sin fallback', async () => {
        m.quotes.mockResolvedValue({});
        render(<RefreshPortfolioButton userId="u1" />);
        click();
        await waitFor(() => expect(m.routerRefresh).toHaveBeenCalledTimes(1));
        expect(m.quotes).toHaveBeenCalledWith('u1');
        expect(m.all).not.toHaveBeenCalled();
        expect(m.success).toHaveBeenCalledTimes(1);
        expect(m.warning).not.toHaveBeenCalled();
        expect(m.error).not.toHaveBeenCalled();
    });

    it('si el proveedor falla cae a updateAllPortfolioPrices con toast.warning (no éxito)', async () => {
        m.quotes.mockImplementation(() => Promise.reject(new Error('proveedor')));
        m.all.mockResolvedValue({});
        render(<RefreshPortfolioButton userId="u1" />);
        click();
        await waitFor(() => expect(m.routerRefresh).toHaveBeenCalledTimes(1));
        expect(m.all).toHaveBeenCalledWith('u1');
        expect(m.warning).toHaveBeenCalledTimes(1);
        expect(m.success).not.toHaveBeenCalled();
        expect(m.error).not.toHaveBeenCalled();
    });

    it('si también falla el fallback muestra el error con reintento y no refresca la ruta', async () => {
        const failure = new Error('todo caído');
        m.quotes.mockImplementation(() => Promise.reject(new Error('proveedor')));
        m.all.mockImplementation(() => Promise.reject(failure));
        render(<RefreshPortfolioButton userId="u1" />);
        click();
        await waitFor(() => expect(m.error).toHaveBeenCalledTimes(1));
        expect(m.error.mock.calls[0][0]).toBe(failure);
        expect(typeof m.error.mock.calls[0][1].onRetry).toBe('function');
        expect(m.routerRefresh).not.toHaveBeenCalled();
        expect(m.warning).not.toHaveBeenCalled();
        expect(m.success).not.toHaveBeenCalled();
    });

    it('el reintento del toast vuelve a lanzar el refresco', async () => {
        m.quotes.mockImplementationOnce(() => Promise.reject(new Error('a')));
        m.all.mockImplementationOnce(() => Promise.reject(new Error('b')));
        render(<RefreshPortfolioButton userId="u1" />);
        click();
        await waitFor(() => expect(m.error).toHaveBeenCalled());
        m.quotes.mockResolvedValue({});
        await m.error.mock.calls[0][1].onRetry();
        expect(m.quotes).toHaveBeenCalledTimes(2);
        expect(m.success).toHaveBeenCalledTimes(1);
    });

    it('mientras refresca queda deshabilitado con aria-busy y se rehabilita 1 s después', async () => {
        vi.useFakeTimers();
        m.quotes.mockResolvedValue({});
        render(<RefreshPortfolioButton userId="u1" />);
        const button = screen.getByRole('button');
        expect(button).toBeEnabled();
        expect(button).toHaveAttribute('aria-busy', 'false');
        await act(async () => { click(); await vi.advanceTimersByTimeAsync(0); });
        expect(screen.getByRole('button')).toBeDisabled();
        expect(screen.getByRole('button')).toHaveAttribute('aria-busy', 'true');
        expect(screen.getByRole('button').querySelector('svg')).toHaveClass('animate-spin');
        await act(async () => { await vi.advanceTimersByTimeAsync(999); });
        expect(screen.getByRole('button')).toBeDisabled();
        await act(async () => { await vi.advanceTimersByTimeAsync(2); });
        expect(screen.getByRole('button')).toBeEnabled();
    });
});
