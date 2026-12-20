import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

// /portfolio no debe esperar a las lecturas tolerantes (movimientos, factores,
// tearsheet, previsión y dividendos) para devolver el documento: solo el
// resumen es esencial; el resto llega como promesas que cada panel desenvuelve
// en su <Suspense> (medido en prod 17-nov-2026: TTFB 0,3 s pero primer
// contenido a los 9,6 s cuando la página esperaba a todas a la vez).
const m = vi.hoisted(() => ({
    summary: vi.fn(), history: vi.fn(), scores: vi.fn(),
    tearsheet: vi.fn(), forecast: vi.fn(), dividends: vi.fn(), moves: vi.fn(),
    requireUser: vi.fn(), xray: vi.fn(async () => null), wealth: vi.fn(async () => null),
}));
vi.mock('@/lib/actions/portfolio.actions', () => ({
    getPortfolioSummary: m.summary,
    getPortfolioScores: m.scores,
    getPortfolioTearsheet: m.tearsheet,
    getPortfolioTearsheetStrict: m.tearsheet,
    getPortfolioForecast: m.forecast,
    getPortfolioDividendProjection: m.dividends,
    getPortfolioMoves: m.moves,
    getPortfolioXray: m.xray,
    getPortfolioWealth: m.wealth,
}));
vi.mock('@/lib/actions/portfolio-history.actions', () => ({ getPortfolioHistory: m.history }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: m.requireUser }));
vi.mock('@/lib/i18n/server', () => ({
    getT: async () => (key: string, params?: Record<string, unknown>) => (params ? `${key}:${JSON.stringify(params)}` : key),
    getLocale: async () => 'es',
}));
vi.mock('@/components/portfolio/PortfolioTabs', () => ({ default: function PortfolioTabs() { return null; } }));
const signInRedirect = vi.hoisted(() => vi.fn(() => 'REDIRECT_TO_SIGNIN'));
vi.mock('@/lib/auth/sign-in-redirect', () => ({ redirectToSignIn: signInRedirect }));
vi.mock('@/components/portfolio/PortfolioValuationSummaryGrid', () => ({ default: function PortfolioValuationSummaryGrid() { return null; } }));
vi.mock('@/components/system/BackendOffline', () => ({ default: function BackendOffline() { return null; } }));

type El = { type?: { name?: string } | string; props?: Record<string, unknown> };
function find(node: unknown, name: string, out: El[] = []): El[] {
    if (Array.isArray(node)) node.forEach((n) => find(n, name, out));
    else if (node && typeof node === 'object') {
        const el = node as El;
        if (typeof el.type === 'function' && el.type.name === name) out.push(el);
        if (el.props) Object.values(el.props).forEach((v) => find(v, name, out));
    }
    return out;
}

const summaryValue = {
    totalValue: 10000, totalCost: 8000, totalGain: 2000, totalGainPercent: 25, baseCurrency: 'EUR', cash: 0,
    holdings: [{ symbol: 'A', currentPrice: 100, nativeCurrency: 'EUR' }], quality: undefined,
};

// Import/transform time is not page data latency (cold VM imports can exceed
// 1s): load the module before the streaming assertion's clock starts.
let PortfolioPage: typeof import('@/app/(root)/portfolio/page')['default'];
let generateMetadata: typeof import('@/app/(root)/portfolio/page')['generateMetadata'];
beforeAll(async () => {
    ({ default: PortfolioPage, generateMetadata } = await import('@/app/(root)/portfolio/page'));
});

beforeEach(() => {
    m.requireUser.mockResolvedValue({ id: 'u1' });
});

const historyValue = { items: [], total: 0, hasMore: false, nextOffset: null, kind: 'all', offset: 0, limit: 50 };

