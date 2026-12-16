import { PassThrough } from 'node:stream';
import { Suspense } from 'react';
import { renderToPipeableStream } from 'react-dom/server.node';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    locale: 'es',
    indices: null as unknown,
    movers: null as unknown,
    unified: null as unknown,
    calendar: null as unknown,
    weekThrows: false,
    refresh: vi.fn(),
    propicks: null as unknown,
    propicksThrows: false,
}));

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: mocks.refresh }) }));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => ({ value: mocks.locale }) }), headers: async () => new Headers() }));
vi.mock('@/lib/actions/live-quotes.actions', () => ({
    getLiveMarketGroup: vi.fn(async () => {
        if (mocks.indices instanceof Error) throw mocks.indices;
        return mocks.indices;
    }),
}));
vi.mock('@/lib/actions/market.actions', () => ({
    getMarketMoversResult: vi.fn(async () => mocks.movers),
}));
vi.mock('@/lib/actions/propicks-unified.actions', () => ({ getUnifiedProPicks: async () => mocks.unified }));
vi.mock('@/lib/actions/proPicks.actions', () => ({
    generateEnhancedProPicksWithRun: async () => {
        if (mocks.propicksThrows) throw new Error('embudo caído');
        return mocks.propicks;
    },
}));
vi.mock('@/lib/actions/catalysts.actions', () => ({
    getCatalystCalendar: async () => {
        if (mocks.weekThrows) throw new Error('calendario caído');
        return mocks.calendar;
    },
}));

import { DEGRADED_TIMEOUT_MS } from '@/lib/ui/degraded-timeout';
import type { LiveMarketsResult, LiveQuote } from '@/lib/market/live-quotes';
import { getLiveMarketGroup } from '@/lib/actions/live-quotes.actions';
import { getMarketMoversResult } from '@/lib/actions/market.actions';
import type { ProPick } from '@/lib/actions/proPicks.actions';
import DiscoverIdeasBlock from '@/components/discover/DiscoverIdeasBlock';
import DiscoverMarketBlock from '@/components/discover/DiscoverMarketBlock';
import DiscoverRecommendations from '@/components/discover/DiscoverRecommendations';
import DiscoverWeekBlock from '@/components/discover/DiscoverWeekBlock';
import esDiscover from '@/lib/i18n/messages/es/discover.json';
import enDiscover from '@/lib/i18n/messages/en/discover.json';
import esPropicks from '@/lib/i18n/messages/es/propicks.json';
import enPropicks from '@/lib/i18n/messages/en/propicks.json';

function retryLink(name: string): string | null {
    const link = screen.getByRole('link', { name });
    // Objetivo táctil de 44 px a 390 px de ancho.
    expect(link.className).toMatch(/\bmin-h-11\b/);
    return link.getAttribute('href');
}

const index: LiveQuote = {
    symbol: '^GSPC',
    nameKey: 'gspc',
    kind: 'indice',
    decimals: 2,
    price: 5500.12,
    change: 67.8,
    changePercent: 1.25,
    unit: 'index' as const,
    timestamp: 1733000000,
    currency: 'USD',
    session: 'regular',
    exchangeName: null,
    instrumentType: 'INDEX',
};

const mover = {
    ticker: 'ACME',
    name: 'Acme Corp',
    sector: 'Technology',
    currency: 'USD',
    price: 100,
    change_pct: 5.5,
    volume: 1_000_000,
    date: '2026-11-28',
};

const indicators = (): LiveMarketsResult => ({
    fetchedAt: 1733000000000,
    groups: [{ key: 'indice', quotes: [index] }],
});
const movers = (gainers: unknown[] = [mover], losers: unknown[] = [{ ...mover, ticker: 'LOSS', change_pct: -4.2 }], error: unknown = null) => ({
    data: { as_of: '2026-11-28', universe: 100, gainers, losers, most_active: [] },
    error,
});

const datum = (value: number | null, status = 'ok') => ({ status, value, reasonCodes: [] });

const pick = (ticker: string, margin: number, quality: number) => ({
    instrumentId: ticker,
    asOf: '2026-11-15',
    listing: {
        ticker,
        name: `${ticker} Corp`,
        status: 'listed',
        instrumentStatus: 'active',
        tradingStatus: 'trading',
        identityStatus: 'unverified',
        identityEvidence: [],
        identityReasonCodes: [],
        issuerLegalStatus: 'active',
    },
    quality: { passed: true, score: datum(quality), reasonCodes: [] },
    valuation: {
        status: 'ok',
        price: datum(100),
        fcfYield: datum(0.05),
        priceToBook: datum(2),
        marginOfSafety: datum(margin),
    },
    dca: { status: 'ok', level: datum(2), confirmedLevel: datum(2), periodState: 'confirmed' },
    tracking: { held: false, watched: false },
    eligibility: { state: 'investigate', reasonCodes: [] },
    reviewReasons: [],
    evidenceFlags: [],
});

