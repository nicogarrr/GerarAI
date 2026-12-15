// @ts-expect-error TS5097
import { formatMoney, naFor } from '../format.ts';
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { DEFAULT_LOCALE, type Locale } from '../i18n/locale.ts';

/**
 * F311: los importes de «Posiciones fiscales» llegaban crudos a la tabla
 * («3589.265983») porque RecordList renderiza con String(value). Las tres
 * columnas monetarias se formatean en es-ES con la divisa de la PROPIA fila
 * (una cartera puede mezclar EUR y USD); sin divisa válida se asume EUR,
 * que es la base del informe fiscal. Con la app en inglés, cifras y «N/A» en
 * inglés (el locale llega del componente).
 */
export const TAX_HOLDING_MONEY_COLUMNS = ['cost_basis', 'market_value', 'unrealized_pnl'] as const;

export function formatHoldingMoney(value: unknown, currency: unknown, locale: Locale = DEFAULT_LOCALE): string {
    if (value === null || value === undefined || value === '') return naFor(locale);
    // Fuente unica P0: «GBp» son peniques; un toUpperCase() lo rotulaba
    // GBP con el importe en peniques (x100 al leerlo). Las subunidades
    // conservan su forma (formatMoney ya las pinta como «p») y el resto
    // de codigos se normaliza a mayusculas (eur -> EUR).
    const trimmed = typeof currency === 'string' ? currency.trim() : '';
    const cur = /^[A-Za-z]{3}$/.test(trimmed)
        ? (['GBp', 'GBX', 'GBx', 'ZAc', 'ILa'].includes(trimmed) ? trimmed : trimmed.toUpperCase())
        : 'EUR';
    return formatMoney(value as number | string, cur, undefined, undefined, locale);
}

/**
 * Una posicion con cantidad > 0 y base de coste 0 (o ausente) NO tiene coste
 * conocido: el 0 es ausencia de dato, no un coste real. Mismo criterio que el
 * resumen de cartera (cost > 0). Base de coste y plusvalia latente (market_value
 * menos esa base) se muestran N/D; el valor de mercado no depende de la base.
 */
export function formatHoldingCell(
    column: (typeof TAX_HOLDING_MONEY_COLUMNS)[number],
    value: unknown,
    record: { quantity?: unknown; cost_basis?: unknown; currency?: unknown },
    locale: Locale = DEFAULT_LOCALE,
): string {
    if (column === 'cost_basis' || column === 'unrealized_pnl') {
        const quantity = Number(record.quantity);
        const cost = record.cost_basis === null || record.cost_basis === undefined || record.cost_basis === ''
            ? null
            : Number(record.cost_basis);
        // Coste negativo con cantidad positiva tampoco es una base válida
        // (un corto lleva cantidad negativa): coste y plusvalía latente
        // derivada son N/D, no una cifra negativa que luego no cuadra con
        // valor de mercado menos coste en la misma fila fiscal.
        const costUnknown = cost === null || !Number.isFinite(cost) || (cost <= 0 && quantity > 0);
        if (costUnknown) return naFor(locale);
    }
    return formatHoldingMoney(value, record.currency, locale);
}
