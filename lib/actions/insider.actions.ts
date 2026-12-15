'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';
import { cachedFetch } from '@/lib/cache/memoryTTL';
import type { OwnershipSignals } from '@/lib/research/ownership-signals';
import type { InsiderSummary } from '@/lib/research/insiders-politicians';

export type InsiderSignal = Record<string, unknown>;

export interface InsiderSignalsResult extends Record<string, unknown> {
    ticker: string;
    cik?: string | null;
    status: string;
    source?: 'persisted' | 'live';
    filings_scanned?: number;
    filings_parsed?: number;
    filings_failed?: number;
    buy_count?: number;
    signals: InsiderSignal[];
    reason?: string;
    filing_errors?: string[];
    /** Fallos de escritura: la lectura live sigue en `signals`; no son fallos de parseo. */
    persist_error_count?: number;
    persist_errors?: string[];
    warnings?: string[];
    notification?: Record<string, unknown>;
}

export interface InsiderSignalsOptions {
    limit?: number;
    notify?: boolean;
}

/** GET /api/insider/signals — señales cluster_buy / c_suite_buy / big_buy (Form 4, SEC EDGAR) */
export async function getInsiderSignals(
    ticker: string,
    options?: InsiderSignalsOptions,
): Promise<InsiderSignalsResult> {
    // Clave de caché con userId: la caché es por proceso de servidor y sin
    // identidad devolvería los datos del usuario que 충전ó primero.
    const { id: userId } = await requireAuthenticatedUser();
    const clean = ticker.trim().toUpperCase();
    const params = new URLSearchParams({ ticker: clean });
    if (options?.limit !== undefined) params.set('limit', String(options.limit));
    if (options?.notify) params.set('notify', 'true');
    const path = `/api/insider/signals?${params.toString()}`;
    if (options?.notify) return researchRequest<InsiderSignalsResult>(path, { fast: true });
    return cachedFetch(
        `insider:user:${userId}:signals:${clean}:${params.get('limit') ?? 'default'}`,
        () => researchRequest<InsiderSignalsResult>(path, { fast: true }),
        15,
    );
}

export interface InsiderFilingTransaction {
    insider?: string | null;
    role?: string | null;
    officer_title?: string | null;
    code?: string | null;
    /** Derivado (opciones) vs acciones; explica tramos M duplicados. */
    is_derivative?: boolean | null;
    /** Titulo del valor en el Form 4 (RSU, PSU, opcion...): distingue concesiones del mismo tamano. */
    security_title?: string | null;
    /** Operacion declarada bajo plan 10b5-1 (checkbox o nota al pie del Form 4). */
    rule_10b5_1?: boolean | null;
    shares?: number | null;
    price?: number | null;
    /** Deuda derivada (nota convertible): shares es el principal y value el importe agregado pagado, sin precio por acción. */
    aggregate_principal?: boolean;
    conversion_price?: number | null;
    underlying_shares?: number | null;
    underlying_title?: string | null;
    monetary_verification?: 'unverified' | 'inconsistent';
    /** Divisa declarada de la operacion (USD en SEC, GBP en PDMR UK). */
    currency?: string | null;
    value?: number | null;
    tx_date?: string | null;
    source_url?: string | null;
}

export interface InsiderFilingEntry {
    accession_number: string;
    form: string;
    is_amendment: boolean;
    filing_date?: string | null;
    report_date?: string | null;
    source_url?: string | null;
    transaction_count: number;
    transactions: InsiderFilingTransaction[];
}

export interface InsiderFilingsResult {
    ticker: string;
    status: string;
    reason?: string;
    count: number;
    /** Total persistido del ticker; `count` son los de esta página. */
    total?: number;
    filings: InsiderFilingEntry[];
    /**
     * Causa real cuando está vacío: true = emisor privado extranjero (FPI,
     * derivado de sus formularios SEC guardados: 20-F/40-F/6-K sin 10-K/10-Q,
     * exento de Form 4); false = presenta 10-K/10-Q; null = se desconoce.
     */
    foreign_issuer?: boolean | null;
}

