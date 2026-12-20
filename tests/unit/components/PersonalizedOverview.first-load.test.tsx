import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// El inicio pide sus secciones rápidas en PARALELO a route handlers propios
// (app/api/home/*): las server actions de un cliente se ejecutan en serie y el
// POST agrupado anterior devolvía las secciones a la vez, así la más rápida
// esperaba a la más lenta (cartera 64 ms, respuesta 344 ms por la watchlist;
// medido en prod, 11-nov-2026). Tesis es una query DISTINCT pequeña; las
// oportunidades van en su propia llamada porque su sondeo DCF cotiza con
// proveedores externos en síncrono (~7 s medidos en prod, 31-oct).
//
// Primera carga sincronizada: las lecturas primarias se piden en paralelo
// pero se publican DE UNA VEZ. Antes cada sección pintaba al llegar (y la
// caché guardada antes que el dato fresco): el titular «Qué ha cambiado»
// y los contadores mezclaban fotos de instantes distintos y la página
// parpadeaba sección a sección. Ahora, hasta que todas resuelven hay un
// único esqueleto y ningún dato parcial; después, una sola foto.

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

    it('primera carga sincronizada: nada parcial hasta que todas las primarias resuelven, y titular y contadores salen de la misma foto', async () => {
        render(<PersonalizedOverview userId="u1" initialLayout="v1:completa:tmpsalcwon:" />);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(4));
        // Cartera, alertas y tesis ya resolvieron; la watchlist sigue en
        // vuelo. Antes cartera y alertas ya se pintaban (y el titular se
        // reescribía al llegar la watchlist): ahora solo hay el esqueleto
        // único, sin dato parcial ni contador de otra foto.
        const recent = new Date(Date.now() - 60 * 60 * 1000).toISOString();
        respond('/api/home/portfolio', { data: summary, error: null });
        respond('/api/home/alerts', {
            data: {
                rules: [{ _id: 'a', symbol: 'AAA', type: 'news', condition: { value: 1 } }],
                total: 7,
                triggered: [{ ...firedAlert, triggeredAt: recent, createdAt: recent }],
            },
            error: null,
        });
        respond('/api/home/thesis', { data: { tickers: [] }, error: null });
        await act(async () => {});
        expect(screen.getByTestId('home-first-load-skeleton')).toBeInTheDocument();
        expect(screen.queryAllByText(/Cargando(?:…|\.\.\.)/u)).toHaveLength(1);
        expect(screen.queryByText(/5\.000,00\s*€/)).not.toBeInTheDocument();
        expect(screen.queryByText(/7 reglas activas/)).not.toBeInTheDocument();
        expect(screen.queryByTestId('today-priority')).not.toBeInTheDocument();
        // Al resolver la última primaria se publica la foto entera de una
        // vez: cartera, contador de alertas y titular (con su conteo de
        // 24 h del mismo conjunto) aparecen juntos, sin esqueleto.
        respond('/api/home/watchlist?limit=3', {
            data: { unavailable: false, total: 1, items: [{ symbol: 'NVDA', name: 'NVIDIA Inc', price: 100, currency: 'USD', changePercent: -4.5, priceKind: 'live', priceAsOf: null }] },
            error: null,
        });
        expect(await screen.findByText(/5\.000,00\s*€/)).toBeInTheDocument();
        expect(screen.getByText(/7 reglas activas/)).toBeInTheDocument();
        const priority = screen.getByTestId('today-priority');
        expect(within(priority).getByText(/1 en 24 h/)).toBeInTheDocument();
        expect(within(priority).getByText(/NVIDIA Inc \(NVDA\) -4,50\s% hoy/)).toBeInTheDocument();
        expect(screen.queryByTestId('home-first-load-skeleton')).not.toBeInTheDocument();
        expect(screen.queryAllByText(/Cargando(?:…|\.\.\.)/u)).toHaveLength(0);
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
        id: 1, title: 'Alerta AAA', message: 'msg', severity: 'high', status: 'open', alert_type: 'filing', channels: [],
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
        // La tesis forma parte de la foto sincronizada: sin ella la foto
        // no se publica y el sondeo tampoco arranca.
        await act(async () => {});
        expect(getHomeOpportunities).not.toHaveBeenCalled();
        respond('/api/home/thesis', { data: { tickers: [] }, error: null });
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
        // La watchlist de la cuenta anterior queda EN VUELO al cambiar:
        // es la respuesta tardía que debe descartarse. Antes el test la
        // resolvía aquí y luego «respondía» dos veces a la watchlist de
        // la cuenta nueva (la primera respuesta pintaba VIE1 en la cuenta
        // nueva y la segunda no tenía petición que resolver), así que
        // «Cuenta Nueva SA» no podía aparecer nunca.
        await act(async () => {});
        expect(screen.getByTestId('home-first-load-skeleton')).toBeInTheDocument();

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
        // La caché ya no se pinta antes que el dato fresco mezclando fotos:
        // hasta que la foto se publica solo hay el esqueleto único.
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(4));
        expect(screen.getByTestId('home-first-load-skeleton')).toBeInTheDocument();
        expect(screen.queryByText(/5\.000,00\s*€/)).not.toBeInTheDocument();
        // La lectura de cartera falla y el resto resuelve: la foto publica
        // el respaldo guardado, fechado, con su error encima.
        respond('/api/home/alerts', { data: { rules: [], triggered: [] }, error: null });
        respond('/api/home/watchlist?limit=3', { data: { unavailable: false, total: 0, items: [] }, error: null });
        respond('/api/home/thesis', { data: { tickers: [] }, error: null });
        await act(async () => respond('/api/home/portfolio', { data: null, error: 'ui.sectionError.generic' }));
        expect(await screen.findByText(/5\.000,00\s*€/)).toBeInTheDocument();
        // Inicio ya no pinta el desglose de Cartera: el total vive directo en
        // la tarjeta, así que se acota por su encabezado, no por ancestros.
        const card = screen.getByRole('heading', { name: 'Tu cartera hoy' }).closest('div[class*="rounded"]')!;
        // La marca se acota a la tarjeta: la columna de prioridad lleva la suya propia.
        expect(within(card as HTMLElement).getByText(/Guardado de/)).toBeInTheDocument();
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
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(4));
        respond('/api/home/alerts', { data: { rules: [], triggered: [] }, error: null });
        respond('/api/home/watchlist?limit=3', { data: { unavailable: false, total: 0, items: [] }, error: null });
        respond('/api/home/thesis', { data: { tickers: [] }, error: null });
        respond('/api/home/portfolio', { data: null, error: 'ui.sectionError.generic' });
        expect(await screen.findByText(/5\.000,00\s*€/)).toBeInTheDocument();
        ui.rerender(<PersonalizedOverview userId="u2" initialLayout="v1:completa:tmpsalcwon:" />);
        expect(screen.queryByText(/5\.000,00\s*€/)).not.toBeInTheDocument();
        expect(screen.queryByText(/Guardado de/)).not.toBeInTheDocument();
        expect(screen.getAllByText(/Cargando/).length).toBeGreaterThan(0);
    });

    it('tope de sincronización: una primaria atascada no deja Inicio en esqueleto y su llegada tardía no reescribe el titular', async () => {
        vi.useFakeTimers();
        try {
            render(<PersonalizedOverview userId="u1" initialLayout="v1:completa:tmpsalcwon:" />);
            await act(async () => {});
            expect(fetchMock).toHaveBeenCalledTimes(4);
            const recent = new Date(Date.now() - 60 * 60 * 1000).toISOString();
            respond('/api/home/portfolio', { data: summary, error: null });
            respond('/api/home/alerts', {
                data: { rules: [], total: 0, triggered: [{ ...firedAlert, triggeredAt: recent, createdAt: recent }] },
                error: null,
            });
            respond('/api/home/thesis', { data: { tickers: [] }, error: null });
            await act(async () => {});
            // La watchlist sigue atascada: aún esqueleto único, sin parciales.
            expect(screen.getByTestId('home-first-load-skeleton')).toBeInTheDocument();
            expect(screen.queryByText(/5\.000,00\s*€/)).not.toBeInTheDocument();
            // Al vencer el tope (3 s) se publica lo resuelto; la watchlist
            // conserva su esqueleto en su tarjeta.
            await act(async () => { vi.advanceTimersByTime(3_000); });
            expect(screen.getByText(/5\.000,00\s*€/)).toBeInTheDocument();
            expect(screen.queryByTestId('home-first-load-skeleton')).not.toBeInTheDocument();
            const priority = screen.getByTestId('today-priority');
            expect(priority.querySelectorAll('ul > li')).toHaveLength(1);
            // La watchlist llega tarde con un gran movimiento: su tarjeta
            // se actualiza, pero el titular ya publicado no cambia ni
            // gana una fila que mueva la decisión.
            respond('/api/home/watchlist?limit=3', {
                data: { unavailable: false, total: 1, items: [{ symbol: 'NVDA', name: 'NVIDIA Inc', price: 100, currency: 'USD', changePercent: -4.5, priceKind: 'live', priceAsOf: null }] },
                error: null,
            });
            await act(async () => {});
            expect(screen.getByText('NVIDIA Inc')).toBeInTheDocument();
            expect(screen.getByTestId('today-priority').querySelectorAll('ul > li')).toHaveLength(1);
            expect(within(screen.getByTestId('today-priority')).queryByText(/mayor movimiento/)).not.toBeInTheDocument();
        } finally {
            vi.useRealTimers();
        }
    });

    it('resultados de hoy que llegan tras la foto no entran en el titular (la tira de abajo es su dueña)', async () => {
        const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Madrid' }).format(new Date());
        const calendar = {
            desde: today, hasta: today, followed_count: 1, count: 1,
            days: [{ date: today, events: [{ ticker: 'NVDA', company: 'NVDA', origin: 'cartera' as const, date: today, session: 'after_market' as const, fiscal_label: null, confirmed: true, source: 'test', source_url: null }] }],
            without_date_in_range: [],
        };
        let resolveCalendar: (value: typeof calendar) => void = () => {};
        const earningsCalendar = new Promise<typeof calendar>((resolve) => { resolveCalendar = resolve; });
        render(<PersonalizedOverview userId="u1" initialLayout="v1:completa:tmpsalcwon:" earningsCalendar={earningsCalendar} />);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(4));
        respond('/api/home/portfolio', { data: summary, error: null });
        respond('/api/home/alerts', { data: { rules: [], triggered: [] }, error: null });
        respond('/api/home/watchlist?limit=3', { data: { unavailable: false, total: 0, items: [] }, error: null });
        respond('/api/home/thesis', { data: { tickers: [] }, error: null });
        // La foto se publica sin la fila de resultados: aún no había llegado.
        expect(await screen.findByText(/5\.000,00\s*€/)).toBeInTheDocument();
        expect(screen.queryByText(/Resultados hoy/)).not.toBeInTheDocument();
        // Al llegar tarde no reescribe el titular.
        await act(async () => { resolveCalendar(calendar); });
        expect(screen.queryByText(/Resultados hoy/)).not.toBeInTheDocument();
        expect(screen.queryByTestId('today-priority')).not.toBeInTheDocument();
    });

    it('oportunidades: el sondeo tardío pinta su bloque pero nunca entra en el titular', async () => {
        getHomeOpportunities.mockResolvedValue([
            { evaluated: true, opportunity: { symbol: 'TOP', name: 'TOP', price: 10, currency: 'USD', fairValue: 20, upside: 80 } },
        ]);
        render(<PersonalizedOverview userId="u1" initialLayout="v1:completa:tmpsalcwon:" />);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(4));
        const recent = new Date(Date.now() - 60 * 60 * 1000).toISOString();
        respond('/api/home/portfolio', { data: summary, error: null });
        respond('/api/home/alerts', {
            data: { rules: [], total: 0, triggered: [{ ...firedAlert, triggeredAt: recent, createdAt: recent }] },
            error: null,
        });
        respond('/api/home/watchlist?limit=3', { data: { unavailable: false, total: 0, items: [] }, error: null });
        respond('/api/home/thesis', { data: { tickers: [] }, error: null });
        const priority = await screen.findByTestId('today-priority');
        expect(priority.querySelectorAll('ul > li')).toHaveLength(1);
        // El sondeo resuelve y su bloque aparece abajo…
        expect(await screen.findByText(/\+80,0\s% potencial/)).toBeInTheDocument();
        // …sin añadir fila al titular ni mover la decisión.
        expect(screen.getByTestId('today-priority').querySelectorAll('ul > li')).toHaveLength(1);
        expect(within(screen.getByTestId('today-priority')).queryByText(/TOP/)).not.toBeInTheDocument();
    });

});
