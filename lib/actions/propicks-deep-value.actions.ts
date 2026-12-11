'use server';

import { researchRequest } from '@/lib/research/client';
import { AppError } from '@/lib/types/errors';

/** Causa del fallo, resuelta del error real: 429 = limite de peticiones,
    resto = servidor/red. La vista la ensena; nunca se inventa un motivo. */
export type PropicksLoadCause = 'rate_limit' | 'server';

function loadCause(error: unknown): PropicksLoadCause {
    if (error instanceof AppError && error.statusCode === 429) return 'rate_limit';
    return 'server';
}

export interface DeepValueItem {
    ticker: string;
    name: string;
    exchange: string;
    currency: string;
    sector: string | null;
    score: number | null;
    price_to_book: number;
    pb_price_date: string | null;
    pb_fiscal_year: number | null;
    dividend_yield: number | null;
    yield_status: string | null;
    desacuerdo_fuentes: boolean;
    yield_extremo_revisar: boolean;
    finnhub_yield_indicated: number | null;
    fuentes: string[];
    metric_as_of: string | null;
    review_reasons?: string[];
}

export interface DeepValueResult {
    estrategia: string;
    rotulo: string;
    resultados: DeepValueItem[];
    pendientes_revision?: DeepValueItem[];
}

/**
 * Cribado deep value (P/B + yield) del backend. Estrategia SEPARADA del
 * embudo de calidad: el rotulo que llega del servidor lo dice en cada carga.
 */
export async function getDeepValue(
    pbMax: number = 1.0,
    yieldMin: number = 0,
): Promise<DeepValueResult | { error: string; cause: PropicksLoadCause }> {
    try {
        return await researchRequest<DeepValueResult>(
            `/api/propicks/deep-value?pb_max=${pbMax}&yield_min=${yieldMin}&limit=50`,
            { fast: true },
        );
    } catch (error) {
        console.error('getDeepValue error:', error);
        return { error: 'No se pudo cargar el cribado deep value.', cause: loadCause(error) };
    }
}