function mockTolerant(pending: boolean) {
    m.history.mockReturnValue(pending ? new Promise(() => {}) : Promise.resolve(historyValue));
    m.scores.mockReturnValue(pending ? new Promise(() => {}) : Promise.resolve({ quality: 1, growth: 1, value: 1, dividend: 1, cagr3y: 1 }));
    m.tearsheet.mockReturnValue(pending ? new Promise(() => {}) : Promise.resolve(null));
    m.forecast.mockReturnValue(pending ? new Promise(() => {}) : Promise.resolve(null));
    m.dividends.mockReturnValue(pending ? new Promise(() => {}) : Promise.resolve(null));
    m.moves.mockReturnValue(pending ? new Promise(() => {}) : Promise.resolve(null));
}

describe('portfolio: la latencia de los módulos no es la latencia del documento', () => {
    it('devuelve la página con las lecturas tolerantes aún pendientes', async () => {
        m.summary.mockResolvedValue(summaryValue);
        mockTolerant(true);
        m.xray.mockReturnValue(new Promise(() => {}));
        const history = Promise.withResolvers<typeof historyValue>();
        m.history.mockReturnValue(history.promise);
        const started = performance.now();
        let timeout: ReturnType<typeof setTimeout> | undefined;
        const result = await Promise.race([
            PortfolioPage({ searchParams: Promise.resolve({}) }),
            new Promise((resolve) => { timeout = setTimeout(() => resolve('blocked'), 2500); }),
        ]).finally(() => clearTimeout(timeout));
        console.log('SIMULATED tolerant=pending document_ms=' + Math.round(performance.now() - started));
        expect(result).not.toBe('blocked');
        const tabs = find(result, 'PortfolioTabs');
        expect(tabs.length).toBe(1);
        // Solo se lanzan las lecturas de la pestaña activa (Resumen por
        // defecto); las inactivas se cargan bajo demanda vía
        // /api/portfolio/tab y llegan undefined, no como promesas.
        for (const prop of ['scores', 'tearsheet', 'partialMessage']) {
            expect(tabs[0].props?.[prop]).toBeInstanceOf(Promise);
        }
        for (const prop of ['history', 'forecast', 'dividends', 'moves', 'wealth']) {
            expect(tabs[0].props?.[prop]).toBeUndefined();
        }
        expect(m.history).not.toHaveBeenCalled();
        expect(find(tabs[0].props?.xrayPanel, 'PortfolioXraySlot')).toHaveLength(1);
        m.xray.mockResolvedValue(null);
        expect(tabs[0].props?.summary).toEqual(summaryValue);
        history.resolve(historyValue);
    });

    it('las lecturas de pestañas inactivas no se lanzan en el servidor; las de Resumen salen ya', async () => {
        // Prioridad primera pantalla: resumen + factores/gráfico + tearsheet
        // no compiten con historial/previsión/dividendos/movimientos/
        // patrimonio, que se cargan bajo demanda vía /api/portfolio/tab.
        vi.clearAllMocks();
        const summary = Promise.withResolvers<typeof summaryValue>();
        m.summary.mockReturnValue(summary.promise);
        mockTolerant(false);
        const page = PortfolioPage({ searchParams: Promise.resolve({}) });
        await vi.waitFor(() => expect(m.scores).toHaveBeenCalled());
        expect(m.tearsheet).toHaveBeenCalled();
        for (const fn of [m.history, m.forecast, m.dividends, m.moves, m.wealth]) {
            expect(fn).not.toHaveBeenCalled();
        }
        summary.resolve(summaryValue);
        const result = await page;
        for (const fn of [m.history, m.forecast, m.dividends, m.moves, m.wealth]) {
            expect(fn).not.toHaveBeenCalled();
        }
        // Las valoraciones van tras el wrapper lazy (chunk + lectura al
        // acercarse al viewport), no en el bundle inicial.
        expect(find(result, 'PortfolioValuationSummaryGrid')).toHaveLength(1);
    });

    it('si el resumen falla no se lanzan las lecturas de pestañas inactivas', async () => {
        vi.clearAllMocks();
        m.summary.mockRejectedValue(new Error('backend 500'));
        mockTolerant(false);
        const result = await PortfolioPage({ searchParams: Promise.resolve({}) });
        expect(find(result, 'BackendOffline').length).toBe(1);
        for (const fn of [m.history, m.forecast, m.dividends, m.moves, m.wealth]) {
            expect(fn).not.toHaveBeenCalled();
        }
    });

    it('un fallo de resumen degrada al aviso con Reintentar, nunca a un 500', async () => {
        m.summary.mockRejectedValue(new Error('backend 500'));
        mockTolerant(true);
        const result = await PortfolioPage({ searchParams: Promise.resolve({}) });
        expect(find(result, 'BackendOffline').length).toBe(1);
    });

    it('el aviso de lectura parcial se resuelve sin bloquear y solo con errores', async () => {
        m.summary.mockResolvedValue(summaryValue);
        mockTolerant(false);
        m.scores.mockRejectedValue(new Error('timeout'));
        const result = await PortfolioPage({ searchParams: Promise.resolve({}) });
        const tabs = find(result, 'PortfolioTabs');
        const partial = await (tabs[0].props?.partialMessage as Promise<string | null>);
        expect(partial).toContain('portfolio.page.partialPrefix');
    });

    it('un fallo de sesión al leer el resumen vuelve al login', async () => {
        const { AuthenticationError } = await import('@/lib/types/errors');
        m.summary.mockRejectedValue(new AuthenticationError('sesión caducada'));
        mockTolerant(true);
        const result = await PortfolioPage({ searchParams: Promise.resolve({}) });
        expect(result).toBe('REDIRECT_TO_SIGNIN');
        expect(signInRedirect).toHaveBeenCalled();
    });

    it('keeps paginated history available when only the market moves digest fails', async () => {
        m.summary.mockResolvedValue(summaryValue);
        mockTolerant(false);
        m.moves.mockRejectedValue(new Error('upstream error'));
        const result = await PortfolioPage({ searchParams: Promise.resolve({ tab: 'movimientos' }) });
        const [tabs] = find(result, 'PortfolioTabs');
        await expect(tabs.props?.moves).resolves.toEqual({ value: null, error: 'portfolio.page.loadMovesFailed' });
        await expect(tabs.props?.history).resolves.toEqual({ value: historyValue, error: null });
        await expect(tabs.props?.partialMessage).resolves.toBeNull();
    });

    it('sin errores tolerantes el aviso se resuelve a null', async () => {
        m.summary.mockResolvedValue(summaryValue);
        mockTolerant(false);
        const result = await PortfolioPage({ searchParams: Promise.resolve({}) });
        const tabs = find(result, 'PortfolioTabs');
        await expect(tabs[0].props?.partialMessage as Promise<string | null>).resolves.toBeNull();
    });
});

