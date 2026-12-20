'use server';

import { researchRequest } from '@/lib/research/client';

export interface RadarDcaChange {
    status: 'history_pending' | 'not_comparable' | 'not_newer' | 'compared';
    changed: boolean | null;
    from_level?: number;
    to_level?: number;
    since_price_date?: string;
}

export interface RadarDcaQuality {
    passed: boolean;
    reasons: string[];
    policy: string;
    market_cap_usd: number | null;
}

export interface RadarDcaOpportunity {
    ticker: string;
    name: string | null;
    sector: string | null;
    currency: string | null;
    level: number | null;
    level_label: string | null;
    /** "confirmed" | "forming" (mes en curso). */
    status: string | null;
    signal_date: string | null;
    close: number | null;
    price_date: string | null;
    source: string | null;
    price_verified: boolean | null;
    confirmed_level: number | null;
    confirmed_period: string | null;
    /** 4X claro: nivel 4 confirmado y vigente con precio verificado. */
    clear_price_signal: boolean | null;
    /** Caída desde el máximo de cierres mensuales (0-1); discrimina dentro del nivel. */
    drawdown: number | null;
    /** Distancia bajo la media larga (0-1; negativo = sobre la media). */
    sma_gap: number | null;
    change: RadarDcaChange;
    formula_version: string | null;
    /** Fecha del barrido que produjo la fila: la vigencia se muestra, no se adivina. */
    scan_date: string;
    /** Overlay quality-v1 (datos del tenant, calculado en lectura). */
    quality: RadarDcaQuality | null;
    /** Margen de seguridad canónico (V-P)/V, ratio; null = sin valoración usable. */
    margin_of_safety?: number | null;
    margin_as_of?: string | null;
    /** Importe que el reparto del plan sugiere este mes; null = fuera del plan o sin aportación. Nunca 0. */
    suggested_amount?: number | null;
    suggested_currency?: string | null;
    /** Caída >=80 % verificada: extrema, detrás de las ordinarias y sin importe sugerido. */
    extreme_drawdown?: boolean;
}

export interface RadarDcaCoverage {
    universe: number;
    evaluated: number;
    ok: number;
    invalid: number;
    stale: number;
    /** Caída >=95%, o 90-95% sin precio verificado: nunca oportunidad. */
    implausible?: number;
    /** Penny stocks (cierre < 5 en su divisa): excluidas siempre, contadas aparte. */
    penny?: number;
    /** Fecha del último barrido/cierre evaluado: fecha el hueco si todo caducó. */
    latest_scan_date?: string | null;
    latest_price_date?: string | null;
    /** Sin evaluar del universo y señales ya fuera del universo: la partición cuadra. */
    not_evaluated?: number;
    outside_universe?: number;
}

export interface RadarDcaQualitySummary {
    evaluated: number;
    passed: number;
    excluded: number;
    /** Empresas por motivo (una puede caer por varios: puede sumar más que excluded). */
    by_reason: Record<string, number>;
}

export interface RadarDcaFilterCounts {
    current: number;
    after_sector: number | null;
    after_quality: number | null;
    after_outside_tracked: number | null;
    total: number | null;
}

export interface RadarDcaExcluded {
    /** Excluidas por calidad/liquidez; null si ese filtro no se aplicó. */
    quality: number | null;
    /** Filas que llegaron al filtro de calidad (tras buscador/sector): el
        denominador de `quality`, no las vigentes globales. */
    quality_base?: number | null;
    implausible: number;
    penny?: number;
    /** Compatibilidad: ya no hay repliegue; el filtro excluye y se cuenta. */
    quality_fallback?: boolean;
    quality_summary?: RadarDcaQualitySummary | null;
}

export interface RadarDcaResult {
    as_of: string;
    page: number;
    page_size: number;
    total: number;
    has_more: boolean;
    items: RadarDcaOpportunity[];
    counts_by_level: Record<string, number>;
    sectors: string[];
    coverage: RadarDcaCoverage;
    excluded?: RadarDcaExcluded;
    filter_counts?: RadarDcaFilterCounts;
    auto_relaxed_quality_count?: number;
}

export interface RadarDcaQuery {
    page?: number;
    level?: number | null;
    sector?: string | null;
    outsideTracked?: boolean;
    /** Solo oportunidades con calidad clara (quality-v1). */
    qualityClear?: boolean;
    autoRelaxQuality?: boolean;
    /** Buscador por ticker o nombre sobre las vigentes. */
    q?: string | null;
}

/** Radar ProPicks+DCA (nico-v2): oportunidades del barrido acotado. Solo lectura. */
export async function getRadarDcaOpportunities(query: RadarDcaQuery = {}): Promise<RadarDcaResult> {
    const params = new URLSearchParams();
    params.set('page', String(query.page ?? 1));
    if (query.level != null) params.set('level', String(query.level));
    if (query.sector) params.set('sector', query.sector);
    if (query.outsideTracked) params.set('outside_tracked', 'true');
    if (query.qualityClear) params.set('quality', 'clear');
    if (query.qualityClear && query.autoRelaxQuality) params.set('auto_relax_quality', 'true');
    if (query.q?.trim()) params.set('q', query.q.trim());
    return researchRequest<RadarDcaResult>(`/api/propicks/radar/opportunities?${params.toString()}`);
}
