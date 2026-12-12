import { act, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ServiceStatusBanner } from '@/components/system/ServiceStatusBanner';

/**
 * Equipo 4 (resiliencia): la banda de estado sondeaba /api/backend-status
 * cada 60 s también con la pestaña oculta, a diferencia del resto de
 * sondeos (LiveMarketsPanel, WatchlistRefreshButton, ManualDemoPanel).
 * En red floja eso es gasto de datos y batería sin nadie mirando.
 */
describe('ServiceStatusBanner: sondeo solo con la pestaña visible', () => {
    let visibility: DocumentVisibilityState = 'visible';

    beforeEach(() => {
        vi.useFakeTimers();
        visibility = 'visible';
        Object.defineProperty(document, 'visibilityState', {
            configurable: true,
            get: () => visibility,
        });
        vi.stubGlobal('fetch', vi.fn(async () => Response.json({ status: 'down' }, { status: 503 })));
    });

    afterEach(() => {
        vi.useRealTimers();
        vi.unstubAllGlobals();
    });

    it('oculta no sondea; al volver a visible comprueba al instante', async () => {
        render(<ServiceStatusBanner />);
        await act(async () => { await Promise.resolve(); await Promise.resolve(); await Promise.resolve(); });
        expect(fetch).toHaveBeenCalledTimes(1);
        expect(screen.getByRole('status')).toBeInTheDocument();

        visibility = 'hidden';
        await act(async () => { await vi.advanceTimersByTimeAsync(180_000); });
        expect(fetch).toHaveBeenCalledTimes(1);

        visibility = 'visible';
        await act(async () => {
            document.dispatchEvent(new Event('visibilitychange'));
            await Promise.resolve();
        });
        expect(fetch).toHaveBeenCalledTimes(2);

        await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
        expect(fetch).toHaveBeenCalledTimes(3);
    });
});
