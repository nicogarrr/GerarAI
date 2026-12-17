import { renderToReadableStream } from 'react-dom/server';
import CalendarPage from '@/app/(root)/calendar/page';
import { render, screen } from '@testing-library/react';
import { openInfoTips } from './info-tips';
import { describe, expect, it, vi } from 'vitest';
import type { CatalystCalendar } from '@/lib/actions/catalysts.actions';
import { CalendarEvents } from '@/components/calendar/CalendarEvents';

const request = vi.hoisted(() => ({ locale: 'es', load: vi.fn() }));
vi.mock('@/lib/actions/catalysts.actions', () => ({ getCatalystCalendar: request.load }));
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: (key: string) => key === 'gerarai_locale' && request.locale === 'en' ? { value: 'en' } : undefined }),
    headers: async () => new Headers({ 'accept-language': request.locale }),
}));
vi.mock('@/components/calendar/CompanyLogo', () => ({ CompanyLogo: () => null }));

async function show(overrides: Partial<CatalystCalendar>, locale = 'es') {
    request.locale = locale;
    const calendar: CatalystCalendar = {
        status: 'partial', desde: '2026-11-09', hasta: '2026-11-23', held_count: 1,
        count: 1, errors: ['detalle interno'], events: [{
            date: '2026-11-10', ticker: 'ACME', type: 'dividend_payment',
            title: 'Pago de dividendo', detail: '0,5000 EUR por acción', source: 'fmp',
        }], ...overrides,
    };
    render(await CalendarEvents({ calendarPromise: Promise.resolve(calendar) }));
    expect(document.body).not.toHaveTextContent('detalle interno');
}

// La lista también anuncia un resumen. Selecciona el aviso por su texto,
// sin confundirlo con ese resumen ni con otro aviso de distinto alcance.
function announcedNotice(text: RegExp) {
    const matches = screen.getAllByRole('status').filter((node) => text.test(node.textContent ?? ''));
    expect(matches).toHaveLength(1);
    return matches[0]!;
}

describe('cobertura del calendario por fuente', () => {
    it.each(['ok', 'partial', 'unavailable'] as const)('no confunde ausencia de datos y cero eventos (%s)', async status => {
        request.locale = 'es';
        request.load.mockResolvedValue({
            status, desde: '2026-11-09', hasta: '2026-11-23', held_count: 1,
            count: 0, errors: [], events: [],
        });
        const stream = await renderToReadableStream(await CalendarPage({ searchParams: Promise.resolve({}) }));
        await stream.allReady;
        const host = document.createElement('div');
        host.innerHTML = await new Response(stream).text();
        expect(host.textContent?.includes('0 eventos')).toBe(status === 'ok');
        expect(host.textContent?.includes('Sin eventos de tu cartera ni de tu watchlist')).toBe(status === 'ok');
        expect(host.querySelector('ol')).toBeNull();
    });
    it('un fallo exclusivo de SEC no culpa a NASDAQ ni oculta pagos importados', async () => {
        await show({ incomplete_sources: ['filings'] });
        openInfoTips();
        announcedNotice(/10-Q\/10-K \(SEC\)/);
        expect(screen.getAllByRole('status').every((notice) => !/\bNASDAQ\b/.test(notice.textContent ?? ''))).toBe(true);
        expect(screen.getByText('Historial importado')).toBeVisible();
        expect(screen.getByText('0,5000 EUR por acción')).toBeVisible();
    });
    it('una caída total conserva el pago y distingue los días con copia guardada', async () => {
        await show({ status: 'unavailable', incomplete_sources: ['earnings', 'dividends', 'filings'], stale_days: ['2026-11-10'] });
        openInfoTips();
        const coverage = announcedNotice(/Resultados \(NASDAQ\)/);
        expect(coverage).toHaveTextContent('Ex-dividendo (NASDAQ)');
        expect(coverage).toHaveTextContent('10-Q/10-K (SEC)');
        const stale = announcedNotice(/Copia guardada de .*10.* con más de una hora/);
        expect(stale).not.toBe(coverage);
        expect(screen.getByText('Pago de dividendo')).toBeVisible();
        expect(document.body).not.toHaveTextContent('no se pueden mostrar');
    });
    it('la versión antigua de la API no identifica por error al proveedor', async () => {
        await show({ status: 'unavailable', events: [], count: 0 });
        // El vacío degradado se anuncia en el cuerpo, sin abrir una viñeta.
        const notice = announcedNotice(/no responde/);
        expect(notice).toBeVisible();
        expect(notice).not.toHaveTextContent(/NASDAQ|SEC/);
        expect(document.body).not.toHaveTextContent('Sin eventos de tu cartera ni de tu watchlist');
    });
    it('en inglés solo nombra la cobertura afectada', async () => {
        await show({ incomplete_sources: ['earnings'] }, 'en');
        openInfoTips();
        announcedNotice(/Earnings \(NASDAQ\)/);
        expect(screen.getAllByRole('status').every((notice) => !/\bSEC\b|\bEx-dividend\b/.test(notice.textContent ?? ''))).toBe(true);
        expect(screen.getByText('Imported history')).toBeVisible();
    });
});