const unified = (items: unknown[], status = 'ok') => ({
    ok: true,
    result: {
        schemaVersion: 'propicks-unified-v1',
        status,
        asOf: '2026-11-15',
        coverage: {},
        blocks: {
            quality: { status: 'ok' },
            valuation: { status: 'ok' },
            dca: { status: 'ok' },
            tracking: { status: 'ok' },
        },
        items,
    },
});

const calendar = (events: unknown[], over: Record<string, unknown> = {}) => ({
    status: 'ok',
    desde: '2026-12-01',
    hasta: '2026-12-07',
    held_count: 2,
    watchlist_count: 1,
    count: events.length,
    events,
    errors: [],
    stale_days: [],
    ...over,
});

const event = (ticker: string, type: string, title: string, date = '2026-12-01') => ({
    date,
    ticker,
    type,
    title,
    detail: null,
    source: 'NASDAQ',
    origin: 'cartera',
});

const topPick = (symbol: string, score: number, confidenceLevel: ProPick['confidenceLevel'] = 'Alta', why = 'Score 96/100 con confianza alta') => ({
    symbol,
    company: `${symbol} Corp`,
    score,
    grade: 'A+',
    categoryScores: { value: 80, growth: 80, profitability: 80, cashFlow: 80, momentum: 50, debtLiquidity: 80 },
    reasons: [],
    confidenceReasons: [{ text: why, metric: 'score', value: score }],
    confidence: 90,
    confidenceLevel,
    asOf: '2026-12-10T22:33:00.000Z',
    facts: {},
    currentPrice: 100,
});

const propicksResult = (picks: unknown[], runAsOf: string | null = '2026-12-10T22:33:00.000Z', shared = false) => ({
    picks,
    runAsOf,
    passedCount: picks.length,
    shared,
});

beforeEach(() => {
    mocks.locale = 'es';
    mocks.indices = indicators();
    mocks.movers = movers();
    mocks.unified = unified([pick('IDEA1', 0.3, 80), pick('IDEA2', 0.2, 70)]);
    mocks.calendar = calendar([event('ACME', 'earnings', 'Resultados de ACME')]);
    mocks.weekThrows = false;
    mocks.refresh.mockClear();
    mocks.propicks = propicksResult([topPick('ASTS', 96), topPick('MSFT', 86, 'Media', 'Score 86/100 con confianza media')]);
    mocks.propicksThrows = false;
});

async function renderMarket() {
    await act(async () => { render(await DiscoverMarketBlock()); });
}

