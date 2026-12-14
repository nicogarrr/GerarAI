import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// El inicio pide sus secciones rápidas en PARALELO a route handlers propios
// (app/api/home/*): las server actions de un cliente se ejecutan en serie y el
// POST agrupado anterior devolvía las secciones a la vez, así la más rápida
// esperaba a la más lenta (cartera 64 ms, respuesta 344 ms por la watchlist;
// medido en prod, 11-nov-2026). Tesis es una query DISTINCT pequeña; las
// oportunidades van en su propia llamada porque su sondeo DCF cotiza con
// proveedores externos en síncrono (~7 s medidos en prod, 31-oct).

vi.mock('@/components/HomeAttention', () => ({ default: () => <div>Atención aislada</div> }));

const getPortfolioSummary = vi.fn();
const getUserAlerts = vi.fn();
const getRecentTriggeredAlerts = vi.fn();
const getHomeWatchlistPreview = vi.fn();
const getHomeOpportunities = vi.fn();
const getHoldingSignals = vi.fn();

vi.mock('@/lib/actions/portfolio.actions', () => ({ getPortfolioSummary: (...a: unknown[]) => getPortfolioSummary(...a) }));
vi.mock('@/lib/actions/alerts.actions', () => ({
    getUserAlerts: () => getUserAlerts(),
    getRecentTriggeredAlerts: (...a: unknown[]) => getRecentTriggeredAlerts(...a),
}));
vi.mock('@/lib/actions/home-overview.actions', () => ({
    getHomeWatchlistPreview: (...a: unknown[]) => getHomeWatchlistPreview(...a),
    getHomeOpportunities: (...a: unknown[]) => getHomeOpportunities(...a),
}));
vi.mock('@/lib/portfolio/holding-signals-fetch', () => ({ fetchHoldingSignals: (...a: unknown[]) => getHoldingSignals(...a) }));
vi.mock('@/components/research/ExternalNewsHeadline', () => ({
    ExternalNewsHeadline: ({ headline }: { headline: string }) => <span>{headline}</span>,
}));

import PersonalizedOverview from '@/components/PersonalizedOverview';

const holding = {
    symbol: 'AAPL', quantity: 1, avgPrice: 10, currentPrice: 12, valuationHold: null, value: 1200, cost: 1000, gain: 200,
    gainPercent: 20, nativeCurrency: 'USD', baseCurrency: 'EUR', fxMissing: false, nativeGain: null, nativeCost: null,
    valueMissing: false, firstBuyDate: null, holdingDays: null, fiscalBucket: null,
};

const summary = {
    totalValue: 5000, totalCost: 4000, totalGain: 1000, totalGainPercent: 25, holdings: [holding], equityValue: 4000, cash: 1000, baseCurrency: 'EUR', status: 'ok', missingFx: [], valuationHold: [],
};

type Resolver = (response: Response) => void;

