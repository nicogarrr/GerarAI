/**
 * Patrimonio manual (deuda / inmuebles / cripto): lógica pura de presentación.
 *
 * Todo importe es DECLARADO por el usuario a una fecha, sin verificar y sin
 * precio en vivo. La deuda resta (el importe guardado es siempre >= 0) y las
 * divisas nunca se suman entre sí: sin tipo de cambio, un total mezclado
 * sería una cifra inventada. Tampoco se suma al valor de la cartera.
 */

export type ManualNetWorthKind = 'debt' | 'real_estate' | 'crypto';

export type ManualNetWorthItem = {
  id: number;
  kind: ManualNetWorthKind;
  label: string;
  currency: string;
  amount: number;
  quantity?: number | null;
  symbol?: string | null;
  source: 'manual';
  verified: false;
  as_of: string;
};

export type ManualNetWorthCurrencyTotal = {
  currency: string;
  assets: number;
  debts: number;
  net: number;
  item_count: number;
  oldest_as_of: string;
};

/** Días tras los que una foto manual se declara posiblemente desfasada. */
export const MANUAL_NET_WORTH_STALE_DAYS = 90;

/** Importe con signo para pintar: la deuda resta, el resto suma. */
export function signedManualAmount(item: Pick<ManualNetWorthItem, 'kind' | 'amount'>): number {
  return item.kind === 'debt' ? -item.amount : item.amount;
}

/**
 * Totales por divisa desde las partidas. El backend manda los suyos; esto
 * sirve para repintar tras editar sin esperar a otra lectura, con la misma
 * regla: activos (inmuebles + cripto) menos deuda, por divisa.
 */
export function manualNetWorthTotals(
  items: readonly ManualNetWorthItem[],
): ManualNetWorthCurrencyTotal[] {
  const byCurrency = new Map<string, ManualNetWorthCurrencyTotal>();
  for (const item of items) {
    const currency = item.currency.toUpperCase();
    const total = byCurrency.get(currency) ?? {
      currency,
      assets: 0,
      debts: 0,
      net: 0,
      item_count: 0,
      oldest_as_of: item.as_of,
    };
    if (item.kind === 'debt') total.debts += item.amount;
    else total.assets += item.amount;
    total.net = total.assets - total.debts;
    total.item_count += 1;
    if (item.as_of < total.oldest_as_of) total.oldest_as_of = item.as_of;
    byCurrency.set(currency, total);
  }
  return [...byCurrency.values()].sort((a, b) => a.currency.localeCompare(b.currency));
}

/** true si la fecha declarada tiene más de MANUAL_NET_WORTH_STALE_DAYS días. */
export function isManualNetWorthStale(asOf: string, today: string): boolean {
  const declared = Date.parse(`${asOf}T00:00:00Z`);
  const now = Date.parse(`${today}T00:00:00Z`);
  if (!Number.isFinite(declared) || !Number.isFinite(now)) return false;
  return now - declared > MANUAL_NET_WORTH_STALE_DAYS * 86_400_000;
}
