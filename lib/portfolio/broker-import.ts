/**
 * Importación de extractos de bróker (Trade Republic, DEGIRO,
 * MyInvestor/Inversis, XTB, IBKR Activity, Indexa/Finizens, ING, Renta 4
 * Norma 43 y banca española/Self Bank): piezas puras de la vista previa.
 *
 * Los parsers viven en el backend (`broker_import`) y detectan el formato por
 * cabeceras; aquí solo se resume lo que entraría para conciliar antes de
 * confirmar: variación neta de títulos y efecto en caja de las patas. La caja
 * NO es el saldo del extracto (ingresos/retiradas/intereses se omiten con
 * aviso en el backend): la UI lo declara, no lo finge.
 */

export interface BrokerPreviewItem {
    row_number: number;
    ticker: string;
    date: string;
    action: string;
    quantity: number;
    price: number;
    fees: number;
    currency: string;
    notes?: string | null;
    // Nombre del valor e id de operacion del extracto: viajan tal cual al
    // commit (registro de ISIN nuevo e identidad al reimportar).
    name?: string | null;
    external_ref?: string | null;
}

/** Conciliacion calculada por el backend en la vista previa (#8211). */
export interface BrokerReconciliation {
    positions: { ticker: string; currency: string; quantity_delta: number; legs: number }[];
    cash: { currency: string; amount: number }[];
    // Saldo leido del extracto (ancla fechada): no se aplica a la caja.
    statement_cash?: { currency: string; amount: number; as_of: string | null; source: string }[];
    date_from: string | null;
    date_to: string | null;
    legs: number;
    rows_without_leg: number;
    cash_is_statement_balance: boolean;
    note: string;
}

export interface BrokerPreviewIssue {
    row_number: number;
    field: string;
    message: string;
    raw_value?: string | null;
}

export interface BrokerPreview {
    success: boolean;
    total_rows: number;
    valid_rows_count: number;
    invalid_rows_count: number;
    detected_columns: Record<string, string>;
    preview_items: BrokerPreviewItem[];
    errors: BrokerPreviewIssue[];
    warnings: BrokerPreviewIssue[];
    reconciliation?: BrokerReconciliation | null;
}

/** Resultado agregado de la acción, no la respuesta de un lote de la API. */
export type BrokerCommitResult = {
    imported_count: number;
    duplicates_skipped: number;
    message: string;
} & (
    | { success: true; partial?: false; failed_legs?: never }
    // Los lotes confirmados quedan registrados; reintentarlos no duplica.
    | { success: false; partial: true; failed_legs: number }
);

const BROKER_LABELS: Record<string, string> = {
    trade_republic: 'Trade Republic',
    degiro_transactions: 'DEGIRO (Transactions)',
    degiro_account: 'DEGIRO (Account)',
    myinvestor_fondos: 'MyInvestor/Inversis (Funds)',
    myinvestor_movimientos: 'MyInvestor/Inversis (Movements)',
    xtb_cash_operations: 'XTB (Cash Operation History)',
    ibkr_activity_statement: 'Interactive Brokers (Activity Statement)',
    indexa_finizens_transacciones: 'Indexa/Finizens (fund transactions)',
    ing_movimientos: 'ING (account movements)',
    norma43_movimientos: 'Norma 43 (Renta 4 / Spanish banks)',
    banca_es_movimientos: 'Spanish bank (account movements)',
};

/** Nombre legible del formato detectado; null si es el importador genérico. */
export function brokerLabel(detected: Record<string, string>): string | null {
    const broker = detected?.broker;
    return broker ? (BROKER_LABELS[broker] ?? broker) : null;
}

export interface BrokerPositionDelta {
    ticker: string;
    currency: string;
    quantityDelta: number;
    legs: number;
}

export interface BrokerCashDelta {
    currency: string;
    amount: number;
}

export interface BrokerPreviewSummary {
    positions: BrokerPositionDelta[];
    cash: BrokerCashDelta[];
    statementCash: { currency: string; amount: number; asOf: string | null }[];
    dateFrom: string | null;
    dateTo: string | null;
    legs: number;
}

/** Resumen de conciliación de las patas que entrarían (no del saldo). */
export function summarizeBrokerPreview(items: BrokerPreviewItem[]): BrokerPreviewSummary {
    const positions = new Map<string, BrokerPositionDelta>();
    const cash = new Map<string, number>();
    for (const tx of items) {
        const action = tx.action.toLowerCase();
        const currency = tx.currency.toUpperCase();
        let delta: number | null = null;
        if (action === 'buy' || action === 'sell') {
            const key = `${tx.ticker.toUpperCase()}|${currency}`;
            const entry = positions.get(key) ?? {
                ticker: tx.ticker.toUpperCase(), currency, quantityDelta: 0, legs: 0,
            };
            entry.quantityDelta += action === 'buy' ? tx.quantity : -tx.quantity;
            entry.legs += 1;
            positions.set(key, entry);
            delta = action === 'buy'
                ? -(tx.quantity * tx.price + tx.fees)
                : tx.quantity * tx.price - tx.fees;
        } else if (action === 'dividend' || action === 'interest' || action === 'cash_misc') {
            delta = tx.price;
        } else if (action === 'withholding' || action === 'fee') {
            delta = -tx.price;
        }
        if (delta !== null) cash.set(currency, (cash.get(currency) ?? 0) + delta);
    }
    const dates = items.map((tx) => tx.date).sort();
    return {
        positions: [...positions.values()].sort((a, b) => a.ticker.localeCompare(b.ticker)),
        cash: [...cash.entries()]
            .map(([currency, amount]) => ({ currency, amount: Math.round(amount * 100) / 100 }))
            .sort((a, b) => a.currency.localeCompare(b.currency)),
        statementCash: [],
        dateFrom: dates[0] ?? null,
        dateTo: dates[dates.length - 1] ?? null,
        legs: items.length,
    };
}