describe('portfolio: ramas de error y metadatos', () => {
    it('generateMetadata traduce título y descripción', async () => {
        m.summary.mockResolvedValue(summaryValue);
        await expect(generateMetadata()).resolves.toEqual({
            title: 'portfolio.page.metaTitle', description: 'portfolio.page.metaDescription',
        });
    });

    it('sin sesión válida redirige al login sin lanzar lecturas', async () => {
        m.requireUser.mockRejectedValue(new Error('no session'));
        const result = await PortfolioPage({ searchParams: Promise.resolve({}) });
        expect(result).toBe('REDIRECT_TO_SIGNIN');
        expect(m.summary).not.toHaveBeenCalled();
    });

    it('transactionOffset inválido o negativo cae a 0 y el válido se respeta', async () => {
        m.summary.mockResolvedValue(summaryValue);
        mockTolerant(false);
        await PortfolioPage({ searchParams: Promise.resolve({ tab: 'movimientos', transactionOffset: 'abc' }) });
        expect(m.history).toHaveBeenLastCalledWith('u1', 'all', 0, 50);
        await PortfolioPage({ searchParams: Promise.resolve({ tab: 'movimientos', transactionOffset: '-3' }) });
        expect(m.history).toHaveBeenLastCalledWith('u1', 'all', 0, 50);
        await PortfolioPage({ searchParams: Promise.resolve({ tab: 'movimientos', transactionOffset: '2' }) });
        expect(m.history).toHaveBeenLastCalledWith('u1', 'all', 2, 50);
        await PortfolioPage({ searchParams: Promise.resolve({ tab: 'movimientos', kind: 'sell', historyOffset: '4', transactionOffset: '2' }) });
        expect(m.history).toHaveBeenLastCalledWith('u1', 'sell', 4, 50);
    });

    it('los fallos tolerantes llegan a cada panel como { value, error } sin romper la página', async () => {
        m.summary.mockResolvedValue(summaryValue);
        m.history.mockRejectedValue(new Error('backend timeout'));
        m.scores.mockResolvedValue({ quality: 1, growth: 1, value: 1, dividend: 1, cagr3y: 1 });
        m.tearsheet.mockRejectedValue(new Error('backend timeout'));
        m.forecast.mockRejectedValue(new Error('backend timeout'));
        m.dividends.mockRejectedValue(new Error('backend timeout'));
        // Cada lectura tolerante solo se lanza en su pestaña: se recorre
        // cada una y el fallo llega como { value, error } a su panel.
        const byTab: Record<string, string> = {
            movimientos: 'history', resumen: 'tearsheet',
            prevision: 'forecast', dividendos: 'dividends',
        };
        for (const [tab, prop] of Object.entries(byTab)) {
            const result = await PortfolioPage({ searchParams: Promise.resolve({ tab }) });
            const tabs = find(result, 'PortfolioTabs');
            const r = await tabs[0].props?.[prop] as { value: unknown; error: string | null };
            if (prop === 'history') expect(r.value).toEqual(historyValue);
            else expect(r.value).toBeNull();
            expect(r.error).toBeTruthy();
        }
        const result = await PortfolioPage({ searchParams: Promise.resolve({}) });
        const tabs = find(result, 'PortfolioTabs');
        const partial = await tabs[0].props?.partialMessage as string | null;
        expect(partial).toContain('portfolio.page.partialPrefix');
    });

    it('un fallo tolerante que no es Error usa el texto genérico localizado', async () => {
        m.summary.mockResolvedValue(summaryValue);
        m.history.mockRejectedValue('caido' as never);
        m.scores.mockRejectedValue('caido' as never);
        m.tearsheet.mockRejectedValue('caido' as never);
        m.forecast.mockRejectedValue('caido' as never);
        m.dividends.mockRejectedValue('caido' as never);
        const expected: Record<string, [string, string]> = {
            history: ['movimientos', 'portfolio.page.loadTransactionsFailed'],
            scores: ['resumen', 'portfolio.page.loadScoresFailed'],
            tearsheet: ['resumen', 'portfolio.page.loadTearsheetFailed'],
            forecast: ['prevision', 'portfolio.page.loadForecastFailed'],
            dividends: ['dividendos', 'portfolio.page.loadDividendsFailed'],
        };
        for (const [prop, [tab, key]] of Object.entries(expected)) {
            const result = await PortfolioPage({ searchParams: Promise.resolve({ tab }) });
            const tabs = find(result, 'PortfolioTabs');
            const r = await tabs[0].props?.[prop] as { error: string | null };
            expect(r.error).toBe(key);
        }
    });

    it('un fallo de resumen que no es Error también degrada al aviso', async () => {
        m.summary.mockRejectedValue('caido' as never);
        mockTolerant(false);
        const result = await PortfolioPage({ searchParams: Promise.resolve({}) });
        expect(find(result, 'BackendOffline').length).toBe(1);
    });

    it('backend caído de forma síncrona degrada al aviso con Reintentar', async () => {
        const { ExternalAPIError } = await import('@/lib/types/errors');
        m.summary.mockImplementation(() => { throw new ExternalAPIError('ECONNREFUSED', 'backend'); });
        mockTolerant(false);
        const result = await PortfolioPage({ searchParams: Promise.resolve({}) });
        expect(find(result, 'BackendOffline').length).toBe(1);
    });

    it('un error que no es de backend disponible se propaga', async () => {
        m.summary.mockImplementation(() => { throw new Error('bug inesperado'); });
        mockTolerant(false);
        await expect(PortfolioPage({ searchParams: Promise.resolve({}) })).rejects.toThrow('bug inesperado');
    });
});