/** GET /api/insider/filings — filings Form 4/4-A persistidos (lectura durable). */
export async function getInsiderFilings(
    ticker: string,
    limit = 20,
): Promise<InsiderFilingsResult> {
    const { id: userId } = await requireAuthenticatedUser();
    const clean = ticker.trim().toUpperCase();
    const params = new URLSearchParams({ ticker: clean, limit: String(limit) });
    return cachedFetch(
        `insider:user:${userId}:filings:${clean}:${limit}`,
        () => researchRequest<InsiderFilingsResult>(`/api/insider/filings?${params.toString()}`, { fast: true }),
        30,
    );
}

/** Página siguiente de filings persistidos (botón «Cargar más»); sin caché. */
export async function loadMoreInsiderFilings(
    ticker: string,
    offset: number,
    limit = 20,
): Promise<InsiderFilingsResult> {
    await requireAuthenticatedUser();
    const clean = ticker.trim().toUpperCase();
    const safeOffset = Math.max(0, Math.floor(Number(offset) || 0));
    const safeLimit = Math.min(50, Math.max(1, Math.floor(Number(limit) || 20)));
    const params = new URLSearchParams({
        ticker: clean,
        limit: String(safeLimit),
        offset: String(safeOffset),
    });
    return researchRequest<InsiderFilingsResult>(`/api/insider/filings?${params.toString()}`, { fast: true });
}

export interface InsiderFeedTransaction {
    ticker: string;
    issuer_name?: string | null;
    insider?: string | null;
    role?: string | null;
    officer_title?: string | null;
    side?: 'compra' | 'venta' | null;
    shares?: number | null;
    price?: number | null;
    /** Deuda derivada (nota convertible): shares es el principal y value el importe agregado pagado, sin precio por acción. */
    aggregate_principal?: boolean;
    conversion_price?: number | null;
    underlying_shares?: number | null;
    underlying_title?: string | null;
    monetary_verification?: 'unverified' | 'inconsistent';
    /** Divisa declarada (USD en SEC, GBP en PDMR UK); nunca se asume. */
    currency?: string | null;
    /** Formulario origen: "4"/"4/A" (SEC), "PDMR" (UK) o "CA-INSIDER" (Canada, Yahoo no oficial). */
    form?: string | null;
    value?: number | null;
    date?: string | null;
    /** Tramos Form 4 agregados en esta fila (mismo filing + insider + codigo). */
    tranches?: number;
    /** Plan 10b5-1 declarado en todos los tramos de la fila. */
    rule_10b5_1?: boolean;
    accession_number: string;
    source_url?: string | null;
}

export interface InsiderFeedSignal {
    ticker: string;
    /** Nombre de la empresa emisora (Form 4); la fila lo pinta junto al ticker. */
    issuer_name?: string | null;
    insider?: string | null;
    role?: string | null;
    officer_title?: string | null;
    value?: number | null;
    date?: string | null;
    accession_number?: string;
    tx_line?: number;
    insider_count?: number;
    /** null when any purchase amount is unknown; never a partial sum presented as complete. */
    total_value?: number | null;
    known_total_value?: number | null;
    window_value_missing?: number;
    window_start?: string;
    /** Última compra de la ventana del cluster (= date). */
    window_end?: string;
}

export interface InsiderFeedResult {
    status: string;
    days: number;
    side: string;
    count: number;
    totals: {
        buy_count: number;
        buy_value: number | null;
        buy_known_value?: number;
        buy_value_missing?: number;
        sell_count: number;
        sell_value: number | null;
        sell_known_value?: number;
        sell_value_missing?: number;
        filings_total: number;
        filings_with_transactions: number;
        filings_pending: number;
        /** Copias de la misma operación retiradas antes de sumar (totales = filas deduplicadas). */
        duplicates_removed?: number;
        /** Señales totales antes de capar las listas visibles (10/20/10). */
        clusters_count?: number;
        c_suite_buys_count?: number;
        big_buys_count?: number;
    };
    /** Frescura del motor sobre toda la ventana deduplicada (sin filtro ni límite). */
    as_of?: string;
    latest_transaction_date?: string | null;
    latest_filing_date?: string | null;
    /** Operaciones con fecha futura excluidas del feed (se declaran, no se suman). */
    excluded_future_rows?: number;
    clusters: InsiderFeedSignal[];
    c_suite_buys: InsiderFeedSignal[];
    /** Compras codigo P de mas de $1M (detectadas, no siempre presentes). */
    big_buys?: InsiderFeedSignal[];
    transactions: InsiderFeedTransaction[];
}

