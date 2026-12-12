'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';

export type DealCondition = {
    kind: 'accionistas' | 'regulatorio' | 'financiacion' | 'minimo_oferta' | 'otras';
    status: 'pendiente' | 'cumplida' | 'no_aplica' | 'desconocida';
    quote: string | null;
};

export type DealSource = {
    form: string | null;
    accession: string;
    url: string;
    filed_on: string | null;
    quote: string | null;
};

export type PublicDeal = {
    id: number;
    target_name: string | null;
    target_ticker: string | null;
    buyer_name: string | null;
    buyer_ticker: string | null;
    cash_price: number | null;
    currency: string;
    announced_on: string | null;
    outside_date: string | null;
    expected_close_text: string | null;
    estimated_close_on: string | null;
    estimated_close_is_estimate: boolean;
    pre_announcement_price: number | null;
    pre_announcement_source: string | null;
    status: 'anunciado' | 'cerrado' | 'roto';
    completeness: 'completo' | 'incompleto';
    missing: string[];
    conditions: DealCondition[];
    sources: DealSource[];
    current_price: { price: number; as_of: string; currency: string; source: string } | null;
    math: {
        spread_gross_pct: number | null;
        spread_annualized_pct: number | null;
        days_to_estimated_close: number | null;
        gain_per_share: number | null;
        gain_per_1000: number | null;
        loss_if_broken_pct: number | null;
        loss_per_1000: number | null;
        implied_probability_pct: number | null;
    };
    disclaimer?: string;
};

export type PublicDealsResult =
    | { status: 'ok'; deals: PublicDeal[]; incomplete_hidden: boolean; disclaimer: string }
    | { status: 'disabled' | 'unavailable'; deals: [] };

/** GET /api/public-deals: 404 con el flag apagado = sección inexistente. */
export async function getPublicDeals(): Promise<PublicDealsResult> {
    await requireAuthenticatedUser();
    try {
        return await researchRequest<Extract<PublicDealsResult, { status: 'ok' }>>('/api/public-deals');
    } catch {
        return { status: 'disabled', deals: [] };
    }
}

export async function getPublicDeal(id: number): Promise<PublicDeal | null> {
    await requireAuthenticatedUser();
    try {
        return await researchRequest<PublicDeal>(`/api/public-deals/${id}`);
    } catch {
        return null;
    }
}