describe('DiscoverMarketBlock', () => {
    it.each([
        { locale: 'es', slow: 'indices', first: 'href="/research/ACME"', last: 'S&amp;P 500' },
        { locale: 'en', slow: 'movers', first: 'S&amp;P 500', last: 'href="/research/ACME"' },
    ] as const)('sirve el dato listo aunque $slow siga pendiente ($locale)', async ({ locale, slow, first, last }) => {
        mocks.locale = locale;
        let release!: () => void;
        vi.mocked(getLiveMarketGroup).mockClear();
        vi.mocked(getMarketMoversResult).mockClear();
        const result = mocks[slow];
        mocks[slow] = new Promise(resolve => { release = () => resolve(result); });
        const messages = locale === 'es' ? esDiscover.market : enDiscover.market;
        const output = new PassThrough();
        let html = '';
        output.setEncoding('utf8');
        output.on('data', chunk => { html += chunk; });
        const stream = renderToPipeableStream(
            <main><Suspense fallback={null}><DiscoverMarketBlock /></Suspense></main>,
            { onShellReady: () => { stream.pipe(output); } },
        );
        try {
            await vi.waitFor(() => expect(html).toContain(first));
            expect(html).not.toContain(last);
            expect(html).toContain('href="/mercados"');
            expect(html).toContain('aria-busy="true"');
            expect(html).not.toContain(messages.moversEmpty);
            if (slow === 'indices') expect(html).not.toContain('market-row-freshness');
            expect(html).not.toContain(messages.moversUnavailable);
            expect(html).not.toContain(messages.indicesUnavailable);
            release();
            await vi.waitFor(() => expect(html).toContain(last));
            expect(getLiveMarketGroup).toHaveBeenCalledExactlyOnceWith('indice');
            expect(getMarketMoversResult).toHaveBeenCalledExactlyOnceWith(5);
        } finally {
            release();
            stream.abort();
            output.destroy();
        }
    });

    it('el plazo y la recuperación afectan solo a la lectura pendiente', async () => {
        vi.useFakeTimers();
        let release!: () => void;
        mocks.indices = new Promise(resolve => { release = () => resolve(indicators()); });
        try {
            await renderMarket();
            const ticker = screen.getByRole('link', { name: 'ACME' });
            ticker.focus();
            expect(screen.getByRole('status', { busy: true })).toHaveTextContent('Índices');
            await act(async () => { await vi.advanceTimersByTimeAsync(DEGRADED_TIMEOUT_MS); });
            expect(screen.getByRole('alert')).toHaveTextContent('Índices');
            expect(screen.getByRole('button', { name: 'Reintentar' })).toBeVisible();
            expect(ticker).toHaveFocus();
            await act(async () => { release(); });
            expect(screen.queryByRole('alert')).toBeNull();
            expect(screen.getByText('S&P 500')).toBeVisible();
            expect(ticker).toHaveFocus();
        } finally {
            release();
            vi.useRealTimers();
        }
    });

    it('pinta índices y movers de la última sesión', async () => {
        await renderMarket();

        expect(screen.getByText(esDiscover.market.title)).toBeTruthy();
        expect(screen.getByText('S&P 500')).toBeTruthy();
        expect(screen.getByText('ACME')).toBeTruthy();
        expect(screen.getByText('LOSS')).toBeTruthy();
        expect(screen.getByText('+5,50 %')).toBeTruthy();
    });

    it('un fallo de índices no oculta los movers', async () => {
        mocks.indices = new Error('sin índices');
        await renderMarket();

        expect(screen.getByText(esDiscover.market.indicesUnavailable)).toBeTruthy();
        expect(screen.getByText('ACME')).toBeTruthy();
        expect(retryLink(esDiscover.market.retry)).toBe('/discover');
    });

    it('un fallo de movers no oculta los índices', async () => {
        mocks.movers = { data: null, error: new Error('sin movers') };
        await renderMarket();

        expect(screen.getByText('S&P 500')).toBeTruthy();
        expect(screen.getAllByText(esDiscover.market.moversUnavailable).length).toBeGreaterThan(0);
        expect(retryLink(esDiscover.market.retry)).toBe('/discover');
    });

    it('con índices y movers cargados no hay enlace de reintentar', async () => {
        await renderMarket();

        expect(screen.queryByRole('link', { name: esDiscover.market.retry })).toBeNull();
    });

    it('sin movimientos comparables lo declara en ambas listas', async () => {
        mocks.movers = movers([], []);
        await renderMarket();

        expect(screen.getAllByText(esDiscover.market.moversEmpty)).toHaveLength(2);
    });

    it('datos de movers sin las listas se tratan como vacíos, nunca como fallo', async () => {
        mocks.movers = { data: { as_of: '2026-11-28', universe: 100, most_active: [] }, error: null };
        await renderMarket();

        expect(screen.getAllByText(esDiscover.market.moversEmpty)).toHaveLength(2);
        expect(screen.queryByText(esDiscover.market.moversUnavailable)).toBeNull();
    });

    it('variación ausente se pinta N/D apagada y un nombre igual al ticker no se repite', async () => {
        mocks.movers = movers([
            { ...mover, ticker: 'SINVAR', name: 'Sinvar Holdings', change_pct: null },
            { ...mover, ticker: 'MISMO', name: ' mismo ', change_pct: 1.2 },
            { ...mover, ticker: 'NONAME', name: null, change_pct: -0.5 },
            { ...mover, ticker: 'PLANO', name: null, change_pct: 0 },
            { ...mover, ticker: 'CASI0', name: null, change_pct: 0.004 },
            { ...mover, ticker: 'CASI1', name: null, change_pct: 0.006 },
        ], []);
        await renderMarket();

        const na = within(screen.getByText('SINVAR').closest('li')!).getByText('N/D');
        expect(na.className.split(/\s+/)).toContain('text-gray-500');
        expect(screen.getByText('Sinvar Holdings')).toBeTruthy();
        expect(document.querySelector('p[title=" mismo "]')).toBeNull();
        expect(document.querySelector('p[title]')).toBeTruthy();
        const gain = screen.getByText('+1,20 %');
        expect(gain.className.split(/\s+/)).toContain('text-good');
        const loss = screen.getByText('-0,50 %');
        expect(loss.className.split(/\s+/)).toContain('text-bad');
        // 0 % exacto y lo que redondea a «0,00 %»: neutro, nunca verde ni rojo.
        for (const flat of screen.getAllByText('0,00 %')) {
            expect(flat.className.split(/\s+/)).toContain('text-gray-500');
            expect(flat.className.split(/\s+/)).not.toContain('text-good');
        }
        // Desde 0,005 ya se ve «+0,01 %» y lleva tono.
        const almost = screen.getByText('+0,01 %');
        expect(almost.className.split(/\s+/)).toContain('text-good');
    });
});

