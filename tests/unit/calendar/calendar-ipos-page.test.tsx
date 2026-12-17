// La cookie de la app prevalece sobre la preferencia del navegador.
const request = vi.hoisted(() => ({ cookie: undefined as string | undefined, language: 'es-ES' }));
vi.mock('next/headers', () => ({
    cookies: async () => ({
        get: (key: string) =>
            key === 'gerarai_locale' && request.cookie ? { value: request.cookie } : undefined,
    }),
    headers: async () => new Headers({ 'accept-language': request.language }),
}));
import { render, screen } from '@testing-library/react';
import { openInfoTips } from './info-tips';
import { describe, expect, it, vi } from 'vitest';

/**
 * Calendario de IPOs (/calendar/ipos): solo se pinta lo que la fuente publica
 * (precio fijado vs rango previsto), con huecos declarados («por confirmar»)
 * en vez de inventar, y aviso degradado cuando NASDAQ no responde.
 */
const getIpoCalendar = vi.fn();
vi.mock('@/lib/actions/catalysts.actions', () => ({
    getIpoCalendar: () => getIpoCalendar(),
}));
vi.mock('@/lib/backend-offline', () => ({ isBackendUnavailableError: () => true }));
vi.mock('@/components/system/BackendOffline', () => ({ default: () => <p>backend caído</p> }));
vi.mock('@/components/research/ResearchRateLimited', () => ({
    default: ({ waitSeconds }: { waitSeconds: number }) => <p>reintento en {waitSeconds} s</p>,
}));

import IposPage from '@/app/(root)/calendar/ipos/page';
import { AppError } from '@/lib/types/errors';

const calendarOk = {
    status: 'ok',
    months: ['noviembre', 'diciembre'],
    count: 2,
    events: [
        {
            status: 'upcoming', symbol: 'NTRA', company: 'Nutra Labs', date: '2026-11-20',
            exchange: 'NASDAQ', price: '14-16 USD', offer_amount: '120 M USD',
        },
        {
            status: 'priced', symbol: 'BLQ', company: 'Bloque Inc', date: '2026-11-05',
            exchange: 'NYSE', price: '19 USD', offer_amount: '300 M USD',
        },
    ],
};

