import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

const searchStocksWithStatus = vi.fn();

vi.mock('@/lib/actions/watchlist.actions', () => ({
    addToWatchlistCanonical: vi.fn(),
}));
vi.mock('@/lib/actions/finnhub.actions', () => ({
    searchStocksWithStatus: (q: string) => searchStocksWithStatus(q),
}));
vi.mock('next/navigation', () => ({
    useRouter: () => ({ refresh: vi.fn(), push: vi.fn(), replace: vi.fn() }),
}));
vi.mock('sonner', () => ({
    toast: { success: vi.fn(), error: vi.fn() },
}));

import { addToWatchlistCanonical } from '@/lib/actions/watchlist.actions';
import WatchlistAddButton from '@/components/watchlist/WatchlistAddButton';

async function flush(ms = 0) {
    await act(async () => {
        await vi.advanceTimersByTimeAsync(ms);
    });
}

async function openDialog(followed: string[]) {
    render(<WatchlistAddButton followedSymbols={followed} />);
    fireEvent.click(screen.getByRole('button', { name: /Añadir empresa/ }));
    // El contenido del diálogo llega en chunk diferido (next/dynamic): cada
    // vuelta cede al event loop sin romper los timers fake del debounce.
    for (let i = 0; i < 50 && !screen.queryByRole('dialog'); i++) await flush(100);
    return screen.getByRole('dialog');
}

beforeAll(async () => {
    // Calienta el chunk diferido del diálogo (next/dynamic) en tiempo real,
    // antes de que los tests activen los timers fake: la primera resolución
    // del import dinámico tarda tiempo real (transform del módulo en vitest).
    await import('@/components/watchlist/WatchlistAddDialog');
});

