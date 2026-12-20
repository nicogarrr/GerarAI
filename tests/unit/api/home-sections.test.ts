import { beforeEach, describe, expect, it, vi } from 'vitest';

// Route handlers de las secciones del inicio (app/api/home/*): cada sección
// responde en cuanto su lectura termina y un fallo se queda en su sección
// con la clave genérica por categoría (nunca el error crudo).

const h = vi.hoisted(() => ({
    requireAuthenticatedUser: vi.fn(),
    getPortfolioSummary: vi.fn(),
    getPortfolioTearsheet: vi.fn(),
    getUserAlerts: vi.fn(),
    getRecentTriggeredAlerts: vi.fn(),
    getAlertInbox: vi.fn(),
    getOpenAlertsCount: vi.fn(),
    getTelegramStatus: vi.fn(),
    getTelegramSubscriptions: vi.fn(),
    getEmailAlertStatus: vi.fn(),
    getPushStatus: vi.fn(),
    getHomeWatchlistPreview: vi.fn(),
    getResearchThesisTickers: vi.fn(),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: h.requireAuthenticatedUser }));
vi.mock('@/lib/actions/portfolio.actions', () => ({ getPortfolioSummary: h.getPortfolioSummary, getPortfolioTearsheet: h.getPortfolioTearsheet }));
vi.mock('@/lib/actions/alerts.actions', () => ({ getUserAlerts: h.getUserAlerts, getRecentTriggeredAlerts: h.getRecentTriggeredAlerts, getAlertInbox: h.getAlertInbox }));
vi.mock('@/lib/alerts/open-count', () => ({ getOpenAlertsCount: h.getOpenAlertsCount }));
vi.mock('@/lib/actions/telegram.actions', () => ({ getTelegramStatus: h.getTelegramStatus, getTelegramSubscriptions: h.getTelegramSubscriptions }));
vi.mock('@/lib/actions/email-alerts.actions', () => ({ getEmailAlertStatus: h.getEmailAlertStatus }));
vi.mock('@/lib/actions/push.actions', () => ({ getPushStatus: h.getPushStatus }));
vi.mock('@/lib/actions/home-overview.actions', () => ({ getHomeWatchlistPreview: h.getHomeWatchlistPreview }));
vi.mock('@/lib/actions/research.actions', () => ({ getResearchThesisTickers: h.getResearchThesisTickers }));

import { GET as portfolioGET } from '@/app/api/home/portfolio/route';
import { GET as alertsGET } from '@/app/api/home/alerts/route';
import { GET as thesisGET } from '@/app/api/home/thesis/route';
import { GET as watchlistGET } from '@/app/api/home/watchlist/route';
import { NextRequest } from 'next/server';
import { AuthenticationError } from '@/lib/types/errors';

const req = (url: string) => new NextRequest(`http://localhost${url}`);

beforeEach(() => {
    vi.resetAllMocks();
    h.requireAuthenticatedUser.mockResolvedValue({ id: 'u1' });
    // Sin ningún canal externo configurado, como la cuenta auditada.
    h.getTelegramStatus.mockResolvedValue({ configured: false });
    h.getTelegramSubscriptions.mockResolvedValue([]);
    h.getEmailAlertStatus.mockResolvedValue({ email: null, smtp: false, preferences: [] });
    h.getPushStatus.mockResolvedValue({ enabled: false, public_key: null, devices: 0, preferences: [] });
    h.getOpenAlertsCount.mockResolvedValue({ open: 0, critical: 0, high: 0, medium: 0, low: 0, info: 0 });
    // Por defecto la bandeja exacta no trae página (motor anterior o
    // fuera de presupuesto): la ruta cae a muestra + conteo canónico.
    h.getAlertInbox.mockResolvedValue({ recent: [], page: null });
});

