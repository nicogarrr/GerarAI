// La página es un server component traducido con getT(): lib/i18n/server lee
// la cookie de locale vía next/headers; sin cookie se usa el idioma solicitado.
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => undefined }),
    headers: async () => new Headers({ 'accept-language': 'es-ES' }),
}));
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

/**
 * Usuario nuevo (sin posiciones ni watchlist): el calendario de catalizadores
 * no puede quedarse en un «no hay nada que seguir» sin salida; ofrece los dos
 * primeros pasos que lo llenan.
 */
const getCatalystCalendar = vi.fn();
vi.mock('@/lib/actions/catalysts.actions', () => ({
    getCatalystCalendar: () => getCatalystCalendar(),
}));
vi.mock('next/navigation', () => ({ redirect: vi.fn() }));

// La página pinta la cabecera al instante y los eventos llegan por
// streaming (Suspense): estos estados se prueban sobre CalendarEvents, el
// server component async que los renderiza.
import CalendarPage from '@/app/(root)/calendar/page';
import { CalendarEvents } from '@/components/calendar/CalendarEvents';

describe('calendario de catalizadores: estado vacío de un usuario nuevo', () => {
    it('sin posiciones ni watchlist enlaza a añadir empresa y a añadir inversión', async () => {
        getCatalystCalendar.mockResolvedValue({
            status: 'ok', desde: '2026-10-30', hasta: '2026-11-13', count: 0, events: [],
            held_count: 0, watchlist_count: 0,
        });
        render(await CalendarEvents({ calendarPromise: Promise.resolve(getCatalystCalendar()) }));
        expect(screen.getByText(/No tienes posiciones abiertas ni watchlist/)).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Añadir a la watchlist' })).toHaveAttribute('href', '/watchlist?anadir=1');
        expect(screen.getByRole('link', { name: 'Añadir inversión' })).toHaveAttribute('href', '/portfolio?anadir=1');
    });

    it('con posiciones pero sin eventos no muestra los enlaces de primer uso', async () => {
        getCatalystCalendar.mockResolvedValue({
            status: 'ok', desde: '2026-10-30', hasta: '2026-11-13', count: 0, events: [],
            held_count: 2, watchlist_count: 0,
        });
        render(await CalendarEvents({ calendarPromise: Promise.resolve(getCatalystCalendar()) }));
        expect(screen.getByText(/Sin eventos de tu cartera ni de tu watchlist del .* al/)).toBeInTheDocument();
        expect(screen.queryByRole('link', { name: 'Añadir inversión' })).not.toBeInTheDocument();
    });

    it('la cabecera pinta sin esperar al calendario (streaming)', async () => {
        getCatalystCalendar.mockReturnValue(new Promise(() => {})); // nunca resuelve
        render(await CalendarPage({ searchParams: Promise.resolve({}) }));
        expect(screen.getByRole('heading', { level: 1 })).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Alertas' })).toHaveAttribute('href', '/alerts');
    });
    it('reutiliza una sola normalización para el contador y la lista', async () => {
        let titleReads = 0;
        const event = {
            type: 'earnings', ticker: 'AAPL', date: '2026-10-30',
            get title() { titleReads += 1; return 'Resultados'; },
            detail: null,
        };
        getCatalystCalendar.mockResolvedValue({
            status: 'ok', desde: '2026-10-30', hasta: '2026-11-13',
            count: 2, events: [event, event], held_count: 1, watchlist_count: 0,
        });
        const page = await CalendarPage({ searchParams: Promise.resolve({}) });
        const [header, list] = page.props.children;
        const count = header.props.actions.props.children;
        const events = list.props.children;
        await count.type(count.props);
        const countReads = titleReads;
        titleReads = 0;
        await events.type(events.props);
        const sharedListReads = titleReads;
        titleReads = 0;
        await CalendarEvents({ calendarPromise: Promise.resolve(await events.props.calendarPromise) });
        expect(countReads).toBe(2);
        expect(titleReads - sharedListReads).toBe(2);
    });
});
