import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('next/link', () => ({
    default: ({ prefetch, ...props }: React.ComponentProps<'a'> & { prefetch?: boolean }) =>
        <a {...props} data-prefetch={String(prefetch)} />,
}));
vi.mock('@/components/HomeAttention', () => ({ default: () => <div>Atención aislada</div> }));
vi.mock('@/components/portfolio/PortfolioValueBreakdown', () => ({
    PortfolioValueBreakdown: () => <div>desglose</div>,
}));

const updateHomeLayout = vi.fn();
vi.mock('@/lib/actions/home-layout.actions', () => ({
    updateHomeLayout: (...args: unknown[]) => updateHomeLayout(...args),
}));

const summary = {
    totalValue: 5000, totalCost: 4000, totalGain: 1000, totalGainPercent: 25,
    holdings: [{
        symbol: 'AAA', quantity: 1, avgPrice: 10, currentPrice: 12, valuationHold: null,
        value: 1200, cost: 1000, gain: 200, gainPercent: 20, nativeCurrency: 'USD',
        baseCurrency: 'EUR', fxMissing: false, nativeGain: null, nativeCost: null,
        valueMissing: false, firstBuyDate: null, holdingDays: null, fiscalBucket: null,
    }],
    equityValue: 4000, cash: 1000, dailyChange: null,
};

vi.stubGlobal('fetch', (url: RequestInfo | URL): Promise<Response> => {
    const u = String(url);
    if (u.startsWith('/api/home/portfolio')) return Promise.resolve(Response.json({ data: summary, error: null }));
    if (u.startsWith('/api/home/alerts')) return Promise.resolve(Response.json({ data: { rules: [], triggered: [] }, error: null }));
    if (u.startsWith('/api/home/watchlist')) return Promise.resolve(Response.json({ data: { unavailable: false, total: 0, items: [] }, error: null }));
    if (u.startsWith('/api/home/thesis')) return Promise.resolve(Response.json({ data: { tickers: [] }, error: null }));
    return Promise.resolve(Response.json({ error: 'no encontrada' }, { status: 404 }));
});
vi.mock('@/lib/actions/home-overview.actions', () => ({
    getHomeWatchlistPreview: async () => ({ unavailable: false, total: 0, items: [] }),
    getHomeOpportunities: async () => [],
}));
vi.mock('@/lib/portfolio/holding-signals-fetch', () => ({
    fetchHoldingSignals: async () => ({ fairValues: {}, dca: null }),
}));

import PersonalizedOverview from '@/components/PersonalizedOverview';
import { homePresetLayout, isHomeBlockHalfWidth, parseHomeLayout, serializeHomeLayout } from '@/lib/home/home-layout';

async function renderHome(props: Partial<React.ComponentProps<typeof PersonalizedOverview>> = {}) {
    const view = render(
        <PersonalizedOverview
            userId="u1"
            afterToday={<div>Bloque mercado</div>}
            afterAlerts={<div>Bloque calendario</div>}
            news={<div>Bloque noticias</div>}
            {...props}
        />,
    );
    await screen.findByRole('heading', { name: /Tu cartera hoy/ });
    return view;
}

beforeEach(() => {
    window.localStorage.clear();
    updateHomeLayout.mockReset();
    updateHomeLayout.mockResolvedValue({ ok: true, spec: 'v1:completa:tmpsalcwon:' });
});

