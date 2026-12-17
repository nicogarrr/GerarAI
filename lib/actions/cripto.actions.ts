'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';
import { dedupeByIdentity } from '@/lib/calendar/macro-series';

/**
 * Presupuesto de /cripto: el backend declara su plazo a los 6 s y sirve
 * copia fechada o vacío honesto. Con el presupuesto global (15 s + reintento
 * de timeout = hasta 24 s por sección) la página entera esperaba a la
 * sección más lenta y salía vacía. 8 s sin reintento: el fallo se declara
 * en la sección y el reintento es del usuario, no una segunda ejecución
 * automática sobre un motor ya lento.
 */
const CRIPTO_REQUEST = { timeoutMs: 8_000, retryOnTimeout: false, retryOnRateLimit: false } as const;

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
    const result = await researchRequest<CriptoSentimentResult>('/api/cripto/sentimiento', CRIPTO_REQUEST);
    return {
        ...result,
        indicators: dedupeByIdentity(
            Array.isArray(result.indicators) ? result.indicators : [],
            (item) => item.id ?? '',
        ),
    };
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
    /** Variación de hoy %: último precio vs apertura de hoy de Kraken (INFERIDO). */
    variacion_pct?: number | null;
    variacion_procedencia?: 'OFICIAL' | 'INFERIDO' | 'SIN_DATOS';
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
    /** true cuando Kraken no contestó dentro del plazo y se sirve la copia fechada en `leido`. */
    actualizando?: boolean;
    aviso: string | null;
    items: CriptoMarketItem[];
};

/** GET /api/cripto/mercado: ranking por volumen (Kraken) con contraste de precio (Coinbase). */
export async function getCriptoMarket(): Promise<CriptoMarketResult> {
    await requireAuthenticatedUser();
    const result = await researchRequest<CriptoMarketResult>('/api/cripto/mercado', CRIPTO_REQUEST);
    return {
        ...result,
        // Una fila por moneda: el mismo símbolo dos veces salía con dos
        // precios/rangos y la misma clave de React.
        items: dedupeByIdentity(
            Array.isArray(result.items) ? result.items : [],
            (item) => (item.simbolo ?? '').trim().toUpperCase(),
        ),
    };
}

export type CriptoSenalItem = {
    simbolo: string;
    tipo: string;
    estado: 'vigente' | 'desfasado';
    /** null cuando esta desfasado: nunca se sirve una cifra vieja. */
    valor: string | null;
    umbral: string | null;
    fuente: string;
    ts_dato_utc: string;
    leido_utc: string;
};

export type CriptoSenalesResult = {
    /** 'restricted' cuando el tenant no puede verlo: sin cifras. */
    status?: string;
    senales?: CriptoSenalItem[];
    limite?: number;
    devueltas?: number;
};

/** GET /api/cripto/senales: ultimas senales del escaner (desfasadas sin cifra). */
export async function getCriptoSenales(): Promise<CriptoSenalesResult> {
    await requireAuthenticatedUser();
    const result = await researchRequest<CriptoSenalesResult>('/api/cripto/senales', CRIPTO_REQUEST);
    return {
        ...result,
        senales: dedupeByIdentity(
            Array.isArray(result.senales) ? result.senales : [],
            (item) => (item.simbolo ? `${item.simbolo}|${item.tipo}|${item.ts_dato_utc}` : ''),
        ),
    };
}

export type CriptoInformeTipo = {
    tipo: string;
    cerrados: number;
    pnl_medio_pct: string | null;
    aciertos: number;
    win_rate_pct: string | null;
};

export type CriptoInformeResult = {
    status?: string;
    abiertos?: number;
    cerrados?: number;
    /** null = N/D: sin trades cerrados no hay cifra (o muestra < 30: ver aviso). */
    pnl_total_pct?: string | null;
    pnl_medio_pct?: string | null;
    win_rate_pct?: string | null;
    por_tipo?: CriptoInformeTipo[];
    /** Muestra insuficiente (< 30 cerrados): los rendimientos vienen en null. */
    aviso?: string | null;
};

/** GET /api/cripto/informe: resumen del paper trading (N/D donde no hay datos). */
export async function getCriptoInforme(): Promise<CriptoInformeResult> {
    await requireAuthenticatedUser();
    const result = await researchRequest<CriptoInformeResult>('/api/cripto/informe', CRIPTO_REQUEST);
    return {
        ...result,
        por_tipo: dedupeByIdentity(
            Array.isArray(result.por_tipo) ? result.por_tipo : [],
            (item) => item.tipo ?? '',
        ),
    };
}