describe('GET /api/home/portfolio', () => {
    it('devuelve {data, error:null} con el resumen del usuario autenticado', async () => {
        const summary = { totalValue: 5000, holdings: [] };
        h.getPortfolioSummary.mockResolvedValue(summary);
        h.getPortfolioTearsheet.mockResolvedValue({
            performance: { mwrr_xirr: 0.1234, start_date: '2025-01-01', end_date: '2026-01-01', reason: null, days: 365 },
        });
        const res = await portfolioGET();
        expect(res.status).toBe(200);
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        expect(await res.json()).toEqual({
            data: {
                ...summary,
                headlineReturn: { xirr: 0.1234, startDate: '2025-01-01', endDate: '2026-01-01', reason: null, days: 365 },
            },
            error: null,
        });
        expect(h.getPortfolioSummary).toHaveBeenCalledWith('u1');
    });

    it('sin XIRR calculable viaja el motivo del tearsheet, no un guion mudo', async () => {
        const summary = { totalValue: 5000, holdings: [] };
        h.getPortfolioSummary.mockResolvedValue(summary);
        h.getPortfolioTearsheet.mockResolvedValue({
            performance: { mwrr_xirr: null, start_date: null, end_date: null, reason: 'sin_tramo_continuo', days: null },
        });
        const res = await portfolioGET();
        expect((await res.json()).data.headlineReturn).toEqual({
            xirr: null, startDate: null, endDate: null, reason: 'sin_tramo_continuo', days: null,
        });
    });

    it('lectura caída: fallback null con clave genérica, nunca el error crudo', async () => {
        h.getPortfolioSummary.mockRejectedValue(new Error('ECONNREFUSED postgres://interno:5432'));
        h.getPortfolioTearsheet.mockResolvedValue(null);
        const res = await portfolioGET();
        const body = await res.json();
        expect(body.data).toBeNull();
        expect(body.error).toBe('ui.sectionError.network');
        expect(JSON.stringify(body)).not.toContain('postgres');
    });
});

