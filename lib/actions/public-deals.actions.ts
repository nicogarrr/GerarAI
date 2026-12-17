'use server';

import { z } from 'zod';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';
import { AppError } from '@/lib/types/errors';

const currencyCode = z.string().regex(/^[A-Za-z]{3}$/);
const dateOrNull = z.iso.date().nullable();
const amountOrNull = z.number().nullable();
const currentPrice = z.object({
    price: z.number(), as_of: z.iso.date(), currency: currencyCode, source: z.string(),
}).nullable();

const dealCondition = z.object({
    kind: z.enum(['accionistas', 'regulatorio', 'financiacion', 'minimo_oferta', 'otras']),
    status: z.enum(['pendiente', 'cumplida', 'no_aplica', 'desconocida']),
    quote: z.string().nullable(),
});

const dealSource = z.object({
    form: z.string().nullable(),
    accession: z.string(),
    url: z.string(),
    filed_on: dateOrNull,
    quote: z.string().nullable(),
});

const dealDetail = z.object({
    id: z.int().positive(),
    target_name: z.string().nullable(),
    target_ticker: z.string().nullable(),
    buyer_name: z.string().nullable(),
    buyer_ticker: z.string().nullable(),
    cash_price: amountOrNull,
    currency: currencyCode,
    announced_on: dateOrNull,
    outside_date: dateOrNull,
    expected_close_text: z.string().nullable(),
    estimated_close_on: dateOrNull,
    estimated_close_is_estimate: z.boolean(),
    pre_announcement_price: amountOrNull,
    pre_announcement_source: z.string().nullable(),
    status: z.enum(['anunciado', 'cerrado', 'roto']),
    completeness: z.literal('completo'),
    missing: z.array(z.string()),
    conditions: z.array(dealCondition),
    sources: z.array(dealSource),
    current_price: currentPrice,
    math: z.object({
        spread_gross_pct: amountOrNull,
        spread_annualized_pct: amountOrNull,
        days_to_estimated_close: z.int().nullable(),
        gain_per_share: amountOrNull,
        gain_per_1000: amountOrNull,
        loss_if_broken_pct: amountOrNull,
        loss_per_1000: amountOrNull,
        implied_probability_pct: amountOrNull,
    }),
    disclaimer: z.string().optional(),
}).refine((deal) => Boolean(deal.target_name?.trim() || deal.target_ticker?.trim()));

export type DealCondition = z.infer<typeof dealCondition>;
export type DealSource = z.infer<typeof dealSource>;
export type PublicDeal = z.infer<typeof dealDetail>;

// Proyección de la lista. No le impone los campos del detalle.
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
    current_price: currentPrice,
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
        const payload = dealDetail.safeParse(await researchRequest<unknown>(`/api/public-deals/${id}`));
        return payload.success && payload.data.id === id
            ? { status: 'ok', deal: payload.data }
            : { status: 'unavailable' };
    } catch (error) {
        if (error instanceof AppError && error.code === 'RESEARCH_API_ERROR' && error.statusCode === 404
            && (error.message === 'public_deals_disabled' || error.message === 'deal_not_found')) {
            return { status: 'not_found' };
        }
        return { status: 'unavailable' };
    }
}