describe('página de IPOs', () => {
    it('separa próximas y fijadas, con rango previsto y precio fijado', async () => {
        getIpoCalendar.mockResolvedValue(calendarOk);
        render(await IposPage());
        expect(screen.getByText('Próximas salidas')).toBeInTheDocument();
        expect(screen.getByText('Precio fijado en el periodo')).toBeInTheDocument();
        expect(screen.getByText('Nutra Labs')).toBeInTheDocument();
        expect(screen.getByText(/rango 14-16 USD/)).toBeInTheDocument();
        expect(screen.getByText(/precio 19 USD/)).toBeInTheDocument();
        expect(screen.getByText(/oferta 300 M USD/)).toBeInTheDocument();
    });

    it('huecos de la fuente declarados, nunca inventados', async () => {
        getIpoCalendar.mockResolvedValue({
            ...calendarOk,
            events: [{ status: 'upcoming', symbol: null, company: null, date: null, exchange: null, price: null, offer_amount: null }],
        });
        render(await IposPage());
        expect(screen.getByText('ticker por confirmar')).toBeInTheDocument();
        expect(screen.getByText('Empresa sin nombre en la fuente')).toBeInTheDocument();
        expect(screen.getByText('fecha por confirmar')).toBeInTheDocument();
    });

    it('listas vacías: aviso de que la fuente no publica, no una página rota', async () => {
        getIpoCalendar.mockResolvedValue({ ...calendarOk, count: 0, events: [] });
        render(await IposPage());
        expect(screen.getByText(/no publica próximas salidas/)).toBeInTheDocument();
        expect(screen.getByText(/Ninguna salida fijó precio/)).toBeInTheDocument();
    });

    it('fuente degradada: aviso ámbar sin ocultar la incertidumbre', async () => {
        getIpoCalendar.mockResolvedValue({ ...calendarOk, status: 'partial' });
        render(await IposPage());
        openInfoTips();
        expect(screen.getByText(/falló en alguno de los meses/)).toBeInTheDocument();
    });

    it('copia caducada: declara los meses servidos desde la copia guardada', async () => {
        getIpoCalendar.mockResolvedValue({ ...calendarOk, stale_months: ['diciembre'] });
        render(await IposPage());
        openInfoTips();
        expect(screen.getByText(/Copia guardada de diciembre con más de una hora/)).toBeInTheDocument();
    });

    it.each([
        { via: 'cookie sobre cabecera española', cookie: 'en', language: 'es-ES' },
        { via: 'cookie con cabecera inglesa', cookie: 'en', language: 'en-GB,en;q=0.8,es;q=0.4' },
    ])('en inglés por $via, el aviso y el subtítulo traducen los meses del backend', async ({ cookie, language }) => {
        request.cookie = cookie;
        request.language = language;
        try {
            getIpoCalendar.mockResolvedValue({ ...calendarOk, stale_months: ['diciembre'] });
            render(await IposPage());
            openInfoTips();
            expect(screen.getByText(/Saved copy of December over an hour old/)).toBeInTheDocument();
            expect(screen.getByText(/Current and next month \(November, December\)/)).toBeInTheDocument();
        } finally {
            request.cookie = undefined;
            request.language = 'es-ES';
        }
    });

    it.each([
        ['es', 'diciembre de 2026, enero de 2027', 'Copia guardada de enero de 2027'],
        ['en', 'December 2026, January 2027', 'Saved copy of January 2027'],
    ] as const)('localiza el intervalo y la copia del mes ISO en %s', async (locale, range, stale) => {
        request.cookie = locale;
        try {
            getIpoCalendar.mockResolvedValue({ ...calendarOk, months: ['2026-12', '2027-01'], stale_months: ['2027-01'] });
            render(await IposPage());
            expect(screen.getByText(new RegExp(range))).toBeVisible();
            openInfoTips();
            expect(screen.getByText(new RegExp(stale))).toBeVisible();
            expect(screen.queryByText(/2026-12|2027-01/)).not.toBeInTheDocument();
        } finally {
            request.cookie = undefined;
        }
    });

    it('sin copia caducada no pinta el aviso', async () => {
        getIpoCalendar.mockResolvedValue({ ...calendarOk, stale_months: [] });
        render(await IposPage());
        expect(screen.queryByText(/Copia guardada/)).not.toBeInTheDocument();
    });

    it('degradado y sin eventos: vacío honesto en el cuerpo con reintento, sin contador 0', async () => {
        getIpoCalendar.mockResolvedValue({ ...calendarOk, status: 'unavailable', count: 0, events: [] });
        render(await IposPage());
        expect(screen.getByText(/no responde|no se pudo|sin datos/i)).toBeInTheDocument();
        expect(screen.queryByText(/no publica próximas salidas/)).not.toBeInTheDocument();
        expect(screen.queryByText(/0 salidas/)).not.toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Reintentar' })).toHaveAttribute('href', '/calendar/ipos');
    });

    it('backend caído: pantalla de reintento, no un error en crudo', async () => {
        getIpoCalendar.mockRejectedValue(new Error('ECONNREFUSED'));
        render(await IposPage());
        expect(screen.getByText('backend caído')).toBeInTheDocument();
    });

    it('429: pantalla de reintento con espera, no la de backend caído', async () => {
        getIpoCalendar.mockRejectedValue(new AppError('rate limited', 'RESEARCH_API_ERROR', 429, { retryAfterSeconds: 2 }));
        render(await IposPage());
        // Retry-After de 2 s se eleva al mínimo de 60 s (la ventana del gate).
        expect(screen.getByText('reintento en 60 s')).toBeInTheDocument();
        expect(screen.queryByText('backend caído')).not.toBeInTheDocument();
    });
});
