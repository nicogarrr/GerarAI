import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { createTranslator } from '@/lib/i18n/translate';
import { ScreenerPricesPending } from '@/components/screener/ScreenerPricesPending';

const refresh = vi.fn();
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh }) }));

const retryHref = '/screener?sector=Health%20Care&orden=cambio&dir=asc&q=MSFT';
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); refresh.mockClear(); });

describe('/screener: respuesta vacía con refresco en curso', () => {
    it.each([
        ['es', /Cargando precios/, 'La actualización de precios está tardando', 'Reintentar'],
        ['en', /Loading market prices/, 'The price update is taking longer than expected', 'Retry'],
    ] as const)('acota la espera visible, mantiene el foco y sondea con tope (%s)', async (locale, loading, delayed, retry) => {
        vi.useFakeTimers();
        const fetch = vi.fn();
        vi.stubGlobal('fetch', fetch);
        const t = createTranslator(locale);
        render(<ScreenerPricesPending retryHref={retryHref} labels={{
            initial: t('screener.loadingPrices'), delayed: t('screener.pricesDelayed'),
            lastRead: t('screener.pricesLastReadPending'), retry: t('common.actions.retry'),
        }} />);
        const notice = screen.getByRole('status');
        const link = screen.getByRole('link', { name: retry });
        expect(link).toHaveAttribute('href', retryHref);
        link.focus();
        expect(notice).toHaveTextContent(loading);
        await act(async () => { vi.advanceTimersByTime(11_999); });
        expect(notice).toHaveTextContent(loading);
        await act(async () => { vi.advanceTimersByTime(1); });
        expect(notice).toHaveTextContent(delayed);
        expect(notice).not.toHaveTextContent(loading);
        for (let i = 0; i < 12; i += 1) {
            await act(async () => { vi.advanceTimersByTime(4_000); });
        }
        expect(notice).toHaveTextContent(delayed);
        expect(link).toHaveFocus();
        expect(fetch).not.toHaveBeenCalled();
        // Sondeo acotado: 8 refrescos y para (antes: ninguno, espera manual).
        expect(refresh).toHaveBeenCalledTimes(8);
    });
});