describe('DiscoverIdeasBlock', () => {
    it('ordena por margen y limita a las 5 mejores oportunidades', async () => {
        mocks.unified = unified([
            pick('IDEA1', 0.1, 90),
            pick('IDEA2', 0.3, 60),
            pick('IDEA3', 0.2, 80),
            pick('IDEA4', 0.05, 95),
            pick('IDEA5', 0.01, 70),
            pick('IDEA6', -0.1, 99),
        ]);
        render(await DiscoverIdeasBlock());

        const tickers = screen.getAllByText(/^IDEA\d$/).map((element) => element.textContent);
        expect(tickers).toEqual(['IDEA2', 'IDEA3', 'IDEA1', 'IDEA4', 'IDEA5']);
        expect(screen.queryByText('IDEA6')).toBeNull();
        expect(screen.getByText(esDiscover.ideas.open)).toBeTruthy();
        expect(screen.getByRole('link', { name: 'IDEA2' })).toHaveAttribute('href', '/research/IDEA2');
    });

    it('declara el fallo del contrato sin inventar ideas', async () => {
        mocks.unified = { ok: false, errorKind: 'unavailable', retryAfterSeconds: null };
        render(await DiscoverIdeasBlock());

        expect(screen.getByText(esDiscover.ideas.unavailable)).toBeTruthy();
        expect(screen.getByRole('link', { name: esDiscover.ideas.retry }).getAttribute('href')).toBe('/discover');
        expect(screen.getByRole('link', { name: esDiscover.ideas.retry }).className).toMatch(/\bmin-h-11\b/);
    });

    it('con datos parciales avisa y muestra solo lo declarado', async () => {
        mocks.unified = unified([pick('IDEA1', 0.2, 70)], 'partial');
        render(await DiscoverIdeasBlock());

        expect(screen.getByText(esDiscover.ideas.partial)).toBeTruthy();
        expect(screen.getByText('IDEA1')).toBeTruthy();
    });

    it('sin oportunidades elegibles lo dice, no rellena con descartadas', async () => {
        mocks.unified = unified([{ ...pick('OUT', 0.4, 90), eligibility: { state: 'excluded' } }]);
        render(await DiscoverIdeasBlock());

        expect(screen.getByText(esDiscover.ideas.empty.replace('{date}', '15 nov 2026'))).toBeTruthy();
        expect(screen.queryByText('OUT')).toBeNull();
    });

    it('un resultado con estado error se declara no disponible, sin inventar ideas', async () => {
        mocks.unified = unified([pick('IDEA1', 0.3, 80)], 'error');
        render(await DiscoverIdeasBlock());

        expect(screen.getByText(esDiscover.ideas.unavailable)).toBeTruthy();
        expect(screen.queryByText('IDEA1')).toBeNull();
        expect(screen.getByRole('link', { name: esDiscover.ideas.retry }).className).toMatch(/\bmin-h-11\b/);
    });

    it('desempata por calidad y luego por ticker cuando el margen coincide', async () => {
        mocks.unified = unified([
            pick('ZZZ', 0.2, 70),
            pick('AAA', 0.2, 70),
            pick('MID', 0.2, 80),
        ]);
        render(await DiscoverIdeasBlock());

        const tickers = screen.getAllByText(/^(ZZZ|AAA|MID)$/).map((element) => element.textContent);
        expect(tickers).toEqual(['MID', 'AAA', 'ZZZ']);
    });

    it('un margen no declarado ordena como el peor, nunca como 0', async () => {
        const noMargin = pick('NOMARGEN', 0.5, 99);
        noMargin.valuation.marginOfSafety = datum(null);
        mocks.unified = unified([noMargin, pick('CONMARGEN', 0.0, 10)]);
        render(await DiscoverIdeasBlock());

        const tickers = screen.getAllByText(/^(NOMARGEN|CONMARGEN)$/).map((element) => element.textContent);
        expect(tickers).toEqual(['CONMARGEN', 'NOMARGEN']);
    });

    it('un margen ausente a la izquierda tambien ordena como el peor', async () => {
        const noMargin = pick('NOMARGEN', 0.5, 99);
        noMargin.valuation.marginOfSafety = datum(null);
        mocks.unified = unified([pick('CONMARGEN', 0.0, 10), noMargin]);
        render(await DiscoverIdeasBlock());

        const tickers = screen.getAllByText(/^(NOMARGEN|CONMARGEN)$/).map((element) => element.textContent);
        expect(tickers).toEqual(['CONMARGEN', 'NOMARGEN']);
    });

    it.each([
        ['sin calidad primero', 0],
        ['sin calidad despues', 1],
    ] as const)('a igual margen, la calidad ausente ordena como la peor (%s)', async (_label, nullFirst) => {
        const noQuality = pick('SINCALIDAD', 0.2, 50);
        noQuality.quality.score = datum(null);
        const withQuality = pick('CONCALIDAD', 0.2, 50);
        const items = nullFirst === 0 ? [noQuality, withQuality] : [withQuality, noQuality];
        mocks.unified = unified(items);
        render(await DiscoverIdeasBlock());

        const tickers = screen.getAllByText(/^(SINCALIDAD|CONCALIDAD)$/).map((element) => element.textContent);
        expect(tickers).toEqual(['CONCALIDAD', 'SINCALIDAD']);
    });

    it.each([
        ['null a la izquierda', 0],
        ['null a la derecha', 1],
    ] as const)('a igual margen, calidad ausente ordena peor que calidad 0 declarada (%s)', async (_label, nullFirst) => {
        // La null lleva el ticker alfabeticamente primero: si el comparador la
        // tratara como 0, el desempate alfabetico la pondria delante.
        const noQuality = pick('AAA', 0.2, 90);
        noQuality.quality.score = datum(null);
        const zeroQuality = pick('BBB', 0.2, 0);
        const items = nullFirst === 0 ? [noQuality, zeroQuality] : [zeroQuality, noQuality];
        mocks.unified = unified(items);
        render(await DiscoverIdeasBlock());

        const tickers = screen.getAllByText(/^(AAA|BBB)$/).map((element) => element.textContent);
        expect(tickers).toEqual(['BBB', 'AAA']);
    });

    it('una cifra no declarada se pinta ausente y el nombre igual al ticker no se repite', async () => {
        const row = pick('AAA', 0.2, 70);
        row.valuation.marginOfSafety = datum(null);
        row.quality.score = datum(null);
        row.listing.name = 'AAA';
        mocks.unified = unified([row]);
        render(await DiscoverIdeasBlock());

        expect(screen.getAllByText(esDiscover.ideas.missing)).toHaveLength(2);
        expect(screen.queryByText('AAA Corp')).toBeNull();
    });
});

