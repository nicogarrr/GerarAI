import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { refresh } = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh }) }));

import WatchlistRefreshButton from '@/components/watchlist/WatchlistRefreshButton';

const setVisibility = (state: DocumentVisibilityState) => {
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => state });
};

describe('WatchlistRefreshButton', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        setVisibility('visible');
        vi.useFakeTimers();
    });
    afterEach(() => {
        vi.useRealTimers();
    });

    it('el botón vuelve a resolver la página sin recargarla', () => {
        render(<WatchlistRefreshButton />);
        fireEvent.click(screen.getByRole('button', { name: /actualizar/i }));
        expect(refresh).toHaveBeenCalledOnce();
    });

    it('se actualiza solo cada minuto con la pestaña visible', () => {
        render(<WatchlistRefreshButton />);
        act(() => vi.advanceTimersByTime(59_000));
        expect(refresh).not.toHaveBeenCalled();
        act(() => vi.advanceTimersByTime(1_000));
        expect(refresh).toHaveBeenCalledOnce();
        act(() => vi.advanceTimersByTime(60_000));
        expect(refresh).toHaveBeenCalledTimes(2);
    });

    it('no gasta lecturas con la pestaña oculta', () => {
        setVisibility('hidden');
        render(<WatchlistRefreshButton />);
        act(() => vi.advanceTimersByTime(180_000));
        expect(refresh).not.toHaveBeenCalled();
    });
});
