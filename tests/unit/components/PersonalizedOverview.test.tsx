import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Exponemos la política de Next Link sin precargas reales en jsdom.
vi.mock('next/link', () => ({
    default: ({ prefetch, ...props }: React.ComponentProps<'a'> & { prefetch?: boolean }) =>
        <a {...props} data-prefetch={String(prefetch)} />,
}));

// El shell real consume el handoff; el panel de chat tiene su suite propia.
vi.mock('@/components/brain/GlobalBrainPanel', () => ({
    GlobalBrainPanel: ({ openDetail }: { openDetail: { seq: number } | null }) =>
        <div role="dialog" aria-label="Cerebro de prueba" data-open-seq={openDetail?.seq} />,
}));

vi.mock('@/components/HomeAttention', () => ({ default: () => <div>Atención aislada</div> }));

const getPortfolioSummary = vi.fn();
const getUserAlerts = vi.fn();
const getRecentTriggeredAlerts = vi.fn();
const getHomeWatchlistPreview = vi.fn();
const getHomeOpportunities = vi.fn();
const getHoldingSignals = vi.fn();
const getResearchThesisTickers = vi.fn();
// Conteo canónico (campana/bandeja) que viaja en la sección de
// alertas (ruta real): por defecto leído y a cero; cada test puede
// ponerlo a null (no llegó a tiempo) o con miles de hechos abiertos.
type HomeOpenCount = { open: number; critical: number; high: number; medium: number; low: number; info: number };
const zeroOpenCount: HomeOpenCount = { open: 0, critical: 0, high: 0, medium: 0, low: 0, info: 0 };
let homeOpenCount: HomeOpenCount | null = zeroOpenCount;

vi.mock('@/lib/actions/portfolio.actions', () => ({ getPortfolioSummary: (...a: unknown[]) => getPortfolioSummary(...a) }));
vi.mock('@/lib/actions/alerts.actions', () => ({
    getUserAlerts: () => getUserAlerts(),
    getRecentTriggeredAlerts: (...a: unknown[]) => getRecentTriggeredAlerts(...a),
}));
vi.mock('@/lib/actions/home-overview.actions', () => ({
    getHomeWatchlistPreview: (...a: unknown[]) => getHomeWatchlistPreview(...a),
    getHomeOpportunities: (...a: unknown[]) => getHomeOpportunities(...a),
}));
vi.mock('@/lib/actions/research.actions', () => ({
    getResearchThesisTickers: () => getResearchThesisTickers(),
}));
vi.mock('@/lib/portfolio/holding-signals-fetch', () => ({ fetchHoldingSignals: (...a: unknown[]) => getHoldingSignals(...a) }));
// Bloques con sus propios tests: aquí solo se comprueba que el inicio los recibe.
vi.mock('@/components/research/ExternalNewsHeadline', () => ({
    ExternalNewsHeadline: ({ headline, url }: { headline: string; url?: string | null }) => <a href={url ?? undefined}>{headline}</a>,
}));

import { sectionErrorKey } from '@/lib/section-error';

// Las secciones de la primera carga llegan por route handlers
// (app/api/home/*); aquí el fetch se resuelve con las mismas acciones
// simuladas, replicando la forma {data, error} de sectionResponse.
const homeSectionJson = async (read: () => Promise<unknown>, fallback: unknown) => {
    try {
        return Response.json({ data: await read(), error: null });
    } catch (error) {
        return Response.json({ data: fallback, error: sectionErrorKey(error) });
    }
};
vi.stubGlobal('fetch', (url: RequestInfo | URL): Promise<Response> => {
    const u = String(url);
    if (u.startsWith('/api/home/portfolio')) return homeSectionJson(() => getPortfolioSummary('u1'), null);
    if (u.startsWith('/api/home/alerts')) return homeSectionJson(
        () => Promise.all([getUserAlerts(), getRecentTriggeredAlerts(3)]).then(([rules, triggered]) => ({ rules, triggered, openCount: homeOpenCount })),
        { rules: [], triggered: [], openCount: null });
    if (u.startsWith('/api/home/watchlist')) return homeSectionJson(
        () => getHomeWatchlistPreview(3).then((preview: { unavailable?: boolean }) => {
            if (preview?.unavailable) throw new Error('No se pudo cargar la watchlist');
            return preview;
        }),
        { unavailable: false, total: 0, items: [] });
    if (u.startsWith('/api/home/thesis')) return homeSectionJson(
        () => getResearchThesisTickers().then((tickers: string[]) => ({ tickers })),
        { tickers: null });
    return Promise.resolve(Response.json({ error: 'no encontrada' }, { status: 404 }));
});

import PersonalizedOverview from '@/components/PersonalizedOverview';
import { LocaleProvider } from '@/lib/i18n/client';

const holding = (symbol: string, over: Record<string, unknown> = {}) => ({
    symbol, quantity: 1, avgPrice: 10, currentPrice: 12, valuationHold: null, value: 1200, cost: 1000, gain: 200,
    gainPercent: 20, nativeCurrency: 'USD', baseCurrency: 'EUR', fxMissing: false, nativeGain: null, nativeCost: null,
    valueMissing: false, firstBuyDate: null, holdingDays: null, fiscalBucket: null, ...over,
});

const summary = (holdings: unknown[], over: Record<string, unknown> = {}) => ({
    // Sin posiciones ni caja el total es 0: un fixture con total y caja
    // pero sin posiciones ya no es «cartera vacía», es solo caja.
    ...(holdings.length
        ? { totalValue: 5000, totalCost: 4000, totalGain: 1000, totalGainPercent: 25, equityValue: 4000, cash: 1000 }
        : { totalValue: 0, totalCost: null, totalGain: null, totalGainPercent: null, equityValue: 0, cash: 0 }),
    holdings, baseCurrency: 'EUR', status: 'ok', missingFx: [], valuationHold: [], ...over,
});

const triggered = (over: Record<string, unknown> = {}) => ({
    id: 1, title: 'Alerta ASTS', message: 'msg', severity: 'high', status: 'open', alert_type: 'filing', channels: [],
    deliveries: {}, ticker: 'ASTS', triggeredAt: null, sourceUrl: 'https://sec.gov/doc', companyName: 'AST SpaceMobile',
    eventDate: null, eventDateSource: null, eventForm: '8-K', createdAt: '2026-10-27T10:00:00Z', ...over,
});

const rule = (id: string, over: Record<string, unknown> = {}) => ({
    _id: id, symbol: 'AAPL', type: 'price_above', condition: { operator: '>', value: 200 }, isActive: true,
    createdAt: '', updatedAt: '', channels: [], triggerCount: 0, ...over,
});

const watch = (symbol: string, over: Record<string, unknown> = {}) => ({
    symbol, name: `${symbol} Inc`, price: 100, currency: 'USD', changePercent: 1.5, priceKind: 'live', priceAsOf: null, ...over,
});

const opp = (symbol: string, upside: number, over: Record<string, unknown> = {}) => ({
    evaluated: true,
    opportunity: { symbol, name: symbol, price: 10, currency: 'USD', fairValue: 20, upside, ...over },
});

function setup(o: {
    portfolio?: unknown; alerts?: unknown; trig?: unknown; watch?: unknown; opps?: unknown; signals?: unknown; thesis?: unknown;
    openCount?: HomeOpenCount | null;
} = {}) {
    homeOpenCount = o.openCount === undefined ? zeroOpenCount : o.openCount;
    getPortfolioSummary.mockImplementation(() => (o.portfolio instanceof Error ? Promise.reject(o.portfolio) : Promise.resolve(o.portfolio ?? summary([]))));
    getUserAlerts.mockImplementation(() => (o.alerts instanceof Error ? Promise.reject(o.alerts) : Promise.resolve(o.alerts ?? [])));
    getRecentTriggeredAlerts.mockImplementation(() => Promise.resolve(o.trig ?? []));
    getHomeWatchlistPreview.mockImplementation(() =>
        o.watch instanceof Error ? Promise.reject(o.watch) : Promise.resolve(o.watch ?? { unavailable: false, total: 0, items: [] }));
    getHomeOpportunities.mockImplementation(() => (o.opps instanceof Error ? Promise.reject(o.opps) : Promise.resolve(o.opps ?? [])));
    getResearchThesisTickers.mockImplementation(() => (o.thesis instanceof Error ? Promise.reject(o.thesis) : Promise.resolve(o.thesis ?? [])));
    getHoldingSignals.mockResolvedValue(o.signals ?? { fairValues: {}, dca: null });
}

async function renderHome(props: Partial<React.ComponentProps<typeof PersonalizedOverview>> = {}) {
    // Vista completa explicita: estos tests prueban los bloques, no el
    // defecto enfocado (cubierto en HomeCustomize.test).
    const view = render(<PersonalizedOverview userId="u1" initialLayout="v1:completa:tmpsalcwon:" {...props} />);
    await waitFor(() => expect(screen.queryAllByText(/Cargando(?:…|\.\.\.)/u)).toHaveLength(0));
    return view;
}

/** La lista de pasos; el título elegido también aparece en «siguiente acción». */
function onboardingList(): HTMLElement {
    const root = screen.getByText('Primeros pasos').parentElement?.parentElement;
    const list = root?.querySelector('ol');
    if (!list) throw new Error('No se encontró la lista de pasos');
    return list as HTMLElement;
}

/** La tarjeta que contiene un encabezado: acota consultas cuando un texto
 *  se repite en varias tarjetas (la columna de prioridad de arriba repite
 *  el enlace de la alerta y de la oportunidad de abajo). */
function cardWithHeading(name: string | RegExp): HTMLElement {
    const heading = screen.getByRole('heading', { name });
    const card = heading.closest('div[class*="rounded"]');
    if (!card) throw new Error(`No se encontró la tarjeta de ${String(name)}`);
    return card as HTMLElement;
}

beforeEach(() => {
    window.localStorage.clear();
    [getPortfolioSummary, getUserAlerts, getRecentTriggeredAlerts, getHomeWatchlistPreview, getHomeOpportunities, getHoldingSignals, getResearchThesisTickers].forEach((m) => m.mockReset());
});