describe('DiscoverWeekBlock', () => {
    function expectWeekRetry() {
        // El bloque vive en Inicio, no en Explorar. Hay que refrescar la
        // ruta actual para conservar también la entrada /inicio?panel=1.
        const button = screen.getByRole('button', { name: esDiscover.week.retry });
        expect(button).toHaveClass('min-h-11');
        fireEvent.click(button);
        expect(mocks.refresh).toHaveBeenCalledTimes(1);
    }

    it('al faltar la lista no rompe Inicio ni afirma que la semana está vacía', async () => {
        mocks.calendar = calendar([], { events: null });
        render(await DiscoverWeekBlock());

        expect(screen.getByText(esDiscover.week.unavailable)).toBeVisible();
        expect(screen.queryByText(esDiscover.week.empty)).toBeNull();
        expectWeekRetry();
    });

    it('la misma cita en dos listas ocupa una sola plaza antes del recorte, con prioridad de cartera', async () => {
        mocks.calendar = calendar([
            { ...event('ACME', 'earnings', 'RESULTADOS DE ACME.'), origin: 'watchlist' },
            event('ACME', 'earnings', 'Resultados de Acme'),
            ...Array.from({ length: 5 }, (_, i) => event(`EV${i}`, 'earnings', `Resultados ${i}`, `2026-12-0${i + 2}`)),
        ]);
        render(await DiscoverWeekBlock());

        expect(screen.getAllByText('ACME')).toHaveLength(1);
        expect(screen.getByText('1 dic 2026 · Resultados · cartera')).toBeVisible();
        expect(screen.queryByText(/watchlist$/)).toBeNull();
        expect(screen.getByRole('link', { name: 'EV4' })).toHaveAttribute('href', '/research/EV4');
        expect(screen.queryByText(/más en el calendario/)).toBeNull();
    });

    it('cuenta solo hechos adicionales y conserva dos pagos distintos del mismo día', async () => {
        const first = event('DIV', 'dividend_payment', 'Dividendo ordinario');
        mocks.calendar = calendar([
            first, { ...first },
            event('DIV', 'dividend_payment', 'Dividendo especial'),
            ...Array.from({ length: 5 }, (_, i) => event(`EV${i}`, 'earnings', `Resultados ${i}`, `2026-12-0${i + 2}`)),
        ]);
        render(await DiscoverWeekBlock());

        expect(screen.getAllByText('DIV')).toHaveLength(2);
        expect(screen.getByText('Dividendo especial')).toBeVisible();
        expect(screen.getByText('Dividendo ordinario')).toBeVisible();
        expect(screen.getByRole('link', { name: '1 más en el calendario' })).toHaveAttribute('href', '/calendar');
    });

    it('muestra resultados y dividendos y excluye plazos de presentación', async () => {
        mocks.calendar = calendar([
            event('ACME', 'earnings', 'Resultados de ACME', '2026-12-01'),
            event('DIV', 'dividend_ex', 'Ex-dividendo de DIV', '2026-12-02'),
            event('FILING', 'filing_deadline', 'Plazo 10-Q de FILING', '2026-12-03'),
        ]);
        render(await DiscoverWeekBlock());

        expect(screen.getByText('ACME')).toBeTruthy();
        expect(screen.getByText('DIV')).toBeTruthy();
        expect(screen.queryByText('FILING')).toBeNull();
        expect(screen.getByText(esDiscover.week.open)).toBeTruthy();
    });

    it('un fallo del calendario degrada solo este bloque', async () => {
        mocks.weekThrows = true;
        render(await DiscoverWeekBlock());

        expect(screen.getByText(esDiscover.week.unavailable)).toBeTruthy();
        expectWeekRetry();
    });

    it('un calendario parcial avisa y conserva los eventos', async () => {
        mocks.calendar = calendar([event('ACME', 'earnings', 'Resultados de ACME')], { status: 'partial' });
        render(await DiscoverWeekBlock());

        expect(screen.getByText(esDiscover.week.partial)).toBeTruthy();
        expect(screen.getByText('ACME')).toBeTruthy();
    });

    it('sin cartera ni watchlist lo declara en vez de fingir una semana vacía', async () => {
        mocks.calendar = calendar([], { held_count: 0, watchlist_count: 0 });
        render(await DiscoverWeekBlock());

        expect(screen.getByText(esDiscover.week.emptyNoFollow)).toBeTruthy();
    });

    it('conteos no declarados no prueban una cartera y watchlist vacías', async () => {
        const cal = calendar([], {}) as Record<string, unknown>;
        delete cal.held_count;
        delete cal.watchlist_count;
        mocks.calendar = cal;
        render(await DiscoverWeekBlock());

        expect(screen.queryByText(esDiscover.week.emptyNoFollow)).toBeNull();
    });

    it('etiqueta cartera y watchlist, y no inventa origen cuando falta', async () => {
        const sinOrigen = event('SOR', 'dividend_ex', 'Ex de SOR', '2026-12-02') as Record<string, unknown>;
        delete sinOrigen.origin;
        mocks.calendar = calendar([
            { ...event('WL', 'earnings', 'Resultados de WL', '2026-12-01'), origin: 'watchlist' },
            sinOrigen,
            event('CAR', 'dividend_payment', 'Pago de CAR', '2026-12-03'),
        ]);
        render(await DiscoverWeekBlock());

        expect(screen.getByText('1 dic 2026 · Resultados · watchlist')).toBeTruthy();
        expect(screen.getByText('2 dic 2026 · Ex-dividendo')).toBeTruthy();
        expect(screen.getByText('3 dic 2026 · Pago de dividendo · cartera')).toBeTruthy();
    });

    it('ordena por fecha aunque el calendario llegue desordenado', async () => {
        mocks.calendar = calendar([
            event('TARDE', 'earnings', 'Resultados de TARDE', '2026-12-05'),
            event('PRONTO', 'earnings', 'Resultados de PRONTO', '2026-12-01'),
            event('MEDIO', 'earnings', 'Resultados de MEDIO', '2026-12-03'),
        ]);
        render(await DiscoverWeekBlock());

        const tickers = screen.getAllByText(/^(TARDE|PRONTO|MEDIO)$/).map((element) => element.textContent);
        expect(tickers).toEqual(['PRONTO', 'MEDIO', 'TARDE']);
    });

    it('a misma fecha ordena por tipo y luego por ticker', async () => {
        mocks.calendar = calendar([
            event('DIVP', 'dividend_payment', 'Pago de DIVP', '2026-12-02'),
            event('ZZZ', 'earnings', 'Resultados de ZZZ', '2026-12-02'),
            event('DIVX', 'dividend_ex', 'Ex de DIVX', '2026-12-02'),
            event('AAA', 'earnings', 'Resultados de AAA', '2026-12-02'),
        ]);
        render(await DiscoverWeekBlock());

        const tickers = screen.getAllByText(/^(DIVP|ZZZ|DIVX|AAA)$/).map((element) => element.textContent);
        expect(tickers).toEqual(['AAA', 'ZZZ', 'DIVX', 'DIVP']);
        expect(screen.getByText(/Pago de dividendo/)).toBeTruthy();
    });

    it('más de 6 eventos se recortan con enlace al calendario', async () => {
        const events = Array.from({ length: 8 }, (_, i) => event(`EV${i}`, 'earnings', `Resultados ${i}`, `2026-12-0${i + 1}`));
        mocks.calendar = calendar(events);
        render(await DiscoverWeekBlock());

        expect(screen.getAllByText(/^EV\d$/)).toHaveLength(6);
        expect(screen.queryByText('EV6')).toBeNull();
        expect(screen.queryByText('EV7')).toBeNull();
        expect(screen.getByText('2 más en el calendario')).toBeTruthy();
    });

    it('justo 6 eventos no muestran enlace de más', async () => {
        mocks.calendar = calendar(Array.from({ length: 6 }, (_, i) => event(`SEIS${i}`, 'earnings', `R ${i}`, `2026-12-0${i + 1}`)));
        render(await DiscoverWeekBlock());

        expect(screen.getAllByText(/^SEIS\d$/)).toHaveLength(6);
        expect(screen.queryByText(/más en el calendario/)).toBeNull();
    });

    it('calendario no disponible sin eventos se declara caído, no vacío', async () => {
        mocks.calendar = calendar([], { status: 'unavailable' });
        render(await DiscoverWeekBlock());

        expect(screen.getByText(esDiscover.week.unavailable)).toBeTruthy();
        expect(screen.queryByText(esDiscover.week.empty)).toBeNull();
        expectWeekRetry();
    });

    it('datos desde copia guardada (stale) se avisan con los días exactos aunque el status sea ok', async () => {
        mocks.calendar = calendar([event('ACME', 'earnings', 'Resultados de ACME')], { stale_days: ['2026-12-01'] });
        render(await DiscoverWeekBlock());

        // El aviso dice QUÉ días vienen de la copia guardada, no un «parcial»
        // genérico: el usuario sabe qué está pendiente de actualizar.
        expect(screen.getByText(esDiscover.week.partialStale.replace('{days}', '1 dic 2026'))).toBeTruthy();
        expect(screen.queryByText(esDiscover.week.partial)).toBeNull();
        expect(screen.getByText('ACME')).toBeTruthy();
    });

    it('parcial sin eventos visibles declara que no hay eventos verificados, no que no existan', async () => {
        mocks.calendar = calendar([], { status: 'partial', held_count: 0, watchlist_count: 0 });
        render(await DiscoverWeekBlock());

        expect(screen.getByText(esDiscover.week.emptyPartial)).toBeTruthy();
        expect(screen.getByText(esDiscover.week.partial)).toBeTruthy();
        expect(screen.queryByText(esDiscover.week.empty)).toBeNull();
        expect(screen.queryByText(esDiscover.week.emptyNoFollow)).toBeNull();
    });
});

