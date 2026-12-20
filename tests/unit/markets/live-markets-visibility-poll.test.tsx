import { act, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ getLiveMarketGroup: vi.fn(async () => null) }));
vi.mock('@/lib/actions/live-quotes.actions', () => ({ getLiveMarketGroup: mocks.getLiveMarketGroup }));

import { LiveMarketsPanel } from '@/components/markets/LiveMarketsPanel';
import { LocaleProvider } from '@/lib/i18n/client';

function setVisibility(state: DocumentVisibilityState) {
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => state });
}

describe('sondeo de mercados en directo', () => {
    beforeEach(() => {
        vi.useFakeTimers();
        setVisibility('visible');
        mocks.getLiveMarketGroup.mockClear();
    });

    afterEach(() => {
        vi.useRealTimers();
        setVisibility('visible');
    });

    it('al recuperar la conexión solo actualiza la pestaña visible y no duplica peticiones', async () => {
        setVisibility('hidden');
        render(<LocaleProvider locale="es"><LiveMarketsPanel initial={null} /></LocaleProvider>);
        await act(async () => { window.dispatchEvent(new Event('online')); });
        expect(mocks.getLiveMarketGroup).not.toHaveBeenCalled();
        setVisibility('visible');
        await act(async () => {
            window.dispatchEvent(new Event('online'));
            window.dispatchEvent(new Event('online'));
        });
        expect(mocks.getLiveMarketGroup.mock.calls).toEqual([['indice', true]]);
    });

    it('sondea cada 30 segundos con la pestaña visible', async () => {
        render(<LocaleProvider locale="es"><LiveMarketsPanel initial={null} /></LocaleProvider>);
        // Dos minutos en dos pasos con las microtareas drenadas: en una sola
        // llamada síncrona el segundo tick llega con la primera lectura aún
        // pendiente y loadingRef la descarta (comportamiento correcto, no
        // sondeo perdido).
        await act(async () => { vi.advanceTimersByTime(60_000); });
        await act(async () => { vi.advanceTimersByTime(60_000); });
        expect(mocks.getLiveMarketGroup).toHaveBeenCalledTimes(2);
        // Solo el grupo visible: las demás pestañas no se sondean.
        expect(mocks.getLiveMarketGroup.mock.calls).toEqual([['indice', true], ['indice', true]]);
    });

    it('una petición pendiente no se duplica en el siguiente minuto', async () => {
        mocks.getLiveMarketGroup.mockImplementationOnce(() => new Promise<null>(() => {}));
        render(<LocaleProvider locale="es"><LiveMarketsPanel initial={null} /></LocaleProvider>);
        await act(async () => { vi.advanceTimersByTime(60_000); });
        await act(async () => { vi.advanceTimersByTime(60_000); });
        // La primera sigue en vuelo: el segundo minuto no lanza otra.
        expect(mocks.getLiveMarketGroup).toHaveBeenCalledTimes(1);
    });

    it('no sondea con la pestaña oculta y refresca al volver', async () => {
        render(<LocaleProvider locale="es"><LiveMarketsPanel initial={null} /></LocaleProvider>);
        setVisibility('hidden');
        await act(async () => {
            vi.advanceTimersByTime(300_000);
        });
        expect(mocks.getLiveMarketGroup).not.toHaveBeenCalled();

        setVisibility('visible');
        await act(async () => {
            document.dispatchEvent(new Event('visibilitychange'));
        });
        expect(mocks.getLiveMarketGroup).toHaveBeenCalledTimes(1);
    });
});
