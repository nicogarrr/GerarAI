/**
 * /hoy (IAW-09): un fallo del proveedor NO se presenta como «sin datos»
 * legítimo — se declara el error con reintento manual — y la carga fría
 * está acotada por conPlazo (mismo plazo que /resumenes). La ausencia
 * legítima (proveedor responde sin cambios medibles) sigue diciendo
 * «sin datos».
 */
import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    locale: 'es',
    getLiveMarketGroup: vi.fn(),
    getTickerContext: vi.fn(),
}));

vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => ({ value: mocks.locale }) }),
    headers: async () => new Headers(),
}));
vi.mock('next/navigation', () => ({
    notFound: () => { throw new Error('NEXT_NOT_FOUND'); },
    usePathname: () => '/hoy',
}));
vi.mock('next/link', () => ({
    default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) =>
        <a href={href} {...rest}>{children}</a>,
}));
vi.mock('@/lib/actions/live-quotes.actions', () => ({
    getLiveMarketGroup: mocks.getLiveMarketGroup,
}));
vi.mock('@/lib/actions/ticker-context.actions', () => ({
    getTickerContext: mocks.getTickerContext,
}));
vi.mock('@/components/NewsSection', () => ({
    default: ({ symbols }: { symbols?: string[] }) => (
        <section data-testid="hoy-seguimiento">{(symbols ?? []).join(',')}</section>
    ),
}));

import HoyPage from '@/app/(root)/hoy/page';
import type { LiveQuote } from '@/lib/market/live-quotes';

function quote(symbol: string, changePercent: number | null, timestamp: number | null = 1_700_000_000): LiveQuote {
    return {
        symbol,
        nameKey: 'ibex',
        kind: 'indice',
        unit: 'index',
        decimals: 2,
        price: 100,
        change: changePercent,
        changePercent,
        timestamp,
        currency: null,
        session: 'regular',
        exchangeName: null,
        instrumentType: null,
    } as LiveQuote;
}

const snapshot = (quotes: LiveQuote[]) => ({ groups: [{ quotes }], fetchedAt: 1_700_000_000_000 });

async function renderHtml() {
    const page = await HoyPage();
    const { prelude } = await prerender(page);
    return new Response(prelude).text();
}

beforeEach(() => {
    mocks.locale = 'es';
    mocks.getLiveMarketGroup.mockReset();
    mocks.getTickerContext.mockReset();
    mocks.getTickerContext.mockResolvedValue({
        portfolioTickers: ['ASTS'], watchlistTickers: ['NVDA', 'ASTS'],
        availability: { portfolio: true, watchlist: true },
    });
});

describe('/hoy: fallo honesto, ausencia legítima y lectura normal', () => {
    it('el proveedor falla: se declara el error con reintento, nunca «sin datos»', async () => {
        mocks.getLiveMarketGroup.mockRejectedValue(new Error('proveedor caído'));
        const html = await renderHtml();
        expect(html).toContain('No se han podido cargar las cotizaciones');
        expect(html).toContain('>Reintentar<');
        expect(html).toContain('href="/hoy"');
        expect(html).not.toContain('Todavía no hay índices');
        expect(html).not.toContain('Dato más reciente del proveedor');
    });

    it('el proveedor responde sin cambios medibles: ausencia legítima «sin datos»', async () => {
        mocks.getLiveMarketGroup.mockResolvedValue(snapshot([quote('^IBEX', null)]));
        const html = await renderHtml();
        expect(html).toContain('Todavía no hay índices');
        expect(html).not.toContain('No se han podido cargar las cotizaciones');
        expect(html).not.toContain('Dato más reciente del proveedor');
    });

    it.each([
        ['es', /^Cotizaciones del .*30.*nov.*2026.*hora de Madrid/i, /Dato más reciente del proveedor: .*30.*nov.*2026.*00:55.*hora de Madrid/i, /Fuera de la mediana.*: 2/, /^Fuente: cotizaciones de Yahoo Finance/],
        ['en', /^Quotes for .*Nov.*30.*2026.*Madrid time/i, /Latest provider data: .*Nov.*30.*2026.*12:55\s*AM.*Madrid time/i, /Excluded from the median.*: 2/, /^Source: Yahoo Finance quotes/],
    ] as const)('distingue sesión de Madrid, exclusiones y hora real de la observación (%s)', async (locale, session, observation, excluded, source) => {
        mocks.locale = locale;
        const unix = (value: string) => Date.parse(value) / 1000;
        mocks.getLiveMarketGroup.mockResolvedValue(snapshot([
            quote('MADRID_YESTERDAY', -90, unix('2026-11-29T22:50:00Z')),
            quote('SAME_MADRID_SESSION_A', 1, unix('2026-11-29T23:30:00Z')),
            quote('SAME_MADRID_SESSION_B', 3, unix('2026-11-29T23:55:00Z')),
            quote('UNDATED', -80, null),
            quote('^VIX', 10, unix('2026-11-30T02:45:00Z')),
        ]));
        const doc = new DOMParser().parseFromString(await renderHtml(), 'text/html');
        const section = doc.querySelector('main > section');
        expect(section).not.toBeNull();
        const paragraphs = [...section!.querySelectorAll('p')].map(p => p.textContent ?? '');
        expect(paragraphs.filter(p => session.test(p))).toHaveLength(1);
        expect(paragraphs.filter(p => observation.test(p))).toHaveLength(1);
        expect(paragraphs.filter(p => excluded.test(p))).toHaveLength(1);
        expect(paragraphs.filter(p => source.test(p))).toHaveLength(1);
        expect(section!.textContent).toContain(locale === 'es' ? '+2,00 %' : '+2.00%');
        expect(section!.textContent).not.toMatch(/-90|-80|03:45/);
        expect(mocks.getLiveMarketGroup).toHaveBeenCalledExactlyOnceWith('indice');
    });

    it('conecta con cartera y watchlist: sus noticias se piden sin duplicar tickers', async () => {
        mocks.getLiveMarketGroup.mockResolvedValue(snapshot([quote('A', 0.4)]));
        const html = await renderHtml();
        expect(html).toContain('ASTS,NVDA');
    });

    it('sin cartera ni watchlist no finge noticias personales', async () => {
        mocks.getLiveMarketGroup.mockResolvedValue(snapshot([quote('A', 0.4)]));
        mocks.getTickerContext.mockResolvedValue({
            portfolioTickers: [], watchlistTickers: [],
            availability: { portfolio: true, watchlist: true },
        });
        const html = await renderHtml();
        expect(html).toContain('Todavía no tienes empresas en cartera');
        expect(html).not.toContain('hoy-seguimiento');
    });

    it('lectura normal: el pulso agregado se pinta con la sesión medida', async () => {
        mocks.getLiveMarketGroup.mockResolvedValue(snapshot([
            quote('A', 0.4), quote('B', 0.3), quote('C', 0.2), quote('D', 0.1), quote('E', -3),
        ]));
        const html = await renderHtml();
        expect(html).toContain('Pulso en positivo');
        expect(html).toContain('Sin fecha de referencia: 5');
        expect(html).not.toContain('No se han podido cargar las cotizaciones');
        expect(html).not.toContain('Todavía no hay índices');
    });
});
