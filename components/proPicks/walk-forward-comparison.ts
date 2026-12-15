import type { WalkForwardBacktestResult } from '@/lib/actions/propicks-backtest.actions';

/** Una respuesta anterior podía sumar SPY solo en algunos meses y el neto en todos. */
export function walkForwardComparison(result: Partial<WalkForwardBacktestResult>) {
    if (result.partialComparison) return { ...result.partialComparison, partial: true };
    const incomplete = (result.basis?.coverage?.monthsOmitted ?? 0) > 0
        || result.tablaMensual?.some((row) => row.spy === null);
    return {
        net: result.retornoNeto,
        spy: incomplete ? null : result.spy ?? null,
        partial: false,
    };
}