describe('GET /api/home/alerts', () => {
    it('una cola y un canal colgados no hacen perder las reglas ni la muestra', async () => {
        vi.useFakeTimers();
        try {
            h.getUserAlerts.mockResolvedValue([{ _id: 'r1' }]);
            h.getRecentTriggeredAlerts.mockResolvedValue([{ id: 9, status: 'open', severity: 'high' }]);
            h.getOpenAlertsCount.mockReturnValue(new Promise(() => {}));
            h.getEmailAlertStatus.mockReturnValue(new Promise(() => {}));
            const result = alertsGET().then((res) => res.json());
            // Cola y conteo comparten presupuesto de 6 s en paralelo: un
            // canal colgado (2 s) no retrasa, pero el total no se inventa
            // antes de agotar el presupuesto de la cola.
            await vi.advanceTimersByTimeAsync(6_500);
            const body = await Promise.race([result, Promise.resolve(null)]);
            expect(body?.error).toBeNull();
            expect(body.data).toMatchObject({
                total: 1, rules: [{ _id: 'r1' }], triggered: [{ id: 9, status: 'open', severity: 'high' }], queueAsOf: null, queueStale: true,
                openCount: null,
                channels: { email: { state: 'unknown' }, push: { state: 'off' } },
            });
            expect(h.getOpenAlertsCount).toHaveBeenCalledTimes(1);
        } finally {
            vi.useRealTimers();
        }
    });

    it('viaja el conteo canónico de la campana/bandeja, no el resumen de backlog', async () => {
        // Re-test 2026-12-18: Inicio numeraba 3 (backlog) con la
        // campana en 74. La ruta ya no lee el backlog: publica el
        // mismo OpenAlertsCount que /api/alerts/badge.
        h.getUserAlerts.mockResolvedValue([]);
        h.getRecentTriggeredAlerts.mockResolvedValue([]);
        h.getOpenAlertsCount.mockResolvedValue({ open: 4660, critical: 20, high: 54, medium: 2000, low: 1500, info: 1086 });
        const body = await (await alertsGET()).json();
        expect(body.data.openCount).toEqual({ open: 4660, critical: 20, high: 54, medium: 2000, low: 1500, info: 1086 });
        expect(body.data).not.toHaveProperty('backlog');
        expect(h.getOpenAlertsCount).toHaveBeenCalledWith('u1');
    });

    it('cola y contador salen de la misma página prioritaria de la bandeja', async () => {
        // Inicio pintaba una muestra reciente con otro orden/filtro y
        // numeraba con otra lectura: su cola no coincidía con la
        // bandeja. Ahora viaja la primera página entera «por revisar»
        // (la tarjeta pinta 3 tras excluir/plegar, con relleno de la
        // misma cola) y el openCount de esa misma proyección, sin
        // leer muestra ni conteo aparte.
        const openCount = { open: 4660, critical: 20, high: 54, medium: 2000, low: 1500, info: 1086 };
        h.getUserAlerts.mockResolvedValue([]);
        h.getAlertInbox.mockResolvedValue({
            recent: [{ id: 5 }, { id: 4 }, { id: 3 }, { id: 2 }],
            page: { total: 4660, offset: 0, limit: 15, priorityOnly: true, openCount, asOf: null, stale: false },
        });
        const body = await (await alertsGET()).json();
        expect(body.data.triggered).toEqual([{ id: 5 }, { id: 4 }, { id: 3 }, { id: 2 }]);
        expect(body.data.openCount).toEqual(openCount);
        expect(h.getAlertInbox).toHaveBeenCalledWith(0, true);
        expect(h.getRecentTriggeredAlerts).not.toHaveBeenCalled();
        // El conteo arranca en paralelo (no paga el timeout de la
        // cola), pero si la bandeja llega manda su openCount.
        expect(h.getOpenAlertsCount).toHaveBeenCalledWith('u1');
    });

    it('conteo no leído viaja null sin invalidar la sección ni leerse como cero', async () => {
        h.getUserAlerts.mockResolvedValue([{ _id: 'r1' }]);
        h.getRecentTriggeredAlerts.mockResolvedValue([]);
        h.getOpenAlertsCount.mockResolvedValue(null);
        const body = await (await alertsGET()).json();
        expect(body.data.openCount).toBeNull();
        expect(body.data.total).toBe(1);
        expect(body.error).toBeNull();
    });

    it('reglas + página de disparadas de relleno en una respuesta', async () => {
        h.getUserAlerts.mockResolvedValue([{ _id: 'r1' }]);
        h.getRecentTriggeredAlerts.mockResolvedValue([{ id: 9, status: 'open', severity: 'high' }]);
        const res = await alertsGET();
        const body = await res.json();
        expect(body.data.rules).toEqual([{ _id: 'r1' }]);
        expect(body.data.total).toBe(1);
        expect(body.data.triggered).toEqual([{ id: 9, status: 'open', severity: 'high' }]);
        expect(body.data.queueStale).toBe(true);
        expect(body.error).toBeNull();
        expect(h.getRecentTriggeredAlerts).toHaveBeenCalledWith(15);
    });

    it('contrato: solo las 3 primeras reglas (mismo orden) y el total exacto', async () => {
        const rules = Array.from({ length: 7 }, (_, i) => ({ _id: `r${i}`, symbol: 'AAPL', note: 'x'.repeat(100) }));
        h.getUserAlerts.mockResolvedValue(rules);
        h.getRecentTriggeredAlerts.mockResolvedValue([]);
        const body = await (await alertsGET()).json();
        expect(body.error).toBeNull();
        expect(body.data.total).toBe(7);
        expect(body.data.rules.map((r: { _id: string }) => r._id)).toEqual(['r0', 'r1', 'r2']);
        // `openCount` es el conteo canónico compartido con la campana;
        // el guard de tamaño de abajo sigue cubriendo el recorte de reglas.
        expect(Object.keys(body.data).sort()).toEqual(['channels', 'openCount', 'queueAsOf', 'queueStale', 'rules', 'total', 'triggered']);
        expect(JSON.stringify(body).length).toBeLessThan(JSON.stringify({ data: { rules }, error: null }).length);
    });

    it('con 3 reglas o menos no recorta nada y el total coincide', async () => {
        h.getUserAlerts.mockResolvedValue([{ _id: 'a' }, { _id: 'b' }, { _id: 'c' }]);
        h.getRecentTriggeredAlerts.mockResolvedValue([]);
        const body = await (await alertsGET()).json();
        expect(body.data.rules).toHaveLength(3);
        expect(body.data.total).toBe(3);
    });

    it('sin canal externo: channels lo dice (allKnown, sin outbound) y sin PII', async () => {
        h.getUserAlerts.mockResolvedValue([{ _id: 'r1' }]);
        h.getRecentTriggeredAlerts.mockResolvedValue([]);
        const body = await (await alertsGET()).json();
        expect(body.data.channels.hasActiveOutbound).toBe(false);
        expect(body.data.channels.allKnown).toBe(true);
        expect(body.data.channels.telegram).toEqual({ state: 'off', reason: 'server' });
        expect(body.data.channels.email).toEqual({ state: 'off', reason: 'server' });
        expect(JSON.stringify(body.data.channels)).not.toContain('@');
    });

    it('canal activo y lectura caída: activo manda, el caído queda unknown', async () => {
        h.getUserAlerts.mockResolvedValue([]);
        h.getRecentTriggeredAlerts.mockResolvedValue([]);
        h.getTelegramStatus.mockResolvedValue({ configured: true });
        h.getTelegramSubscriptions.mockResolvedValue([{ event_type: 'price_alert', enabled: true, chat_id: '123' }]);
        h.getEmailAlertStatus.mockRejectedValue(new Error('500 del backend'));
        const body = await (await alertsGET()).json();
        expect(body.error).toBeNull();
        expect(body.data.channels.hasActiveOutbound).toBe(true);
        expect(body.data.channels.telegram.state).toBe('on');
        expect(body.data.channels.email.state).toBe('unknown');
        expect(body.data.channels.allKnown).toBe(false);
    });

    it('primera carga en frío: reglas y muestra colgadas responden dentro del plazo', async () => {
        vi.useFakeTimers();
        try {
            h.getUserAlerts.mockResolvedValue([{ _id: 'r1' }]);
            h.getAlertInbox.mockReturnValue(new Promise(() => {}));
            h.getRecentTriggeredAlerts.mockReturnValue(new Promise(() => {}));
            const result = alertsGET().then((res) => res.json());
            // Cola 6 s + muestra con el resto del plazo de sección (7 s):
            // la respuesta llega antes del corte de 8 s del cliente con
            // reglas y sin inventar disparadas.
            await vi.advanceTimersByTimeAsync(7_500);
            const body = await Promise.race([result, Promise.resolve(null)]);
            expect(body?.error).toBeNull();
            expect(body.data).toMatchObject({ total: 1, triggered: [] });
        } finally {
            vi.useRealTimers();
        }
    });

    it('reglas colgadas: timeout de sección, no respuesta tardía descartada', async () => {
        vi.useFakeTimers();
        try {
            h.getUserAlerts.mockReturnValue(new Promise(() => {}));
            h.getRecentTriggeredAlerts.mockResolvedValue([]);
            const result = alertsGET().then((res) => res.json());
            await vi.advanceTimersByTimeAsync(7_500);
            const body = await Promise.race([result, Promise.resolve(null)]);
            expect(body?.error).toBe('ui.sectionError.timeout');
        } finally {
            vi.useRealTimers();
        }
    });

    it('un fallo deja listas vacías con clave de error', async () => {
        h.getUserAlerts.mockRejectedValue(new Error('500 del backend'));
        const body = await (await alertsGET()).json();
        expect(body).toEqual({ data: { rules: [], total: 0, triggered: [], channels: null, openCount: null, queueAsOf: null, queueStale: false }, error: 'ui.sectionError.server' });
    });
});