describe('WatchlistAddButton: ticker ya seguido', () => {
    beforeEach(() => {
        vi.useFakeTimers();
        searchStocksWithStatus.mockResolvedValue([]);
    });
    afterEach(() => {
        vi.useRealTimers();
        vi.clearAllMocks();
    });

    it('dice «Ya sigues» en vez de dejar el diálogo en blanco (prueba real 27/10, AAPL)', async () => {
        const dialog = await openDialog(['AAPL', 'POOL']);
        const input = within(dialog).getByLabelText('Buscar acciones para añadir a la watchlist');
        fireEvent.change(input, { target: { value: 'aapl' } });
        await flush(300);
        expect(within(dialog).getByText(/Ya sigues «AAPL»/)).toBeInTheDocument();
        expect(within(dialog).queryByRole('button', { name: /por su símbolo/ })).not.toBeInTheDocument();
    });

    it('tras añadirlo desde la búsqueda NO dice «Ya sigues»: el alta acaba de confirmarse', async () => {
        // Prod 7-dic-2026 (cuenta Instinct Audit): al elegir MCD en el buscador el
        // alta salía bien (toast «MCD añadido a la watchlist») pero el diálogo
        // mostraba a la vez «Ya sigues «MCD»: está en tu watchlist». El buscador
        // deja el símbolo escrito al elegir (TickerSearchInput.choose) y el alta
        // lo mete en `followed` de sesión, disparando el aviso alreadyFollowed.
        const { addToWatchlistCanonical } = await import('@/lib/actions/watchlist.actions');
        vi.mocked(addToWatchlistCanonical).mockResolvedValue({ success: true } as never);
        searchStocksWithStatus.mockResolvedValue({
            status: 'ok',
            stocks: [{ symbol: 'MCD', name: "McDonald's Corp", exchange: '', type: '', isInWatchlist: false }],
        } as never);
        const dialog = await openDialog([]);
        const input = within(dialog).getByLabelText('Buscar acciones para añadir a la watchlist');
        fireEvent.focus(input);
        fireEvent.change(input, { target: { value: 'mcdonald' } });
        await flush(400);
        fireEvent.click(screen.getByRole('option', { name: /MCD/ }));
        await flush(400);
        expect(vi.mocked(addToWatchlistCanonical)).toHaveBeenCalledWith('MCD', "McDonald's Corp");
        expect(within(dialog).queryByText(/Ya sigues/)).not.toBeInTheDocument();
    });

    it('ni tras el refresh del servidor: «Ya sigues» no reaparece cuando la prop se actualiza (sonda auditor #6961)', async () => {
        // El alta hace router.refresh() y la página devuelve followedSymbols ya
        // con MCD; con la prop viva el aviso reaparecía a los pocos cientos de
        // ms. El conjunto «seguido al abrir» queda congelado y el aviso no vuelve.
        const { addToWatchlistCanonical } = await import('@/lib/actions/watchlist.actions');
        vi.mocked(addToWatchlistCanonical).mockResolvedValue({ success: true } as never);
        searchStocksWithStatus.mockResolvedValue({
            status: 'ok',
            stocks: [{ symbol: 'MCD', name: "McDonald's Corp", exchange: '', type: '', isInWatchlist: false }],
        } as never);
        const { rerender } = render(<WatchlistAddButton followedSymbols={[]} />);
        fireEvent.click(screen.getByRole('button', { name: /Añadir empresa/ }));
        for (let i = 0; i < 50 && !screen.queryByRole('dialog'); i++) await flush(100);
        const dialog = screen.getByRole('dialog');
        const input = within(dialog).getByLabelText('Buscar acciones para añadir a la watchlist');
        fireEvent.focus(input);
        fireEvent.change(input, { target: { value: 'mcdonald' } });
        await flush(400);
        fireEvent.click(screen.getByRole('option', { name: /MCD/ }));
        await flush(400);
        expect(vi.mocked(addToWatchlistCanonical)).toHaveBeenCalledWith('MCD', "McDonald's Corp");
        // Lo que llega tras router.refresh(): la prop ya incluye MCD.
        rerender(<WatchlistAddButton followedSymbols={['MCD']} />);
        await flush(300);
        expect(within(dialog).queryByText(/Ya sigues/)).not.toBeInTheDocument();
    });

    it('al REABRIR el diálogo el aviso vuelve para lo ya seguido (sonda reapertura auditor #6961)', async () => {
        // El contenido queda montado al cerrar (openedOnce): el conjunto
        // «seguido al abrir» no puede congelarse en el montaje, sino en cada
        // apertura; si no, reabrir y escribir MCD dejaba el diálogo en blanco
        // (bug del 27/10 reabierto): sin botón (prop viva) y sin aviso.
        const { addToWatchlistCanonical } = await import('@/lib/actions/watchlist.actions');
        vi.mocked(addToWatchlistCanonical).mockResolvedValue({ success: true } as never);
        searchStocksWithStatus.mockResolvedValue({
            status: 'ok',
            stocks: [{ symbol: 'MCD', name: "McDonald's Corp", exchange: '', type: '', isInWatchlist: false }],
        } as never);
        const { rerender } = render(<WatchlistAddButton followedSymbols={[]} />);
        fireEvent.click(screen.getByRole('button', { name: /Añadir empresa/ }));
        for (let i = 0; i < 50 && !screen.queryByRole('dialog'); i++) await flush(100);
        const input = within(screen.getByRole('dialog')).getByLabelText('Buscar acciones para añadir a la watchlist');
        fireEvent.focus(input);
        fireEvent.change(input, { target: { value: 'mcdonald' } });
        await flush(400);
        fireEvent.click(screen.getByRole('option', { name: /MCD/ }));
        await flush(400);
        rerender(<WatchlistAddButton followedSymbols={['MCD']} />);
        await flush(100);
        // Cerrar con Escape y reabrir: el aviso debe volver para lo ya seguido.
        fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
        await flush(100);
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /Añadir empresa/ }));
        for (let i = 0; i < 50 && !screen.queryByRole('dialog'); i++) await flush(100);
        const dialog = screen.getByRole('dialog');
        const input2 = within(dialog).getByLabelText('Buscar acciones para añadir a la watchlist');
        fireEvent.change(input2, { target: { value: 'MCD' } });
        await flush(300);
        expect(within(dialog).getByText(/Ya sigues «MCD»/)).toBeInTheDocument();
    });

    it('no muestra el aviso para un ticker que no sigues', async () => {
        const dialog = await openDialog(['AAPL']);
        const input = within(dialog).getByLabelText('Buscar acciones para añadir a la watchlist');
        fireEvent.change(input, { target: { value: 'KKR' } });
        await flush(300);
        expect(within(dialog).queryByText(/Ya sigues/)).not.toBeInTheDocument();
    });
});

