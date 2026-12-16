'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';
import { dedupeByIdentity, dedupeMacroSeries, type MacroSeriesLike } from '@/lib/calendar/macro-series';

/**
 * Presupuesto de /macro-calendar: sin él cada lectura heredaba el global
 * (15 s + reintento de timeout = hasta 24 s) y la página entera esperaba
 * a la agenda/8-K, con 14 secciones de indicadores detrás. El backend
 * acota la recarga de eventos a 6 s y sirve copia fechada o vacío
 * declarado; los indicadores en frío siguen en segundo plano poblando
 * su caché. 8 s sin reintento, como /cripto: el fallo se declara en la
 * sección y reintenta el usuario, no una segunda ejecución automática.
 */
const MACRO_REQUEST = { timeoutMs: 8_000, retryOnTimeout: false } as const;

export type MacroEvent = {
    kind: string;
    date: string;
    start_date: string;
    time_et: string | null;
    title: string;
    detail: string | null;
    source: string;
    source_url: string;
    label: 'OFICIAL';
};

export type MacroSource = {
    name: string;
    url: string;
    status: 'ready' | 'partial' | 'unavailable';
    fetched_at: string;
    /** true si se sirve la copia guardada vencida (fetched_at es su fecha). */
    stale?: boolean;
    covered_until: string | null;
};

export type MacroEventsResult = {
    status: 'ready' | 'partial' | 'unavailable';
    from: string;
    to: string;
    total: number;
    page: number;
    page_size: number;
    events: MacroEvent[];
    sources: MacroSource[];
};

export type EightKItem = {
    code: string;
    title: string;
    official_title: string | null;
    excerpts: { text: string; chunk_id: number }[];
};

export type EightKEntry = {
    document_id: number;
    ticker: string;
    company: string;
    filed_at: string | null;
    source: 'SEC';
    source_url: string;
    label: 'OFICIAL';
    matching: string[];
    status: 'ready' | 'insufficient_data';
    reason?: string;
    items: EightKItem[];
};

export type EightKDigest = {
    status: 'ready' | 'insufficient_data';
    reason: string | null;
    page: number;
    page_size: number;
    total: number;
    scanned: number;
    items: EightKEntry[];
};

/** Una fila por serie visible desde el origen (auditoría 5ab72dc7): sin
 *  esto, las secciones sin dedup propio pintaban la misma serie dos
 *  veces con cifras incompatibles y repetían su nombre en los avisos. */
async function indicatorRequest<T extends { indicators: MacroSeriesLike[] }>(path: string): Promise<T> {
    const result = await researchRequest<T>(path, MACRO_REQUEST);
    return {
        ...result,
        indicators: dedupeMacroSeries(Array.isArray(result.indicators) ? result.indicators : []),
    };
}

/** GET /api/macro-calendar/events: FOMC y publicaciones BLS (fuentes oficiales). */
export async function getMacroEvents(page = 1): Promise<MacroEventsResult> {
    await requireAuthenticatedUser();
    return researchRequest<MacroEventsResult>(
        `/api/macro-calendar/events?page=${page}&page_size=10`,
        MACRO_REQUEST,
    );
}

/** GET /api/macro-calendar/8k: 8-K recientes de cartera y watchlist. */
export async function getEightKDigest(page = 1): Promise<EightKDigest> {
    await requireAuthenticatedUser();
    return researchRequest<EightKDigest>(`/api/macro-calendar/8k?page=${page}&page_size=5`, MACRO_REQUEST);
}

export type EurostatIndicator = {
    id: 'paro_area_euro' | 'paro_espana' | 'pib_area_euro' | 'pib_espana';
    nombre: string;
    unidad: string;
    fuente: 'Eurostat';
    fuente_url: string;
    /** Procedencia Eurostat: dataset y geo exactos de la serie. */
    dataset: string;
    geo: string;
    territorio: string | null;
    /** Fecha (YYYY-MM-DD) de la última actualización del dataset en Eurostat. */
    actualizado: string | null;
    valor: number | null;
    /** "2026-10" (mensual) o "2026-Q3" (trimestral), tal como lo publica Eurostat. */
    periodo: string | null;
    periodo_texto: string | null;
    estado: 'ok' | 'desfasado' | 'sin_datos' | 'no_disponible';
    aviso: string | null;
};