describe('DiscoverRecommendations', () => {
    it('pinta las propuestas en orden con el porqué, la confianza y la fecha del dato', async () => {
        render(await DiscoverRecommendations());

        expect(screen.getByText(esPropicks.page.title)).toBeTruthy();
        expect(screen.getByText('Top 2 para investigar')).toBeTruthy();
        const tickers = screen.getAllByText(/^(ASTS|MSFT)$/).map((element) => element.textContent);
        expect(tickers).toEqual(['ASTS', 'MSFT']);
        expect(screen.getByText('Score 96/100')).toBeTruthy();
        expect(screen.queryByText(/con confianza alta/)).not.toBeInTheDocument();
        expect(screen.getByText(/Fuerza de la señal \(0-100, no es una probabilidad\): Alta \(90\/100\)/)).toBeTruthy();
        expect(screen.queryByText(/Dato de la empresa:/)).not.toBeInTheDocument();
        expect(screen.getByText(/10 dic 2026/)).toHaveAttribute('dateTime', '2026-12-10T22:33:00.000Z');
        const row = screen.getByRole('link', { name: /ASTS Corp/ });
        expect(row.getAttribute('href')).toBe('/research/ASTS');
        expect(screen.getByRole('link', { name: esDiscover.recommendations.open }).getAttribute('href')).toBe('/propicks');
    });

    it.each([
        ['es', 'Corte del embudo: 11 dic 2026', 'Corte anterior: 11 dic 2026'],
        ['en', 'Funnel cut-off: Dec 11, 2026', 'Earlier cut-off: Dec 11, 2026'],
    ] as const)('un solo corte en la zona de ProPicks, con aviso al cambiar de día (%s)', async (locale, current, previous) => {
        vi.useFakeTimers({ toFake: ['Date'] });
        try {
            mocks.locale = locale;
            const asOf = '2026-12-10T23:30:00Z';
            mocks.propicks = propicksResult([{ ...topPick('ASTS', 96), asOf }], asOf);
            vi.setSystemTime(new Date('2026-12-11T12:00:00Z'));
            const view = render(await DiscoverRecommendations());
            expect(screen.getByText(current)).toHaveAttribute('dateTime', asOf);
            expect(screen.queryByText(/10 dic 2026|Dec 10, 2026/)).not.toBeInTheDocument();
            vi.setSystemTime(new Date('2026-12-11T23:01:00Z'));
            view.rerender(await DiscoverRecommendations());
            expect(screen.getByText(previous)).toHaveAttribute('dateTime', asOf);
            expect(screen.queryByText(current)).not.toBeInTheDocument();
        } finally {
            vi.useRealTimers();
        }
    });

    it.each([null, '2026-02-30', '2026-12-09T22:33:00Z'])(
        'no clasifica empresas con un corte distinto o sin verificar: %s', async (cutoff) => {
            mocks.propicks = propicksResult([topPick('ASTS', 96)], cutoff);
            render(await DiscoverRecommendations());
            expect(screen.getByText(esDiscover.ideas.unavailable)).toBeInTheDocument();
            expect(screen.queryByText('ASTS')).not.toBeInTheDocument();
            expect(screen.queryByText(esDiscover.recommendations.empty)).not.toBeInTheDocument();
        },
    );

    it('un fallo del embudo se declara con enlace a ProPicks, sin lista inventada', async () => {
        mocks.propicksThrows = true;
        render(await DiscoverRecommendations());

        expect(screen.getByText(esDiscover.ideas.unavailable)).toBeTruthy();
        expect(screen.queryByText('ASTS')).toBeNull();
        const retry = screen.getByRole('link', { name: esDiscover.recommendations.open });
        expect(retry.getAttribute('href')).toBe('/propicks');
        expect(screen.queryByRole('link', { name: esDiscover.ideas.retry })).not.toBeInTheDocument();
        expect(retry.className).toMatch(/\bmin-h-11\b/);
    });

    it('sin selección publicada lo dice, sin rellenar con descartadas', async () => {
        mocks.propicks = propicksResult([], null);
        render(await DiscoverRecommendations());

        expect(screen.getByText(esDiscover.recommendations.empty)).toBeTruthy();
        expect(screen.queryByText('ASTS')).toBeNull();
        expect(screen.queryByText(/Corte de datos/)).toBeNull();
        expect(screen.getByRole('link', { name: esDiscover.recommendations.open })).toHaveAttribute('href', '/propicks');
    });

    it('una selección compartida avisa de que es de otro workspace', async () => {
        mocks.propicks = propicksResult([topPick('ASTS', 96)], '2026-12-10T22:33:00.000Z', true);
        render(await DiscoverRecommendations());

        expect(screen.getByText(esPropicks.page.sharedSelection)).toBeTruthy();
        expect(screen.getByText('ASTS')).toBeTruthy();
    });

    it.each([
        ['es', 'Fuerza de la señal', 'Puntuación 0-100', 'Alta (90/100)'],
        ['en', 'Signal strength', 'Score 0-100', 'High (90/100)'],
    ] as const)('conserva puntuación y letra sin pintar una fila vacía de fuerza de señal en %s', async (locale, strength, scoreLabel, known) => {
        mocks.locale = locale;
        mocks.propicks = propicksResult([
            { ...topPick('ASTS', 96, null), confidence: null, confidenceReasons: [] },
            { ...topPick('AAPL', 94), confidence: null, confidenceReasons: [] },
            { ...topPick('AMZN', 92, null), confidenceReasons: [] },
            { ...topPick('NVDA', 90), confidence: Number.NaN, confidenceReasons: [] },
            topPick('MSFT', 86),
        ]);
        render(await DiscoverRecommendations());

        const missing = screen.getByRole('link', { name: /ASTS Corp/ });
        expect(missing).toHaveTextContent('96');
        expect(missing).toHaveTextContent(`${scoreLabel} · A+`);
        for (const symbol of ['ASTS', 'AAPL', 'AMZN', 'NVDA']) {
            expect(screen.getByRole('link', { name: new RegExp(`${symbol} Corp`) })).not.toHaveTextContent(strength);
        }
        expect(screen.getByRole('link', { name: /MSFT Corp/ })).toHaveTextContent(known);
    });

    it('en inglés traduce título, enlace y motivo', async () => {
        mocks.locale = 'en';
        render(await DiscoverRecommendations());

        expect(screen.getByText(enPropicks.page.title)).toBeTruthy();
        expect(screen.getByText(enDiscover.recommendations.open)).toBeTruthy();
        const why = screen.getByText('Score 96/100');
        expect(why).toHaveClass('whitespace-normal', 'wrap-anywhere');
        expect(why).not.toHaveClass('truncate');
        expect(screen.getByText(/Signal strength \(0-100, not a probability\): High \(90\/100\)/)).toBeTruthy();
        expect(screen.getByText(/Signal strength \(0-100, not a probability\): Medium \(90\/100\)/)).toBeTruthy();
        expect(screen.queryByText(/Confidence: Alta/)).not.toBeInTheDocument();
        expect(screen.queryByText(/Company data:/)).not.toBeInTheDocument();
        expect(screen.getByText(/Dec 10, 2026/)).toHaveAttribute('dateTime', '2026-12-10T22:33:00.000Z');
    });
});

