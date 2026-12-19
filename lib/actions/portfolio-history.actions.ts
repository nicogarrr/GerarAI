'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';
import { AuthorizationError } from '@/lib/types/errors';

/**
 * Historial único de cartera (Movimientos): una sola lista servida y
 * paginada por el backend —compras, ventas, aportaciones y retiradas
 * mezcladas por fecha—, nunca dos listas fusionadas en el cliente.
 * Contrato: GET /api/portfolio/history?kind=all|buy|sell|contribution|withdrawal&limit=&offset=
 *   -> { items: [{ id, kind, date, symbol, name, isin, quantity, price,
 *        gross, net, fees, currency, fx_rate, amount, notes }],
 *        total, has_more, next_offset }
 * Todo campo que el backend no conoce llega null y se pinta como ausencia,
 * nunca como 0 ni con una divisa supuesta.
 */
export type PortfolioHistoryKind = 'all' | 'buy' | 'sell' | 'contribution' | 'withdrawal';
export type PortfolioHistoryItemKind = Exclude<PortfolioHistoryKind, 'all'>;

export type PortfolioHistoryItem = {
    /** Clave visual por fuente, no se envía a endpoints de transacciones. */
    id: string;
    /** ID canónico de una compra/venta editable. Ningún flujo de caja lo tiene. */
    transactionId: string | null;
    /** Procedencia: operación, registro manual del plan o extracto. */
    source: 'transaction' | 'plan' | 'broker';
    kind: PortfolioHistoryItemKind;
    date: string;
    symbol: string | null;
    name: string | null;
    isin: string | null;
    quantity: number | null;
    price: number | null;
    gross: number | null;
    net: number | null;
    fees: number | null;
    currency: string | null;
    fxRate: number | null;
    amount: number | null;
    /** Nota registrada (compra/venta o aportación); '' si no hay. */
    notes: string;
};

export type PortfolioHistoryPage = {
    items: PortfolioHistoryItem[];
    total: number;
    hasMore: boolean;
    nextOffset: number | null;
    kind: PortfolioHistoryKind;
    offset: number;
    limit: number;
};

type RawHistoryItem = {
    id: string | number;
    source?: string | null;
    kind: string;
    date: string;
    symbol?: string | null;
    name?: string | null;
    isin?: string | null;
    quantity?: number | null;
    price?: number | null;
    gross?: number | null;
    net?: number | null;
    fees?: number | null;
    currency?: string | null;
    fx_rate?: number | null;
    amount?: number | null;
    notes?: string | null;
};

type RawHistoryPage = {
    items: RawHistoryItem[];
    total: number;
    has_more: boolean;
    next_offset: number | null;
};

const KINDS: readonly PortfolioHistoryKind[] = ['all', 'buy', 'sell', 'contribution', 'withdrawal'];
const ITEM_KINDS: readonly PortfolioHistoryItemKind[] = ['buy', 'sell', 'contribution', 'withdrawal'];

function finiteOrNull(value: number | null | undefined): number | null {
    return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function textOrNull(value: string | null | undefined): string | null {
    const text = value?.trim();
    return text ? text : null;
}

function historyTransactionId(item: RawHistoryItem): string | null {
    if ((item.kind !== 'buy' && item.kind !== 'sell')
        || (item.source != null && item.source !== 'transaction')) return null;
    const id = String(item.id);
    // El backend espera un entero. No se trata una clave visual ni una
    // cadena con prefijo, sufijo o decimales como si fuera un ID parcial.
    return /^[1-9][0-9]*$/.test(id) && Number.isSafeInteger(Number(id)) ? id : null;
}

export async function getPortfolioHistory(
    userId: string,
    kind: PortfolioHistoryKind = 'all',
    offset = 0,
    limit = 50,
): Promise<PortfolioHistoryPage> {
    // Misma autorización que el resto de lecturas de cartera: la sesión manda
    // y pedir la cartera de otro usuario es un error, no un fallback.
    const user = await requireAuthenticatedUser();
    if (userId && userId !== user.id) {
        throw new AuthorizationError('Cannot access another user portfolio');
    }
    const safeKind = KINDS.includes(kind) ? kind : 'all';
    const safeOffset = Number.isSafeInteger(offset) && offset >= 0 ? offset : 0;
    const safeLimit = Number.isSafeInteger(limit) && limit > 0 ? Math.min(limit, 100) : 50;
    const page = await researchRequest<RawHistoryPage>(
        `/api/portfolio/history?kind=${safeKind}&limit=${safeLimit}&offset=${safeOffset}`,
        { fast: true },
    );
    const items = (page.items ?? [])
        .filter((item) => (ITEM_KINDS as readonly string[]).includes(item.kind))
        .map((item): PortfolioHistoryItem => ({
            // El id solo es único dentro de su fuente: una aportación
            // manual y un depósito del extracto pueden compartirlo.
            id: `${item.source ?? 'transaction'}-${item.id}`,
            transactionId: historyTransactionId(item),
            source: item.source === 'plan' || item.source === 'broker'
                ? item.source
                : 'transaction',
            kind: item.kind as PortfolioHistoryItemKind,
            date: item.date,
            symbol: textOrNull(item.symbol),
            name: textOrNull(item.name),
            isin: textOrNull(item.isin),
            quantity: finiteOrNull(item.quantity),
            price: finiteOrNull(item.price),
            gross: finiteOrNull(item.gross),
            net: finiteOrNull(item.net),
            fees: finiteOrNull(item.fees),
            currency: textOrNull(item.currency),
            fxRate: finiteOrNull(item.fx_rate),
            amount: finiteOrNull(item.amount),
            notes: typeof item.notes === 'string' ? item.notes : '',
        }));
    const total = Number.isSafeInteger(page.total) && page.total >= 0 ? page.total : items.length;
    const nextOffset = Number.isSafeInteger(page.next_offset) && (page.next_offset as number) >= 0
        ? page.next_offset
        : null;
    return {
        items,
        total,
        hasMore: Boolean(page.has_more) && nextOffset !== null,
        nextOffset,
        kind: safeKind,
        offset: safeOffset,
        limit: safeLimit,
    };
}