export type EurostatIndicatorsResult = {
    status: 'ok' | 'partial' | 'unavailable';
    indicators: EurostatIndicator[];
};

/** GET /api/macro-calendar/eurostat: paro y PIB del área euro y de España, con fuente y fecha del dato. */
export async function getEurostatIndicators(): Promise<EurostatIndicatorsResult> {
    await requireAuthenticatedUser();
    return indicatorRequest<EurostatIndicatorsResult>('/api/macro-calendar/eurostat');
}

export type EcbIndicator = {
    id: 'tipo_bce_dfr' | 'tipo_bce_mro' | 'euribor_3m' | 'bono_aaa_10a';
    nombre: string;
    unidad: string;
    fuente: 'BCE';
    fuente_url: string;
    /** diaria y mensual envejecen; cambio es una serie que solo registra la fecha de cada cambio. */
    tipo: 'diaria' | 'mensual' | 'cambio';
    valor: number | null;
    /** "2026-12-04" (diaria o fecha del cambio) o "2026-11" (mensual). */
    periodo: string | null;
    estado: 'ok' | 'desfasado' | 'sin_datos' | 'no_disponible';
    aviso: string | null;
};

export type EcbIndicatorsResult = {
    status: 'ok' | 'partial' | 'unavailable';
    indicators: EcbIndicator[];
};

/** GET /api/macro-calendar/ecb: tipos del BCE (depósito y MRO), Euribor 3M y bono AAA a 10 años con fuente y periodo. */
export async function getEcbIndicators(): Promise<EcbIndicatorsResult> {
    await requireAuthenticatedUser();
    return indicatorRequest<EcbIndicatorsResult>('/api/macro-calendar/ecb');
}

export type CotIndicator = {
    id: 'sp500' | 'nasdaq100' | 'bono_usa_10a' | 'oro' | 'petroleo_wti' | 'euro_dolar';
    nombre: string;
    unidad: string;
    fuente: 'CFTC';
    fuente_url: string;
    /** Bolsa del contrato, tal como la publica la CFTC (en inglés). */
    territorio: string | null;
    actualizado: string | null;
    /** Neta no comercial (largos menos cortos), en contratos; null si la CFTC no publica ambos. */
    valor: number | null;
    /** Fecha del informe (martes), "2026-12-01". */
    periodo: string | null;
    periodo_texto: string | null;
    largos: number | null;
    cortos: number | null;
    interes_abierto: number | null;
    /** Diferencia de la neta con el informe anterior; null si falta alguno de los dos. */
    variacion_semanal: number | null;
    estado: 'ok' | 'desfasado' | 'sin_datos' | 'no_disponible';
    aviso: string | null;
};

export type CotIndicatorsResult = {
    status: 'ok' | 'partial' | 'unavailable';
    indicators: CotIndicator[];
};

/** GET /api/macro-calendar/cot: posicionamiento no comercial en futuros (CFTC COT). */
export async function getCotIndicators(): Promise<CotIndicatorsResult> {
    await requireAuthenticatedUser();
    return indicatorRequest<CotIndicatorsResult>('/api/macro-calendar/cot');
}

export type BeaIndicator = {
    id: 'pib_usa_var' | 'pib_usa_nivel';
    nombre: string;
    unidad: string;
    fuente: 'BEA';
    fuente_url: string;
    territorio: string | null;
    /** Fecha (YYYY-MM-DD) de la última revisión oficial de la tabla NIPA. */
    actualizado: string | null;
    valor: number | null;
    /** "2026-Q3" (trimestral), normalizado del "2026Q3" que publica la BEA. */
    periodo: string | null;
    periodo_texto: string | null;
    estado: 'ok' | 'desfasado' | 'sin_datos' | 'no_disponible';
    aviso: string | null;
};