/** Un solo lote atómico: el commit admite las 20.000 patas de la vista previa.
 * Trocear dejaba operaciones dentro si un lote posterior fallaba. */
export const BROKER_COMMIT_CHUNK = 20_000;

/**
 * Identidad de deduplicación de una pata, como la del backend: con
 * external_ref manda (ref, acción, valor); sin él, la huella económica.
 */
export function brokerLegIdentity(item: BrokerPreviewItem): string {
    const ticker = item.ticker.toUpperCase();
    const action = item.action.toLowerCase();
    return item.external_ref
        ? `ref|${item.external_ref}|${action}|${ticker}`
        : `eco|${ticker}|${item.date}|${action}|${item.quantity}|${item.price}|${item.fees}|${item.currency.toUpperCase()}`;
}

/**
 * Trocea sin partir una racha de patas con la misma identidad: el contador
 * de ocurrencias del backend vive dentro de cada lote, así que dos patas
 * idénticas legítimas separadas por el corte del lote se leerían como
 * «ya importada» la segunda y se perdería en silencio. Una racha mayor que
 * el lote se parte igual (tope duro del backend).
 */
export function chunkBrokerItems<T extends BrokerPreviewItem>(items: T[], size: number = BROKER_COMMIT_CHUNK): T[][] {
    const chunks: T[][] = [];
    let current: T[] = [];
    for (const item of items) {
        if (current.length >= size) {
            const identity = brokerLegIdentity(item);
            let runStart = current.length;
            while (runStart > 0 && brokerLegIdentity(current[runStart - 1]) === identity) runStart -= 1;
            if (runStart > 0 && runStart < current.length) {
                // La racha de idénticas pasa entera al lote siguiente.
                chunks.push(current.slice(0, runStart));
                current = current.slice(runStart);
            } else {
                chunks.push(current);
                current = [];
            }
        }
        current.push(item);
    }
    if (current.length) chunks.push(current);
    return chunks;
}

/**
 * Límite ÚNICO de subida por la UI: 3,5 MB. La server action corta el body
 * en 4 MB (next.config bodySizeLimit, techo de Vercel Hobby ~4,5 MB) y el
 * multipart añade sobrecoste; prometer 10 MB en la UI (el tope del backend
 * para la API directa) hacía que un extracto de 5 MB pasara la validación
 * y muriera en la action con un error opaco. Mismo límite que IBKR.
 */
export const BROKER_MAX_BYTES = 3.5 * 1024 * 1024;
export const BROKER_ACCEPT = '.csv,.xlsx,.xls,.txt,.json';

/** Problema del fichero antes de subirlo, o null si puede subirse. */
export function brokerFileProblem(file: { name: string; size: number }): 'empty' | 'tooBig' | 'extension' | null {
    if (file.size === 0) return 'empty';
    if (file.size > BROKER_MAX_BYTES) return 'tooBig';
    if (!/\.(csv|xlsx|xls|txt|json)$/i.test(file.name)) return 'extension';
    return null;
}

/** Resumen desde la conciliacion del backend: una sola lectura, sin recalcular. */
export function summaryFromReconciliation(rec: BrokerReconciliation): BrokerPreviewSummary {
    return {
        positions: rec.positions.map((pos) => ({
            ticker: pos.ticker, currency: pos.currency,
            quantityDelta: pos.quantity_delta, legs: pos.legs,
        })),
        cash: rec.cash.map((cash) => ({ currency: cash.currency, amount: cash.amount })),
        statementCash: (rec.statement_cash ?? []).map((cash) => ({
            currency: cash.currency, amount: cash.amount, asOf: cash.as_of,
        })),
        dateFrom: rec.date_from,
        dateTo: rec.date_to,
        legs: rec.legs,
    };
}

/**
 * Orden cronologico del commit (compras antes que ventas el mismo dia, como
 * el backend dentro del lote): un extracto en orden inverso (DEGIRO) en
 * orden de fichero confirmaria ventas antes que sus compras.
 */
export function sortBrokerItems<T extends BrokerPreviewItem>(items: T[]): T[] {
    const rank = (action: string) =>
        action === 'buy' || action === 'deposit' ? 0
        : action === 'sell' || action === 'withdrawal' ? 1 : 2;
    return [...items].sort((a, b) =>
        a.date.localeCompare(b.date)
        || rank(a.action.toLowerCase()) - rank(b.action.toLowerCase())
        || a.row_number - b.row_number);
}