describe('paridad es/en de los bloques de Discover', () => {
    it('los bloques de Discover se traducen al inglés', async () => {
        mocks.locale = 'en';
        mocks.calendar = calendar([event('ACME', 'earnings', 'ACME results')]);
        await renderMarket();
        expect(screen.getByText(enDiscover.market.title)).toBeTruthy();

        render(await DiscoverIdeasBlock());
        expect(screen.getByText(enDiscover.ideas.open)).toBeTruthy();

        render(await DiscoverRecommendations());
        expect(screen.getByText(enPropicks.page.title)).toBeTruthy();

        render(await DiscoverWeekBlock());
        expect(screen.getByText(enDiscover.week.title)).toBeTruthy();
    });

    it('las claves nuevas existen en ambos idiomas con los mismos placeholders', () => {
        const leaves = (node: unknown, prefix = ''): Array<[string, string]> => {
            if (typeof node === 'string') return [[prefix, node]];
            return Object.entries(node as Record<string, unknown>).flatMap(([key, value]) =>
                leaves(value, prefix ? `${prefix}.${key}` : key),
            );
        };
        const es = new Map(leaves(esDiscover));
        const en = new Map(leaves(enDiscover));
        expect([...en.keys()].sort()).toEqual([...es.keys()].sort());
        for (const [key, value] of es) {
            const vars = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((match) => match[1]).sort();
            expect(vars(en.get(key) ?? '')).toEqual(vars(value));
        }
    });
});
