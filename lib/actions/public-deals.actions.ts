'use server';

import { z } from 'zod';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';
import { AppError } from '@/lib/types/errors';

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

// Proyección de la lista. Valida los campos que esta pantalla usa, sin imponer
// su contrato de detalle a la lista ni enviar cifras sin validar al cliente.
const currencyCode = z.string().regex(/^[A-Za-z]{3}$/);
const dealListRow = z.object({
    id: z.int().positive(),
    target_name: z.string().nullable(),
    target_ticker: z.string().nullable(),
    buyer_name: z.string().nullable(),
    cash_price: z.number().nullable(),
    currency: currencyCode,
    announced_on: z.iso.date().nullable(),
    // as_of/source se conservan: sin ellos la lista pintaba el precio actual
    // sin fecha de sesión, a diferencia del detalle que sí lo fecha.
    current_price: z.object({ price: z.number(), as_of: z.iso.date(), currency: currencyCode, source: z.string() }).nullable(),
    math: z.object({
        spread_gross_pct: z.number().nullable(),
        spread_annualized_pct: z.number().nullable(),
    }),
}).refine((row) => Boolean(row.target_name?.trim() || row.target_ticker?.trim()));

const dealsListPayload = z.object({
    status: z.literal('ok'),
    deals: z.array(dealListRow),
    incomplete_hidden: z.boolean(),
    disclaimer: z.string(),
});

export type PublicDealListRow = z.infer<typeof dealListRow>;
export type PublicDealsResult =
    | z.infer<typeof dealsListPayload>
    | { status: 'disabled'; deals: [] }
    | { status: 'unavailable'; deals: [] };

/** Solo el 404 explícito del backend confirma que la función está apagada. */
export async function getPublicDeals(): Promise<PublicDealsResult> {
    await requireAuthenticatedUser();
    try {
        const payload = dealsListPayload.safeParse(await researchRequest<unknown>('/api/public-deals'));
        return payload.success ? payload.data : { status: 'unavailable', deals: [] };
    } catch (error) {
        if (error instanceof AppError && error.code === 'RESEARCH_API_ERROR'
            && error.statusCode === 404 && error.message === 'public_deals_disabled') {
            return { status: 'disabled', deals: [] };
        }
        return { status: 'unavailable', deals: [] };
    }
}

type PublicDealResult =
    | { status: 'ok'; deal: PublicDeal }
    | { status: 'not_found' }
    | { status: 'unavailable' };

export async function getPublicDeal(id: number): Promise<PublicDealResult> {
    await requireAuthenticatedUser();
    try {
        const deal = await researchRequest<PublicDeal | null>(`/api/public-deals/${id}`);
        return deal ? { status: 'ok', deal } : { status: 'unavailable' };
    } catch (error) {
        if (error instanceof AppError && error.code === 'RESEARCH_API_ERROR' && error.statusCode === 404
            && (error.message === 'public_deals_disabled' || error.message === 'deal_not_found')) {
            return { status: 'not_found' };
        }
        return { status: 'unavailable' };
    }
}