describe('GET /api/home/watchlist', () => {
    it('pasa el limit validado y devuelve la vista previa', async () => {
        h.getHomeWatchlistPreview.mockResolvedValue({ unavailable: false, total: 7, items: [{ symbol: 'AAPL' }] });
        const res = await watchlistGET(req('/api/home/watchlist?limit=5'));
        expect(await res.json()).toEqual({ data: { unavailable: false, total: 7, items: [{ symbol: 'AAPL' }] }, error: null });
        expect(h.getHomeWatchlistPreview).toHaveBeenCalledWith(5, expect.objectContaining({ measure: expect.any(Function) }));
    });

    it('Server-Timing lleva las sub-lecturas que anota la acción, sin tocar el cuerpo', async () => {
        h.getHomeWatchlistPreview.mockImplementation(async (_limit: number, timer: { measure: <T>(n: string, f: () => Promise<T>) => Promise<T> }) => {
            await timer.measure('basics', async () => null);
            await timer.measure('quote-0', async () => null);
            return { unavailable: false, total: 0, items: [] };
        });
        const res = await watchlistGET(req('/api/home/watchlist?limit=3'));
        const header = res.headers.get('Server-Timing') ?? '';
        expect(header).toMatch(/auth;dur=[\d.]+/);
        expect(header).toMatch(/basics;dur=[\d.]+/);
        expect(header).toMatch(/quote-0;dur=[\d.]+/);
        expect(await res.json()).toEqual({ data: { unavailable: false, total: 0, items: [] }, error: null });
    });

    it('limit fuera de rango o inválido cae al tope por defecto', async () => {
        h.getHomeWatchlistPreview.mockResolvedValue({ unavailable: false, total: 0, items: [] });
        for (const url of ['/api/home/watchlist', '/api/home/watchlist?limit=abc', '/api/home/watchlist?limit=999', '/api/home/watchlist?limit=-2']) {
            await watchlistGET(req(url));
        }
        expect(h.getHomeWatchlistPreview.mock.calls.map((c) => c[0])).toEqual([3, 3, 3, 3]);
    });

    it('watchlist no disponible: error genérico con la tarjeta vacía, no un 500', async () => {
        h.getHomeWatchlistPreview.mockResolvedValue({ unavailable: true, total: 0, items: [] });
        const res = await watchlistGET(req('/api/home/watchlist?limit=3'));
        const body = await res.json();
        expect(res.status).toBe(200);
        expect(body.error).toBe('ui.sectionError.generic');
        expect(body.data).toEqual({ unavailable: false, total: 0, items: [] });
    });
});

