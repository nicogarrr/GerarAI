import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    locale: 'es' as 'es' | 'en',
    mode: 'principiante',
    snapshot: vi.fn(),
    chat: vi.fn(),
}));
vi.mock('next/headers', () => ({
    headers: async () => new Headers(),
    cookies: async () => ({ get: () => ({ value: mocks.locale }) }),
}));
vi.mock('next/navigation', () => ({ usePathname: () => '/resumenes', notFound: vi.fn() }));
vi.mock('@/lib/auth/require-user', () => ({
    requireAuthenticatedUser: async () => ({ id: 'fixture', experienceMode: mocks.mode }),
}));
vi.mock('@/lib/actions/live-quotes.actions', () => ({ getLiveMarketGroup: mocks.snapshot }));
vi.mock('@/lib/actions/ai-availability.actions', () => ({ getAiAvailability: async () => null }));
vi.mock('@/lib/actions/brain.actions', () => ({ chatWithPortfolio: mocks.chat }));

import HoyPage from '@/app/(root)/hoy/page';
import ResumenesPage from '@/app/(root)/resumenes/page';
import { LiveMarketsPanel } from '@/components/markets/LiveMarketsPanel';
import { LocaleProvider } from '@/lib/i18n/client';
import { LIVE_INDICES, parseYahooQuote, type LiveQuote, type LiveMarketsResult } from '@/lib/market/live-quotes';

const epoch = (day: string) => Date.parse(`${day}T12:00:00Z`) / 1000;
const monday = '2026-12-14';
const tuesday = '2026-12-15';
const wednesday = '2026-12-16';

function quote(symbol: string, base: string, price = 102, day = wednesday) {
    return parseYahooQuote(LIVE_INDICES.find((q) => q.symbol === symbol)!, {
        regularMarketTime: epoch(day), regularMarketPrice: price,
        exchangeTimezoneName: symbol === '^IBEX' ? 'Europe/Madrid' : 'Europe/London',
    }, { timestamps: [epoch(base), epoch(day)], closes: [100, price] })!;
}

function snapshot(...quotes: LiveQuote[]): LiveMarketsResult {
    const data: LiveMarketsResult = { fetchedAt: epoch(wednesday) * 1000, groups: [{ key: 'indice', quotes }] };
    mocks.snapshot.mockResolvedValue(data);
    return data;
}

beforeEach(() => {
    mocks.mode = 'principiante';
    mocks.locale = 'es';
    mocks.chat.mockReset().mockResolvedValue({ success: true, message: 'Fixture', citations: [] });
});

