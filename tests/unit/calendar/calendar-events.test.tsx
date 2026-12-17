// Server component traducido con getT(): lib/i18n/server lee la cookie de
// locale vía next/headers; sin cookie se usa el idioma solicitado.
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => undefined }),
    headers: async () => new Headers({ 'accept-language': 'es-ES' }),
}));
// El aviso 429 (ResearchRateLimited) reintenta con router.refresh().
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
import { render, screen } from '@testing-library/react';
import { openInfoTips } from './info-tips';
import { describe, expect, it, vi } from 'vitest';

/**
 * CalendarEvents: agrupa por fecha, pinta el aviso ámbar cuando el calendario
 * viene degradado y convierte un backend caído en pantalla de reintento (sin
 * disfrazar otros errores). Los estados vacíos ya los cubre
 * calendar-page-empty.test.tsx.
 */
vi.mock('@/components/calendar/CompanyLogo', () => ({
    CompanyLogo: ({ ticker }: { ticker: string }) => <span data-testid="logo">{ticker}</span>,
}));
vi.mock('@/components/system/BackendOfflineAutoRetry', () => ({
    BackendOfflineAutoRetry: () => null,
    ScopedBackendOfflineRetry: () => null,
}));
const isBackendUnavailableError = vi.fn();
vi.mock('@/lib/backend-offline', () => ({ isBackendUnavailableError: (e: unknown) => isBackendUnavailableError(e) }));

import { isValidElement, type ComponentProps } from 'react';
import BackendOffline from '@/components/system/BackendOffline';
import { CalendarEvents } from '@/components/calendar/CalendarEvents';
import { AppError } from '@/lib/types/errors';
import type { CatalystCalendar, CatalystEvent } from '@/lib/actions/catalysts.actions';

const event = (over: Partial<CatalystEvent>): CatalystEvent => ({
    date: '2026-11-10', ticker: 'AAPL', type: 'earnings', title: 'Resultados',
    detail: 'BPA estimado 1,50, tras el cierre', source: 'nasdaq', origin: 'cartera', ...over,
});
const calendar = (over: Partial<CatalystCalendar>): CatalystCalendar => ({
    status: 'ok', desde: '2026-11-09', hasta: '2026-11-23', held_count: 1,
    watchlist_count: 0, count: 1, events: [event({})], errors: [], ...over,
});
const show = async (cal: CatalystCalendar) => render(await CalendarEvents({ calendarPromise: Promise.resolve(cal) }));

