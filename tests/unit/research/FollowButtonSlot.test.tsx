import { PassThrough } from 'node:stream';
import { renderToPipeableStream } from 'react-dom/server.node';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import FollowButtonSlot from '@/components/research/FollowButtonSlot';
import { getCompanyFollowState } from '@/lib/actions/company-follow.actions';
import { WATCHLIST_FOLLOW_STATE_BUDGET_MS } from '@/lib/watchlist/read-budget';

const m = vi.hoisted(() => ({ read: vi.fn(), add: vi.fn(), remove: vi.fn() }));
vi.mock('@/lib/actions/watchlist.actions', () => ({
    getWatchlistState: m.read,
    addToWatchlist: m.add,
    removeFromWatchlist: m.remove,
}));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: vi.fn() }));

beforeEach(() => { vi.resetAllMocks(); });
afterEach(() => { vi.useRealTimers(); });

async function show() {
    const membership = getCompanyFollowState('MSFT');
    await act(async () => {
        render(<main><h1>MSFT</h1>
            <FollowButtonSlot symbol="MSFT" company="Microsoft" membership={membership} />
        </main>);
    });
}

describe('seguimiento en la ficha', () => {
    it('entrega el título de la ficha por streaming antes de conocer el seguimiento', async () => {
        let finish!: (value: boolean) => void;
        const membership = new Promise<boolean>(resolve => { finish = resolve; });
        const output = new PassThrough();
        const reader = output[Symbol.asyncIterator]();
        const stream = renderToPipeableStream(
            <main><h1>MSFT</h1>
                <FollowButtonSlot symbol="MSFT" company="Microsoft" membership={membership} />
            </main>,
            { onShellReady: () => { stream.pipe(output); } },
        );
        try {
            const shell = String((await reader.next()).value);
            expect(shell).toContain('<h1>MSFT</h1>');
            expect(shell).toContain('aria-busy="true"');
            expect(shell).not.toContain('aria-pressed=');
            finish(true);
            let final = '';
            for await (const chunk of output) final += String(chunk);
            expect(final).toContain('aria-pressed="true"');
        } finally {
            stream.abort();
            output.destroy();
        }
    });

    it.each([
        { items: [{ symbol: 'msft' }], expected: 'true' },
        { items: [{ symbol: 'NVDA' }], expected: 'false' },
        { items: [], expected: 'false' },
    ])('solo muestra un estado accionable tras una lectura válida: $expected', async ({ items, expected }) => {
        m.read.mockResolvedValue({ items, unavailable: false });
        await show();
        expect(await screen.findByRole('button')).toHaveAttribute('aria-pressed', expected);
        expect(m.read).toHaveBeenCalledTimes(1);
        expect(m.add).not.toHaveBeenCalled();
        expect(m.remove).not.toHaveBeenCalled();
    });

    it('mantiene la empresa y carga únicamente el seguimiento, sin un falso Seguir', async () => {
        let finish!: (value: unknown) => void;
        m.read.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
        await show();
        expect(screen.getByRole('heading', { name: 'MSFT' })).toBeVisible();
        expect(screen.getByRole('status')).toHaveAttribute('aria-busy', 'true');
        expect(screen.queryByRole('button')).toBeNull();
        await act(async () => finish({ items: [{ symbol: 'MSFT' }], unavailable: false }));
        expect(await screen.findByRole('button')).toHaveAttribute('aria-pressed', 'true');
    });

    it('si el servidor devuelve lista vacía por error, solo ofrece reintentar la lectura', async () => {
        m.read.mockResolvedValueOnce({ items: [], unavailable: true })
            .mockResolvedValueOnce({ items: [{ symbol: 'MSFT' }], unavailable: false });
        await show();
        const retry = await screen.findByRole('button', { name: /no disponible.*Reintentar/i });
        expect(retry).not.toHaveAttribute('aria-pressed');
        expect(m.read).toHaveBeenCalledTimes(1);
        fireEvent.click(retry);
        await waitFor(() => expect(screen.getByRole('button')).toHaveAttribute('aria-pressed', 'true'));
        expect(m.read).toHaveBeenCalledTimes(2);
        expect(m.add).not.toHaveBeenCalled();
        expect(m.remove).not.toHaveBeenCalled();
    });

    it('un timeout no permite mutaciones y la respuesta tardía no suplanta el reintento', async () => {
        vi.useFakeTimers();
        let finish!: (value: unknown) => void;
        m.read.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }))
            .mockResolvedValueOnce({ items: [], unavailable: false });
        await show();
        await act(async () => { await vi.advanceTimersByTimeAsync(WATCHLIST_FOLLOW_STATE_BUDGET_MS); });
        const retry = screen.getByRole('button', { name: /Reintentar/i });
        await act(async () => { fireEvent.click(retry); });
        await act(async () => finish({ items: [{ symbol: 'MSFT' }], unavailable: false }));
        expect(screen.getByRole('button')).toHaveAttribute('aria-pressed', 'false');
        expect(m.read).toHaveBeenCalledTimes(2);
        expect(m.add).not.toHaveBeenCalled();
        expect(m.remove).not.toHaveBeenCalled();
    });

    it('reconcilia dos lecturas false con un alta local confirmada entre ellas', async () => {
        const first = Promise.resolve(false);
        const next = Promise.resolve(false);
        m.add.mockResolvedValue({ success: true });
        let view!: ReturnType<typeof render>;
        await act(async () => {
            view = render(<FollowButtonSlot symbol="MSFT" company="Microsoft" membership={first} />);
        });
        const control = screen.getByRole('button');
        await act(async () => fireEvent.click(control));
        expect(control).toHaveAttribute('aria-pressed', 'true');
        await act(async () => view.rerender(<FollowButtonSlot symbol="MSFT" company="Microsoft Inc." membership={first} />));
        expect(control).toHaveAttribute('aria-pressed', 'true');
        await act(async () => view.rerender(<FollowButtonSlot symbol="MSFT" company="Microsoft Inc." membership={next} />));
        expect(screen.getByRole('button')).toBe(control);
        expect(control).toHaveAttribute('aria-pressed', 'false');
        expect(m.add).toHaveBeenCalledTimes(1);
    });

    it('una lectura lenta pero dentro del presupuesto de seguimiento no cae en Reintentar', async () => {
        // Regresión: la pertenencia heredaba el corte de fila de 2,8 s y
        // una respuesta válida a los ~5 s (motor contendido) se pintaba
        // «Seguir no disponible · Reintentar» en bucle.
        vi.useFakeTimers();
        m.read.mockImplementation(() => new Promise(resolve => {
            setTimeout(() => resolve({ items: [{ symbol: 'MSFT' }], unavailable: false }), 5_000);
        }));
        const membership = getCompanyFollowState('MSFT');
        await act(async () => { await vi.advanceTimersByTimeAsync(5_000); });
        await expect(membership).resolves.toBe(true);
    });

    it('con la lectura caída, un positivo de la última copia buena se muestra; un negativo no se inventa', async () => {
        m.read.mockResolvedValue({ items: [{ symbol: 'MSFT' }], unavailable: true, stale: true });
        await expect(getCompanyFollowState('MSFT')).resolves.toBe(true);
        await expect(getCompanyFollowState('NVDA')).resolves.toBeNull();
    });

    it('un rechazo inesperado conserva el estado desconocido', async () => {
        m.read.mockRejectedValue(new Error('offline'));
        expect(await getCompanyFollowState('MSFT')).toBeNull();
    });
});
