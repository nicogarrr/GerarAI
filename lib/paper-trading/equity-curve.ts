/**
 * Curva de capital de la cuenta demo manual (idea portada de PanWatch).
 *
 * Reconstruye el patrimonio simulado operación a operación desde el
 * historial ya registrado, sin pedir cotizaciones nuevas:
 * - Efectivo por divisa desde el saldo inicial, como la contabilidad FIFO
 *   (`lib/paper-trading/accounting.ts`): una compra sin saldo o una venta
 *   sin posición no se aplica y cuenta como operación omitida.
 * - Posiciones valoradas al último precio de operación registrado por el
 *   usuario para ese instrumento. Es el precio que él introdujo, no una
 *   cotización de mercado: entre operaciones la curva es plana por
 *   construcción y la pantalla lo explica tras la (i).
 * - EUR y USD nunca se mezclan ni se convierten: una serie por divisa.
 * - Los splits registrados reescalan cantidad y precio de referencia.
 */

import type { Currency } from './types';
import type { HistoryRow } from '@/components/paper-trading/submit';

export interface EquityPoint {
    /** Epoch ms de la operación que produce el punto (null = saldo inicial). */
    at: number | null;
    equity: number;
    cash: number;
    positionsValue: number;
}

export interface EquitySeries {
    currency: Currency;
    points: EquityPoint[];
    startEquity: number;
    endEquity: number;
    /** Variación total en %; null si el capital inicial de la divisa es 0. */
    changePct: number | null;
    /** Peor caída desde un máximo previo, en % (0 si nunca cae). */
    maxDrawdownPct: number;
}

export interface EquityCurve {
    series: EquitySeries[];
    /** Operaciones ejecutadas que no cuadran con el libro y no se aplicaron. */
    skipped: number;
}

type Holding = { quantity: number; lastPrice: number; multiplier: number; currency: Currency };

const r2 = (n: number) => Math.round(n * 100) / 100;

function seriesFor(currency: Currency, points: EquityPoint[]): EquitySeries {
    const startEquity = points[0]?.equity ?? 0;
    const endEquity = points.at(-1)?.equity ?? 0;
    let peak = -Infinity;
    let maxDrawdownPct = 0;
    for (const point of points) {
        peak = Math.max(peak, point.equity);
        if (peak > 0) {
            maxDrawdownPct = Math.max(maxDrawdownPct, ((peak - point.equity) / peak) * 100);
        }
    }
    return {
        currency,
        points,
        startEquity,
        endEquity,
        changePct: startEquity > 0 ? ((endEquity - startEquity) / startEquity) * 100 : null,
        maxDrawdownPct,
    };
}

/**
 * Serie de patrimonio por divisa a partir de las filas del historial.
 * Las rechazadas no mueven capital. Devuelve serie solo para las divisas
 * con saldo inicial u operaciones aplicadas.
 */
export function buildEquityCurve(
    rows: readonly HistoryRow[],
    startingCash: Record<Currency, number>,
): EquityCurve {
    const cash: Record<Currency, number> = { ...startingCash };
    const holdings = new Map<string, Holding>();
    const active = new Set<Currency>(
        (Object.keys(startingCash) as Currency[]).filter((c) => startingCash[c] > 0),
    );
    const points: Record<Currency, EquityPoint[]> = { EUR: [], USD: [] };
    let skipped = 0;

    const snapshot = (currency: Currency, at: number | null) => {
        let positionsValue = 0;
        for (const holding of holdings.values()) {
            if (holding.currency === currency) {
                positionsValue += holding.quantity * holding.lastPrice * holding.multiplier;
            }
        }
        points[currency].push({
            at,
            cash: r2(cash[currency]),
            positionsValue: r2(positionsValue),
            equity: r2(cash[currency] + positionsValue),
        });
    };
    for (const currency of active) snapshot(currency, null);

    const ordered = rows
        .filter((row) => row.status === 'filled' && row.executedAt !== null)
        .slice()
        .sort((a, b) => (a.executedAt! - b.executedAt!) || (a.createdAt - b.createdAt));

    for (const row of ordered) {
        const at = row.executedAt!;
        if (row.kind === 'fx') {
            const from = row.currency;
            const to: Currency = from === 'EUR' ? 'USD' : 'EUR';
            const rate = row.fillPrice ?? NaN;
            if (!(row.quantity > 0) || !(rate > 0) || cash[from] < row.quantity) {
                skipped += 1;
                continue;
            }
            if (points[to].length === 0) {
                points[to].push({ at: null, cash: r2(cash[to]), positionsValue: 0, equity: r2(cash[to]) });
            }
            cash[from] = r2(cash[from] - row.quantity);
            cash[to] = r2(cash[to] + row.quantity * rate);
            active.add(from).add(to);
            snapshot(from, at);
            snapshot(to, at);
            continue;
        }
        if (row.kind === 'split') {
            const ratioNew = row.splitNew ?? NaN;
            const ratioOld = row.splitOld ?? NaN;
            let applied = false;
            if (Number.isInteger(ratioNew) && Number.isInteger(ratioOld) && ratioNew > 0 && ratioOld > 0) {
                for (const [key, holding] of holdings) {
                    if (key.startsWith(`${row.currency}|accion|${row.symbol.toUpperCase()}|`)) {
                        holding.quantity = (holding.quantity * ratioNew) / ratioOld;
                        holding.lastPrice = (holding.lastPrice * ratioOld) / ratioNew;
                        applied = true;
                    }
                }
            }
            if (!applied) skipped += 1;
            else snapshot(row.currency, at);
            continue;
        }
        const price = row.fillPrice ?? NaN;
        if (!(price > 0) || !Number.isInteger(row.quantity) || row.quantity <= 0 || !(row.fee >= 0)) {
            skipped += 1;
            continue;
        }
        const multiplier = row.kind === 'opcion' ? 100 : 1;
        const key = `${row.currency}|${row.kind}|${row.symbol.toUpperCase()}|${row.name}`;
        const holding = holdings.get(key) ?? { quantity: 0, lastPrice: price, multiplier, currency: row.currency };
        if (row.side === 'buy') {
            const cost = r2(row.quantity * price * multiplier + row.fee);
            if (cash[row.currency] < cost) {
                skipped += 1;
                continue;
            }
            cash[row.currency] = r2(cash[row.currency] - cost);
            holding.quantity += row.quantity;
        } else {
            if (holding.quantity < row.quantity) {
                skipped += 1;
                continue;
            }
            const proceeds = r2(row.quantity * price * multiplier);
            if (cash[row.currency] + proceeds < row.fee) {
                skipped += 1;
                continue;
            }
            cash[row.currency] = r2(cash[row.currency] + proceeds - row.fee);
            holding.quantity -= row.quantity;
        }
        holding.lastPrice = price;
        holdings.set(key, holding);
        if (!active.has(row.currency)) {
            active.add(row.currency);
            if (points[row.currency].length === 0) {
                points[row.currency].push({ at: null, cash: r2(startingCash[row.currency]), positionsValue: 0, equity: r2(startingCash[row.currency]) });
            }
        }
        snapshot(row.currency, at);
    }

    return {
        series: (['EUR', 'USD'] as Currency[])
            .filter((currency) => active.has(currency) && points[currency].length > 0)
            .map((currency) => seriesFor(currency, points[currency])),
        skipped,
    };
}
