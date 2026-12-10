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

export type CriptoMarketItem = {
    simbolo: string;
    nombre: string;
    /** Posición por volumen USD 24 h en Kraken; null si Kraken no devuelve la moneda. */
    rank: number | null;
    precio_usd: number | null;
    precio_procedencia: 'OFICIAL' | 'INFERIDO' | 'SIN_DATOS';
    /** Volumen base 24 h x VWAP 24 h de Kraken: INFERIDO, no lo publica Kraken. */
    volumen_usd_24h: number | null;
    volumen_procedencia: 'OFICIAL' | 'INFERIDO' | 'SIN_DATOS';
    precio_contraste_usd: number | null;
    divergencia_pct: number | null;
    estado: 'ok' | 'sin_datos';
    aviso: string | null;
};

export type CriptoMarketResult = {
    /** restricted: los términos de las fuentes limitan el mercado a uso personal (tenant de Nico). */
    status: 'ok' | 'partial' | 'unavailable' | 'restricted';
    fuente: 'Kraken';
    fuente_url: string;
    contraste: 'Coinbase Exchange';
    contraste_url: string;
    /** Hora de lectura (ISO, UTC): ninguna de las dos APIs publica la hora del dato. */
    leido: string | null;
    /** true cuando Kraken ha fallado y se sirve la última lectura en caché: la UI lo avisa. */
    fuente_caida: boolean;
    aviso: string | null;
    items: CriptoMarketItem[];
};

/** GET /api/cripto/mercado: ranking por volumen (Kraken) con contraste de precio (Coinbase). */
export async function getCriptoMarket(): Promise<CriptoMarketResult> {
    await requireAuthenticatedUser();
    return researchRequest<CriptoMarketResult>('/api/cripto/mercado');
}