describe('GET /api/home/thesis', () => {
    it('devuelve los tickers con tesis en una sola lectura', async () => {
        h.getResearchThesisTickers.mockResolvedValue(['AAPL', 'MSFT']);
        const res = await thesisGET();
        expect(res.status).toBe(200);
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        expect(await res.json()).toEqual({ data: { tickers: ['AAPL', 'MSFT'] }, error: null });
        expect(h.getResearchThesisTickers).toHaveBeenCalledTimes(1);
    });

    it('lectura caída: tickers null y clave genérica, nunca el error crudo', async () => {
        h.getResearchThesisTickers.mockRejectedValue(new Error('postgres://interno'));
        const body = await (await thesisGET()).json();
        expect(body.data).toEqual({ tickers: null });
        expect(body.error).toBe('ui.sectionError.server');
        expect(JSON.stringify(body)).not.toContain('postgres');
    });

    it('lectura colgada: se corta a los 1,5 s y responde N/D', async () => {
        vi.useFakeTimers();
        try {
            h.getResearchThesisTickers.mockReturnValue(new Promise(() => {}));
            const pending = thesisGET();
            await Promise.resolve();
            await vi.advanceTimersByTimeAsync(1500);
            expect(await (await pending).json()).toEqual({ data: { tickers: null }, error: null });
        } finally {
            vi.useRealTimers();
        }
    });
});

describe('autenticación', () => {
    it('sin sesión: 401 JSON vía withAuthErrors en las cuatro secciones', async () => {
        h.requireAuthenticatedUser.mockRejectedValue(new AuthenticationError('sin sesión'));
        for (const call of [() => portfolioGET(), () => alertsGET(), () => thesisGET(), () => watchlistGET(req('/api/home/watchlist'))]) {
            const res = await call();
            expect(res.status).toBe(401);
            expect(await res.json()).toEqual({ error: 'No autenticado' });
        }
    });
});

describe('Server-Timing de las secciones del inicio (solo observabilidad)', () => {
    const ROUTES: Array<[string, () => Promise<Response>]> = [
        ['portfolio', () => portfolioGET()],
        ['alerts', () => alertsGET()],
        ['thesis', () => thesisGET()],
        ['watchlist', () => watchlistGET(req('/api/home/watchlist?limit=3'))],
    ];

    beforeEach(() => {
        h.getPortfolioSummary.mockResolvedValue(null);
        h.getUserAlerts.mockResolvedValue([]);
        h.getRecentTriggeredAlerts.mockResolvedValue([]);
        h.getResearchThesisTickers.mockResolvedValue(['AAPL']);
        h.getHomeWatchlistPreview.mockResolvedValue({ unavailable: false, total: 0, items: [] });
    });

    it.each(ROUTES)('%s: añade auth, data y total sin tocar estado ni Cache-Control', async (_name, call) => {
        const res = await call();
        expect(res.status).toBe(200);
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        const timing = res.headers.get('Server-Timing') ?? '';
        expect(timing).toMatch(/^auth;dur=\d+\.\d, data;dur=\d+\.\d, total;dur=\d+\.\d$/);
    });

    it.each(ROUTES)('%s: con la lectura caída sigue midiendo y devuelve la misma clave de error', async (name, call) => {
        h.getPortfolioSummary.mockRejectedValue(new Error('500 del backend'));
        h.getUserAlerts.mockRejectedValue(new Error('500 del backend'));
        h.getResearchThesisTickers.mockRejectedValue(new Error('500 del backend'));
        h.getHomeWatchlistPreview.mockRejectedValue(new Error('500 del backend'));
        const res = await call();
        expect(res.status).toBe(200);
        expect((await res.json()).error).not.toBeNull();
        expect(res.headers.get('Server-Timing'), name).toMatch(/data;dur=\d+\.\d/);
    });

    it('sin sesión no hay cabecera Server-Timing ni se llama a la lectura', async () => {
        h.requireAuthenticatedUser.mockRejectedValue(new AuthenticationError('no session'));
        const res = await portfolioGET();
        expect(res.headers.get('Server-Timing')).toBeNull();
        expect(h.getPortfolioSummary).not.toHaveBeenCalled();
    });
});