describe('bases del pulso: la fecha de la cotización no acredita el cierre anterior', () => {
    it.each(['es', 'en'] as const)('Mercados mantiene el cierre real, no rellena el martes (%s)', (locale) => {
        const data = snapshot(quote('^FTSE', monday));
        render(<LocaleProvider locale={locale}><LiveMarketsPanel initial={data} /></LocaleProvider>);
        expect(screen.getByText(/14\/12\/2026/)).toBeVisible();
        expect(screen.queryByText(/15\/12\/2026/)).toBeNull();
    });

    it.each(['es', 'en'] as const)('Hoy declara el intervalo, no una rentabilidad de sesión (%s)', async (locale) => {
        mocks.locale = locale;
        snapshot(quote('^FTSE', monday));
        render(await HoyPage());
        const panel = screen.getByRole('region', { name: locale === 'es' ? 'Hoy' : 'Today' });
        expect(panel).toHaveTextContent(locale === 'es' ? '14 dic 2026' : 'Dec 14, 2026');
        expect(panel).toHaveTextContent(locale === 'es' ? '16 dic 2026' : 'Dec 16, 2026');
        expect(panel).not.toHaveTextContent(/mediana de la sesión|session median|positive session|sesión en positivo/i);
    });

    for (const locale of ['es', 'en'] as const) {
        it.each(['principiante', 'intermedio', 'avanzado'])('Resúmenes ' + locale + ' avisa de bases distintas antes del detalle (%s)', async (mode) => {
            mocks.mode = mode;
            mocks.locale = locale;
            snapshot(quote('^FTSE', monday), quote('^IBEX', tuesday, 96));
            render(<LocaleProvider locale={locale}>{await ResumenesPage()}</LocaleProvider>);
            const panel = screen.getByRole('region', { name: locale === 'es' ? 'Resumen de datos' : 'Data briefing' });
            const notice = within(panel).getByText(locale === 'es' ? /cierres distintos/i : /different closes/i);
            expect(notice).toBeVisible();
            expect(notice).toHaveTextContent(locale === 'es' ? /14 dic 2026.*15 dic 2026/ : /Dec 14, 2026.*Dec 15, 2026/);
            expect(panel).toHaveTextContent(locale === 'es' ? '-1,00' : '-1.00');
            expect(panel).not.toHaveTextContent(/mediana de la sesión|session median/i);
        });
    }

    it('clic en generar: traslada bases y cautela al Cerebro, sin gastar cuota al cargar', async () => {
        snapshot(quote('^FTSE', monday), quote('^IBEX', tuesday, 96));
        render(await ResumenesPage());
        expect(mocks.chat).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole('button', { name: 'Generar redacción IA' }));
        expect(await screen.findByText('Fixture')).toBeVisible();
        const prompt = mocks.chat.mock.calls[0][0];
        expect(prompt).toContain(wednesday);
        expect(prompt).toContain(monday);
        expect(prompt).toContain(tuesday);
        expect(prompt).toContain('-1.00');
        expect(prompt).not.toMatch(/mediana de la sesión/);
    });

    it('el festivo de Pascua sí está acreditado para el IBEX; ni otra fecha ni el VIX lo contaminan', async () => {
        snapshot(quote('^IBEX', '2026-04-02', 102, '2026-04-07'),
            quote('^FTSE', '2026-04-01', 98, '2026-04-02'), quote('^VIX', '2026-04-06', 110, '2026-04-07'));
        render(await HoyPage());
        const panel = screen.getByRole('region', { name: 'Hoy' });
        expect(panel).toHaveTextContent(/cierre de la sesión anterior.*2 abr 2026/i);
        expect(panel).not.toHaveTextContent(/cierres distintos|6 abr 2026/i);
        expect(panel).toHaveTextContent('1 de 1');
    });

    it('un fin de semana sin calendario no se diagnostica como barra perdida', async () => {
        snapshot(quote('^FTSE', '2026-12-11', 102, monday));
        render(await HoyPage());
        const panel = screen.getByRole('region', { name: 'Hoy' });
        expect(panel).toHaveTextContent('11 dic 2026');
        expect(panel).not.toHaveTextContent(/falta el cierre|sesión perdida|mediana de la sesión/i);
    });

    it('no atribuye una base común a una fila sin fecha de referencia', async () => {
        snapshot(quote('^IBEX', tuesday), { ...quote('^FTSE', monday), changeReferenceDate: null });
        render(await HoyPage());
        expect(screen.getByRole('region', { name: 'Hoy' })).toHaveTextContent(/sin fecha de referencia: 1/i);
    });

    it.each(['es', 'en'] as const)('33 cotizaciones, 32 medidas sin VIX: base común pero sin sesión demostrada (%s)', async (locale) => {
        mocks.locale = locale;
        const indices = LIVE_INDICES.filter((q) => !['^IBEX', '^VIX'].includes(q.symbol)).slice(0, 32);
        snapshot(...indices.map((q, i) => quote(q.symbol, monday, i < 2 ? 103 : 99)), quote('^VIX', tuesday, 112));
        render(<LocaleProvider locale={locale}>{await ResumenesPage()}</LocaleProvider>);
        const panel = screen.getByRole('region', { name: locale === 'es' ? 'Resumen de datos' : 'Data briefing' });
        const notice = within(panel).getByText(locale === 'es' ? /no se ha confirmado/i : /not confirmed/i);
        expect(notice).toBeVisible();
        expect(notice).toHaveTextContent(locale === 'es' ? '14 dic 2026' : 'Dec 14, 2026');
        expect(notice).not.toHaveTextContent(locale === 'es' ? '15 dic 2026' : 'Dec 15, 2026');
        expect(panel).toHaveTextContent(locale === 'es' ? '2 de 32' : '2 of 32');
    });

    it('si el cierre intermedio existe pero viene nulo no hay mediana y se puede reintentar', async () => {
        const ftse = LIVE_INDICES.find((q) => q.symbol === '^FTSE')!;
        const row = parseYahooQuote(ftse, {
            regularMarketTime: epoch(wednesday), regularMarketPrice: 102, exchangeTimezoneName: 'Europe/London',
        }, { timestamps: [monday, tuesday, wednesday].map(epoch), closes: [100, null, 102] })!;
        expect(row.changePercent).toBeNull();
        snapshot(row);
        render(await ResumenesPage());
        expect(screen.getByRole('link', { name: 'Reintentar' })).toBeVisible();
        expect(screen.queryByText(/mediana de la sesión/i)).toBeNull();
    });

    it('no llama cierre anterior a la referencia de postmercado del mismo día', async () => {
        const spec = LIVE_INDICES.find((q) => q.symbol === '^IBEX')!;
        const row = parseYahooQuote(spec, {
            postMarketTime: epoch(wednesday) + 3600, postMarketPrice: 103, exchangeTimezoneName: 'Europe/Madrid',
        }, { timestamps: [epoch(wednesday)], closes: [100] })!;
        expect(row.session).toBe('post');
        snapshot(row);
        render(await HoyPage());
        const panel = screen.getByRole('region', { name: 'Hoy' });
        expect(panel).toHaveTextContent(/postmercado/i);
        expect(panel).not.toHaveTextContent(/cierre de la sesión anterior/i);
    });
});
