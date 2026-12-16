// La página es un server component traducido con getT(); aquí la copia se
// comprueba por clave y parámetros para no congelar textos.
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => undefined }),
    headers: async () => new Headers({ 'accept-language': 'es-ES' }),
}));
import { render, screen } from '@testing-library/react';
import { openInfoTips } from '../calendar/info-tips';
import { beforeEach, describe, expect, it, vi } from 'vitest';

/**
 * /deals/[id]: un id que no es entero positivo ni llega al backend (404), un
 * deal inexistente da 404, y un deal vigente pinta su ficha para principiantes:
 * cuánto gano, qué debe pasar, qué puede salir mal y las fuentes oficiales.
 */
const getPublicDeal = vi.fn();
vi.mock('@/lib/actions/public-deals.actions', () => ({
    getPublicDeal: (id: number) => getPublicDeal(id),
}));
vi.mock('next/navigation', () => ({
    notFound: () => {
        throw new Error('NOT_FOUND');
    },
}));
vi.mock('@/lib/i18n/server', () => ({
    getT: async () => (key: string, params?: Record<string, unknown>) =>
        params ? `${key}:${JSON.stringify(params)}` : key,
    getFormat: async () => ({
        formatPrice: (v: number, c: string) => `${v} ${c}`,
        formatNumber: (v: number) => `${v}`,
        formatPercent: (v: number) => `${v}%`,
        formatDate: (d: string) => d,
        na: 'N/D',
    }),
}));
vi.mock('@/lib/i18n/metadata', () => ({
    i18nPageMetadata: async () => ({}),
}));

import DealPage from '@/app/(root)/deals/[id]/page';

const dealCompleto = {
    id: 7,
    target_name: 'Objetivo SA',
    target_ticker: 'OBJ',
    buyer_name: 'Comprador Corp',
    currency: 'USD',
    announced_on: '2026-11-05',
    outside_date: null,
    expected_close_text: null,
    estimated_close_on: null,
    cash_price: 25,
    pre_announcement_price: 18,
    pre_announcement_source: 'cierre previo',
    status: 'anunciado' as const,
    conditions: [
        { kind: 'accionistas' as const, status: 'pendiente' as const, quote: null },
        { kind: 'financiacion' as const, status: 'no_aplica' as const, quote: null },
    ],
    sources: [
        { form: '8-K', accession: '000-1', url: 'https://sec.gov/doc', filed_on: '2026-11-05', quote: 'oferta de 25 por acción' },
    ],
    current_price: { price: 22, as_of: '2026-12-14', currency: 'USD', source: 'bolsa' },
    math: {
        spread_gross_pct: 13.6,
        spread_annualized_pct: null,
        gain_per_share: 3,
        gain_per_1000: 3000,
        loss_if_broken_pct: -18.2,
        loss_per_1000: -4000,
        implied_probability_pct: null,
    },
};

const dealMinimo = {
    ...dealCompleto,
    target_name: null,
    cash_price: null,
    current_price: null,
    pre_announcement_price: null,
    conditions: [] as never[],
    sources: [] as never[],
    math: {
        spread_gross_pct: null,
        spread_annualized_pct: null,
        gain_per_share: null,
        gain_per_1000: null,
        loss_if_broken_pct: null,
        loss_per_1000: null,
        implied_probability_pct: null,
    },
};

const params = (id: string) => Promise.resolve({ id });

beforeEach(() => {
    getPublicDeal.mockReset();
});

describe('/deals/[id]', () => {
    it('id que no es entero positivo: 404 sin llamar al backend', async () => {
        await expect(DealPage({ params: params('abc') })).rejects.toThrow('NOT_FOUND');
        await expect(DealPage({ params: params('-3') })).rejects.toThrow('NOT_FOUND');
        await expect(DealPage({ params: params('2.5') })).rejects.toThrow('NOT_FOUND');
        expect(getPublicDeal).not.toHaveBeenCalled();
    });

    it('deal inexistente: 404', async () => {
        getPublicDeal.mockResolvedValue({ status: 'not_found' });
        await expect(DealPage({ params: params('7') })).rejects.toThrow('NOT_FOUND');
        expect(getPublicDeal).toHaveBeenCalledWith(7);
    });

    it('deal vigente: cabecera, ganancia, condiciones (financiación no aplica), riesgo y fuentes', async () => {
        getPublicDeal.mockResolvedValue({ status: 'ok', deal: dealCompleto });
        render(await DealPage({ params: params('7') }));
        expect(screen.getByRole('heading', { name: /Objetivo SA \(OBJ\)/ })).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'discover.deals.back' })).toHaveAttribute(
            'href',
            '/deals',
        );
        expect(screen.getByText(/gainExplain/)).toBeInTheDocument();
        expect(screen.getByText(/noAnnualized/)).toBeInTheDocument();
        // La financiación «no aplica» se dice con su frase propia, no con la genérica.
        expect(screen.getByText('discover.deals.financingNo')).toBeInTheDocument();
        expect(screen.getByText(/statusPendiente/)).toBeInTheDocument();
        expect(screen.getByText(/riskBroken/)).toBeInTheDocument();
        expect(screen.getByRole('link', { name: /000-1/ })).toHaveAttribute(
            'href',
            'https://sec.gov/doc',
        );
        expect(screen.getByText('oferta de 25 por acción')).toBeInTheDocument();
        openInfoTips();
        expect(screen.getByText('discover.deals.disclaimer')).toBeInTheDocument();
    });

    it('deal sin precios: sin ganancia inventada y con el riesgo genérico honesto', async () => {
        getPublicDeal.mockResolvedValue({ status: 'ok', deal: dealMinimo });
        render(await DealPage({ params: params('7') }));
        expect(screen.getByRole('heading', { name: /OBJ/ })).toBeInTheDocument();
        expect(screen.getAllByText('discover.deals.noPrice').length).toBeGreaterThan(0);
        expect(screen.getByText('discover.deals.conditionsNone')).toBeInTheDocument();
        expect(screen.getByText('discover.deals.riskNoPre')).toBeInTheDocument();
        expect(screen.queryByText(/gainExplain/)).not.toBeInTheDocument();
    });
});
