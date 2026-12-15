import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';

const h = vi.hoisted(() => ({ add: vi.fn(), refresh: vi.fn(), success: vi.fn(), showError: vi.fn() }));
vi.mock('@/lib/actions/watchlist.actions', () => ({ addToWatchlistCanonical: h.add }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: h.refresh }) }));
vi.mock('sonner', () => ({ toast: { success: h.success } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: h.showError }));
vi.mock('@/components/search/TickerSearchInput', () => ({
    TickerSearchInput: (p: any) => (
        <div>
            <input aria-label="q" value={p.value} disabled={p.disabled} onChange={(e) => p.onValueChange(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') p.onEnterWithoutResults?.(p.value); }} />
            <button onClick={() => p.onSelect({ symbol: 'SAN.MC', name: 'Santander', exchange: 'BME', type: 'EQ', isInWatchlist: false })}>pick-san</button>
            <button onClick={() => p.onSelect({ symbol: 'AAPL', name: '', exchange: '', type: '', isInWatchlist: false })}>pick-aapl</button>
            <output data-testid="disabled">{p.disabledSymbols.join(',')}</output>
        </div>
    ),
}));
import WatchlistAddButton from '@/components/watchlist/WatchlistAddButton';
import { LocaleProvider } from '@/lib/i18n/client';

async function open(followed: string[] = [], locale: 'es' | 'en' = 'es') {
    render(<LocaleProvider locale={locale}><WatchlistAddButton followedSymbols={followed} /></LocaleProvider>);
    fireEvent.click(screen.getByRole('button', { name: locale === 'es' ? /Añadir empresa/ : /Add company/ }));
    // El contenido del diálogo llega en chunk diferido (next/dynamic).
    return within(await screen.findByRole('dialog'));
}
const type = (d: Awaited<ReturnType<typeof open>>, v: string) => fireEvent.change(d.getByLabelText('q'), { target: { value: v } });

beforeEach(() => vi.clearAllMocks());

describe('WatchlistAddButton alta', () => {
    it('seleccionar un resultado lo anade con su nombre, avisa y refresca', async () => {
        h.add.mockResolvedValue({ success: true });
        const d = await open();
        fireEvent.click(d.getByText('pick-san'));
        await waitFor(() => expect(h.success).toHaveBeenCalledWith('SAN.MC añadido a la watchlist'));
        expect(h.add).toHaveBeenCalledWith('SAN.MC', 'Santander');
        expect(h.refresh).toHaveBeenCalled();
        expect(d.getByTestId('disabled').textContent).toContain('SAN.MC');
    });

    it('sin nombre pasa undefined, no cadena vacia', async () => {
        h.add.mockResolvedValue({ success: true });
        const d = await open();
        fireEvent.click(d.getByText('pick-aapl'));
        await waitFor(() => expect(h.add).toHaveBeenCalledWith('AAPL', undefined));
    });

    it('un ticker ya seguido no se vuelve a anadir', async () => {
        const d = await open(['aapl']);
        fireEvent.click(d.getByText('pick-aapl'));
        expect(h.add).not.toHaveBeenCalled();
        expect(d.getByTestId('disabled').textContent).toBe('AAPL');
    });

    it.each([['es', 'Ya sigues «AAPL»: está en tu watchlist.'], ['en', 'You already follow “AAPL”: it is in your watchlist.']] as const)(
        'duplicado de servidor en %s: marca como seguido y localiza el aviso', async (locale, duplicateMessage) => {
            h.add.mockResolvedValue({ success: false, code: 'duplicate', message: 'already exists' });
            const d = await open([], locale);
            fireEvent.click(d.getByText('pick-aapl'));
            await waitFor(() => expect(h.showError).toHaveBeenCalledWith('already exists', expect.objectContaining({ duplicateMessage })));
            expect(d.getByTestId('disabled').textContent).toContain('AAPL');
            expect(h.success).not.toHaveBeenCalled();
        },
    );

    it('otro error: no se marca como seguido, texto de reserva y reintento', async () => {
        h.add.mockResolvedValue({ success: false });
        const d = await open();
        fireEvent.click(d.getByText('pick-aapl'));
        await waitFor(() => expect(h.showError).toHaveBeenCalled());
        expect(h.showError.mock.calls[0][0]).toBe('No se pudo añadir a la watchlist');
        expect(d.getByTestId('disabled').textContent).toBe('');
        h.add.mockResolvedValue({ success: true });
        h.showError.mock.calls[0][1].onRetry();
        await waitFor(() => expect(h.success).toHaveBeenCalledWith('AAPL añadido a la watchlist'));
    });

    it('excepcion: showErrorToast y se puede volver a intentar', async () => {
        h.add.mockRejectedValue(new Error('net'));
        const d = await open();
        fireEvent.click(d.getByText('pick-aapl'));
        await waitFor(() => expect(h.showError).toHaveBeenCalled());
        expect(d.getByLabelText('q')).not.toBeDisabled();
    });

    it('mientras anade: estado Anadiendo y buscador desactivado', async () => {
        let resolve!: (v: unknown) => void;
        h.add.mockReturnValue(new Promise((r) => { resolve = r; }));
        const d = await open();
        fireEvent.click(d.getByText('pick-aapl'));
        expect(await d.findByText('Añadiendo AAPL…')).toBeInTheDocument();
        expect(d.getByLabelText('q')).toBeDisabled();
        fireEvent.click(d.getByText('pick-san'));
        expect(h.add).toHaveBeenCalledTimes(1);
        resolve({ success: false });
        await waitFor(() => expect(d.queryByText('Añadiendo AAPL…')).not.toBeInTheDocument());
    });
});

describe('WatchlistAddButton alta manual por simbolo', () => {
    it('texto con forma de ticker ofrece anadir en mayusculas y lo guarda sin nombre', async () => {
        h.add.mockResolvedValue({ success: true });
        const d = await open();
        type(d, ' kkr ');
        fireEvent.click(d.getByRole('button', { name: 'Añadir «KKR» por su símbolo' }));
        await waitFor(() => expect(h.add).toHaveBeenCalledWith('KKR', undefined));
    });

    it('Enter sin sugerencias añade lo escrito por su símbolo (antes no hacía nada)', async () => {
        h.add.mockResolvedValue({ success: true });
        const d = await open();
        type(d, ' kkr ');
        fireEvent.keyDown(d.getByLabelText('q'), { key: 'Enter' });
        await waitFor(() => expect(h.add).toHaveBeenCalledWith('KKR', undefined));
    });

    it('Enter con un texto que no es ticker o ya seguido no añade nada', async () => {
        const d = await open(['AAPL']);
        type(d, 'no es ticker!');
        fireEvent.keyDown(d.getByLabelText('q'), { key: 'Enter' });
        type(d, 'aapl');
        fireEvent.keyDown(d.getByLabelText('q'), { key: 'Enter' });
        expect(h.add).not.toHaveBeenCalled();
    });

    it.each([['', 0], ['   ', 0], ['no es ticker!', 0], ['a'.repeat(40), 0]])('%j no ofrece alta manual', async (value) => {
        const d = await open();
        type(d, value as string);
        expect(d.queryByRole('button', { name: /por su símbolo/ })).not.toBeInTheDocument();
    });

    it('un ticker ya seguido no ofrece alta manual y dice que ya se sigue', async () => {
        const d = await open(['KKR']);
        type(d, 'kkr');
        expect(d.queryByRole('button', { name: /por su símbolo/ })).not.toBeInTheDocument();
        expect(d.getByText(/Ya sigues «KKR»/)).toBeInTheDocument();
    });
});
