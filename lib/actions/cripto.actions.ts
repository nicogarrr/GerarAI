'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';

export type CriptoSentimentIndicator = {
    id: 'fng_cripto';
    nombre: string;
    unidad: string;
    fuente: 'alternative.me';
    fuente_url: string;
    territorio: string | null;
    /** Día del último valor (YYYY-MM-DD), del timestamp unix que publica la API. */
    actualizado: string | null;
    valor: number | null;
    periodo: string | null;
    periodo_texto: string | null;
    /** Clasificación tal como la publica la API ("Extreme Fear"... en inglés); la UI la traduce. */
    clasificacion: string | null;
    estado: 'ok' | 'desfasado' | 'sin_datos' | 'no_disponible';
    aviso: string | null;
};

export type CriptoSentimentResult = {
    status: 'ok' | 'partial' | 'unavailable';
    indicators: CriptoSentimentIndicator[];
};

/** GET /api/cripto/sentimiento: Fear & Greed Index (alternative.me) con fuente y día. */
export async function getCriptoSentiment(): Promise<CriptoSentimentResult> {
    await requireAuthenticatedUser();
    return researchRequest<CriptoSentimentResult>('/api/cripto/sentimiento');
}