describe('Inicio configurable', () => {
    it('por defecto Inicio es enfocado (sin mercado ni noticias) y el panel está cerrado', async () => {
        await renderHome();
        expect(screen.queryByText('Bloque mercado')).not.toBeInTheDocument();
        expect(screen.queryByText('Bloque noticias')).not.toBeInTheDocument();
        expect(screen.queryByRole('heading', { name: 'Personalizar Inicio' })).not.toBeInTheDocument();
        expect(updateHomeLayout).not.toHaveBeenCalled();
    });

    it('la preferencia guardada manda al cargar: vista mínima sin mercado ni noticias', async () => {
        await renderHome({ initialLayout: serializeHomeLayout(homePresetLayout('minima')) });
        expect(screen.queryByText('Bloque mercado')).not.toBeInTheDocument();
        expect(screen.queryByText('Bloque noticias')).not.toBeInTheDocument();
        expect(screen.getByRole('heading', { name: /Alertas/ })).toBeInTheDocument();
    });

    it('ocultar un bloque lo retira al instante y guarda la spec en la cuenta', async () => {
        await renderHome();
        fireEvent.click(screen.getByRole('button', { name: 'Personalizar' }));
        fireEvent.click(screen.getByRole('checkbox', { name: 'Mostrar Noticias' }));
        expect(screen.getByText('Bloque noticias')).toBeInTheDocument();
        await waitFor(() => expect(updateHomeLayout).toHaveBeenCalledTimes(1));
        const spec = updateHomeLayout.mock.calls[0][0] as string;
        expect(parseHomeLayout(spec)?.hidden).not.toContain('news');
        expect(await screen.findByText('Guardado en tu cuenta.')).toBeInTheDocument();
    });

    it('la vista Completa muestra todo, y Restablecer vuelve a la Mínima por defecto', async () => {
        await renderHome();
        fireEvent.click(screen.getByRole('button', { name: 'Personalizar' }));
        fireEvent.click(screen.getByRole('button', { name: 'Completa' }));
        expect(screen.getByText('Bloque mercado')).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Mínima' }));
        expect(screen.queryByText('Bloque mercado')).not.toBeInTheDocument();
        expect(screen.queryByRole('heading', { name: /Watchlist/ })).not.toBeInTheDocument();
        await waitFor(() => expect(updateHomeLayout).toHaveBeenCalled());
        expect(parseHomeLayout(updateHomeLayout.mock.calls.at(-1)?.[0] as string)?.view).toBe('minima');

        fireEvent.click(screen.getByRole('button', { name: 'Restablecer' }));
        expect(screen.queryByText('Bloque mercado')).not.toBeInTheDocument();
        await waitFor(() => expect(updateHomeLayout.mock.calls.length).toBeGreaterThanOrEqual(2));
        expect(parseHomeLayout(updateHomeLayout.mock.calls.at(-1)?.[0] as string)?.view).toBe('minima');
    });

    it('subir un bloque cambia el orden visible y se guarda como personalizada', async () => {
        const { container } = await renderHome();
        fireEvent.click(screen.getByRole('button', { name: 'Personalizar' }));
        fireEvent.click(screen.getByRole('button', { name: 'Subir Tu cartera hoy' }));
        await waitFor(() => expect(updateHomeLayout).toHaveBeenCalledTimes(1));
        const layout = parseHomeLayout(updateHomeLayout.mock.calls[0][0] as string);
        expect(layout?.view).toBe('personalizada');
        expect(layout?.order[0]).toBe('portfolio');
        expect(container.textContent).toContain('Tu cartera hoy');
    });

    it('si el guardado falla se dice y se puede reintentar, sin fingir guardado', async () => {
        updateHomeLayout.mockResolvedValueOnce({ ok: false, message: 'sin conexión' });
        await renderHome();
        fireEvent.click(screen.getByRole('button', { name: 'Personalizar' }));
        fireEvent.click(screen.getByRole('checkbox', { name: 'Mostrar Mercado' }));
        expect(await screen.findByText(/No se pudo guardar/)).toBeInTheDocument();
        expect(screen.queryByText('Guardado en tu cuenta.')).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        expect(await screen.findByText('Guardado en tu cuenta.')).toBeInTheDocument();
        expect(updateHomeLayout).toHaveBeenCalledTimes(2);
    });

    it('serializa las escrituras y conserva la última vista elegida', async () => {
        let finish!: () => void;
        updateHomeLayout.mockImplementationOnce(() => new Promise(resolve => {
            finish = () => resolve({ ok: true });
        }));
        await renderHome();
        fireEvent.click(screen.getByRole('button', { name: 'Personalizar' }));
        fireEvent.click(screen.getByRole('checkbox', { name: 'Mostrar Noticias' }));
        await waitFor(() => expect(updateHomeLayout).toHaveBeenCalledTimes(1));
        fireEvent.click(screen.getByRole('checkbox', { name: 'Mostrar Mercado' }));
        fireEvent.click(screen.getByRole('button', { name: 'Decisiones' }));
        expect(updateHomeLayout).toHaveBeenCalledTimes(1);
        finish();
        await waitFor(() => expect(updateHomeLayout).toHaveBeenCalledTimes(2));
        expect(parseHomeLayout(updateHomeLayout.mock.calls[1][0])?.view).toBe('decisiones');
    });

    it('la media anchura de un bloque se guarda en la cuenta y se puede deshacer', async () => {
        await renderHome();
        fireEvent.click(screen.getByRole('button', { name: 'Personalizar' }));
        fireEvent.click(screen.getByRole('button', { name: 'Media anchura: Tu cartera hoy' }));
        await waitFor(() => expect(updateHomeLayout).toHaveBeenCalledTimes(1));
        const layout = parseHomeLayout(updateHomeLayout.mock.calls[0][0] as string);
        expect(layout && isHomeBlockHalfWidth(layout, 'portfolio')).toBe(true);
        fireEvent.click(screen.getByRole('button', { name: 'Anchura completa: Tu cartera hoy' }));
        await waitFor(() => expect(updateHomeLayout).toHaveBeenCalledTimes(2));
        const back = parseHomeLayout(updateHomeLayout.mock.calls[1][0] as string);
        expect(back && isHomeBlockHalfWidth(back, 'portfolio')).toBe(false);
    });
});