export type BeaIndicatorsResult = {
    status: 'ok' | 'partial' | 'unavailable';
    reason_code?: string;
    indicators: BeaIndicator[];
};

/** GET /api/macro-calendar/bea: PIB de EE. UU. (NIPA) con fuente, periodo y fecha de revisión. */
export async function getBeaIndicators(): Promise<BeaIndicatorsResult> {
    await requireAuthenticatedUser();
    return indicatorRequest<BeaIndicatorsResult>('/api/macro-calendar/bea');
}

export type CensusIndicator = {
    id: 'poblacion_usa' | 'ingreso_mediano_hogar_usa' | 'valor_mediano_vivienda_usa';
    nombre: string;
    unidad: string;
    fuente: 'US Census Bureau';
    fuente_url: string;
    territorio: string | null;
    /** Fecha (YYYY-MM-DD) de modificación del dataset según el catálogo de la API. */
    actualizado: string | null;
    valor: number | null;
    /** Año de la estimación ACS 1-year, p. ej. "2025". */
    periodo: string | null;
    periodo_texto: string | null;
    estado: 'ok' | 'desfasado' | 'sin_datos' | 'no_disponible';
    aviso: string | null;
};

export type CensusIndicatorsResult = {
    status: 'ok' | 'partial' | 'unavailable';
    reason_code?: string;
    /** Aviso verbatim exigido por los términos de la API del Census (siempre en inglés). */
    disclaimer: string;
    indicators: CensusIndicator[];
};

/** GET /api/macro-calendar/census: población, ingresos y vivienda de EE. UU. (ACS 1-year). */
export async function getCensusIndicators(): Promise<CensusIndicatorsResult> {
    await requireAuthenticatedUser();
    return indicatorRequest<CensusIndicatorsResult>('/api/macro-calendar/census');
}

export type TreasuryIndicator = {
    id: 'treasury_3m' | 'treasury_2y' | 'treasury_10y' | 'treasury_30y';
    nombre: string;
    unidad: string;
    fuente: 'US Department of the Treasury';
    fuente_url: string;
    territorio: string | null;
    /** Fecha (YYYY-MM-DD) de la curva publicada. */
    actualizado: string | null;
    valor: number | null;
    /** Fecha (YYYY-MM-DD) de la curva publicada. */
    periodo: string | null;
    periodo_texto: string | null;
    estado: 'ok' | 'desfasado' | 'sin_datos' | 'no_disponible';
    aviso: string | null;
};

export type TreasuryIndicatorsResult = {
    status: 'ok' | 'partial' | 'unavailable';
    indicators: TreasuryIndicator[];
};

/** GET /api/macro-calendar/treasury: curva de tipos del Tesoro de EE. UU. (3M, 2Y, 10Y, 30Y). */
export async function getTreasuryIndicators(): Promise<TreasuryIndicatorsResult> {
    await requireAuthenticatedUser();
    return indicatorRequest<TreasuryIndicatorsResult>('/api/macro-calendar/treasury');
}

export type SofrIndicator = {
    id: 'sofr' | 'sofr_media_30' | 'sofr_media_90' | 'sofr_media_180';
    nombre: string;
    unidad: string;
    fuente: 'Federal Reserve Bank of New York';
    fuente_url: string;
    territorio: string | null;
    actualizado: string | null;
    valor: number | null;
    periodo: string | null;
    periodo_texto: string | null;
    estado: 'ok' | 'desfasado' | 'sin_datos' | 'no_disponible';
    aviso: string | null;
};

export type SofrIndicatorsResult = {
    status: 'ok' | 'partial' | 'desfasado' | 'unavailable';
    /** Aviso específico de Reference Rates, verbatim de los términos del NY Fed (siempre en inglés, sin año). */
    atribucion: string;
    /** Aviso de DTCC Solutions sobre los datos SOFR, verbatim (siempre en inglés). */
    aviso_dtcc: string;
    indicators: SofrIndicator[];
};

/** GET /api/macro-calendar/sofr: SOFR y medias SOFR (30/90/180 días) del NY Fed. */
export async function getSofrIndicators(): Promise<SofrIndicatorsResult> {
    await requireAuthenticatedUser();
    return indicatorRequest<SofrIndicatorsResult>('/api/macro-calendar/sofr');
}

