import type { Formatters } from '@/lib/format';

const DISPLAY_FLOOR = 0.0001; // 0,01 %

type WipeoutDisplay =
    | { kind: 'value'; value: string }
    | { kind: 'interval'; lower: string; upper: string };

/** La magnitud no nula no se presenta como cero. Un umbral por debajo de
 *  la precisión visible se expresa como intervalo abierto, no como choque. */
export function formatWipeoutShock(f: Pick<Formatters, 'formatPercent'>, ratio: number, digits: 0 | 1): WipeoutDisplay {
    const magnitude = Math.abs(ratio);
    if (magnitude > 0 && magnitude < DISPLAY_FLOOR) {
        const zero = f.formatPercent(0, { digits: 0 }).replaceAll(' ', '\u00a0');
        const bound = f.formatPercent(ratio < 0 ? -DISPLAY_FLOOR : DISPLAY_FLOOR, { digits: 2 }).replaceAll(' ', '\u00a0');
        return ratio < 0
            ? { kind: 'interval', lower: bound, upper: zero }
            : { kind: 'interval', lower: zero, upper: bound };
    }
    const roundsToZero = magnitude > 0 && magnitude * 100 < 0.5 * 10 ** -digits;
    return { kind: 'value', value: f.formatPercent(ratio, { digits: roundsToZero ? 2 : digits }) };
}