it('opens from the one-shot query after prefetch events without creating membership', async () => {
    window.history.replaceState({}, '', '/watchlist?anadir=1');
    render(<WatchlistAddButton followedSymbols={[]} />);
    expect(window.location.search).not.toContain('anadir=1');
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
});

it('prefetches on focus and pointerdown without opening the add dialog', () => {
    window.history.replaceState({}, '', '/watchlist');
    render(<WatchlistAddButton followedSymbols={[]} />);
    const trigger = screen.getByRole('button', { name: /Añadir empresa/ });
    fireEvent.focus(trigger); fireEvent.pointerDown(trigger);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
});

describe('desde un foro a la watchlist', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        searchStocksWithStatus.mockResolvedValue([]);
    });
    afterEach(() => {
        window.history.replaceState({}, '', '/watchlist');
    });

    it('precarga el símbolo una vez y espera la decisión explícita, incluso con dos gatillos', async () => {
        window.history.replaceState({}, '', '/watchlist?sort=name&anadir=1&simbolo=brk.b#lista');
        render(<><WatchlistAddButton followedSymbols={[]} /><WatchlistAddButton followedSymbols={[]} /></>);

        const dialog = within(await screen.findByRole('dialog'));
        expect(dialog.getByLabelText('Buscar acciones para añadir a la watchlist')).toHaveValue('BRK.B');
        expect(window.location.search + window.location.hash).toBe('?sort=name#lista');
        expect(dialog.queryByText('¿No aparece en la lista?')).toBeNull();
        expect(searchStocksWithStatus).not.toHaveBeenCalled();
        expect(addToWatchlistCanonical).not.toHaveBeenCalled();

        vi.mocked(addToWatchlistCanonical).mockResolvedValueOnce({ success: true });
        await act(async () => { fireEvent.click(dialog.getByRole('button', { name: /Añadir «BRK.B»/ })); });
        expect(addToWatchlistCanonical).toHaveBeenCalledExactlyOnceWith('BRK.B', undefined);
    });

    it('si ya se sigue, lo dice sin ofrecer duplicar el alta y permite cambiar de empresa', async () => {
        window.history.replaceState({}, '', '/watchlist?anadir=1&simbolo=msft');
        render(<WatchlistAddButton followedSymbols={['MSFT']} />);
        const dialog = within(await screen.findByRole('dialog'));
        expect(dialog.getByText(/Ya sigues «MSFT»/)).toBeVisible();
        expect(dialog.queryByRole('button', { name: /Añadir «MSFT»/ })).toBeNull();
        fireEvent.change(dialog.getByLabelText('Buscar acciones para añadir a la watchlist'), { target: { value: 'nvda' } });
        expect(dialog.getByRole('button', { name: /Añadir «NVDA»/ })).toBeVisible();
        expect(addToWatchlistCanonical).not.toHaveBeenCalled();
    });

    it.each(['../otra-ruta', 'una empresa', 'ABCDEFGHIJK', '.'])('no precarga ni busca un valor no válido: %s', async symbol => {
        window.history.replaceState({}, '', '/watchlist?anadir=1&simbolo=' + encodeURIComponent(symbol));
        render(<WatchlistAddButton followedSymbols={[]} />);
        const dialog = within(await screen.findByRole('dialog'));
        expect(dialog.getByLabelText('Buscar acciones para añadir a la watchlist')).toHaveValue('');
        expect(dialog.queryByRole('button', { name: /Añadir «/ })).toBeNull();
        expect(searchStocksWithStatus).not.toHaveBeenCalled();
        expect(addToWatchlistCanonical).not.toHaveBeenCalled();
    });
});