export type WorldBankIndicator = {
    id: string;
    nombre: string;
    unidad: string;
    fuente: string;
    fuente_url: string;
    territorio: string | null;
    actualizado: string | null;
    valor: number | null;
    periodo: string | null;
    periodo_texto: string | null;
    estado: 'ok' | 'desfasado' | 'sin_datos' | 'no_disponible';
    aviso: string | null;
};

export type WorldBankIndicatorsResult = {
    status: 'ok' | 'partial' | 'desfasado' | 'unavailable';
    /** Atribución exigida por CC BY 4.0 (crédito, licencia, aviso de cambios). */
    atribucion: string;
    indicators: WorldBankIndicator[];
};

/** GET /api/macro-calendar/worldbank: indicadores macro por país del Banco Mundial (WDI). */
export async function getWorldBankIndicators(): Promise<WorldBankIndicatorsResult> {
    await requireAuthenticatedUser();
    return indicatorRequest<WorldBankIndicatorsResult>('/api/macro-calendar/worldbank');
}

export type OecdIndicator = {
    id: string;
    nombre: string;
    unidad: string;
    fuente: string;
    fuente_url: string;
    territorio: string | null;
    actualizado: string | null;
    valor: number | null;
    periodo: string | null;
    periodo_texto: string | null;
    estado: 'ok' | 'desfasado' | 'sin_datos' | 'no_disponible';
    aviso: string | null;
};

export type OecdIndicatorsResult = {
    status: 'ok' | 'partial' | 'desfasado' | 'unavailable';
    /** Cita exigida por los términos de la OCDE: OECD (año), dataset, fuente, fecha de consulta. */
    atribucion: string;
    indicators: OecdIndicator[];
};

/** GET /api/macro-calendar/oecd: tasa de paro armonizada de la OCDE. */
export async function getOecdIndicators(): Promise<OecdIndicatorsResult> {
    await requireAuthenticatedUser();
    return indicatorRequest<OecdIndicatorsResult>('/api/macro-calendar/oecd');
}

export type BlsIndicator = {
    id: string;
    nombre: string;
    unidad: string;
    fuente: string;
    fuente_url: string;
    territorio: string | null;
    actualizado: string | null;
    valor: number | null;
    periodo: string | null;
    periodo_texto: string | null;
    estado: 'ok' | 'desfasado' | 'sin_datos' | 'no_disponible';
    aviso: string | null;
};

export type BlsIndicatorsResult = {
    status: 'ok' | 'partial' | 'desfasado' | 'unavailable';
    /** Fecha de consulta y descargo exigidos por los términos del BLS. */
    atribucion: string;
    indicators: BlsIndicator[];
};

/** GET /api/macro-calendar/bls: paro, empleo no agrícola e índice CPI de EE. UU. (BLS). */
export async function getBlsIndicators(): Promise<BlsIndicatorsResult> {
    await requireAuthenticatedUser();
    return indicatorRequest<BlsIndicatorsResult>('/api/macro-calendar/bls');
}

export type FedLiquidityIndicator = {
    id: 'fed_activos_totales' | 'fed_tga' | 'fed_reverse_repo' | 'fed_liquidez_neta';
    nombre: string;
    unidad: string;
    fuente: string;
    fuente_url: string;
    territorio: string | null;
    actualizado: string | null;
    valor: number | null;
    periodo: string | null;
    periodo_texto: string | null;
    estado: 'ok' | 'desfasado' | 'sin_datos' | 'no_disponible';
    aviso: string | null;
    /** Solo en la liquidez neta: formula del calculo de GerarAI. */
    formula?: string;
    nota?: string;
};

export type FedLiquidityResult = {
    status: 'ok' | 'desfasado' | 'unavailable';
    /** Fuente exigida por los terminos de la Fed (H.4.1). */
    atribucion: string;
    url_publicacion?: string;
    indicators: FedLiquidityIndicator[];
};

