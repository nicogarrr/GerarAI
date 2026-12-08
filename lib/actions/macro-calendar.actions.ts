'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';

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

/** GET /api/macro-calendar/events: FOMC y publicaciones BLS (fuentes oficiales). */
export async function getMacroEvents(page = 1): Promise<MacroEventsResult> {
    await requireAuthenticatedUser();
    return researchRequest<MacroEventsResult>(
        `/api/macro-calendar/events?page=${page}&page_size=10`,
    );
}

/** GET /api/macro-calendar/8k: 8-K recientes de cartera y watchlist. */
export async function getEightKDigest(page = 1): Promise<EightKDigest> {
    await requireAuthenticatedUser();
    return researchRequest<EightKDigest>(`/api/macro-calendar/8k?page=${page}&page_size=5`);
}

export type EurostatIndicator = {
    id: 'paro_area_euro' | 'pib_area_euro';
    nombre: string;
    unidad: string;
    fuente: 'Eurostat';
    fuente_url: string;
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

/** GET /api/macro-calendar/eurostat: paro y PIB del área euro con fuente y fecha del dato. */
export async function getEurostatIndicators(): Promise<EurostatIndicatorsResult> {
    await requireAuthenticatedUser();
    return researchRequest<EurostatIndicatorsResult>('/api/macro-calendar/eurostat');
}

export type EcbIndicator = {
    id: 'tipo_bce_mro' | 'euribor_3m' | 'bono_aaa_10a';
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

/** GET /api/macro-calendar/ecb: tipo del BCE, Euribor 3M y bono AAA a 10 años con fuente y periodo. */
export async function getEcbIndicators(): Promise<EcbIndicatorsResult> {
    await requireAuthenticatedUser();
    return researchRequest<EcbIndicatorsResult>('/api/macro-calendar/ecb');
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
    return researchRequest<CotIndicatorsResult>('/api/macro-calendar/cot');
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
    indicators: BeaIndicator[];
};

/** GET /api/macro-calendar/bea: PIB de EE. UU. (NIPA) con fuente, periodo y fecha de revisión. */
export async function getBeaIndicators(): Promise<BeaIndicatorsResult> {
    await requireAuthenticatedUser();
    return researchRequest<BeaIndicatorsResult>('/api/macro-calendar/bea');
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
    /** Aviso verbatim exigido por los términos de la API del Census (siempre en inglés). */
    disclaimer: string;
    indicators: CensusIndicator[];
};

/** GET /api/macro-calendar/census: población, ingresos y vivienda de EE. UU. (ACS 1-year). */
export async function getCensusIndicators(): Promise<CensusIndicatorsResult> {
    await requireAuthenticatedUser();
    return researchRequest<CensusIndicatorsResult>('/api/macro-calendar/census');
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
    return researchRequest<TreasuryIndicatorsResult>('/api/macro-calendar/treasury');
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
    return researchRequest<SofrIndicatorsResult>('/api/macro-calendar/sofr');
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
    return researchRequest<WorldBankIndicatorsResult>('/api/macro-calendar/worldbank');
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
    return researchRequest<OecdIndicatorsResult>('/api/macro-calendar/oecd');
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
    return researchRequest<BlsIndicatorsResult>('/api/macro-calendar/bls');
}

export type FngIndicator = {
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
    clasificacion: string | null;
    clasificacion_original: string | null;
    estado: 'ok' | 'desfasado' | 'sin_datos' | 'no_disponible';
    aviso: string | null;
};

export type FngIndicatorsResult = {
    status: 'ok' | 'desfasado' | 'unavailable';
    /** Atribución exigida por Alternative.me, junto al dato. */
    atribucion: string;
    indicators: FngIndicator[];
};

/** GET /api/macro-calendar/fng: índice de miedo y codicia del mercado cripto (Alternative.me). */
export async function getFngIndicators(): Promise<FngIndicatorsResult> {
    await requireAuthenticatedUser();
    return researchRequest<FngIndicatorsResult>('/api/macro-calendar/fng');
}