/** GET /api/insider/feed — operaciones insider persistidas de todos los emisores. */
export async function getInsiderFeed(side: string, days: number): Promise<InsiderFeedResult> {
    const { id: userId } = await requireAuthenticatedUser();
    const params = new URLSearchParams({ side, days: String(days), limit: '100' });
    return cachedFetch(
        `insider:user:${userId}:feed:${side}:${days}`,
        () => researchRequest<InsiderFeedResult>(`/api/insider/feed?${params.toString()}`, { fast: true }),
        60,
    );
}

export interface InsiderOperationsSide {
    trades: number;
    shares: number;
    value: number;
    /** Importe/acciones solo de filas con AMBOS datos; null si hay filas sin importe (declarado). */
    avg_price: number | null;
    /** Acciones de filas sin importe: no entran al precio medio. */
    shares_without_value: number;
    rows_without_value: number;
    /** Filas sin acciones: tampoco entran al precio medio (lo manda el motor). */
    rows_without_shares?: number;
}

export interface InsiderOperationsInsider {
    insider: string | null;
    role: string | null;
    officer_title: string | null;
    buy: InsiderOperationsSide;
    sell: InsiderOperationsSide;
    last_tx: string | null;
}

export interface InsiderOperationsCompany {
    ticker: string;
    company: string;
    origin: 'cartera' | 'watchlist';
    period: { from: string | null; to: string | null };
    filings: number;
    /** Enmiendas 4/A del periodo: el original sustituido no se puede enlazar (amends_accession sin poblar). */
    amended_filings: number;
    totals: { buy: InsiderOperationsSide; sell: InsiderOperationsSide };
    insiders: InsiderOperationsInsider[];
    excluded_codes: number;
    excluded_derivative: number;
    rows_without_date: number;
    /** Copias de la misma operación retiradas antes de agregar. */
    duplicates_removed?: number;
}

export interface InsiderOperationsResult {
    status: 'ok' | 'unavailable';
    reason?: string;
    days: number;
    as_of?: string;
    note?: string;
    /** Operaciones con fecha futura excluidas del agregado (se declaran, no se suman). */
    excluded_future_rows?: number;
    companies: InsiderOperationsCompany[];
    companies_without_data: string[];
}

/** GET /api/insider/operations — agregado P/S por empresa (cartera + watchlist), Form 4 persistidos. */
export async function getInsiderOperations(days = 365): Promise<InsiderOperationsResult> {
    const { id: userId } = await requireAuthenticatedUser();
    return cachedFetch(
        `insider:user:${userId}:operations:${days}`,
        () => researchRequest<InsiderOperationsResult>(`/api/insider/operations?days=${days}`, { fast: true }),
        60,
    );
}

/** GET /api/insider/ownership-signals — insiders (Form 4, 180 días) + fondos 13F del ticker (lo que lee la tesis). */
export async function getOwnershipSignals(ticker: string): Promise<OwnershipSignals> {
    const { id: userId } = await requireAuthenticatedUser();
    const clean = ticker.trim().toUpperCase();
    const params = new URLSearchParams({ ticker: clean });
    return cachedFetch(
        `insider:user:${userId}:ownership:${clean}`,
        () => researchRequest<OwnershipSignals>(`/api/insider/ownership-signals?${params.toString()}`, { fast: true }),
        60,
    );
}

/** GET /api/insider/summary — insiders del ticker con agregados deterministas (Form 4/5). */
export async function getInsiderSummary(ticker: string): Promise<InsiderSummary> {
    const { id: userId } = await requireAuthenticatedUser();
    const clean = ticker.trim().toUpperCase();
    const params = new URLSearchParams({ ticker: clean });
    return cachedFetch(
        `insider:user:${userId}:summary:pdmr-money-v2:${clean}`,
        () => researchRequest<InsiderSummary>(`/api/insider/summary?${params.toString()}`, { fast: true }),
        60,
    );
}