/** GET /api/macro-calendar/fed-liquidity: liquidez neta de la Fed (H.4.1). */
export async function getFedLiquidityIndicators(): Promise<FedLiquidityResult> {
    await requireAuthenticatedUser();
    return indicatorRequest<FedLiquidityResult>('/api/macro-calendar/fed-liquidity');
}

export type SofrIorbResult = {
    status: 'ok' | 'desfasado' | 'unavailable';
    periodo: string | null;
    /** Porcentajes como texto (Decimal del backend): nunca se recalculan en cliente. */
    sofr_pct: string | null;
    iorb_pct: string | null;
    /** Diferencial SOFR menos IORB, en puntos basicos, misma fecha observada. */
    diferencial_pb: string | null;
    aviso: string | null;
    fuente_sofr: string;
    fuente_sofr_url: string;
    fuente_iorb: string;
    fuente_iorb_url: string;
    nota: string;
    /** Aviso del NY Fed, verbatim en ingles (terminos de Reference Rates). */
    atribucion: string;
    /** Aviso de DTCC Solutions, verbatim en ingles. */
    aviso_dtcc: string;
};

/** GET /api/macro-calendar/sofr-iorb: diferencial SOFR menos IORB (puntos basicos). */
export async function getSofrIorbIndicators(): Promise<SofrIorbResult> {
    await requireAuthenticatedUser();
    return researchRequest<SofrIorbResult>('/api/macro-calendar/sofr-iorb', MACRO_REQUEST);
}

export type CpiEffectsTable = {
    tabla: 6 | 7;
    horizonte_meses: number;
    ajuste_estacional: boolean;
    fuente_url: string;
    unidad: string;
    status: 'ok' | 'partial' | 'unavailable';
    /** Efectos en puntos porcentuales por categoria (food, energy, core, shelter). */
    efectos_pp: Record<string, string | null>;
    aviso: string | null;
};

export type CpiEffectsResult = {
    fuente: string;
    fuente_url: string;
    /** Atribucion exigida por los terminos del BLS (tablas oficiales 6 y 7). */
    atribucion: string;
    nota: string;
    status: 'ok' | 'partial' | 'desfasado' | 'unavailable';
    periodo: string | null;
    /** Antigüedad independiente de la cobertura de las tablas. */
    stale?: boolean | null;
    periodo_texto?: string | null;
    tables: CpiEffectsTable[];
    aviso: string | null;
};

/** GET /api/macro-calendar/cpi-effects: efectos oficiales del CPI-U (tablas 6 y 7 del BLS). */
export async function getCpiEffectsIndicators(): Promise<CpiEffectsResult> {
    await requireAuthenticatedUser();
    const result = await researchRequest<CpiEffectsResult>('/api/macro-calendar/cpi-effects', MACRO_REQUEST);
    return {
        ...result,
        tables: dedupeByIdentity(Array.isArray(result.tables) ? result.tables : [], (table) => String(table.tabla)),
    };
}

export type TreasuryAuction = {
    cusip: string;
    tipo: string;
    plazo: string;
    fecha_subasta: string;
    tipo_tasa: string;
    tasa_porcentaje: string | null;
    bid_to_cover: string | null;
    importe_ofertado_usd: string | null;
};

export type TreasuryAuctionsResult = {
    fuente: string;
    fuente_url: string;
    ventana_dias: number;
    zona_fecha: string;
    status: 'ok' | 'sin_datos' | 'unavailable';
    aviso: string | null;
    auctions: TreasuryAuction[];
};

/** GET /api/macro-calendar/treasury-auctions: subastas finalizadas del Tesoro (ultima semana). */
export async function getTreasuryAuctionsIndicators(): Promise<TreasuryAuctionsResult> {
    await requireAuthenticatedUser();
    const result = await researchRequest<TreasuryAuctionsResult>('/api/macro-calendar/treasury-auctions', MACRO_REQUEST);
    return {
        ...result,
        auctions: dedupeByIdentity(
            Array.isArray(result.auctions) ? result.auctions : [],
            (auction) => `${auction.fecha_subasta}:${auction.cusip}`,
        ),
    };
}