describe('PersonalizedOverview primera carga', () => {
    const fetchMock = vi.fn();
    const pending = new Map<string, Resolver[]>();

    const respond = (urlPart: string, body: unknown) => {
        const resolvers = pending.get(urlPart) ?? [];
        const [first, ...rest] = resolvers;
        first?.(Response.json(body));
        pending.set(urlPart, rest);
    };

    beforeEach(() => {
        window.localStorage.clear();
        vi.clearAllMocks();
        pending.clear();
        // Cada sección cuelga hasta que el test la resuelve: así se fija
        // qué se pide y que ninguna sección espera a otra.
        fetchMock.mockImplementation((url: RequestInfo | URL) => new Promise<Response>((resolve) => {
            const key = String(url);
            pending.set(key, [...(pending.get(key) ?? []), resolve]);
        }));
        vi.stubGlobal('fetch', fetchMock);
        getHoldingSignals.mockResolvedValue({ fairValues: {}, dca: null });
        getHomeOpportunities.mockRejectedValue(new Error('sin red'));
    });

    afterEach(() => {
        vi.unstubAllGlobals();
    });

    it('una petición por sección en paralelo, ninguna server action suelta', async () => {
        render(<PersonalizedOverview userId="u1" initialLayout="v1:completa:tmpsalcwon:" />);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(4));
        const urls = fetchMock.mock.calls.map((call) => String(call[0]));
        expect(urls).toContain('/api/home/portfolio');
        expect(urls).toContain('/api/home/alerts');
        expect(urls).toContain('/api/home/watchlist?limit=3');
        expect(urls).toContain('/api/home/thesis');
        for (const read of [getPortfolioSummary, getUserAlerts, getRecentTriggeredAlerts, getHomeWatchlistPreview]) {
            expect(read).not.toHaveBeenCalled();
        }
    });

    it('cada sección pinta en cuanto llega: cartera no espera a la watchlist', async () => {
        render(<PersonalizedOverview userId="u1" initialLayout="v1:completa:tmpsalcwon:" />);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(4));
        // La watchlist sigue colgada: cartera y alertas responden ya.
        respond('/api/home/portfolio', { data: summary, error: null });
        respond('/api/home/alerts', { data: { rules: [], triggered: [] }, error: null });
        respond('/api/home/thesis', { data: { tickers: [] }, error: null });
        expect(await screen.findByText(/5\.000,00\s*€/)).toBeInTheDocument();
        // La sección de watchlist sigue cargando (skeleton presente): no
        // hubo que esperarla para pintar cartera.
        expect(screen.queryAllByText(/Cargando(?:…|\.\.\.)/u).length).toBeGreaterThan(0);
        // Al llegar la watchlist, su sección termina sin tocar a las demás.
        respond('/api/home/watchlist?limit=3', { data: { unavailable: false, total: 0, items: [] }, error: null });
        await waitFor(() => expect(screen.queryAllByText(/Cargando(?:…|\.\.\.)/u)).toHaveLength(0));
    });

    it('alertas: el contador usa el total del endpoint aunque solo lleguen 3 reglas', async () => {
        render(<PersonalizedOverview userId="u1" initialLayout="v1:completa:tmpsalcwon:" />);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(4));
        const rule = (id: string, symbol: string) => ({ _id: id, symbol, type: 'news', condition: { value: 1 } });
        respond('/api/home/portfolio', { data: summary, error: null });
        respond('/api/home/alerts', { data: { rules: [rule('a', 'AAA'), rule('b', 'BBB'), rule('c', 'CCC')], total: 7, triggered: [] }, error: null });
        respond('/api/home/watchlist?limit=3', { data: { unavailable: false, total: 0, items: [] }, error: null });
        respond('/api/home/thesis', { data: { tickers: [] }, error: null });
        expect(await screen.findByText(/7 reglas activas/)).toBeInTheDocument();
        // La primera regla se pinta dos veces (columna de prioridad y tarjeta):
        // se acota a la tarjeta para no depender de la duplicidad.
        const alertsCard = (await screen.findByRole('heading', { name: 'Alertas' })).closest('div[class*="rounded"]') as HTMLElement;
        expect(within(alertsCard).getByText(/AAA:/)).toBeInTheDocument();
        expect(within(alertsCard).getByText(/CCC:/)).toBeInTheDocument();
    });

    const alertRule = (id: string, symbol: string) => ({
        _id: id, symbol, type: 'news', condition: { value: 1 }, isActive: true, createdAt: '', updatedAt: '', channels: [], triggerCount: 0,
    });
    const firedAlert = {
        id: 1, title: 'Alerta AAA', message: 'msg', severity: 'high', status: 'sent', alert_type: 'filing', channels: [],
        deliveries: {}, ticker: 'AAA', triggeredAt: null, sourceUrl: 'https://sec.gov/doc', companyName: 'AAA Inc',
        eventDate: null, eventDateSource: null, eventForm: '8-K', createdAt: '2026-10-27T10:00:00Z',
    };

    it('conserva reglas de tesis y reglas antiguas sin confundirlas con un fallo de alertas', async () => {
        render(<PersonalizedOverview userId="u1" initialLayout="v1:completa:tmpsalcwon:" />);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(4));
        respond('/api/home/alerts', {
            data: { rules: [
                { ...alertRule('1', 'AAPL'), type: 'thesis_invalidation', ruleType: 'thesis_invalidation', name: 'Margen de la tesis', condition: { operator: '<', value: 12 } },
                { ...alertRule('2', ''), type: 'constructor', condition: {} },
                alertRule('3', 'MSFT'),
            ], total: 7, triggered: [] }, error: null,
        });
        // La primera regla se repite en la columna de prioridad: se acota a la tarjeta.
        const card = (await screen.findByRole('heading', { name: 'Alertas' })).closest('div[class*="rounded"]') as HTMLElement;
        expect(await within(card).findByText('AAPL: Margen de la tesis')).toBeInTheDocument();
        expect(within(card).getByText(/^7 reglas activas/)).toBeInTheDocument();
        expect(within(card).getByText(/MSFT:/)).toBeInTheDocument();
        expect(within(card).queryByRole('button', { name: 'Reintentar' })).toBeNull();
    });

    it('alertas con disparadas: el pie «N reglas activas» usa el total, no las 3 recibidas', async () => {
        render(<PersonalizedOverview userId="u1" initialLayout="v1:completa:tmpsalcwon:" />);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(4));
        respond('/api/home/portfolio', { data: summary, error: null });
        respond('/api/home/alerts', {
            data: { rules: [alertRule('a', 'AAA'), alertRule('b', 'BBB'), alertRule('c', 'CCC')], total: 7, triggered: [firedAlert] },
            error: null,
        });
        respond('/api/home/watchlist?limit=3', { data: { unavailable: false, total: 0, items: [] }, error: null });
        respond('/api/home/thesis', { data: { tickers: [] }, error: null });
        const footer = await screen.findByText(/reglas activas · /);
        expect(footer.textContent).toMatch(/^7 reglas activas/);
        expect(screen.queryByText(/^3 reglas activas/)).not.toBeInTheDocument();
    });

    it('stepper «posición o alerta»: el recuento de alertas usa el total aunque lleguen menos reglas', async () => {
        render(<PersonalizedOverview userId="u1" initialLayout="v1:completa:tmpsalcwon:" />);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(4));
        respond('/api/home/portfolio', { data: summary, error: null });
        respond('/api/home/alerts', {
            data: { rules: [alertRule('a', 'AAA'), alertRule('b', 'BBB'), alertRule('c', 'CCC')], total: 7, triggered: [] },
            error: null,
        });
        respond('/api/home/watchlist?limit=3', { data: { unavailable: false, total: 0, items: [] }, error: null });
        respond('/api/home/thesis', { data: { tickers: [] }, error: null });
        expect(await screen.findByText(/Hecho: tienes 1 posición y 7 alertas\./)).toBeInTheDocument();
        expect(screen.queryByText(/y 3 alertas/)).not.toBeInTheDocument();
    });

    it('Reintentar alertas repite solo su GET y muestra el total del endpoint', async () => {
        render(<PersonalizedOverview userId="u1" initialLayout="v1:completa:tmpsalcwon:" />);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(4));
        respond('/api/home/portfolio', { data: summary, error: null });
        respond('/api/home/alerts', { data: { rules: [], total: 0, triggered: [] }, error: 'ui.sectionError.generic' });
        respond('/api/home/watchlist?limit=3', { data: { unavailable: false, total: 0, items: [] }, error: null });
        respond('/api/home/thesis', { data: { tickers: [] }, error: null });
        const card = (await screen.findByRole('heading', { name: 'Alertas' })).closest('div[class*="rounded"]') as HTMLElement;
        expect(card).not.toBeNull();
        fireEvent.click(within(card).getByRole('button', { name: 'Reintentar' }));
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(5));
        expect(fetchMock.mock.lastCall?.[0]).toBe('/api/home/alerts');
        respond('/api/home/alerts', { data: { rules: [alertRule('a', 'AAA'), alertRule('b', 'BBB'), alertRule('c', 'CCC')], total: 5, triggered: [] }, error: null });
        expect(await screen.findByText(/^5 reglas activas/)).toBeInTheDocument();
        expect(within(card).getByText(/AAA:/)).toBeInTheDocument();
        expect(within(card).getByText(/CCC:/)).toBeInTheDocument();
        expect(within(card).queryByText(/DDD:/)).not.toBeInTheDocument();
        expect(getUserAlerts).not.toHaveBeenCalled();
        expect(getRecentTriggeredAlerts).not.toHaveBeenCalled();
    });

    it('alertas: respuesta sin total (forma antigua) cuenta las reglas recibidas', async () => {
        render(<PersonalizedOverview userId="u1" initialLayout="v1:completa:tmpsalcwon:" />);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(4));
        respond('/api/home/portfolio', { data: summary, error: null });
        respond('/api/home/alerts', { data: { rules: [{ _id: 'a', symbol: 'AAA', type: 'news', condition: { value: 1 } }], triggered: [] }, error: null });
        respond('/api/home/watchlist?limit=3', { data: { unavailable: false, total: 0, items: [] }, error: null });
        respond('/api/home/thesis', { data: { tickers: [] }, error: null });
        expect(await screen.findByText(/1 regla activa/)).toBeInTheDocument();
    });

    it('el error de una sección se queda en su sección', async () => {
        render(<PersonalizedOverview userId="u1" initialLayout="v1:completa:tmpsalcwon:" />);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(4));
        respond('/api/home/portfolio', { data: summary, error: null });
        respond('/api/home/alerts', { data: { rules: [], triggered: [] }, error: 'ui.sectionError.generic' });
        respond('/api/home/watchlist?limit=3', { data: { unavailable: false, total: 0, items: [] }, error: null });
        respond('/api/home/thesis', { data: { tickers: [] }, error: null });
        expect(await screen.findByText(/5\.000,00\s*€/)).toBeInTheDocument();
        // Oportunidades (rechazada) + alertas: dos secciones con aviso, la
        // cartera intacta.
        await waitFor(() => expect(screen.queryAllByText(/No se pudieron cargar los datos/).length).toBeGreaterThanOrEqual(2));
    });

    it('oportunidades se piden APARTE y solo tras pintar las secciones rápidas', async () => {
        render(<PersonalizedOverview userId="u1" initialLayout="v1:completa:tmpsalcwon:" />);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(4));
        // Regression: en su día las oportunidades viajaban DENTRO del primer
        // POST (sondeo DCF ~7 s medidos en prod) y retenían el pintado de
        // cartera, alertas y watchlist. Lanzado a la vez que ellas también
        // les robaba backend: ahora el sondeo espera a que las tres
        // secciones del primer pantallazo hayan pintado.
        expect(getHomeOpportunities).not.toHaveBeenCalled();
        respond('/api/home/portfolio', { data: summary, error: null });
        respond('/api/home/alerts', { data: { rules: [], triggered: [] }, error: null });
        respond('/api/home/watchlist?limit=3', { data: { unavailable: false, total: 0, items: [] }, error: null });
        await waitFor(() => expect(getHomeOpportunities).toHaveBeenCalledTimes(1));
        expect(getHomeOpportunities).toHaveBeenCalledWith(
            expect.objectContaining({ marketCapMoreThan: expect.any(Number), limit: 10, candidateLimit: expect.any(Number) }),
        );
        for (const call of fetchMock.mock.calls) {
            expect(String(call[0])).not.toContain('opportunities');
        }
    });

    it('vista cartera guardada: no se lee la tesis de un bloque oculto', async () => {
        // «cartera» guardada: la tesis solo la consume «Primeros pasos»,
        // oculto en esta vista. Antes se pedía igual en cada carga.
        render(<PersonalizedOverview userId="u1" initialLayout="v1:cartera:tplawnmcos:mcos" />);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3));
        const urls = fetchMock.mock.calls.map((call) => String(call[0]));
        expect(urls).toContain('/api/home/portfolio');
        expect(urls).toContain('/api/home/alerts');
        // La watchlist sí se lee: su mayor movimiento es fila de «Qué ha cambiado».
        expect(urls).toContain('/api/home/watchlist?limit=3');
        expect(urls).not.toContain('/api/home/thesis');
    });

    it('solo cartera visible: una sola lectura, sin sondeo de oportunidades', async () => {
        render(<PersonalizedOverview userId="u1" initialLayout="v1:personalizada:tplwmconas:tlwmconas" />);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
        expect(String(fetchMock.mock.calls[0][0])).toBe('/api/home/portfolio');
        respond('/api/home/portfolio', { data: summary, error: null });
        expect(await screen.findByText(/5\.000,00\s*€/)).toBeInTheDocument();
        // Con la cartera pintada la puerta del sondeo se abre, pero ningún
        // bloque visible consume oportunidades: no se pide.
        expect(getHomeOpportunities).not.toHaveBeenCalled();
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });

    it('cambio de cuenta relanza todas las secciones y descarta la respuesta tardía de la anterior', async () => {
        const { rerender } = render(<PersonalizedOverview userId="u1" initialLayout="v1:completa:tmpsalcwon:" />);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(4));
        respond('/api/home/portfolio', { data: summary, error: null });
        respond('/api/home/alerts', { data: { rules: [], triggered: [] }, error: null });
        respond('/api/home/thesis', { data: { tickers: [] }, error: null });
        expect(await screen.findByText(/5\.000,00\s*€/)).toBeInTheDocument();

        // Mismo componente, otra cuenta: todas las secciones se relanzan.
        // Regresión medida por el auditor: solo cartera recargaba.
        rerender(<PersonalizedOverview userId="u2" initialLayout="v1:completa:tmpsalcwon:" />);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(8));

        // Las lecturas de la cuenta anterior se abortan al cambiar de cuenta.
        const oldWatchlist = fetchMock.mock.calls.slice(0, 4).find(([url]) => url === '/api/home/watchlist?limit=3');
        expect((oldWatchlist?.[1] as RequestInit).signal?.aborted).toBe(true);

        // La respuesta TARDÍA de la cuenta anterior no puede pisar la sección.
        respond('/api/home/watchlist?limit=3', { data: { unavailable: false, total: 1, items: [{ symbol: 'VIE1', name: 'Cuenta Vieja SA', price: 1, currency: 'EUR', changePercent: 0, priceKind: 'live', priceAsOf: null }] }, error: null });
        respond('/api/home/portfolio', { data: summary, error: null });
        respond('/api/home/alerts', { data: { rules: [], triggered: [] }, error: null });
        respond('/api/home/thesis', { data: { tickers: [] }, error: null });
        respond('/api/home/watchlist?limit=3', { data: { unavailable: false, total: 1, items: [{ symbol: 'NUE1', name: 'Cuenta Nueva SA', price: 2, currency: 'EUR', changePercent: 0, priceKind: 'live', priceAsOf: null }] }, error: null });
        expect(await screen.findByText('Cuenta Nueva SA')).toBeInTheDocument();
        expect(screen.queryByText('Cuenta Vieja SA')).not.toBeInTheDocument();
    });
    it('shows cached balance with an error and keeps it after a failed retry', async () => {
        const stored = JSON.stringify({ summary, fetchedAt: '2026-11-16T01:00:00Z' });
        localStorage.setItem('gerarai:home-portfolio:u1', stored);
        render(<PersonalizedOverview userId="u1" initialLayout="v1:completa:tmpsalcwon:" />);
        expect(await screen.findByText(/5\.000,00\s*€/)).toBeInTheDocument();
        // Inicio ya no pinta el desglose de Cartera: el total vive directo en
        // la tarjeta, así que se acota por su encabezado, no por ancestros.
        const card = screen.getByRole('heading', { name: 'Tu cartera hoy' }).closest('div[class*="rounded"]')!;
        // La marca se acota a la tarjeta: la columna de prioridad lleva la suya propia.
        expect(within(card as HTMLElement).getByText(/Guardado de/)).toBeInTheDocument();
        await act(async () => respond('/api/home/portfolio', { data: null, error: 'ui.sectionError.generic' }));
        localStorage.removeItem('gerarai:home-portfolio:u1');
        fireEvent.click(within(card as HTMLElement).getByRole('button', { name: /Reintentar/ }));
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(5));
        expect(fetchMock.mock.lastCall?.[0]).toBe('/api/home/portfolio');
        expect(getPortfolioSummary).not.toHaveBeenCalled();
        // Respuesta malformada: la validación la descarta y el dato cacheado se queda.
        await act(async () => respond('/api/home/portfolio', { data: { ...summary, holdings: [null] }, error: null }));
        expect(screen.getByText(/5\.000,00\s*€/)).toBeInTheDocument();
        expect(within(card as HTMLElement).getByText(/Guardado de/)).toBeInTheDocument();
        expect(localStorage.getItem('gerarai:home-portfolio:u1')).toBeNull();
    });

    it('account change without a cache removes prior balance before the new response', async () => {
        localStorage.setItem('gerarai:home-portfolio:u1', JSON.stringify({ summary, fetchedAt: '2026-11-16T01:00:00Z' }));
        const ui = render(<PersonalizedOverview userId="u1" initialLayout="v1:completa:tmpsalcwon:" />);
        expect(await screen.findByText(/5\.000,00\s*€/)).toBeInTheDocument();
        ui.rerender(<PersonalizedOverview userId="u2" initialLayout="v1:completa:tmpsalcwon:" />);
        expect(screen.queryByText(/5\.000,00\s*€/)).not.toBeInTheDocument();
        expect(screen.queryByText(/Guardado de/)).not.toBeInTheDocument();
        expect(screen.getAllByText(/Cargando/).length).toBeGreaterThan(0);
    });

});