describe('PersonalizedOverview', () => {
    it('no precarga destinos del inicio sin intención y conserva navegación al interactuar', async () => {
        setup({ portfolio: summary([holding('AAA')]), watch: { unavailable: false, total: 1, items: [watch('AAPL')] } });
        const { container } = await renderHome();
        const internal = [...container.querySelectorAll('a[href^="/"]')];
        expect(internal.length).toBeGreaterThan(4);
        // Todos van con intención (IntentLink, prefetch=false al montar).
        // Única excepción declarada: el enlace de nivel de detalle a
        // /settings/perfil es un next/link ordinario (prefetch por
        // defecto de Next al entrar en viewport, página ligera).
        internal.filter((link) => link.getAttribute('data-testid') !== 'experience-level-link')
            .forEach(link => expect(link).toHaveAttribute('data-prefetch', 'false'));
        // Ratón: pointerenter habilita la precarga del destino elegido.
        const details = screen.getByRole('link', { name: /Ver detalles/ });
        fireEvent(details, new PointerEvent('pointerover', { bubbles: true, pointerType: 'mouse' }));
        expect(details).toHaveAttribute('data-prefetch', 'true');
        expect(details).toHaveAttribute('href', '/portfolio');
        // Teclado: solo el foco VISIBLE precarga.
        const watchlist = container.querySelector<HTMLAnchorElement>('a[href="/watchlist"]')!;
        const matches = vi.spyOn(watchlist, 'matches').mockImplementation((selector) => selector === ':focus-visible');
        fireEvent.focus(watchlist);
        expect(watchlist).toHaveAttribute('data-prefetch', 'true');
        matches.mockRestore();
        // Táctil: ni el toque ni sus eventos de compatibilidad precargan —
        // IntentLink no duplica el render de la navegación.
        const alerts = screen.getByRole('link', { name: 'Gestionar' });
        fireEvent.pointerOver(alerts, { pointerType: 'touch' });
        fireEvent.mouseOver(alerts);
        const matchesTouch = vi.spyOn(alerts, 'matches').mockReturnValue(false);
        fireEvent.focus(alerts);
        expect(alerts).toHaveAttribute('data-prefetch', 'false');
        matchesTouch.mockRestore();
        expect(alerts).toHaveAttribute('href', '/alerts');
    });

    it('primera carga sincronizada: un único esqueleto mientras carga y el bloque de oportunidades no aparece', () => {
        setup();
        getPortfolioSummary.mockReturnValue(new Promise(() => {}));
        render(<PersonalizedOverview userId="u1" />);
        // Un solo estado de carga anunciado y ningún bloque a medias:
        // antes cada sección pintaba su esqueleto y su dato al llegar.
        expect(screen.getByTestId('home-first-load-skeleton')).toBeInTheDocument();
        expect(screen.getAllByText(/Cargando(?:…|\.\.\.)/u)).toHaveLength(1);
        // Sin parpadeo de falso onboarding: hasta que las lecturas de los
        // pasos resuelven no se sabe si la tarjeta toca, y no se pinta.
        expect(screen.queryByText('Primeros pasos')).not.toBeInTheDocument();
        expect(screen.queryByText(/Oportunidades por valor intrínseco/)).not.toBeInTheDocument();
        expect(screen.getByRole('heading', { level: 1, name: 'Qué ha cambiado' })).toBeInTheDocument();
    });

    it('el esqueleto único de primera carga reserva la forma de la foto (CLS) sin esqueletos por sección', () => {
        setup();
        getPortfolioSummary.mockReturnValue(new Promise(() => {}));
        render(<PersonalizedOverview userId="u1" />);
        const skeleton = screen.getByTestId('home-first-load-skeleton');
        // Titular + tarjeta principal + dos tarjetas: la forma de la foto
        // que se publicará de una vez, no un esqueleto por sección.
        expect(skeleton.querySelectorAll('.animate-pulse')).toHaveLength(4);
        expect(screen.queryByTestId('portfolio-skeleton')).not.toBeInTheDocument();
        expect(within(skeleton).getByText(/Cargando(?:…|\.\.\.)/u)).toHaveAttribute('role', 'status');
        expect(within(skeleton).getAllByText(/Cargando(?:…|\.\.\.)/u)).toHaveLength(1);
    });

    it('4 de 4 completados: la tarjeta se retira sola y persiste el alta hecha', async () => {
        // Los cuatro pasos verificados: 2 en watchlist, ficha abierta en este
        // navegador, una tesis guardada y una posición registrada.
        window.localStorage.setItem('cavaai:last-visit:AAPL', new Date().toISOString());
        setup({
            portfolio: summary([holding('AAA')]),
            watch: { unavailable: false, total: 2, items: [watch('AAPL')] },
            thesis: ['AAA'],
        });
        await renderHome();
        await waitFor(() => expect(screen.queryByText('Primeros pasos')).not.toBeInTheDocument());
        expect(window.localStorage.getItem('cavaai:onboarding-complete:u1')).toBe('1');
    });

    it('con el alta completada en este navegador, la tarjeta no vuelve aunque falten datos', async () => {
        window.localStorage.setItem('cavaai:onboarding-complete:u1', '1');
        setup();
        await renderHome();
        expect(screen.queryByText('Primeros pasos')).not.toBeInTheDocument();
    });

    it('sin parpadeo: con el alta hecha la tarjeta no aparece ni en el primer render', () => {
        // El layout effect retira la tarjeta ANTES del primer pintado:
        // aquí se comprueba de forma síncrona, sin esperar efectos.
        window.localStorage.setItem('cavaai:onboarding-complete:u1', '1');
        setup();
        render(<PersonalizedOverview userId="u1" />);
        expect(screen.queryByText('Primeros pasos')).not.toBeInTheDocument();
    });

    it('sin parpadeo en navegador: la retirada va en layout effect, no en effect pasivo', () => {
        // jsdom no observa el pintado (act() vacía también los effects
        // pasivos), así que el comportamiento anterior fija el MECANISMO:
        // useLayoutEffect se ejecuta antes del paint del navegador;
        // useEffect se ejecutaría después y la tarjeta parpadearía un frame.
        const src = readFileSync(join(process.cwd(), 'components/PersonalizedOverview.tsx'), 'utf8');
        expect(src).toContain('useLayoutEffect');
        expect(src).not.toContain('const useIsoLayoutEffect = useEffect;');
    });

    it('el alta completada es por usuario: otra cuenta en el mismo navegador sí ve la tarjeta', async () => {
        window.localStorage.setItem('cavaai:onboarding-complete:otro-usuario', '1');
        setup();
        await renderHome();
        expect(screen.getByText('Primeros pasos')).toBeInTheDocument();
        expect(window.localStorage.getItem('cavaai:onboarding-complete:u1')).toBeNull();
    });

    it('ocultar «Primeros pasos»: se retira, persiste por usuario y no afecta a otra cuenta', async () => {
        setup();
        const { unmount } = await renderHome();
        fireEvent.click(screen.getByRole('button', { name: 'Ocultar primeros pasos' }));
        expect(screen.queryByText('Primeros pasos')).not.toBeInTheDocument();
        expect(window.localStorage.getItem('cavaai:onboarding-complete:u1')).toBe('1');
        unmount();
        // Al volver, sigue oculta para u1…
        const again = await renderHome();
        expect(screen.queryByText('Primeros pasos')).not.toBeInTheDocument();
        again.unmount();
        // …pero otra cuenta en el mismo navegador sí la ve.
        await renderHome({ userId: 'u2' });
        expect(screen.getByText('Primeros pasos')).toBeInTheDocument();
        expect(window.localStorage.getItem('cavaai:onboarding-complete:u2')).toBeNull();
    });

    it('vuelta atrás desde Ayuda (?primeros-pasos=1): vuelve a mostrarla y consume el parámetro', async () => {
        window.localStorage.setItem('cavaai:onboarding-complete:u1', '1');
        window.history.replaceState(null, '', '/inicio?primeros-pasos=1');
        try {
            setup();
            await renderHome();
            expect(screen.getByText('Primeros pasos')).toBeInTheDocument();
            expect(window.localStorage.getItem('cavaai:onboarding-complete:u1')).toBeNull();
            expect(window.location.search).toBe('');
        } finally {
            window.history.replaceState(null, '', '/');
        }
    });

    it('sin el alta completada, la tarjeta aparece', async () => {
        // Posición y brief hechos, pero watchlist corta y sin tesis: aún
        // no hay otra señal de uso y la escalera sigue aportando.
        window.localStorage.setItem('cavaai:last-visit:AAPL', new Date().toISOString());
        setup({
            portfolio: summary([holding('AAA')]),
            watch: { unavailable: false, total: 1, items: [watch('AAPL')] },
            thesis: [],
        });
        await renderHome();
        expect(screen.getByText('Primeros pasos')).toBeInTheDocument();
        expect(screen.getByText('2 de 4 pasos completados.')).toBeInTheDocument();
        expect(window.localStorage.getItem('cavaai:onboarding-complete:u1')).toBeNull();
    });

    it('escalera de 4 pasos: siguiendo 2 empresas marca el paso 1 y propone el brief', async () => {
        setup({ watch: { unavailable: false, total: 2, items: [watch('AAPL')] } });
        await renderHome();
        expect(screen.getByText('Primeros pasos')).toBeInTheDocument();
        const list = onboardingList();
        expect(within(list).getByText('Sigue 2 empresas')).toBeInTheDocument();
        expect(within(list).getByText('Mira el brief con fuentes de una empresa')).toBeInTheDocument();
        expect(within(list).getByText('Lee una tesis o genera la tuya con evidencia')).toBeInTheDocument();
        expect(within(list).getByText('Registra una posición o crea una alerta')).toBeInTheDocument();
        expect(within(list).getByText('Hecho: sigues 2 empresas.')).toBeInTheDocument();
        expect(within(list).getByText('Sigue 2 empresas').closest('li')).toHaveAttribute('data-status', 'done');
        expect(screen.getByText('1 de 4 pasos completados.')).toBeInTheDocument();

        const next = screen.getByText('Siguiente mejor acción').closest('div')!;
        expect(within(next).getByText('Mira el brief con fuentes de una empresa')).toBeInTheDocument();
        expect(within(next).getByRole('link', { name: 'Abrir AAPL' })).toHaveAttribute('href', '/research/AAPL');
    });

    it('brief: abrir una ficha en este navegador marca el paso 2 y propone la tesis', async () => {
        window.localStorage.setItem('cavaai:last-visit:MSFT', '2026-11-01T10:00:00.000Z');
        setup({ watch: { unavailable: false, total: 2, items: [watch('AAPL')] } });
        await renderHome();
        expect(await screen.findByText('Hecho: abriste la ficha de MSFT en este navegador.')).toBeInTheDocument();
        expect(within(onboardingList()).getByText('Mira el brief con fuentes de una empresa').closest('li')).toHaveAttribute('data-status', 'done');

        const next = screen.getByText('Siguiente mejor acción').closest('div')!;
        expect(within(next).getByText('Lee una tesis o genera la tuya con evidencia')).toBeInTheDocument();
        expect(within(next).getByRole('link', { name: 'Generar tesis de MSFT' })).toHaveAttribute('href', '/research/MSFT?view=tesis');
        expect(within(next).getByRole('link', { name: 'Ver evidencia' })).toHaveAttribute('href', '/knowledge');
    });

    it('tesis: una tesis guardada marca el paso 3 y propone posición o alerta', async () => {
        window.localStorage.setItem('cavaai:last-visit:AAPL', '2026-11-01T10:00:00.000Z');
        setup({ watch: { unavailable: false, total: 2, items: [watch('AAPL')] }, thesis: ['AAPL'] });
        await renderHome();
        expect(await screen.findByText('Hecho: hay una tesis guardada para AAPL.')).toBeInTheDocument();
        const thesisStep = within(onboardingList()).getByText('Lee una tesis o genera la tuya con evidencia').closest('li')!;
        expect(thesisStep).toHaveAttribute('data-status', 'done');
        expect(within(thesisStep).getByRole('link', { name: 'Abrir tesis de AAPL' })).toHaveAttribute('href', '/research/AAPL?view=tesis');
        expect(within(thesisStep).getByRole('link', { name: 'Ver evidencia' })).toHaveAttribute('href', '/knowledge');
        expect(screen.getByText('3 de 4 pasos completados.')).toBeInTheDocument();

        const next = screen.getByText('Siguiente mejor acción').closest('div')!;
        expect(within(next).getByText('Registra una posición o crea una alerta')).toBeInTheDocument();
        expect(within(next).getByRole('link', { name: 'Añadir posición' })).toHaveAttribute('href', '/portfolio?anadir=1');
        expect(within(next).getByRole('link', { name: 'Crear alerta' })).toHaveAttribute('href', '/alerts');
        // La vía rápida de quien ya invierte: importar el extracto a un toque.
        expect(within(next).getByRole('link', { name: 'Importar extracto de tu bróker' })).toHaveAttribute('href', '/portfolio?importar=1');
    });

    it('tesis ilegible: el paso 3 queda sin marcar y dice sin datos', async () => {
        window.localStorage.setItem('cavaai:last-visit:AAPL', '2026-11-01T10:00:00.000Z');
        setup({ watch: { unavailable: false, total: 2, items: [watch('AAPL')] }, thesis: new Error('tesis caída') });
        await renderHome();
        expect((await screen.findAllByText('Sin datos: no pudimos leer tus tesis ahora mismo. Vuelve a cargar en unos segundos.')).length).toBeGreaterThan(0);
        expect(within(onboardingList()).getByText('Lee una tesis o genera la tuya con evidencia').closest('li')).toHaveAttribute('data-status', 'unknown');
        const next = screen.getByText('Siguiente mejor acción').closest('div')!;
        expect(within(next).getByText('Lee una tesis o genera la tuya con evidencia')).toBeInTheDocument();
        expect(within(next).getByText('Sin datos: no pudimos leer tus tesis ahora mismo. Vuelve a cargar en unos segundos.')).toBeInTheDocument();
    });

    it('watchlist ilegible: el paso 1 queda sin marcar y dice sin datos', async () => {
        setup({ watch: new Error('caída') });
        await renderHome();
        expect(within(onboardingList()).getByText('Sin datos: no pudimos leer tu watchlist ahora mismo. Vuelve a cargar en unos segundos.')).toBeInTheDocument();
        expect(within(onboardingList()).getByText('Sigue 2 empresas').closest('li')).toHaveAttribute('data-status', 'unknown');
    });

    it('cartera vacía: sin «Ver detalles»; con posiciones la escalera sigue visible', async () => {
        setup();
        const { unmount } = await renderHome();
        expect(screen.getByText('Primeros pasos')).toBeInTheDocument();
        expect(screen.queryByRole('link', { name: /Ver detalles/ })).not.toBeInTheDocument();
        unmount();
        setup({ portfolio: summary([holding('AAA')]) });
        await renderHome();
        expect(screen.getByRole('link', { name: /Ver detalles/ })).toHaveAttribute('href', '/portfolio');
        expect(screen.getByText('Primeros pasos')).toBeInTheDocument();
    });

    it('solo caja sin posiciones: Inicio muestra el mismo total que Cartera', async () => {
        setup({ portfolio: summary([], { totalValue: 1234.56, cash: 1234.56, cashAsOf: '2026-11-30', positionsAsOf: '2026-12-14' }) });
        await renderHome();
        const portfolioCard = cardWithHeading('Tu cartera hoy');
        // Total y desglose llevan la misma cifra cuando todo es caja: el
        // total va bajo su rótulo y el desglose conserva la ecuación.
        expect(within(portfolioCard).getByText('Valor total (neto)').parentElement).toHaveTextContent(/1\.234,56/);
        expect(within(portfolioCard).getByTestId('portfolio-net-worth-breakdown')).toHaveTextContent(/1\.234,56/);
        expect(within(portfolioCard).getByTestId('portfolio-cash-positions-as-of')).toBeInTheDocument();
        expect(within(portfolioCard).queryByTestId('home-holding-grid')).not.toBeInTheDocument();
        expect(screen.getByRole('link', { name: /Ver detalles/ })).toHaveAttribute('href', '/portfolio');
    });

    it('Inicio declara la misma foto que Cartera cuando solo quality fecha caja/posiciones (IAW-04)', async () => {
        // cash_as_of/positions_as_of nulos pero quality sí fecha: Cartera
        // declaraba la foto con esas fechas e Inicio decía «sin fecha»
        // para la misma cartera.
        setup({
            portfolio: summary([holding('ASTS')], {
                cashAsOf: null,
                positionsAsOf: null,
                quality: { position_dates: ['2026-12-14'], cash_dates: ['2026-11-30'], cash_native: { EUR: 1000 } },
            }),
        });
        await renderHome();
        const portfolioCard = cardWithHeading('Tu cartera hoy');
        expect(within(portfolioCard).getByTestId('portfolio-cash-positions-as-of'))
            .toHaveTextContent(/caja 30 nov 2026 · posiciones 14 dic 2026/);
    });

    it('todo a cero: «Primeros pasos» va antes que la tarjeta de cartera en el DOM', async () => {
        setup();
        await renderHome({ initialLayout: null });
        const steps = screen.getByText('Primeros pasos');
        const portfolioHeading = screen.getByRole('heading', { name: 'Tu cartera hoy' });
        expect(steps.compareDocumentPosition(portfolioHeading) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    });

    it('con datos: se mantiene el orden de siempre, cartera antes que «Primeros pasos»', async () => {
        setup({ portfolio: summary([holding('AAA')]) });
        await renderHome();
        expect(within(screen.getByTestId('home-holding-grid')).getByRole('link', { name: /AAA/ })).toBeVisible();
        const steps = screen.getByText('Primeros pasos');
        const portfolioHeading = screen.getByRole('heading', { name: 'Tu cartera hoy' });
        expect(portfolioHeading.compareDocumentPosition(steps) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    });

    it('cartera vacía: la tarjeta enlaza al alta (misma salida que la gemela de watchlist)', async () => {
        // El copy invita («Añade tu primera inversión») y antes no había botón:
        // una pantalla sin salida si la escalera ya se retiró. El alta vive en
        // /portfolio (?anadir=1 la abre al llegar), no en un diálogo aquí.
        setup();
        await renderHome();
        const portfolioCard = cardWithHeading('Tu cartera hoy');
        const empty = within(portfolioCard).getByText(/Todavía no tienes posiciones/);
        const cta = within(empty.parentElement as HTMLElement).getByRole('link', { name: 'Añadir posición' });
        expect(cta).toHaveAttribute('href', '/portfolio?anadir=1');
        // Sin posiciones, la tarjeta vacía también ofrece importar el
        // extracto del bróker (?importar=1 abre el importador al llegar).
        expect(within(portfolioCard).getByRole('link', { name: 'Importar extracto de tu bróker' }))
            .toHaveAttribute('href', '/portfolio?importar=1');
    });

    it('con cartera: el paso 4 se marca con posición y alerta, y la siguiente acción es la watchlist', async () => {
        setup({
            portfolio: summary([holding('AAA')]),
            watch: { unavailable: false, total: 1, items: [watch('AAPL')] },
            alerts: [rule('1')],
            thesis: [],
        });
        await renderHome();
        expect(await screen.findByText('Hecho: tienes 1 posición y 1 alerta.')).toBeInTheDocument();
        expect(within(onboardingList()).getByText('Registra una posición o crea una alerta').closest('li')).toHaveAttribute('data-status', 'done');
        const next = screen.getByText('Siguiente mejor acción').closest('div')!;
        expect(within(next).getByText('Sigue 2 empresas')).toBeInTheDocument();
        expect(within(next).getByText('Añade 1 empresa más a la watchlist (mínimo 2).')).toBeInTheDocument();
    });

    it('el CTA de la watchlist se lee completo («Añadir empresas»), no recortado a «Añadir»', async () => {
        setup({
            portfolio: summary([holding('AAA')]),
            watch: { unavailable: false, total: 1, items: [watch('AAPL')] },
            alerts: [rule('1')],
            thesis: [],
        });
        await renderHome();
        const next = screen.getByText('Siguiente mejor acción').closest('div')!;
        expect(within(next).getByRole('link', { name: 'Añadir empresas a la watchlist' })).toHaveAttribute('href', '/watchlist?anadir=1');
    });

    it('los cuatro pasos completados retiran la tarjeta: no hay cierre permanente ni siguiente acción', async () => {
        window.localStorage.setItem('cavaai:last-visit:AAPL', '2026-11-01T10:00:00.000Z');
        setup({
            portfolio: summary([holding('AAA')]),
            watch: { unavailable: false, total: 2, items: [watch('AAPL'), watch('MSFT')] },
            alerts: [rule('1')],
            thesis: ['AAA'],
        });
        await renderHome();
        // El alta está hecha: la escalera se retira sola (y persiste) en
        // lugar de quedarse fija con el mensaje de cierre.
        await waitFor(() => expect(screen.queryByText('Primeros pasos')).not.toBeInTheDocument());
        expect(screen.queryByText('Has completado los cuatro pasos.')).not.toBeInTheDocument();
        expect(screen.queryByText('Siguiente mejor acción')).not.toBeInTheDocument();
        expect(window.localStorage.getItem('cavaai:onboarding-complete:u1')).toBe('1');
    });

    it('cartera con coste: resumen sin desglose, posiciones y enlace a lo que más se mueve', async () => {
        setup({
            portfolio: summary([holding('ASTS', { gainPercent: -35 }), holding('META', { gainPercent: 10 })]),
            signals: {
                fairValues: { ASTS: { value: 18, source: 'tesis', label: 'Tesis v3', asOf: null, currency: 'USD', publishable: true } },
                dca: null,
            },
        });
        await renderHome();
        expect(screen.getByText(/5\.000,00\s*€/)).toBeInTheDocument();
        // Inicio es resumen: el desglose de Cartera no se repite aquí.
        expect(screen.queryByText(/Posiciones \(bruto\)|Caja \(saldos positivos\)|Deuda de margen/)).not.toBeInTheDocument();
        // #8419 retiró la nota global de pesos de Inicio; no reintroducir
        // la microcopia. El peso por fila sí va: es el criterio del orden
        // (#10544) y cada posición lo declara una sola vez en su fila.
        expect(screen.queryByText(/Pesos sobre el valor bruto|Los % de cada posición/)).not.toBeInTheDocument();
        expect(screen.getAllByText(/^· Peso sin caja: 50,0\s?%$/)).toHaveLength(2);
        const portfolioCard = cardWithHeading('Tu cartera hoy');
        expect(within(portfolioCard).getByRole('link', { name: /Revisar ASTS \(mayor variación desde la compra\).*?-35,00\s%/ })).toHaveAttribute('href', '/research/ASTS?view=changes');
        const asts = screen.getByRole('link', { name: /^ASTS/ });
        expect(asts).toHaveAttribute('href', '/research/ASTS');
        expect(within(asts).getByText('-35,00 %')).toBeInTheDocument();
        await waitFor(() => expect(within(asts).getByText(/Valor justo \+50 %/)).toBeInTheDocument());
        expect(within(asts).getByText(/tesis/)).toBeInTheDocument();
        await waitFor(() => expect(within(screen.getByRole('link', { name: /^META/ })).getByText('Sin valor justo')).toBeInTheDocument());
    });

    it('la tarjeta de posición muestra acciones y precio por acción (no una línea «…» vacía)', async () => {
        setup({ portfolio: summary([holding('ASTS', { quantity: 5, currentPrice: 12.3456 })]) });
        await renderHome();
        const asts = screen.getByRole('link', { name: /^ASTS/ });
        // Sin fecha de sesión en la posición, la línea declara «precio sin
        // fecha» (misma procedencia que Cartera), no lo presenta como de hoy.
        expect(within(asts).getByText('5 títulos · 12,35 US$ por acción · precio sin fecha')).toBeInTheDocument();
        // Las señales llegan después: hasta entonces la línea de señales no se
        // pinta (antes el chip DCA dejaba un «…» solo en la tarjeta).
        await waitFor(() => expect(within(asts).getByText('Sin valor justo')).toBeInTheDocument());
        expect(within(asts).queryByText('…')).not.toBeInTheDocument();
    });

    it('no presenta la variación desde la compra como cambio de hoy ni causa verificada', async () => {
        setup({ portfolio: summary([
            holding('KRKNF', { gainPercent: -40, firstBuyDate: '2020-01-01' }),
            holding('META', { gainPercent: 15 }),
        ]) });
        await renderHome();
        const portfolioCard = cardWithHeading('Tu cartera hoy');
        const review = within(portfolioCard).getByRole('link', { name: /Revisar KRKNF \(mayor variación desde la compra\).*?-40,00\s%/ });
        expect(review).toHaveAttribute('href', '/research/KRKNF?view=changes');
        expect(review).not.toHaveClass('whitespace-nowrap');
        expect(review.textContent).not.toMatch(/hoy|diari[oa]|qué ha cambiado|por qué|causa/i);
        expect(screen.queryByRole('link', { name: /Ver qué ha cambiado en/i })).not.toBeInTheDocument();
    });

    it('el precio queda en la fila del símbolo y nunca bajo la insignia DCA (solape)', async () => {
        // Regresión: con la insignia «2X DCA (provisional)» en la segunda fila,
        // el precio (centrado en vertical contra la columna de dos filas) se
        // pintaba encima de la insignia en pantallas estrechas.
        setup({
            portfolio: summary([holding('ASTS', { cost: 0, gain: 0, gainPercent: 0, firstBuyDate: null })]),
            signals: { fairValues: {}, dca: { ASTS: { label: '2X DCA', forming: true } } },
        });
        await renderHome();
        const asts = screen.getByRole('link', { name: /^ASTS/ });
        const symbolRow = within(asts).getByText('ASTS').parentElement as HTMLElement;
        expect(within(symbolRow).getByText(/1\.200/)).toBeInTheDocument();
        expect(within(symbolRow).queryByText(/2X DCA/)).not.toBeInTheDocument();
        await waitFor(() => expect(within(asts).getByText('2X DCA (provisional)')).toBeInTheDocument());
    });

    it('valor justo en otra divisa: muestra el valor sin porcentaje y la fuente', async () => {
        setup({
            portfolio: summary([holding('ASTS')]),
            signals: {
                fairValues: { ASTS: { value: 18, source: 'motor', label: 'Motor', asOf: null, currency: 'EUR', publishable: true } },
                dca: null,
            },
        });
        await renderHome();
        await waitFor(() => expect(screen.getByText(/Valor justo 18/)).toBeInTheDocument());
        expect(screen.getByText(/motor/)).toBeInTheDocument();
    });

    it('fuente de valor justo no publicable se etiqueta como orientación', async () => {
        setup({
            portfolio: summary([holding('ASTS')]),
            signals: { fairValues: { ASTS: { value: 18, source: 'motor_orientativo', label: 'x', asOf: null, currency: 'USD', publishable: false } }, dca: null },
        });
        await renderHome();
        await waitFor(() => expect(screen.getByText(/orientativo, no es una señal/)).toBeInTheDocument());
    });

    it('señales caídas (DCA y valor justo): un solo mensaje para toda la tarjeta, no por posición', async () => {
        // Auditoría A10: en el inicio degradado cada posición repetía dos
        // veces «No se pudieron cargar el nivel DCA ni el valor justo…»
        // (el chip DCA y el valor justo pintaban el mismo texto).
        setup({
            portfolio: summary([holding('AAA'), holding('BBB')]),
            signals: { fairValues: {}, dca: null, fairValuesFailed: true, dcaFailed: true },
        });
        await renderHome();
        await waitFor(() => expect(screen.getAllByText('Señales no disponibles')).toHaveLength(1));
        expect(screen.getAllByTitle('No se pudieron cargar el nivel DCA ni el valor justo. Recarga la página para reintentarlo.')).toHaveLength(1);
    });

    it('sin base de coste: valor y peso sin rentabilidad inventada, hueco discreto en la fila sin valor', async () => {
        setup({
            portfolio: summary([
                holding('AAA', { cost: 0, gain: 0, gainPercent: 0, value: 1000 }),
                holding('BBB', { cost: 0, value: 0, valueMissing: true }),
                holding('CCC', { cost: 0, value: 500, baseCurrency: 'XX?' }),
            ]),
        });
        await renderHome();
        expect(screen.getAllByText('—', { selector: 'span.font-mono' })).toHaveLength(2);
        // La explicación del guion va tras la (i): no ocupa un párrafo.
        expect(screen.queryByText(/Todavía no tenemos la base de coste/)).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Más información: Rentabilidad (MWRR/XIRR)' }));
        expect(await screen.findByText(/Todavía no tenemos la base de coste/)).toBeInTheDocument();
        const aaa = screen.getByRole('link', { name: /^AAA/ });
        // Peso con el denominador canónico de Cartera (#8189): valores
        // conocidos sin suspensión (1000 de 1000+500), no equityValue.
        const amount = within(aaa).getByText(/^1\.?000,00\s*€$/);
        const weight = within(aaa).getByText(/^· Peso sin caja: 66,7\s?%$/);
        expect(amount).toHaveClass('whitespace-nowrap');
        expect(weight.textContent).toMatch(/^·\u00a0Peso/);
        expect(amount.parentElement).toBe(weight.parentElement);
        expect(amount.parentElement).toHaveClass('flex-wrap');
        expect(screen.queryByText(/Los % de cada posición/)).not.toBeInTheDocument();
        expect(within(screen.getByRole('link', { name: /^BBB/ })).queryByText(/Peso sin caja/)).not.toBeInTheDocument();
        const portfolioCard = cardWithHeading('Tu cartera hoy');
        expect(within(portfolioCard).getByRole('link', { name: 'Revisar tu cartera' })).toHaveAttribute('href', '/portfolio');
        expect(screen.queryByText('N/D')).not.toBeInTheDocument();
    });

    it.each([
        ['es', /^987\.654\.321\.012,34\s*€$/, /^· Peso sin caja: 100,0\s?%$/],
        ['en', /^€987,654,321,012\.34$/, /^· Weight excluding cash: 100\.0%$/],
    ] as const)('separa peso de un importe largo sin partir importe ni inventar valor ausente (%s)', async (locale, price, label) => {
        setup({ portfolio: summary([
            holding('LARGO', { cost: 0, gain: 0, gainPercent: 0, value: 987_654_321_012.34 }),
            holding('SINPRECIO', { cost: 0, value: 0, valueMissing: true }),
        ]) });
        render(<LocaleProvider locale={locale}><PersonalizedOverview userId="u1" initialLayout="v1:completa:tmpsalcwon:" /></LocaleProvider>);
        const priced = await screen.findByRole('link', { name: /^LARGO/ });
        const amount = within(priced).getByText(price);
        const weight = within(priced).getByText(label);
        expect(amount).toHaveClass('whitespace-nowrap');
        expect(weight.textContent).toMatch(/^·\u00a0/);
        expect(amount.parentElement).toBe(weight.parentElement);
        expect(amount.parentElement).toHaveClass('flex-wrap');
        const missing = screen.getByRole('link', { name: /^SINPRECIO/ });
        expect(within(missing).getByText('—', { selector: 'span.font-mono' })).toBeVisible();
        expect(within(missing).queryByText(/^·/)).not.toBeInTheDocument();
    });

    it('un corto sin base de coste conserva el valor firmado y su peso, no una rentabilidad', async () => {
        setup({ portfolio: summary([
            holding('LARGO', { value: 150, cost: null, gain: null, gainPercent: null }),
            holding('CORTO', { quantity: -5, value: -50, cost: null, gain: null, gainPercent: null }),
        ], { totalValue: 100, equityValue: 100, cash: 0 }) });
        await renderHome();
        const row = within(screen.getByRole('link', { name: /^CORTO/ }));
        expect(row.getByText(/^[-−]50,00\s*€$/)).toBeInTheDocument();
        expect(row.getByText(/^· Peso sin caja: [-−]25,0\s?%$/)).toBeInTheDocument();
        expect(row.queryByText('—', { selector: 'span.font-mono' })).not.toBeInTheDocument();
    });

    it('sin base de coste: la (i) dice qué falta y el enlace cómo completarlo', async () => {
        setup({ portfolio: summary([holding('AAA', { cost: 0, gain: 0, gainPercent: 0, value: 1000 })]) });
        await renderHome();
        expect(screen.queryByText(/Todavía no tenemos la base de coste/)).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Más información: Rentabilidad (MWRR/XIRR)' }));
        expect(await screen.findByText(/Todavía no tenemos la base de coste/)).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Registrar el coste en tu cartera' })).toHaveAttribute('href', '/portfolio?anadir=1');
    });

    it('rentabilidad parcial lo declara tras la (i)', async () => {
        setup({ portfolio: summary([holding('AAA'), holding('BBB', { cost: 0, value: 100 })]) });
        await renderHome();
        fireEvent.click(screen.getByRole('button', { name: 'Más información: Rentabilidad (MWRR/XIRR)' }));
        expect(await screen.findByText(/la ganancia\/pérdida no incluye las demás/)).toBeInTheDocument();
    });

    it('solo las 4 posiciones de mayor peso, con el criterio declarado', async () => {
        // A gana más pero pesa menos: el recorte manda por peso, como
        // Cartera y la bandeja, no por |G/P %|.
        const hs = ['A', 'B', 'C', 'D', 'E'].map((s, i) => holding(s, {
            gainPercent: 50 - i * 10,
            value: 100 * (i + 1),
        }));
        setup({ portfolio: summary(hs) });
        await renderHome();
        const grid = screen.getByText('Ver detalles').closest('div')!.parentElement!;
        expect(within(grid).queryByRole('link', { name: /^A\b/ })).not.toBeInTheDocument();
        expect(within(grid).getByRole('link', { name: /^E/ })).toBeInTheDocument();
        expect(screen.getByText('Mostrando 4 de 5 posiciones, por peso sin caja.')).toBeInTheDocument();
    });

    it('error de cartera: mensaje y Reintentar vuelve a pedir solo cartera', async () => {
        setup({ portfolio: new Error('boom') });
        await renderHome();
        // Dos «Reintentar»: el de la tarjeta de cartera y el de «Primeros
        // pasos» (el paso 4 queda «Sin datos» sin posiciones ni alertas).
        const retry = screen.getAllByRole('button', { name: 'Reintentar' });
        expect(retry).toHaveLength(2);
        const portfolioCard = cardWithHeading('Tu cartera hoy');
        const portfolioRetry = within(portfolioCard).getByRole('button', { name: 'Reintentar' });
        expect(portfolioRetry).toHaveClass('min-h-11', 'min-w-11', 'inline-flex');
        getPortfolioSummary.mockResolvedValue(summary([holding('ASTS')]));
        fireEvent.click(portfolioRetry);
        await waitFor(() => expect(screen.getByText(/5\.000,00\s*€/)).toBeInTheDocument());
        expect(getPortfolioSummary).toHaveBeenCalledTimes(2);
        expect(getUserAlerts).toHaveBeenCalledTimes(1);
        expect(getHomeWatchlistPreview).toHaveBeenCalledTimes(1);
    });

    it('reintento de cartera con caché: el botón se ve reintentando y la caché sigue visible', async () => {
        setup({ portfolio: summary([holding('ASTS')]) });
        const { unmount } = await renderHome();
        unmount();
        setup({ portfolio: new Error('caída') });
        await renderHome();
        expect(screen.getByText(/5\.000,00\s*€/)).toBeInTheDocument();
        // La marca de caché vive en la tarjeta de cartera (la columna de
        // prioridad puede pintar la suya propia): se busca DENTRO de la tarjeta.
        expect(within(cardWithHeading('Tu cartera hoy')).getByText(/Guardado de/)).toBeInTheDocument();
        expect(screen.getAllByRole('link', { name: /Ver detalles/ })).toHaveLength(2);
        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        const retrying = screen.getByRole('button', { name: 'Reintentando…' });
        expect(retrying).toBeDisabled();
        await waitFor(() => expect(screen.getByRole('button', { name: 'Reintentar' })).toBeInTheDocument());
        expect(screen.getByText(/5\.000,00\s*€/)).toBeInTheDocument();
        expect(getPortfolioSummary).toHaveBeenCalledTimes(3);
    });

    it('alertas disparadas: severidad, cabecera, tesis, documento y recuento de reglas', async () => {
        // Fecha reciente relativa: la severidad pintada decae por edad
        // (>14 días media, >30 baja), así que el createdAt fijo del fixture
        // (2026-10-27) degradaba la crítica con el paso del calendario y el
        // test caducaba solo. triggeredAt sigue nulo: la cabecera de «Qué
        // ha cambiado» no cambia.
        const recent = new Date(Date.now() - 60 * 60 * 1000).toISOString();
        setup({
            portfolio: summary([holding('ASTS')]),
            alerts: [rule('1'), rule('2')],
            trig: [
                triggered({ createdAt: recent }),
                triggered({ id: 2, createdAt: recent, severity: 'low', ticker: null, sourceUrl: 'https://x.com/n', alert_type: 'tracked_news', title: 'Noticia sobre META: Lanza algo', eventForm: null, companyName: 'Meta' }),
                // Crítica publicable: titular adverso verificable + fuente
                // + fecha (sin lado adverso confirmado sería alta).
                triggered({ id: 3, createdAt: recent, ticker: 'ZZZ', companyName: 'ZZZ Inc', title: 'ZZZ aviso material', sourceUrl: 'https://example.com/noticia-real', severity: 'critical', alert_type: 'news_material_update', eventHeadline: 'ZZZ recorta su previsión anual', eventForm: null }),
                // Sin evidencia no se publica como crítica: queda pendiente
                // de revisión y no lleva insignia de severidad.
                triggered({ id: 4, createdAt: recent, ticker: 'QQQ', companyName: 'QQQ Inc', sourceUrl: 'https://example.com/sin-evidencia', severity: 'critical', alert_type: 'news_material_update', eventHeadline: null, eventForm: null, title: 'Aviso sin evidencia verificable' }),
            ],
        });
        await renderHome();
        // Cola de Inicio = bandeja: la crítica accionable es el head,
        // encabeza «Qué ha cambiado» y es la primera tarjeta de la cola
        // (titular incluido, mismo orden que /alerts).
        const today = within(screen.getByTestId('today-priority'));
        expect(today.getByRole('link', { name: /ZZZ/ })).toHaveAttribute(
            'href', '/research/ZZZ?view=fuentes#thesis-alert-3');
        expect(screen.queryByText('baja')).not.toBeInTheDocument();
        const alertsCard = cardWithHeading('Alertas');
        expect(within(alertsCard).getByText('ZZZ recorta su previsión anual')).toBeInTheDocument();
        expect(within(alertsCard).getByText(/AST SpaceMobile · 8-K/)).toBeInTheDocument();
        expect(screen.getByText('2 reglas activas · muestra de las últimas disparadas; el total por revisar está en la bandeja de Alertas')).toBeInTheDocument();
        expect(screen.getAllByText(/Detalle técnico|técnico|Ver|detalle/i).length).toBeGreaterThan(0);
    });

    it.each([
        ['es', 'Pendiente de revisión', 'Abrir fuente del evento', 'Decisión de hoy', 'crítica'],
        ['en', 'Pending review', 'Open event source', "Today's decision", 'critical'],
    ] as const)('sin titular, la noticia apunta a su fuente y no pide decidir (%s)', async (locale, pending, openSource, decision, critical) => {
        const url = 'https://example.test/notice';
        setup({ trig: [triggered({
            alert_type: 'news_material_update', eventForm: null, eventHeadline: '  ', publicSourceHeadline: null,
            sourceName: 'Synthetic Press', sourceUrl: url, severity: 'critical', triggeredAt: new Date(Date.now() - 60000).toISOString(),
        })] });
        render(<LocaleProvider locale={locale}><PersonalizedOverview userId="u1" /></LocaleProvider>);
        const today = within(await screen.findByTestId('today-priority'));
        const link = await today.findByRole('link', { name: new RegExp(openSource) });
        expect(link).toHaveTextContent(pending);
        expect(link).toHaveTextContent('Synthetic Press');
        expect(link).toHaveAttribute('href', url);
        expect(link).toHaveAttribute('target', '_blank');
        expect(link).toHaveAttribute('rel', 'noopener noreferrer');
        expect(link).not.toHaveTextContent(decision);
        expect(link).not.toHaveTextContent(critical);
        expect(link.closest('li')).not.toHaveAttribute('data-decision');
        // Titular en «Qué ha cambiado» y primera fila de la cola de Alertas.
        expect(screen.getAllByText(/AST SpaceMobile ·/)).toHaveLength(2);
    });

    it.each([
        ['es', 'Resultados trimestrales', 'Pendiente de revisión', 'Abrir fuente del evento', 'Decisión de hoy'],
        ['en', 'Quarterly results', 'Pending review', 'Open event source', "Today's decision"],
    ] as const)('conserva el titular público breve sin elevar la urgencia (%s)', async (locale, headline, pending, openSource, decision) => {
        const url = 'https://example.test/quarterly-report';
        setup({ trig: [triggered({
            alert_type: 'news_material_update', eventForm: null, eventHeadline: null, publicSourceHeadline: headline,
            sourceName: 'Synthetic Press', sourceUrl: url, severity: 'critical', triggeredAt: new Date(Date.now() - 60000).toISOString(),
        })] });
        render(<LocaleProvider locale={locale}><PersonalizedOverview userId="u1" /></LocaleProvider>);
        const today = within(await screen.findByTestId('today-priority'));
        const link = await today.findByRole('link', { name: new RegExp(openSource) });
        expect(link).toHaveTextContent(headline);
        expect(link).toHaveTextContent(pending);
        expect(link).toHaveTextContent('Synthetic Press');
        expect(link).toHaveAttribute('href', url);
        expect(link).not.toHaveTextContent(decision);
        expect(link.closest('li')).not.toHaveAttribute('data-decision');
    });

    it.each([
        ['Sin titular', 'https://example.test/quarterly-report'],
        ['Resultados trimestrales', 'https://example.test/'],
    ])('no cita un titular de revisión sin procedencia concreta (%s)', async (headline, url) => {
        setup({ trig: [triggered({
            alert_type: 'news_material_update', eventForm: null, eventHeadline: null, publicSourceHeadline: headline,
            sourceName: 'Synthetic Press', sourceUrl: url, severity: 'critical',
        })] });
        await renderHome();
        const today = within(screen.getByTestId('today-priority'));
        const link = today.getByRole('link', { name: /Abrir fuente del evento/ });
        expect(link).not.toHaveTextContent(headline);
        expect(link).toHaveTextContent('Pendiente de revisión');
        expect(link).toHaveAttribute('href', url);
    });

    it.each([42, 'Review required'])('no cita el valor heredado no apto como titular: %s', async (publicHeadline) => {
        const url = 'https://example.test/quarterly-report';
        setup({ trig: [triggered({
            alert_type: 'news_material_update', eventForm: null, eventHeadline: 'Resultados trimestrales',
            // Simula el valor pasado tal cual por una caché antigua al componente.
            publicSourceHeadline: publicHeadline as string, sourceName: 'Synthetic Press', sourceUrl: url,
        })] });
        await renderHome();
        const today = within(screen.getByTestId('today-priority'));
        const link = today.getByRole('link', { name: /Abrir fuente del evento/ });
        expect(link).not.toHaveTextContent(String(publicHeadline));
        expect(link).toHaveTextContent('Pendiente de revisión');
        expect(link).toHaveAttribute('href', url);
        expect(link.closest('li')).not.toHaveAttribute('data-decision');
    });

    it('conserva ambos avisos: titular en Hoy y en la cola, fuente por contrastar después', async () => {
        const recent = new Date(Date.now() - 60000).toISOString();
        setup({ trig: [
            triggered({ id: 8, alert_type: 'news_material_update', eventForm: null, severity: 'critical',
                sourceName: 'Agencia', sourceUrl: 'https://example.test/informe', triggeredAt: recent }),
            triggered({ id: 9, alert_type: 'tracked_news', eventForm: null, severity: 'critical', ticker: 'BBB', companyName: 'Beta',
                sourceUrl: null, publicSourceHeadline: 'Beta publica resultados', triggeredAt: recent }),
        ] });
        await renderHome();
        const today = within(screen.getByTestId('today-priority'));
        expect(today.getByText('Decisión de hoy')).toBeVisible();
        expect(today.getByText('2 en 24 h')).toBeVisible();
        expect(today.getByRole('link', { name: /Beta publica resultados/ })).toHaveAttribute('href', '/research/BBB?view=fuentes#thesis-alert-9');
        const articles = within(cardWithHeading('Alertas')).getAllByRole('article');
        expect(articles).toHaveLength(2);
        expect(articles[0]).toHaveTextContent('Beta publica resultados');
        const article = articles[1];
        expect(article).toHaveTextContent('Pendiente de revisión');
        expect(article).not.toHaveTextContent(/crítica|Noticia sobre AST SpaceMobile/);
        expect(article).toHaveTextContent('Agencia');
        const source = within(article).getByRole('link', { name: /Abrir fuente del evento/ });
        expect(source).toHaveAttribute('href', 'https://example.test/informe');
        expect(source).toHaveClass('after:inset-0');
        expect(within(article).getByRole('link', { name: /Revisar tesis/ })).toHaveAttribute('href', '/research/ASTS?view=fuentes#thesis-alert-8');
        // Titular en Hoy y primera fila de la cola; la pendiente va detrás.
        expect(screen.getAllByText(/Beta publica resultados/)).toHaveLength(2);
    });

    it('la copia local sin enlace utilizable no ofrece una falsa salida externa ni pierde titulares', async () => {
        setup({ alerts: new Error('offline') });
        window.localStorage.setItem('gerarai:home-alerts:u1', JSON.stringify({ fetchedAt: '2026-12-09T10:00:00Z', data: { rules: [], triggered: [
            triggered({ id: 12, alert_type: 'tracked_news', eventForm: null, sourceUrl: '/interna', sourceName: 'Medio sin enlace' }),
            triggered({ id: 13, alert_type: 'news_material_update', eventForm: null, sourceUrl: '/interna', eventHeadline: 'Evento confirmado' }),
        ] } }));
        await renderHome();
        expect(screen.queryByText(/Medio sin enlace/)).toBeNull();
        expect(screen.getByRole('link', { name: /Evento confirmado/ })).toHaveAttribute('href', '/research/ASTS?view=fuentes#thesis-alert-13');
        expect(document.querySelector('a[href="/interna"]')).toBeNull();
    });

    it('links the real headline, not the generic or filing summary', async () => {
        setup({ trig: [
            triggered({ id: 20, alert_type: 'tracked_news', severity: 'critical', triggeredAt: new Date(Date.now() - 60000).toISOString(), title: 'News about ASTS: Backup', eventHeadline: 'Titular de origen', eventForm: null, sourceUrl: 'https://example.com/source' }),
            triggered({ id: 21, alert_type: 'tracked_news', title: 'News about META:', companyName: 'Meta', eventHeadline: null, eventForm: null, sourceUrl: 'https://example.com/generic' }),
            triggered({ id: 22, alert_type: 'tracked_news', title: 'News about NOD: Titular sin enlace', ticker: null, companyName: null, eventHeadline: null, eventForm: null, sourceUrl: null }),
            triggered({ id: 23, alert_type: 'tracked_news', title: 'News about ASTS: Filing', eventHeadline: 'Not the filing summary', eventForm: '8-K', sourceUrl: 'https://example.com/filing' }),
        ] });
        await renderHome();
        // El head de la cola encabeza «Qué ha cambiado» (enlace a su
        // tesis) y es la primera fila de la tarjeta de Alertas.
        expect(await screen.findAllByText('Titular de origen')).toHaveLength(2);
        expect(screen.queryByText('Backup')).not.toBeInTheDocument();
        expect(screen.getByText('Pendiente de revisión')).toBeInTheDocument();
        expect(screen.queryByText('Noticia sobre Meta.')).not.toBeInTheDocument();
        expect(screen.queryByRole('link', { name: 'Noticia sobre Meta.' })).not.toBeInTheDocument();
        // La tarjeta son las 3 primeras filas de la cola con el titular
        // incluido: la cuarta (sin enlace) queda fuera de Inicio, como
        // en la bandeja al cortar; sigue en /alerts.
        expect(screen.queryByText('Titular sin enlace')).not.toBeInTheDocument();
        expect(screen.queryByRole('link', { name: 'Not the filing summary' })).not.toBeInTheDocument();
    });

    it('una alerta de noticias sin titular verificable ni enlace se enseña pendiente, como en la bandeja', async () => {
        setup({
            alerts: [rule('1')],
            trig: [
                triggered({ id: 9, alert_type: 'tracked_news', title: 'Noticia sobre VOYAGER', sourceUrl: null, eventHeadline: null, eventForm: null, ticker: 'VOY', companyName: 'Voyager' }),
                triggered({ id: 10, alert_type: 'news_material_update', title: 'Algo', sourceUrl: null, eventHeadline: null, eventForm: null, ticker: 'ZZZ', companyName: 'Zzz' }),
            ],
        });
        await renderHome();
        // Sin filtro de publicabilidad: si encabezan la bandeja, también
        // están en la cola de Inicio, pendientes de revisión y sin
        // insignia de severidad que no tienen acreditada.
        const alertsCard = cardWithHeading('Alertas');
        expect(within(alertsCard).getByText(/Voyager/)).toBeInTheDocument();
        expect(within(alertsCard).getByText(/Zzz/)).toBeInTheDocument();
        expect(within(alertsCard).getAllByText('Pendiente de revisión')).toHaveLength(2);
        expect(within(alertsCard).getByText(
            '1 regla activa · muestra de las últimas disparadas; el total por revisar está en la bandeja de Alertas',
        )).toBeVisible();
    });

    it('la cabecera omite la fecha del hecho si es la misma que la de entrega', async () => {
        setup({ trig: [triggered({ eventDate: '2026-10-27T10:00:00Z', eventForm: '10-K' }), triggered({ id: 2, eventDate: '2025-01-05T10:00:00Z', eventForm: '10-Q', sourceUrl: 'https://sec.gov/doc?doc=10-q-2025' })], alerts: [rule('1')] });
        await renderHome();
        const alertsCard = cardWithHeading('Alertas');
        // La 10-K es el head: encabeza «Qué ha cambiado» sin fecha
        // repetida y es la primera fila de la cola; la 10-Q va detrás
        // con su fecha.
        expect(screen.getAllByText('AST SpaceMobile · 10-K')).toHaveLength(2);
        expect(within(alertsCard).getByText('AST SpaceMobile · 10-K')).toBeInTheDocument();
        expect(within(alertsCard).getByText(/AST SpaceMobile · 10-Q · 5 ene 2025/)).toBeInTheDocument();
        expect(screen.getByText('1 regla activa · muestra de las últimas disparadas; el total por revisar está en la bandeja de Alertas')).toBeInTheDocument();
    });

    it('falso onboarding: alta completa en el servidor sin visitas en este navegador retira la tarjeta', async () => {
        // Navegador nuevo: sin cavaai:last-visit, pero la cuenta ya tiene
        // watchlist, tesis y posición. Antes quedaba en 3 de 4 para siempre.
        setup({
            portfolio: summary([holding('AAA')]),
            watch: { unavailable: false, total: 2, items: [watch('AAPL'), watch('MSFT')] },
            alerts: [rule('1')],
            thesis: ['AAA'],
        });
        await renderHome();
        await waitFor(() => expect(screen.queryByText('Primeros pasos')).not.toBeInTheDocument());
        expect(window.localStorage.getItem('cavaai:onboarding-complete:u1')).toBe('1');
    });

    it('falso onboarding: cartera y watchlist sin tesis guardada retiran la tarjeta', async () => {
        // Usuario dado de alta que nunca guardó una tesis: exigirle ese
        // paso dejaba «Primeros pasos» fijo en su Inicio.
        setup({
            portfolio: summary([holding('AAA')]),
            watch: { unavailable: false, total: 2, items: [watch('AAPL'), watch('MSFT')] },
            thesis: [],
        });
        await renderHome();
        await waitFor(() => expect(screen.queryByText('Primeros pasos')).not.toBeInTheDocument());
        expect(window.localStorage.getItem('cavaai:onboarding-complete:u1')).toBe('1');
    });

    it('alertas duplicadas del mismo hecho se pintan una sola vez', async () => {
        setup({
            alerts: [rule('1'), rule('2')],
            trig: [triggered(), triggered({ id: 2 }), triggered()],
        });
        await renderHome();
        // Una sola copia plegada: titular en Hoy y primera fila de la cola.
        expect(screen.getAllByText(/AST SpaceMobile · 8-K/)).toHaveLength(2);
        const alertsCard = cardWithHeading('Alertas');
        expect(within(alertsCard).getByText(/AST SpaceMobile · 8-K/)).toBeInTheDocument();
        expect(within(alertsCard).getByText('2 reglas activas · muestra de las últimas disparadas; el total por revisar está en la bandeja de Alertas')).toBeInTheDocument();
    });

    it('reglas idénticas heredadas ocupan una sola fila en la tarjeta', async () => {
        setup({ alerts: [rule('1'), rule('2'), rule('3', { symbol: 'MSFT' })] });
        await renderHome();
        const alertsCard = cardWithHeading('Alertas');
        const links = within(alertsCard).getAllByRole('link').filter((l) => (l.getAttribute('href') ?? '').startsWith('/alerts?q=') && /:/.test(l.textContent ?? ''));
        expect(links).toHaveLength(2);
    });

    it('sin alertas disparadas lista las reglas (máx. 3) con su texto legible', async () => {
        setup({
            alerts: [
                rule('1'), rule('2', { symbol: 'MSFT', type: 'news' }), rule('3', { symbol: 'NVDA', type: 'earnings' }),
                rule('4', { symbol: 'TSLA', type: 'price_change', condition: { operator: '>', value: 'abc' } }),
            ],
        });
        await renderHome();
        const alertsCard = cardWithHeading('Alertas');
        const links = within(alertsCard).getAllByRole('link').filter((l) => (l.getAttribute('href') ?? '').startsWith('/alerts?q=') && /:/.test(l.textContent ?? ''));
        expect(links).toHaveLength(3);
        expect(links[0]).toHaveTextContent(/^AAPL: .*200$/);
        // Deep-link a la fila exacta de la regla, no /alerts a secas.
        expect(links[0].getAttribute('href')).toBe('/alerts?q=AAPL&filter=all&open=1&groups=group%3AAAPL#reglas');
        expect(links[1].textContent).toMatch(/^MSFT: /);
        // Área táctil de 44 px en móvil: antes eran enlaces de ~24 px (py-0.5).
        for (const l of links) expect(l).toHaveClass('min-h-11');
        expect(screen.getByText('4 reglas activas · sin avisos recientes; las filas son reglas activas, no eventos.')).toBeInTheDocument();
    });

    it('muestra el operador guardado y marca el umbral redondeado', async () => {
        setup({ alerts: [rule('1', { symbol: 'MIND', condition: { operator: '>=', value: '3.19591436' } })] });
        await renderHome();
        expect(within(cardWithHeading('Alertas')).getByRole('link', { name: 'MIND: Precio >= ≈3,1959' })).toBeVisible();
    });

    it('mantiene cada umbral en un bloque de texto con salida de emergencia para un decimal largo', async () => {
        setup({ alerts: [rule('1', { symbol: 'MIND', condition: { operator: '>=', value: '-0.000005' } })] });
        await renderHome();
        const row = within(cardWithHeading('Alertas')).getByRole('link', { name: 'MIND: Precio >= -5E-6' });
        const threshold = within(row).getByTestId('alert-rule-threshold');
        expect(threshold).toHaveTextContent(/^-5E-6$/);
        expect(threshold).toHaveClass('inline-block', 'max-w-full', 'wrap-anywhere');
    });

    it('una sola regla usa singular', async () => {
        setup({ alerts: [rule('1')] });
        await renderHome();
        expect(within(cardWithHeading('Alertas')).getByText(
            '1 regla activa · sin avisos recientes; las filas son reglas activas, no eventos.',
        )).toBeVisible();
    });

    it('regla de invalidación: se pinta como regla con su severidad, no como aviso reciente', async () => {
        setup({ alerts: [rule('1', { symbol: 'ASTS', type: 'thesis_invalidation', name: 'ASTS: invalidación si cae el margen', severity: 'critical' }),
            rule('2', { symbol: 'MSFT', severity: 'medium' })] });
        await renderHome();
        const alertsCard = cardWithHeading('Alertas');
        expect(within(alertsCard).getByText(/invalidación si cae el margen/)).toBeVisible();
        expect(within(alertsCard).getByTestId('home-alert-rule-severity')).toHaveTextContent('crítica');
        // La media (defecto) no añade ruido; y el pie no llama avisos a las reglas.
        expect(within(alertsCard).queryByText('media')).toBeNull();
        expect(within(alertsCard).getByText(/las filas son reglas activas, no eventos/)).toBeVisible();
    });

    it('sin reglas invita a crear la primera alerta', async () => {
        setup();
        await renderHome();
        const alertsCard = cardWithHeading('Alertas');
        expect(within(alertsCard).getByRole('link', { name: 'Crear la primera alerta' })).toHaveAttribute('href', '/alerts');
    });

    it('sin reglas y resumen de bandeja no leído no dice «sin alertas»: lo desconocido no es cero', async () => {
        // Regresión: con el backlog sin leer (null, presupuesto auxiliar
        // agotado) y 0 reglas propias, Inicio caía en «No tienes alertas
        // configuradas / Crea tu primera alerta» aunque la bandeja
        // contara miles de eventos automáticos.
        setup({ openCount: null });
        await renderHome();
        const alertsCard = cardWithHeading('Alertas');
        expect(within(alertsCard).queryByRole('link', { name: 'Crear la primera alerta' })).toBeNull();
        expect(within(alertsCard).queryByText(/No tienes alertas configuradas/)).toBeNull();
        expect(within(alertsCard).getByText(/los eventos abiertos están en la bandeja de Alertas/)).toBeVisible();
    });

    it('con reglas y resumen de bandeja no leído no dice «sin avisos»', async () => {
        setup({ alerts: [rule('1')], openCount: null });
        await renderHome();
        const alertsCard = cardWithHeading('Alertas');
        expect(within(alertsCard).queryByText(/sin avisos recientes/)).toBeNull();
        expect(within(alertsCard).getByText(
            '1 regla activa · las reglas activas no son avisos recientes ni eventos; los eventos abiertos están en la bandeja de Alertas.',
        )).toBeVisible();
    });

    it('sin reglas propias pero con hechos abiertos enseña el conteo de la bandeja', async () => {
        setup({ openCount: { open: 2211, critical: 0, high: 0, medium: 1000, low: 1000, info: 211 } });
        await renderHome();
        const alertsCard = cardWithHeading('Alertas');
        expect(within(alertsCard).getByText(/2\.211 hechos abiertos · ninguno por revisar \(crítica\/alta\)/)).toBeVisible();
        expect(within(alertsCard).queryByRole('link', { name: 'Crear la primera alerta' })).toBeNull();
    });

    it('un solo hecho abierto concuerda en singular en el pie de Alertas', async () => {
        // Antes: «1 hechos abiertos · 1 requieren acción hoy».
        setup({ openCount: { open: 1, critical: 1, high: 0, medium: 0, low: 0, info: 0 } });
        await renderHome();
        const alertsCard = cardWithHeading('Alertas');
        expect(within(alertsCard).getByText(/1 hecho abierto · 1 por revisar \(crítica\/alta\)\./)).toBeVisible();
        expect(within(alertsCard).queryByText(/1 hechos|1 requieren/)).toBeNull();
    });

    it('un solo hecho sin acción concuerda en singular en el pie de Alertas', async () => {
        setup({ openCount: { open: 1, critical: 0, high: 0, medium: 1, low: 0, info: 0 } });
        await renderHome();
        const alertsCard = cardWithHeading('Alertas');
        expect(within(alertsCard).getByText(/1 hecho abierto · ninguno por revisar \(crítica\/alta\)\./)).toBeVisible();
    });

    it('el contador de Inicio es el de la campana: 74 por revisar, no el 3 del backlog', async () => {
        // Re-test 2026-12-18 (308a2adc): Inicio «3 requieren acción
        // hoy» frente a campana 74. Misma fuente y etiqueta ahora.
        setup({ openCount: { open: 4660, critical: 20, high: 54, medium: 2000, low: 1500, info: 1086 } });
        await renderHome();
        const alertsCard = cardWithHeading('Alertas');
        expect(within(alertsCard).getByText(/4\.660 hechos abiertos · 74 por revisar \(crítica\/alta\)\./)).toBeVisible();
        expect(within(alertsCard).queryByText(/requieren acción hoy/)).toBeNull();
    });

    it('error de alertas con Reintentar propio', async () => {
        setup({ alerts: new Error('x') });
        await renderHome();
        const alertsCard = cardWithHeading('Alertas');
        getUserAlerts.mockResolvedValue([]);
        fireEvent.click(within(alertsCard).getByRole('button', { name: 'Reintentar' }));
        await waitFor(() => expect(within(alertsCard).getByRole('link', { name: 'Crear la primera alerta' })).toBeInTheDocument());
        expect(getPortfolioSummary).toHaveBeenCalledTimes(1);
    });

    it('pinta afterAlerts entre alertas y watchlist', async () => {
        setup();
        await renderHome({ afterAlerts: <div>calendario</div> });
        const cal = screen.getByText('calendario');
        const alerts = screen.getByRole('link', { name: /Gestionar/ });
        const wl = screen.getByRole('link', { name: /Ver todo/ });
        expect(alerts.compareDocumentPosition(cal) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        expect(cal.compareDocumentPosition(wl) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    });

    it('watchlist: precios, cierre con y sin fecha, sin cotización y recuento', async () => {
        setup({
            watch: {
                unavailable: false, total: 9,
                items: [
                    watch('AAA', { changePercent: -2 }),
                    watch('BBB', { priceKind: 'close', priceAsOf: '2026-10-23', currency: 'EUR', changePercent: null }),
                    watch('CCC', { priceKind: 'close', priceAsOf: null, currency: null }),
                    watch('DDD', { price: null, noQuoteReason: 'missing' }),
                ],
            },
        });
        await renderHome();
        expect(screen.getByText('100,00 US$', { exact: false, selector: 'div' })).toBeInTheDocument();
        expect(screen.getByText('-2,00 %')).toBeInTheDocument();
        expect(screen.getByText(/^Cierre 23/)).toBeInTheDocument();
        expect(screen.getByText('Cierre sin fecha de la fuente')).toBeInTheDocument();
        expect(screen.getByText('Sin cotización disponible ahora mismo')).toBeInTheDocument();
        expect(screen.getByText(/Las 4 últimas añadidas de 9/)).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'ver la lista completa' })).toHaveAttribute('href', '/watchlist');
        expect(getHomeWatchlistPreview).toHaveBeenCalledWith(3);
    });

    it('watchlist sin cotización: un solo aviso para la vista, guion por fila con motivo en title', async () => {
        setup({ watch: { unavailable: false, total: 3, items: [
            watch('ROW', { name: 'Row Corp', price: null, noQuoteReason: 'timedOut' }),
            watch('PROVIDER', { name: 'Provider Corp', price: null, noQuoteReason: 'quoteTimedOut' }),
            watch('ERROR', { name: 'Error Corp', price: null, noQuoteReason: 'error' }),
        ] } });
        await renderHome();
        // Antes: el motivo repetido bajo cada fila. Ahora una sola línea.
        expect(screen.getAllByTestId('watchlist-quote-reason')).toHaveLength(1);
        for (const symbol of ['ROW', 'PROVIDER', 'ERROR']) {
            const row = screen.getByText(symbol).closest('a')!;
            expect(within(row).queryByTestId('watchlist-quote-reason')).not.toBeInTheDocument();
            expect(within(row).getByText('—')).toBeInTheDocument();
            expect(within(row).getByText(/Corp$/)).toBeInTheDocument();
        }
        expect(screen.getByText('ROW').closest('a')!.querySelector('[title*="no se cargó en 3 s"]')).not.toBeNull();
    });

    it('watchlist y posiciones: lo que se ve «0,00 %» va neutro; desde 0,01 % lleva tono', async () => {
        setup({
            portfolio: summary([
                holding('PLANO', { gainPercent: 0.004 }),
                holding('SUBE', { gainPercent: 0.005 }),
                holding('BAJA', { gainPercent: -0.005 }),
            ]),
            watch: {
                unavailable: false, total: 3,
                items: [
                    watch('WPLANO', { changePercent: 0.004 }),
                    watch('WSUBE', { changePercent: 0.005 }),
                    watch('WBAJA', { changePercent: -0.005 }),
                ],
            },
        });
        await renderHome();
        // Uno en posiciones y otro en watchlist por cada caso.
        for (const el of screen.getAllByText('0,00 %')) expect(el).toHaveClass('text-gray-500');
        // El dato con signo sale además en la columna de prioridad con su propio
        // estilo neutro: el tono se exige en alguna de las apariciones, no en todas.
        expect(screen.getAllByText('+0,01 %').some((el) => el.classList.contains('text-good'))).toBe(true);
        expect(screen.getAllByText('-0,01 %').some((el) => el.classList.contains('text-bad'))).toBe(true);
        expect(screen.getAllByText('0,00 %')).toHaveLength(2);
    });

    it('titular XIRR: sin XIRR va hueco neutro aunque haya ganancia/coste', async () => {
        setup({
            portfolio: {
                ...summary([holding('ASTS', { cost: 0, gain: 0, gainPercent: 0, value: 0, valueMissing: true, currentPrice: null })]),
                totalGainPercent: 25,
                headlineReturn: { xirr: null, startDate: null, endDate: null, reason: 'sin_tramo_continuo', days: null },
            },
        });
        await renderHome();
        const valor = screen.getByTestId('home-headline-return');
        expect(valor).toHaveTextContent('—');
        expect(valor).toHaveClass('text-gray-500');
        expect(valor).not.toHaveClass('text-good');
        // El guion no va mudo: el mismo motivo que declara Cartera.
        expect(screen.getByTestId('home-headline-return-unavailable'))
            .toHaveTextContent('MWRR/XIRR (tu dinero) no calculable todavía: no hay un tramo continuo de fotos verificadas');
    });

    it('titular XIRR con periodo y ganancia sobre coste debajo, etiquetada', async () => {
        setup({
            portfolio: {
                ...summary([holding('ASTS')]),
                headlineReturn: { xirr: 0.1234, startDate: '2025-01-01', endDate: '2026-01-01', reason: null, days: 365 },
            },
        });
        await renderHome();
        expect(screen.getByTestId('home-headline-return')).toHaveTextContent('+12,34 %');
        expect(screen.getByTestId('home-headline-return')).toHaveClass('text-good');
        expect(screen.getByTestId('home-headline-return-period')).toBeInTheDocument();
        expect(screen.queryByTestId('home-headline-return-unavailable')).toBeNull();
        expect(screen.getByTestId('home-gain-on-cost')).toHaveTextContent(/Ganancia sobre coste/);
    });

    it('watchlist completa muestra "N en total"', async () => {
        setup({ watch: { unavailable: false, total: 1, items: [watch('AAA')] } });
        await renderHome();
        expect(screen.getByText(/1 en total/)).toBeInTheDocument();
    });

    it('watchlist vacía invita a añadir; no disponible muestra error y reintenta', async () => {
        setup();
        const { unmount } = await renderHome();
        expect(screen.getByText('Aún no sigues ninguna empresa.')).toBeInTheDocument();
        unmount();
        setup({ watch: { unavailable: true, total: 0, items: [] } });
        await renderHome();
        expect(screen.getByText(/No se pudieron cargar los datos/)).toBeInTheDocument();
        getHomeWatchlistPreview.mockResolvedValue({ unavailable: false, total: 1, items: [watch('AAA')] });
        const watchlistCard = cardWithHeading('Últimas añadidas');
        fireEvent.click(within(watchlistCard).getByRole('button', { name: 'Reintentar' }));
        await waitFor(() => expect(screen.getByText(/1 en total/)).toBeInTheDocument());
    });

    it('watchlist con caché: si el servidor cae, se ven las últimas con su fecha y el reintento', async () => {
        setup({ watch: { unavailable: false, total: 3, items: [watch('AAPL'), watch('MSFT')] } });
        const { unmount } = await renderHome();
        expect(screen.getByText(/Las 2 últimas añadidas de 3/)).toBeInTheDocument();
        unmount();
        setup({ watch: new Error('caída') });
        await renderHome();
        expect(screen.getByText(/Las 2 últimas añadidas de 3/)).toBeInTheDocument();
        expect(within(cardWithHeading('Últimas añadidas')).getByText(/Guardado de/)).toBeInTheDocument();
        // El reintento de la tarjeta de watchlist: la columna de prioridad
        // tiene el suyo propio para la lectura caída.
        expect(within(cardWithHeading('Últimas añadidas')).getByRole('button', { name: 'Reintentar' })).toBeInTheDocument();
        expect(screen.getAllByRole('link', { name: 'Ver todo' })).toHaveLength(2);
    });

    it('oportunidades: orden por potencial, tope de 3, alcance y fuente', async () => {
        setup({
            opps: [
                opp('LOW', 6), opp('TOP', 80, { fairValueLabel: 'Tesis publicada v3', fairValueAsOf: '2026-10-01', orientation: true }),
                opp('MID', 30, { currency: null }), opp('FOUR', 10), { evaluated: false, opportunity: null },
            ],
        });
        await renderHome();
        // La sección vive en un chunk dynamic(ssr:false): la cabecera llega
        // cuando resuelve el import, no con el primer pintado; findByText
        // espera ese chunk en vez de exigirla síncrona.
        // La columna de prioridad repite el rótulo en un span: se espera el encabezado.
        expect(await screen.findByRole('heading', { name: /Oportunidades por valor intrínseco/ })).toBeInTheDocument();
        // La URL canónica de la pestaña es ?view=valoracion (tabHref en
        // research-views); ?view=valuation es la clave de módulo histórica y
        // asView la acepta igual. El enlace va a la forma canónica.
        // La columna de prioridad de arriba repite el enlace de la primera
        // oportunidad: las 3 de la tarjeta se acotan a su tarjeta.
        const oppsCard = cardWithHeading(/Oportunidades por valor intrínseco/);
        const links = within(oppsCard).getAllByRole('link').filter((l) => /view=valoracion/.test(l.getAttribute('href') ?? ''));
        expect(links.map((l) => l.getAttribute('href'))).toEqual([
            '/research/TOP?view=valoracion', '/research/MID?view=valoracion', '/research/FOUR?view=valoracion',
        ]);
        // La tarjeta usa CanonicalFairValueInline (#6307): la fuente es una
        // línea propia (el separador «·» es otro span) y la orientación se
        // declara con la insignia canónica «Orientativo», no con la frase
        // antigua «Orientación del motor, no valoración final».
        expect(screen.getByText(/Fuente: Tesis publicada v3/)).toBeInTheDocument();
        expect(screen.getAllByText('Valor justo orientativo').length).toBeGreaterThanOrEqual(1);
        expect(screen.getByText(/Precio \(divisa N\/D\): 10/)).toBeInTheDocument();
        expect(screen.getByText(/Mostramos 3 de 4/)).toBeInTheDocument();
        fireEvent.click(within(oppsCard).getByRole('button', { name: 'Ver todas las oportunidades' }));
        expect(within(oppsCard).getAllByRole('link').filter(l => l.getAttribute('href')?.includes('view=valoracion'))).toHaveLength(4);
        fireEvent.click(within(oppsCard).getByRole('button', { name: 'Mostrar las principales' }));
        expect(screen.getByText(/1 no se pudieron evaluar/)).toBeInTheDocument();
// La orientación no se presenta como oportunidad verificada: la fila
        // orientativa no pinta % ni barra de potencial («no es una señal»),
        // solo la insignia «Valor justo orientativo»; las publicables sí.
        expect(screen.queryByText(/\+80,0 %/)).not.toBeInTheDocument();
        expect(within(oppsCard).getByText(/\+30,0 % potencial/)).toBeInTheDocument();
        expect(getHomeOpportunities).toHaveBeenCalledWith({ marketCapMoreThan: 10_000_000_000, limit: 10, candidateLimit: 6 });
        // El chunk dynamic(ssr:false) tarda más de 5 s en frío bajo carga
        // paralela: margen para que el findByText de la cabecera no corte.
    }, 15000);

    it('un potencial por encima de 100 no desborda la barra', async () => {
        setup({ opps: [opp('BIG', 250)] });
        const { container } = await renderHome();
        // El bloque es un chunk dynamic(ssr:false) tras la puerta de
        // oportunidades: renderHome vuelve al publicarse la foto, antes
        // de que el chunk pinte la barra (como en el test de arriba).
        await screen.findByRole('heading', { name: /Oportunidades por valor intrínseco/ });
        const bar = container.querySelector('div[style]') as HTMLElement;
        expect(bar.style.width).toBe('100%');
        expect(screen.queryByText(/Mostramos 3 de/)).not.toBeInTheDocument();
    });

    it('error de oportunidades se muestra y se reintenta; sin candidatas no hay bloque', async () => {
        setup({ opps: new Error('dcf') });
        const { unmount } = await renderHome();
        // Como en el test de orden de arriba: la sección de error vive en el
        // chunk dynamic(ssr:false) y solo se monta cuando el sondeo termina
        // con error; renderHome vuelve al pintarse las secciones rápidas,
        // antes de que el import resuelva. findByRole espera ese chunk en
        // vez de exigir el texto síncrono (carrera bajo carga del gate).
        expect(await screen.findByRole('heading', { name: /Oportunidades por valor intrínseco/ })).toBeInTheDocument();
        getHomeOpportunities.mockResolvedValue([opp('OK', 20)]);
        await act(async () => {
            fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        });
        const oppsCard = cardWithHeading(/Oportunidades por valor intrínseco/);
        await waitFor(() => expect(within(oppsCard).getByRole('link', { name: /OK/ })).toBeInTheDocument());
        unmount();
        setup({ opps: [{ evaluated: true, opportunity: null }] });
        await renderHome();
        expect(screen.queryByText(/Oportunidades por valor intrínseco/)).not.toBeInTheDocument();
    });

    it('posición: si solo se conoce una fuente (posiciones o alertas), el paso 4 queda sin dato', async () => {
        // positionKnown exige AMBAS lecturas (&&): con alertas caidas y cartera leida
        // el paso no puede afirmar nada. Mutante && -> ||: marcaria «done» por la cartera.
        setup({ portfolio: summary([holding('AAA')]), alerts: new Error('caído'), thesis: [] });
        await renderHome();
        const step = within(onboardingList()).getByText('Registra una posición o crea una alerta').closest('li')!;
        expect(step).toHaveAttribute('data-status', 'unknown');
        expect(within(step).getByText(/Sin datos: no pudimos leer tus posiciones ni tus alertas/)).toBeInTheDocument();
    });

    it('posición: solo alertas ya marcan el paso 4 como hecho', async () => {
        // El estado es holdingsDone || alertsDone: con 0 posiciones y 2 alertas es «done».
        // Mutante (quitar alertsDone): quedaria «pending».
        setup({ portfolio: summary([]), alerts: [rule('1'), rule('2')], thesis: [] });
        await renderHome();
        expect(await screen.findByText('Hecho: tienes 2 alertas.')).toBeInTheDocument();
        expect(within(onboardingList()).getByText('Registra una posición o crea una alerta').closest('li')).toHaveAttribute('data-status', 'done');
    });

    it('tesis: prefiere la empresa personal (watchlist) sobre la primera de la lista', async () => {
        // thesisList.find(personalSymbols) ?? thesisList[0]: con ZZZ primero y AAPL
        // personal el objetivo es AAPL. Mutante (find siempre vacio): enlazaria ZZZ.
        // Personal vía watchlist, no cartera: posición + tesis ya es alta hecha
        // y la tarjeta se retira (falso onboarding), no habría paso que mirar.
        setup({ watch: { unavailable: false, total: 1, items: [watch('AAPL')] }, thesis: ['ZZZ', 'AAPL'] });
        await renderHome();
        const step = within(onboardingList()).getByText('Lee una tesis o genera la tuya con evidencia').closest('li')!;
        expect(within(step).getByText('Hecho: hay 2 tesis guardadas; por ejemplo, AAPL.')).toBeInTheDocument();
        expect(within(step).getByRole('link', { name: 'Abrir tesis de AAPL' })).toHaveAttribute('href', '/research/AAPL?view=tesis');
    });

    it('brief: prefiere la ficha visitada que es personal (watchlist) sobre la primera visitada', async () => {
        // visitedPersonal ?? visited.tickers[0]: con ZZZ visitada antes y MSFT en watchlist
        // el brief apunta a MSFT. Mutante (find siempre vacio): enlazaria ZZZ.
        // Nota (mutante equivalente documentado en briefDone): setVisited solo escribe
        // {status:'pending',tickers:[]} (inicial), {status:'ok',tickers} (lectura) o
        // {status:'unavailable',tickers:[]} (fallo), asi que tickers.length > 0 es
        // alcanzable unicamente con status === 'ok': el chequeo de status no es observable.
        window.localStorage.setItem('cavaai:last-visit:ZZZ', '2026-11-01T10:00:00.000Z');
        window.localStorage.setItem('cavaai:last-visit:MSFT', '2026-11-01T11:00:00.000Z');
        setup({ watch: { unavailable: false, total: 1, items: [watch('MSFT')] }, thesis: [] });
        await renderHome();
        const step = within(onboardingList()).getByText('Mira el brief con fuentes de una empresa').closest('li')!;
        expect(within(step).getByText('Hecho: abriste la ficha de MSFT en este navegador.')).toBeInTheDocument();
        expect(within(step).getByRole('link', { name: 'Abrir MSFT' })).toHaveAttribute('href', '/research/MSFT');
    });

    it('hoy: una sola columna de prioridad arriba de la foto sincronizada (la cartera y la recomendación viven en sus tarjetas)', async () => {
        // Reloj fijo a mediodía de Madrid: con «hace 1 h» real, entre las
        // 00:00 y la 01:00 la alerta era de AYER y la fila dejaba de ser
        // «Decisión de hoy» (gate de las 00:05, 2026-12-19).
        const clock = vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-12-18T11:00:00Z'));
        try {
        setup({
            portfolio: summary([holding('ASTS', { gainPercent: -35 }), holding('META', { gainPercent: 10 })]),
            alerts: [rule('1')],
            trig: [triggered({ triggeredAt: '2026-12-18T10:00:00Z' })],
            opps: [opp('TOP', 80), opp('MID', 30)],
        });
        const { container } = await renderHome();
        const priority = screen.getByTestId('today-priority');
        // Arriba de todo: antes de la tarjeta de cartera.
        const portfolioHeading = screen.getByRole('heading', { name: 'Tu cartera hoy' });
        expect(priority.compareDocumentPosition(portfolioHeading) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        // Anti-duplicado (queja 2026-12-13): el h1 «Qué ha cambiado» ya titula
        // la página; la tarjeta no repite «Qué ha cambiado hoy» como heading.
        expect(within(priority).queryByRole('heading', { name: /Qué ha cambiado/ })).not.toBeInTheDocument();
        expect(screen.getAllByRole('heading', { name: /Qué ha cambiado/ })).toHaveLength(1);
        // El sondeo DCF empieza después de la foto y su recomendación
        // pinta en su bloque, sin entrar en el titular: antes llegaba
        // ~7 s tarde y reescribía la columna a mitad de lectura.
        const oppsCard = await screen.findByRole('heading', { name: /Oportunidades por valor intrínseco/ });
        expect(oppsCard).toBeInTheDocument();
        expect(within(cardWithHeading(/Oportunidades por valor intrínseco/)).getByText(/TOP/)).toBeInTheDocument();
        expect(within(priority).queryByText(/TOP/)).not.toBeInTheDocument();
        const rows = priority.querySelectorAll('ul > li');
        expect(rows).toHaveLength(1);
        // La primera fila es la decisión del día, etiquetada una sola vez.
        expect(rows[0]).toHaveAttribute('data-decision', 'true');
        expect(within(priority).getAllByText('Decisión de hoy')).toHaveLength(1);
        expect(within(rows[0] as HTMLElement).getByText('Decisión de hoy')).toBeInTheDocument();
        // 1 alerta accionable: la disparada, a la tarjeta decidible de su
        // tesis (destino de #8300; la expectativa anterior quedó obsoleta).
        expect(within(priority).getByRole('link', { name: /AST SpaceMobile · 8-K/ })).toHaveAttribute('href', '/research/ASTS?view=fuentes#thesis-alert-1');
        // Sin fila de cartera en la columna: el enlace a la posición que más
        // se mueve vive UNA sola vez, en la tarjeta de cartera de abajo
        // (auditoría A10: «Revisar tu cartera» salía dos veces en /inicio).
        expect(within(priority).queryByRole('link', { name: /Revisar ASTS/ })).not.toBeInTheDocument();
        const mover = within(cardWithHeading('Tu cartera hoy')).getByRole('link', { name: /Revisar ASTS \(mayor variación desde la compra\)/ });
        expect(mover).toHaveAttribute('href', '/research/ASTS?view=changes');
        expect(mover.textContent).toMatch(/-35,00\s%/); // Intl es-ES separa con espacio duro
        // Dato fresco: la columna no lleva marca de «Guardado de …».
        expect(within(priority).queryByText(/Guardado de/)).not.toBeInTheDocument();
        expect(container.querySelectorAll('[data-testid="today-priority"]')).toHaveLength(1);
        } finally {
            clock.mockRestore();
        }
    });

    it('hoy: una oportunidad caducada no se anuncia como la de más potencial (IAW-01)', async () => {
        // Defensa frente a respuestas cacheadas: el sondeo del servidor ya
        // excluye lo caducado y compareOpportunities lo ordena al final, pero
        // una respuesta vieja puede traer SOLO lecturas caducadas con la flag;
        // la fila «Hoy» no debe anunciar ninguna.
        setup({
            portfolio: summary([holding('ASTS')]),
            alerts: [rule('1')],
            trig: [triggered()],
            opps: [opp('STALE', 90, { publishable: true, stale: true })],
        });
        await renderHome();
        const priority = screen.getByTestId('today-priority');
        // Espera a que el sondeo DCF haya resuelto (la tarjeta de abajo sí la
        // lista, ordenada al final) antes de exigir la ausencia en «Hoy».
        await screen.findByText(/\+90,0\s% potencial/);
        expect(within(priority).queryByRole('link', { name: /STALE ·/ })).not.toBeInTheDocument();
    });

    it('qué ha cambiado hoy: conteo 24 h honesto, mayor movimiento watchlist con alcance y sin disparos se dice', async () => {
        const recent = new Date(Date.now() - 60 * 60 * 1000).toISOString();
        setup({
            portfolio: summary([holding('ASTS')]),
            alerts: [rule('1')],
            trig: [triggered({ triggeredAt: recent }), triggered({ id: 2, triggeredAt: recent, sourceUrl: 'https://sec.gov/doc2' }), triggered({ id: 3, triggeredAt: recent, sourceUrl: 'https://sec.gov/doc3' })],
            watch: { unavailable: false, total: 9, items: [watch('AAA', { changePercent: 1.2 }), watch('NVDA', { changePercent: -4.5 }), watch('BBB', { changePercent: null })] },
            opps: [],
            // Hay más hechos abiertos (5) que filas traídas (3): la cola
            // es un recorte y el conteo de 24 h es un suelo.
            openCount: { open: 5, critical: 0, high: 5, medium: 0, low: 0, info: 0 },
        });
        await renderHome();
        const priority = screen.getByTestId('today-priority');
        // Cola truncada con las 3 filas dentro de 24 h: «al menos», nunca
        // una cifra exacta de un conjunto mayor que el traído.
        expect(within(priority).getByText(/al menos 3 en 24 h/)).toBeInTheDocument();
        // Mayor movimiento absoluto entre las últimas añadidas, con su alcance.
        const mover = within(priority).getByRole('link', { name: /NVDA Inc \(NVDA\) -4,50\s% hoy/ });
        expect(mover).toHaveAttribute('href', '/research/NVDA');
        expect(within(priority).getByText(/Entre las 3 últimas añadidas de 9/)).toBeInTheDocument();
    });

    it('el resumen cuenta disparos reales únicos y no oculta el conteo en enlaces externos', async () => {
        const now = Date.parse('2026-07-01T22:30:00Z');
        const clock = vi.spyOn(Date, 'now').mockReturnValue(now);
        const external = triggered({
            id: 8, ticker: null, companyName: null, eventForm: null, title: 'Aviso de mercado',
            triggeredAt: '2026-07-01T22:15:00Z', sourceUrl: 'https://example.test/aviso',
        });
        try {
            setup({ trig: [
                triggered({ id: 7, triggeredAt: '2026-07-01T22:31:00Z' }),
                external, external,
            ] });
            await renderHome();
            const priority = within(screen.getByTestId('today-priority'));
            const link = priority.getByRole('link', { name: /Aviso de mercado/ });
            expect(link).toHaveAttribute('href', 'https://example.test/aviso');
            expect(link).toHaveAttribute('rel', 'noopener noreferrer');
            expect(within(link).getByText('1 en 24 h')).toBeInTheDocument();
            // Regresión captura 2026-12-14: con las píldoras «Decisión de
            // hoy» + «1 en 24 h» la etiqueta se partía letra a letra en
            // vertical. La etiqueta no se encoge ni se parte; las píldoras
            // bajan de línea (flex-wrap en el contenedor).
            const label = within(link).getByText('Alertas');
            expect(label).toHaveClass('shrink-0', 'whitespace-nowrap');
            expect(label).not.toHaveClass('wrap-anywhere');
            expect(label.parentElement).toHaveClass('flex-wrap');
            // El cruce de medianoche en Madrid no cambia el conteo móvil de 24 h.
            expect(link).toHaveTextContent(/Fecha de aviso: 2 jul 2026.*00:15/);
            expect(priority.queryByText(/AST SpaceMobile/)).toBeNull();
        } finally {
            clock.mockRestore();
        }
    });

    it.each([
        ['es', 'unverified', 'Cambio sin verificar', 'Fuente: Synthetic Wire', 'Decisión de hoy'],
        ['en', 'unchanged', 'No status change', 'Source: Synthetic Wire', "Today's decision"],
    ] as const)('explica el seguimiento de tesis y no lo eleva a decisión (%s %s)', async (locale, status, explanation, source, decision) => {
        const clock = vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-12-18T11:00:00Z'));
        try {
            setup({ trig: [triggered({
                alert_type: 'thesis_watch', eventForm: null, status: 'open',
                triggeredAt: '2026-12-18T10:00:00Z', sourceName: 'Synthetic Wire',
                sourceUrl: 'https://example.test/contract',
                watchReading: { status, label: 'Contract review' },
            })] });
            render(<LocaleProvider locale={locale}><PersonalizedOverview userId="u1" /></LocaleProvider>);
            const today = within(await screen.findByTestId('today-priority'));
            const row = today.getByRole('link');
            expect(row).toHaveTextContent(explanation);
            expect(row).toHaveTextContent('Contract review');
            expect(row).toHaveTextContent(source);
            expect(row).not.toHaveTextContent(decision);
            expect(row.closest('li')).not.toHaveAttribute('data-decision');
            expect(row).toHaveAttribute('href', '/research/ASTS?view=fuentes#thesis-alert-1');
        } finally {
            clock.mockRestore();
        }
    });

    it('mantiene la fecha del hecho si el aviso llegó al día siguiente de su alta', async () => {
        const clock = vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-12-18T11:00:00Z'));
        try {
            setup({ trig: [triggered({
                alert_type: 'tracked_news', eventForm: null, severity: 'high', status: 'open',
                eventHeadline: 'Nueva autorización regulatoria', sourceName: 'Synthetic Wire',
                sourceUrl: 'https://example.test/announcement', eventDate: '2026-12-17', eventDateSource: 'source',
                createdAt: '2026-12-17T10:00:00Z', triggeredAt: '2026-12-18T10:00:00Z',
            })] });
            await renderHome();
            const top = within(screen.getByTestId('today-priority')).getByRole('link', { name: /Nueva autorización regulatoria/ });
            expect(top).toHaveTextContent('17 dic 2026');
            expect(top).toHaveTextContent('Fuente: Synthetic Wire');
            expect(top).not.toHaveTextContent('Fecha de aviso: 18 dic 2026');
            const details = within(cardWithHeading('Alertas')).getByRole('article');
            expect(details).toHaveTextContent('17 dic 2026');
            expect(details).toHaveTextContent('Fecha de aviso: 18 dic 2026');
        } finally {
            clock.mockRestore();
        }
    });

    it('sitúa Watchlist y resultados en su fecha y fuente sin destacar un calendario estimado', async () => {
        const clock = vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-12-18T11:00:00Z'));
        const date = '2026-12-18';
        try {
            setup({ trig: [], watch: { unavailable: false, total: 1, items: [watch('AAPL', {
                priceKind: 'close', priceAsOf: '2026-12-17', priceSource: 'yfinance', changePercent: -2,
            })] } });
            await renderHome({ earningsCalendar: Promise.resolve({
                desde: date, hasta: date, followed_count: 1, count: 1, without_date_in_range: [],
                days: [{ date, events: [{ date, ticker: 'NVDA', company: 'NVIDIA', origin: 'cartera',
                    session: 'after_market', fiscal_label: null, confirmed: false, source: 'Synthetic Calendar', source_url: null }] }],
            }) });
            const today = within(screen.getByTestId('today-priority'));
            const watchlist = today.getByRole('link', { name: /AAPL/ });
            expect(watchlist).toHaveTextContent('Fuente: Yahoo Finance');
            expect(watchlist).toHaveTextContent('17 dic 2026');
            const calendar = today.getByRole('link', { name: /NVIDIA/ });
            expect(calendar).toHaveTextContent('Fuente: Synthetic Calendar');
            expect(calendar).toHaveTextContent('18 dic 2026');
            expect(calendar).toHaveTextContent(/estimada/i);
            expect(calendar).not.toHaveTextContent('Decisión de hoy');
            expect(calendar).toHaveAttribute('href', '/calendar/resultados#d-2026-12-18');
        } finally {
            clock.mockRestore();
        }
    });

    it('una entrega antigua sin fecha de disparo no entra en el contador ni se presenta como fecha de la noticia', async () => {
        setup({ trig: [triggered({ triggeredAt: null, createdAt: '2025-12-01T23:45:00Z' })] });
        await renderHome();
        const priority = within(screen.getByTestId('today-priority'));
        const link = priority.getByRole('link', { name: /AST SpaceMobile/ });
        expect(link).toHaveTextContent(/Fecha de aviso: 2 dic 2025.*00:45/);
        expect(link).not.toHaveTextContent(/en 24 h/);
        expect(link).toHaveAttribute('href', '/research/ASTS?view=fuentes#thesis-alert-1');
    });

    it('prioriza el hecho y su titular sin repetir la fecha de aviso; el cierre no se presenta como hoy', async () => {
        setup({
            trig: [triggered({ id: 41, eventForm: null, alert_type: 'tracked_news',
                eventHeadline: 'Nueva autorización regulatoria', eventDate: '2026-04-04', eventDateSource: 'source' })],
            watch: { unavailable: false, total: 7, items: [watch('ASTS', {
                priceKind: 'close', priceAsOf: '2026-04-03', changePercent: -1.5,
            })] },
        });
        await renderHome();
        const priority = within(screen.getByTestId('today-priority'));
        const link = priority.getByRole('link', { name: /Nueva autorización regulatoria/ });
        expect(link).toHaveAttribute('href', '/research/ASTS?view=fuentes#thesis-alert-41');
        expect(link).toHaveTextContent(/4 abr 2026/);
        expect(link).not.toHaveTextContent('Fecha de aviso');
        const mover = priority.getByRole('link', { name: /ASTS Inc \(ASTS\) -1,50\s%/ });
        expect(mover).not.toHaveTextContent(/hoy/);
        expect(mover).toHaveTextContent(/cierre/i);
        expect(mover).toHaveTextContent('Última añadida de 7');
        for (const row of priority.getAllByRole('listitem')) {
            expect(within(row).getAllByRole('link')).toHaveLength(1);
        }
    });

    it('decisión de hoy: un cierre de ayer no hereda la etiqueta', async () => {
        // Re-test Inicio: la única fila era el mayor movimiento con
        // cierre de ayer y salía destacada como «Decisión de hoy».
        const yesterday = new Date(Date.now() - 24 * 60 * 60 * 1000);
        const yesterdayMadrid = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Madrid' }).format(yesterday);
        setup({
            trig: [],
            watch: { unavailable: false, total: 1, items: [watch('ASTS', {
                priceKind: 'close', priceAsOf: yesterdayMadrid, changePercent: -1.5,
            })] },
        });
        await renderHome();
        const priority = within(screen.getByTestId('today-priority'));
        const mover = priority.getByRole('link', { name: /ASTS Inc \(ASTS\) -1,50\s%/ });
        expect(mover).toHaveTextContent(/cierre/i);
        expect(priority.queryByText('Decisión de hoy')).not.toBeInTheDocument();
        expect(mover.closest('li')).not.toHaveAttribute('data-decision');
    });

    it.each([
        ['2026-07-01T21:45:00Z', /1 jul 2026.*23:45/, false],
        ['2026-07-01T22:05:00Z', /2 jul 2026.*00:05/, true],
    ] as const)('usa el día civil de Madrid solo en el rótulo de la alerta (%s)', async (triggeredAt, notice, isDecision) => {
        const clock = vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-07-01T22:15:00Z'));
        try {
            setup({ trig: [triggered({ id: 73, triggeredAt })] });
            await renderHome();
            const priority = within(screen.getByTestId('today-priority'));
            const link = priority.getByRole('link', { name: /AST SpaceMobile · 8-K/ });
            expect(link).toHaveTextContent(notice);
            expect(within(link).getByText('1 en 24 h')).toBeInTheDocument();
            if (isDecision) {
                expect(link).toHaveTextContent('Decisión de hoy');
                expect(link.closest('li')).toHaveAttribute('data-decision', 'true');
            } else {
                expect(link).not.toHaveTextContent('Decisión de hoy');
                expect(link.closest('li')).not.toHaveAttribute('data-decision');
            }
        } finally {
            clock.mockRestore();
        }
    });

    it.each([
        ['2026-07-01T21:59:30Z', '2026-07-01T21:58:00Z', '2026-07-01T22:00:00Z', 'temporizador'],
        ['2026-12-18T22:59:00Z', '2026-12-18T22:58:00Z', '2026-12-18T23:01:00Z', 'foco'],
    ])('actualiza el día de Madrid sin recargar Inicio (%s)', async (before, triggeredAt, after, via) => {
        const clock = vi.spyOn(Date, 'now').mockReturnValue(Date.parse(before));
        const timeout = vi.spyOn(window, 'setTimeout');
        try {
            setup({ trig: [triggered({ id: 73, triggeredAt })] });
            await renderHome();
            const link = () => within(screen.getByTestId('today-priority'))
                .getByRole('link', { name: /AST SpaceMobile · 8-K/ });
            expect(link().closest('li')).toHaveAttribute('data-decision', 'true');
            clock.mockReturnValue(Date.parse(after));
            if (via === 'temporizador') {
                const callback = timeout.mock.calls.findLast(([, wait]) => wait === 30_000)?.[0];
                if (typeof callback !== 'function') throw new Error('Falta el tick de medianoche');
                act(() => callback());
            } else {
                act(() => window.dispatchEvent(new Event('focus')));
            }
            expect(link().closest('li')).not.toHaveAttribute('data-decision');
            expect(within(link()).getByText('1 en 24 h')).toBeInTheDocument();
        } finally {
            timeout.mockRestore();
            clock.mockRestore();
        }
    });

    it('al cambiar de día, fecha la cartera como histórica y cambia el día de resultados', async () => {
        const clock = vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-12-18T22:59:00Z'));
        const days = [['2026-12-18', 'NVDA'], ['2026-12-19', 'MSFT']].map(([date, ticker]) => ({
            date, events: [{ date, ticker, company: ticker, origin: 'cartera' as const,
                session: 'after_market' as const, fiscal_label: null, confirmed: true, source: 'test', source_url: null }],
        }));
        const earningsCalendar = Promise.resolve({
            desde: '2026-12-18', hasta: '2026-12-19', followed_count: 2, count: 2, days, without_date_in_range: [],
        });
        try {
            setup({ portfolio: { ...summary([holding('ASTS')]), dailyChange: {
                snapshotDate: '2026-12-18', previousDate: '2026-12-17', dailyReturn: 0.0123,
                amountBase: 123.45, baseCurrency: 'EUR', pricingCoverage: 1, netExternalFlowBase: 0, isToday: true,
            } }, trig: [], opps: [] });
            await renderHome({ earningsCalendar });
            const priority = within(screen.getByTestId('today-priority'));
            expect(priority.getByText(/Foto de hoy frente al/)).toBeInTheDocument();
            expect(await priority.findByRole('link', { name: /NVDA/ })).toHaveAttribute('href', '/calendar/resultados#d-2026-12-18');

            clock.mockReturnValue(Date.parse('2026-12-18T23:01:00Z'));
            act(() => document.dispatchEvent(new Event('visibilitychange')));
            expect(priority.getByText(/Última foto guardada/)).toBeInTheDocument();
            expect(priority.queryByRole('link', { name: /NVDA/ })).toBeNull();
            expect(priority.getByRole('link', { name: /MSFT/ })).toHaveAttribute('href', '/calendar/resultados#d-2026-12-19');
        } finally {
            clock.mockRestore();
        }
    });

    it('decisión de hoy: una alerta antigua no tapa la fila de hoy de debajo', async () => {
        setup({
            trig: [triggered({ triggeredAt: new Date(Date.now() - 3 * 24 * 60 * 60 * 1000).toISOString() })],
            watch: { unavailable: false, total: 1, items: [watch('NVDA', { changePercent: -4.5 })] },
        });
        await renderHome();
        const priority = within(screen.getByTestId('today-priority'));
        const alert = priority.getByRole('link', { name: /AST SpaceMobile · 8-K/ });
        const mover = priority.getByRole('link', { name: /NVDA Inc \(NVDA\) -4,50\s% hoy/ });
        expect(alert).not.toHaveTextContent('Decisión de hoy');
        expect(alert.closest('li')).not.toHaveAttribute('data-decision');
        expect(mover).toHaveTextContent('Decisión de hoy');
        expect(mover.closest('li')).toHaveAttribute('data-decision', 'true');
        expect(priority.getAllByText('Decisión de hoy')).toHaveLength(1);
    });

    it('carga parcial: una lectura fallida no oculta una fila útil ni genera un falso vacío', async () => {
        setup({
            alerts: new Error('sin alertas'),
            watch: { unavailable: false, total: 1, items: [watch('MSFT')] },
        });
        getPortfolioSummary.mockReturnValue(new Promise(() => {}));
        render(<PersonalizedOverview userId="u1" />);
        expect(screen.getByRole('status', { busy: true })).toBeInTheDocument();
        const priority = within(await screen.findByTestId('today-priority'));
        expect(priority.getByRole('link', { name: /MSFT/ })).toHaveAttribute('href', '/research/MSFT');
        expect(priority.queryByText(/Ninguna alerta/)).toBeNull();
    });

    it('qué ha cambiado hoy: variación diaria de cartera fechada, y foto vieja no se disfraza de hoy', async () => {
        const dailyChange = {
            snapshotDate: new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Madrid' }).format(Date.now()),
            previousDate: '2026-12-11', dailyReturn: 0.0123,
            amountBase: 123.45, baseCurrency: 'EUR', pricingCoverage: 0.8,
            netExternalFlowBase: 500, isToday: true,
        };
        setup({ portfolio: { ...summary([holding('ASTS')]), dailyChange }, alerts: [rule('1')], trig: [], opps: [] });
        const { unmount } = await renderHome();
        const priority = screen.getByTestId('today-priority');
        const row = within(priority).getByRole('link', { name: /\+1,23\s% \(\+123,45/ });
        expect(row).toHaveAttribute('href', '/portfolio');
        expect(within(priority).getByText(/Foto de hoy frente al/)).toBeInTheDocument();
        expect(within(priority).getByText(/Solo el 80\s% de las posiciones tenía precio/)).toBeInTheDocument();
        expect(within(priority).getByText(/Sin contar aportaciones ni retiradas/)).toBeInTheDocument();
        unmount();
        setup({
            portfolio: { ...summary([holding('ASTS')]), dailyChange: { ...dailyChange, isToday: false, snapshotDate: '2026-12-09', previousDate: '2026-12-08', pricingCoverage: 1, netExternalFlowBase: 0 } },
            alerts: [rule('1')], trig: [], opps: [],
        });
        await renderHome();
        expect(within(screen.getByTestId('today-priority')).getByText(/Última foto guardada/)).toBeInTheDocument();
        expect(within(screen.getByTestId('today-priority')).queryByText(/Foto de hoy/)).not.toBeInTheDocument();
        expect(within(screen.getByTestId('today-priority')).queryByText('Decisión de hoy')).not.toBeInTheDocument();
    });

    it.each([
        ['es', null, 'No se pudo calcular la cobertura de precios', 'partial_unquantified'],
        ['en', undefined, 'Price coverage could not be calculated', undefined],
        ['es', 1.2, 'No se pudo calcular la cobertura de precios', undefined],
        ['en', 0.8, 'Price coverage could not be calculated', 'partial_unquantified'],
    ] as const)('cobertura no cuantificable en %s (%s)', async (locale, pricingCoverage, message, coverageStatus) => {
        setup({ portfolio: summary([holding('ASTS')], { dailyChange: {
            snapshotDate: '2026-12-09', previousDate: '2026-12-08', dailyReturn: 0.0123,
            amountBase: 123.45, baseCurrency: 'EUR', pricingCoverage, coverageStatus, netExternalFlowBase: 0, isToday: false,
        } }) });
        render(<LocaleProvider locale={locale}>
            <PersonalizedOverview userId="u1" initialLayout="v1:completa:tmpsalcwon:" />
        </LocaleProvider>);
        const priority = within(await screen.findByTestId('today-priority'));
        const note = priority.getByText((_, element) => !!element?.textContent?.includes(message)
            && ![...element.children].some(child => child.textContent?.includes(message)));
        expect(note).not.toHaveTextContent('%');
        expect(priority.getByRole('link', { name: /123[,.]45/ })).toHaveAttribute('href', '/portfolio');
    });

    it('qué ha cambiado hoy: sin disparos no hay fila de relleno y watchlist sin cotización no pinta fila', async () => {
        setup({
            portfolio: summary([holding('ASTS')]),
            alerts: [rule('1')],
            trig: [],
            watch: { unavailable: false, total: 1, items: [watch('AAA', { changePercent: null, price: null })] },
            opps: [],
        });
        await renderHome();
        // Sin hechos accionables no hay columna de prioridad: «ninguna
        // alerta disparada» ya lo dice la tarjeta de Alertas, una vez.
        expect(screen.queryByTestId('today-priority')).not.toBeInTheDocument();
        expect(screen.queryByText(/mayor movimiento/)).not.toBeInTheDocument();
    });

    it('qué ha cambiado hoy: resultados de hoy de la misma lectura que la tira, y sin resultados hoy no hay fila', async () => {
        const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Madrid' }).format(new Date());
        const event = (ticker: string, origin: 'cartera' | 'watchlist', session: 'pre_market' | 'after_market' | null) => ({
            ticker, company: ticker, origin, date: today, session,
            fiscal_label: null, confirmed: true, source: 'test', source_url: null,
        });
        const calendar = {
            desde: today, hasta: today, followed_count: 5, count: 4,
            days: [{ date: today, events: [event('NVDA', 'cartera', 'after_market'), event('MSFT', 'cartera', 'after_market'), event('AAPL', 'watchlist', 'after_market'), event('META', 'watchlist', 'after_market')] }],
            without_date_in_range: [],
        };
        setup({ portfolio: summary([holding('NVDA')]), alerts: [rule('1')], trig: [], opps: [] });
        const { unmount } = await renderHome({ earningsCalendar: Promise.resolve(calendar) });
        const priority = screen.getByTestId('today-priority');
        const row = await within(priority).findByRole('link', { name: /NVDA · MSFT · AAPL \+1 más/ });
        expect(row).toHaveAttribute('href', `/calendar/resultados#d-${today}`);
        expect(within(priority).getByText(/2 de tu cartera · 2 de tu watchlist/)).toBeInTheDocument();
        unmount();
        // Sin resultados hoy (solo mañana) la fila no aparece: la tira
        // semanal de abajo ya cuenta la semana.
        const tomorrow = new Date(`${today}T00:00:00Z`); tomorrow.setUTCDate(tomorrow.getUTCDate() + 1);
        const tomorrowIso = tomorrow.toISOString().slice(0, 10);
        setup({ portfolio: summary([holding('NVDA')]), alerts: [rule('1')], trig: [], opps: [] });
        await renderHome({ earningsCalendar: Promise.resolve({ ...calendar, days: [{ date: tomorrowIso, events: calendar.days[0].events }] }) });
        expect(screen.queryByText(/Resultados hoy/)).not.toBeInTheDocument();
        expect(screen.queryByTestId('today-priority')).not.toBeInTheDocument();
    });

    it('P0 A22: la promesa de resultados llega como thenable de Flight (then sin retorno) y no tumba /inicio', async () => {
        // Regresión 753d707d: en producción earningsCalendar no es una
        // Promise nativa, es el ReactPromise de Flight que el servidor pasa
        // al cliente: su then(resolve, reject) NO devuelve promesa (ver
        // react-server-dom-webpack-client: ReactPromise.prototype.then sin
        // return). Encadenar .then(...).catch(...) lanzaba TypeError en el
        // efecto y el ErrorBoundary dejaba /inicio en «No se pudo completar
        // la operación» en cada carga. El test anterior usaba
        // Promise.resolve (nativa) y por eso no lo vio.
        const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Madrid' }).format(new Date());
        const calendar = {
            desde: today, hasta: today, followed_count: 1, count: 1,
            days: [{ date: today, events: [{ ticker: 'NVDA', company: 'NVDA', origin: 'cartera' as const, date: today, session: 'after_market' as const, fiscal_label: null, confirmed: true, source: 'test', source_url: null }] }],
            without_date_in_range: [],
        };
        const flightThenable = {
            then: (resolve: (value: typeof calendar) => void) => { resolve(calendar); },
        } as unknown as Promise<typeof calendar>;
        setup({ portfolio: summary([holding('NVDA')]), alerts: [rule('1')], trig: [], opps: [] });
        await renderHome({ earningsCalendar: flightThenable });
        const priority = screen.getByTestId('today-priority');
        const row = await within(priority).findByRole('link', { name: /NVDA/ });
        expect(row).toHaveAttribute('href', `/calendar/resultados#d-${today}`);
        expect(screen.getByRole('heading', { name: 'Tu cartera hoy' })).toBeInTheDocument();
    });

    it('hoy: la cartera cacheada declara su hora en su tarjeta, no en la columna de prioridad', async () => {
        // Regresión (revisión del candidato combinado): el dato guardado se
        // declaraba en la fila de prioridad; esa fila ya no existe (el enlace
        // a cartera se duplicaba) y la marca vive solo en la tarjeta de abajo.
        window.localStorage.setItem('gerarai:home-portfolio:u1', JSON.stringify({
            summary: summary([holding('ASTS', { gainPercent: -35 })]),
            fetchedAt: '2026-12-10T21:30:00.000Z',
        }));
        setup({ portfolio: new Error('cartera caída') });
        await renderHome();
        // Sin hechos accionables no hay columna; la marca de guardado
        // vive solo en la tarjeta de cartera.
        expect(screen.queryByTestId('today-priority')).not.toBeInTheDocument();
        const mover = within(cardWithHeading('Tu cartera hoy')).getByRole('link', { name: /Revisar ASTS \(mayor variación desde la compra\)/ });
        expect(mover.textContent).toMatch(/-35,00\s%/);
        expect(within(cardWithHeading('Tu cartera hoy')).getByText(/Guardado de/)).toBeInTheDocument();
    });

    it('hoy: sin ninguna fila (todo falla) no hay columna de prioridad', async () => {
        setup({
            portfolio: new Error('cartera caída'),
            alerts: new Error('alertas caídas'),
            watch: new Error('watchlist caída'),
            opps: new Error('dcf caído'),
            thesis: new Error('tesis caída'),
        });
        await renderHome();
        expect(screen.queryByTestId('today-priority')).not.toBeInTheDocument();
    });

    it('pasos: la acción destacada no se duplica en la lista (auditoría 5)', async () => {
        // Sin nada hecho, la siguiente acción es el paso 1: su enlace debe
        // aparecer UNA sola vez en la tarjeta (en el cuadro destacado), no
        // también en el elemento de la lista.
        setup();
        await renderHome();
        const card = screen.getByText('Primeros pasos').closest('div[class*="rounded"]') as HTMLElement;
        const links = within(card).getAllByRole('link').filter((l) => l.getAttribute('href') === '/watchlist?anadir=1');
        expect(links).toHaveLength(1);
        const firstStep = within(onboardingList()).getByText('Sigue 2 empresas').closest('li')!;
        expect(within(firstStep).queryByRole('link', { name: /Añadir/ })).not.toBeInTheDocument();
    });

    it('pasos: «Sin datos» con reintento visible que vuelve a pedir solo la lectura caída', async () => {
        window.localStorage.setItem('cavaai:last-visit:AAPL', '2026-11-01T10:00:00.000Z');
        setup({ watch: { unavailable: false, total: 2, items: [watch('AAPL')] }, thesis: new Error('tesis caída') });
        await renderHome();
        const card = screen.getByText('Primeros pasos').closest('div[class*="rounded"]') as HTMLElement;
        const retry = within(card).getByRole('button', { name: 'Reintentar' });
        getResearchThesisTickers.mockResolvedValue(['AAPL']);
        fireEvent.click(retry);
        await waitFor(() => expect(getResearchThesisTickers).toHaveBeenCalledTimes(2));
        expect(getPortfolioSummary).toHaveBeenCalledTimes(1);
        expect(getUserAlerts).toHaveBeenCalledTimes(1);
        expect(getHomeWatchlistPreview).toHaveBeenCalledTimes(1);
        await waitFor(() => expect(screen.getByText('Hecho: hay una tesis guardada para AAPL.')).toBeInTheDocument());
    });

    it('pasos: el reintento de tesis muestra pendiente, no admite un segundo clic y no relanza otras lecturas', async () => {
        window.localStorage.setItem('cavaai:last-visit:AAPL', '2026-11-01T10:00:00.000Z');
        setup({ watch: { unavailable: false, total: 2, items: [watch('AAPL')] }, thesis: new Error('tesis caída') });
        await renderHome();
        const card = screen.getByText('Primeros pasos').closest('div[class*="rounded"]') as HTMLElement;
        // Respuesta tardía bajo control del test: la ventana «en vuelo» queda abierta.
        let release: (tickers: string[]) => void = () => {};
        getResearchThesisTickers.mockImplementationOnce(() => new Promise<string[]>((resolve) => { release = resolve; }));
        fireEvent.click(within(card).getByRole('button', { name: 'Reintentar' }));
        // Pendiente: el botón desaparece mientras la lectura está en vuelo.
        await waitFor(() => expect(within(card).queryByRole('button', { name: 'Reintentar' })).not.toBeInTheDocument());
        expect(getResearchThesisTickers).toHaveBeenCalledTimes(2);
        // Aislamiento: las lecturas sanas no se repiten.
        expect(getPortfolioSummary).toHaveBeenCalledTimes(1);
        expect(getUserAlerts).toHaveBeenCalledTimes(1);
        expect(getHomeWatchlistPreview).toHaveBeenCalledTimes(1);
        await act(async () => { release(['AAPL']); });
        await waitFor(() => expect(screen.getByText('Hecho: hay una tesis guardada para AAPL.')).toBeInTheDocument());
    });

    it('pasos: sin lecturas fallidas no hay reintento en la tarjeta', async () => {
        setup({ watch: { unavailable: false, total: 2, items: [watch('AAPL')] }, thesis: [] });
        await renderHome();
        const card = screen.getByText('Primeros pasos').closest('div[class*="rounded"]') as HTMLElement;
        expect(within(card).queryByRole('button', { name: 'Reintentar' })).not.toBeInTheDocument();
    });
});
