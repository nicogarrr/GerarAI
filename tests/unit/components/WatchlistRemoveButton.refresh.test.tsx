import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
const { remove, refresh, success, showError } = vi.hoisted(() => ({ remove: vi.fn(), refresh: vi.fn(), success: vi.fn(), showError: vi.fn() }));
vi.mock('@/lib/actions/watchlist.actions', () => ({ removeFromWatchlist: remove }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh }) }));
vi.mock('sonner', () => ({ toast: { success } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: showError }));
import WatchlistRemoveButton from '@/components/watchlist/WatchlistRemoveButton';
import { WatchlistMembership, WatchlistEntry, WatchlistCount } from '@/components/watchlist/WatchlistMembership';

// El paginador separa «Página x de y» en su propio span (NBSP/huérfanos 390px):
// hay que casar por textContent normalizado, no por texto plano.
const byTextContent = (text: string) => (_: string, el?: Element | null) =>
    (el?.textContent ?? '').replace(/\s+/g, ' ').trim() === text;
function clickRemove() {
    fireEvent.click(screen.getByRole('button', { name: 'Quitar AAPL de la watchlist' }));
    fireEvent.click(screen.getByRole('button', { name: 'Quitar de la watchlist' }));
}

function View() {
    return <WatchlistMembership><WatchlistCount symbols={['AAPL', 'MSFT']} page={1} totalPages={1} /><WatchlistEntry as="article" symbol="AAPL"><span>AAPL card</span><WatchlistRemoveButton symbol="AAPL" /></WatchlistEntry><table><tbody><WatchlistEntry as="tr" symbol="AAPL"><td>AAPL row</td></WatchlistEntry></tbody></table><WatchlistEntry as="article" symbol="MSFT"><span>MSFT card</span></WatchlistEntry></WatchlistMembership>;
}
describe('Confirmed watchlist removal while server refresh is pending', () => {
    beforeEach(() => vi.clearAllMocks());
    it('hides mobile card and desktop row and updates count immediately after success', async () => {
        remove.mockResolvedValue({ success: true });
        render(<View />);
        clickRemove();
        await waitFor(() => expect(success).toHaveBeenCalled());
        expect(screen.queryByText('AAPL card')).not.toBeInTheDocument();
        expect(screen.queryByText('AAPL row')).not.toBeInTheDocument();
        expect(screen.getByText('MSFT card')).toBeInTheDocument();
        expect(screen.getByText(byTextContent('1 empresa · Página 1 de 1'))).toBeInTheDocument();
        expect(refresh).toHaveBeenCalledOnce();
    });
    it('keeps membership and count unchanged on failure', async () => {
        remove.mockResolvedValue({ success: false, message: 'Error' });
        render(<View />);
        clickRemove();
        await waitFor(() => expect(showError).toHaveBeenCalled());
        expect(screen.getByText('AAPL card')).toBeInTheDocument();
        expect(screen.getByText(byTextContent('2 empresas · Página 1 de 1'))).toBeInTheDocument();
        expect(refresh).not.toHaveBeenCalled();
    });
    it('a thrown request keeps the entry and can retry successfully', async () => {
        const error = new Error('Offline');
        remove.mockRejectedValueOnce(error).mockResolvedValueOnce({ success: true });
        render(<View />);
        clickRemove();
        await waitFor(() => expect(showError).toHaveBeenCalledWith(error, { onRetry: expect.any(Function) }));
        expect(screen.getByText('AAPL card')).toBeInTheDocument();
        expect(screen.getByRole('button')).toBeEnabled();
        expect(refresh).not.toHaveBeenCalled();
        await act(async () => { await showError.mock.calls[0][1].onRetry(); });
        expect(remove).toHaveBeenCalledTimes(2);
        expect(screen.queryByText('AAPL card')).not.toBeInTheDocument();
        expect(screen.queryByText('AAPL row')).not.toBeInTheDocument();
        expect(screen.getByText(byTextContent('1 empresa · Página 1 de 1'))).toBeInTheDocument();
        expect(refresh).toHaveBeenCalledOnce();
    });
    it('an unsuccessful response exposes retry and never flashes a success', async () => {
        remove.mockResolvedValueOnce({ success: false }).mockResolvedValueOnce({ success: true });
        render(<View />);
        clickRemove();
        await waitFor(() => expect(showError).toHaveBeenCalledWith('No se pudo eliminar de la watchlist', { onRetry: expect.any(Function) }));
        expect(success).not.toHaveBeenCalled();
        expect(screen.getByText(byTextContent('2 empresas · Página 1 de 1'))).toBeInTheDocument();
        await act(async () => { await showError.mock.calls[0][1].onRetry(); });
        expect(success).toHaveBeenCalledWith('AAPL eliminado de la watchlist');
        expect(screen.getByText(byTextContent('1 empresa · Página 1 de 1'))).toBeInTheDocument();
    });
    it('does not replay a failed removal after a newer confirmation succeeds', async () => {
        remove.mockRejectedValueOnce(new Error('Offline')).mockResolvedValue({ success: true });
        render(<View />);
        clickRemove();
        await waitFor(() => expect(showError).toHaveBeenCalledOnce());
        const retryOld = showError.mock.calls[0][1].onRetry;
        clickRemove();
        await waitFor(() => expect(success).toHaveBeenCalledOnce());
        // The user can now add AAPL again. A lingering toast cannot remove it.
        await act(async () => { await retryOld(); });
        expect(remove).toHaveBeenCalledTimes(2);
        expect(success).toHaveBeenCalledOnce();
    });
    it('ignores a stale removal toast after leaving the page', async () => {
        remove.mockRejectedValueOnce(new Error('Offline')).mockResolvedValue({ success: true });
        const { unmount } = render(<View />);
        clickRemove();
        await waitFor(() => expect(showError).toHaveBeenCalledOnce());
        const retryOld = showError.mock.calls[0][1].onRetry;
        unmount();
        await act(async () => { await retryOld(); });
        expect(remove).toHaveBeenCalledOnce();
        expect(refresh).not.toHaveBeenCalled();
    });
    it('retries once when the same toast is activated twice while pending', async () => {
        let resolve!: (value: { success: boolean }) => void;
        remove.mockRejectedValueOnce(new Error('Offline'))
            .mockImplementation(() => new Promise((done) => { resolve = done; }));
        render(<View />);
        clickRemove();
        await waitFor(() => expect(showError).toHaveBeenCalledOnce());
        const retry = showError.mock.calls[0][1].onRetry;
        await act(async () => { void retry(); void retry(); });
        expect(remove).toHaveBeenCalledTimes(2);
        await act(async () => { resolve({ success: true }); });
        expect(success).toHaveBeenCalledOnce();
    });
    it('does not remove before the server confirms the DELETE', async () => {
        let resolve!: (value: { success: boolean }) => void;
        remove.mockReturnValue(new Promise((done) => { resolve = done; }));
        render(<View />);
        clickRemove();
        expect(screen.getByText('AAPL card')).toBeInTheDocument();
        expect(screen.getByRole('button')).toBeDisabled();
        await act(async () => resolve({ success: true }));
        expect(screen.queryByText('AAPL card')).not.toBeInTheDocument();
    });
});