describe('CalendarEvents', () => {
    it('agrupa por fecha: un encabezado por día y cada evento bajo su día', async () => {
        await show(calendar({
            count: 3,
            events: [
                event({ date: '2026-11-12', ticker: 'MSFT' }),
                event({ date: '2026-11-10', ticker: 'AAPL' }),
                event({ date: '2026-11-10', ticker: 'NVDA', type: 'dividend_ex', title: 'Ex-dividendo', detail: '0,83 por acción' }),
            ],
        }));
        const headings = await screen.findAllByRole('heading', { level: 2 });
        expect(headings).toHaveLength(2);
        // Orden cronológico ascendente aunque lleguen al revés (10 antes que 12).
        expect(headings[0].textContent).toContain('10');
        expect(headings[1].textContent).toContain('12');
        expect(screen.getAllByTestId('logo')).toHaveLength(3);
        expect(screen.getAllByText('MSFT').length).toBeGreaterThan(0);
        expect(screen.getByText('0,83 por acción')).toBeInTheDocument();
    });

    it('duplicado del mismo hecho: una fila, resumen y ticker enlazado táctil', async () => {
        await show(calendar({
            count: 2,
            events: [event({}), event({ origin: 'watchlist', detail: null })],
        }));
        expect(screen.getAllByTestId('logo')).toHaveLength(1);
        expect(screen.getByText(/Qué viene:/)).toBeInTheDocument();
        expect(screen.getByText(/Nada requiere acción inmediata/)).toBeInTheDocument();
        const link = screen.getByRole('link', { name: 'AAPL' });
        expect(link).toHaveAttribute('href', '/research/AAPL');
        expect(link.className).toContain('min-h-11');
    });

    it('etiqueta el tipo en español y marca el origen watchlist', async () => {
        await show(calendar({ events: [event({ type: 'dividend_ex', origin: 'watchlist' })], watchlist_count: 1 }));
        expect(await screen.findByText('Ex-dividendo')).toBeInTheDocument();
        expect(screen.getByText('Watchlist')).toBeInTheDocument();
    });

    it('una acción corporativa pinta su título, no la etiqueta genérica', async () => {
        await show(calendar({ events: [event({ type: 'corporate_action', title: 'Split', detail: 'ratio 4' })] }));
        expect(await screen.findByText('Split')).toBeInTheDocument();
        expect(screen.getByText('ratio 4')).toBeInTheDocument();
    });

    it('estado partial: aviso de lista posiblemente incompleta', async () => {
        await show(calendar({ status: 'partial' }));
        openInfoTips();
        expect((await screen.findAllByRole('status')).filter((notice) => notice.textContent?.includes('puede estar incompleta'))).toHaveLength(1);
    });

    it('copia caducada: declara los días servidos desde la copia guardada', async () => {
        await show(calendar({ stale_days: ['2026-11-10'] }));
        openInfoTips();
        const notices = await screen.findAllByRole('status');
        expect(notices.some((n) => /Copia guardada de .*10.* con más de una hora/.test(n.textContent ?? ''))).toBe(true);
    });

    it('sin copia caducada no pinta el aviso', async () => {
        await show(calendar({ stale_days: [] }));
        expect(screen.getAllByTestId('logo').length).toBeGreaterThan(0);
        expect(screen.queryByText(/Copia guardada/)).not.toBeInTheDocument();
    });

    it('estado unavailable sin eventos: vacío explicado en el cuerpo con reintento, nunca en blanco', async () => {
        await show(calendar({ status: 'unavailable', events: [], count: 0 }));
        // Visible sin abrir la viñeta (i): antes solo vivía dentro de ella.
        expect(await screen.findByRole('status')).toHaveTextContent('no responde');
        expect(screen.getByRole('link', { name: 'Reintentar' })).toHaveAttribute('href', '/calendar');
        // Degradado no es «sin eventos en el rango»: no debe aparecer ese mensaje.
        expect(screen.queryByText(/Sin eventos en este rango/)).not.toBeInTheDocument();
    });

    it('backend caído: la recuperación en la lista conserva un único destino para saltar al contenido', async () => {
        isBackendUnavailableError.mockReturnValueOnce(true);
        const state = await CalendarEvents({ calendarPromise: Promise.reject(new Error('connection refused')) });
        if (!isValidElement<ComponentProps<typeof BackendOffline>>(state) || state.type !== BackendOffline) {
            throw new Error('La caída debe conservar el aviso de reintento');
        }
        const { container } = render(<main id="content" tabIndex={-1}>
            <h1>Catalizadores</h1>
            {await BackendOffline(state.props)}
        </main>);
        expect(container.querySelectorAll('#content')).toHaveLength(1);
        expect(screen.getAllByRole('main')).toHaveLength(1);
        expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
        expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent(/no está disponible/);
        expect(screen.getByRole('link', { name: 'Reintentar' })).toHaveAttribute('href', '/calendar');
    });

    it('429: aviso de reintento en la lista, no pantalla de error', async () => {
        isBackendUnavailableError.mockReturnValueOnce(false);
        const throttled = new AppError('rate limited', 'RESEARCH_API_ERROR', 429, { retryAfterSeconds: 2 });
        render(await CalendarEvents({ calendarPromise: Promise.reject(throttled) }));
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('Demasiadas peticiones');
        expect(screen.queryByText(/motor de análisis desconectado/i)).not.toBeInTheDocument();

        // La cuenta atrás prometida por el texto existe y bloquea el
        // reintento hasta que acaba: nada de enlace inmediato que vuelva
        // a chocar con el mismo 429.
        const retry = await screen.findByRole('button', { name: /Reintentar en \d+ s/ });
        expect(retry).toBeDisabled();
        expect(screen.queryByRole('link', { name: 'Reintentar' })).not.toBeInTheDocument();
    });

    it('otro error del backend: estado degradado con reintento, no pantalla en blanco', async () => {
        isBackendUnavailableError.mockReturnValueOnce(false);
        render(await CalendarEvents({ calendarPromise: Promise.reject(new Error('boom 500')) }));
        expect(await screen.findByRole('link', { name: 'Reintentar' })).toBeInTheDocument();
    });
});
