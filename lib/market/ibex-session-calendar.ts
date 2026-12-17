/** Sesiones de contado del IBEX 35 de precios; no futuros, no total return. */
export const IBEX_35_PRICE_SESSION_CALENDAR = {
    symbol: '^IBEX',
    isin: 'ES0SI0000005',
    timezone: 'Europe/Madrid',
    version: 'SIBE-65-2025_161-2026-v1',
    from: '2026-01-01',
    through: '2027-12-31',
    sources: [
        'https://www.bolsasymercados.es/dam/descargas/regulacion/renta-variable/sociedad-de-bolsas/instrucciones-operativas/2025/2025-65-io-calendario-de-sesiones-2026.pdf',
        'https://www.bolsasymercados.es/dam/descargas/regulacion/renta-variable/sociedad-de-bolsas/instrucciones-operativas/2026/2026-161-io-calendario-sesiones-2027.pdf',
    ],
    // Circular 1/2026, §3.1: el calendario del SIBE se aplica de lunes a viernes.
    operatingRules: 'https://www.bolsasymercados.es/dam/descargas/regulacion/renta-variable/sociedad-de-bolsas/circular/2026/circular-01-2026-operating-rules-eng.pdf',
    methodology: 'https://www.bolsasymercados.es/dam/descargas/indices/regulacion/benchmark-statement-ibex35.pdf',
    closedWeekdays: [
        '2026-01-01', '2026-04-03', '2026-04-06', '2026-05-01', '2026-12-25',
        '2027-01-01', '2027-03-26', '2027-03-29',
    ],
} as const;

const closedWeekdays = new Set<string>(IBEX_35_PRICE_SESSION_CALENDAR.closedWeekdays);
const DAY_MS = 86_400_000;

/** Fecha civil ya convertida a Madrid. 24 y 31 dic son sesiones aunque sean cortas. */
export function isIbexPriceSession(day: string): boolean {
    const { from, through } = IBEX_35_PRICE_SESSION_CALENDAR;
    if (!/^\d{4}-\d{2}-\d{2}$/.test(day) || day < from || day > through || closedWeekdays.has(day)) return false;
    const date = new Date(`${day}T12:00:00Z`);
    if (!Number.isFinite(date.getTime()) || date.toISOString().slice(0, 10) !== day) return false;
    return date.getUTCDay() > 0 && date.getUTCDay() < 6;
}

/** La sesión previa debe quedar también dentro del calendario versionado. */
export function previousIbexPriceSession(day: string): string | null {
    if (!isIbexPriceSession(day)) return null;
    const first = Date.parse(`${IBEX_35_PRICE_SESSION_CALENDAR.from}T12:00:00Z`);
    for (let candidate = Date.parse(`${day}T12:00:00Z`) - DAY_MS; candidate >= first; candidate -= DAY_MS) {
        const date = new Date(candidate).toISOString().slice(0, 10);
        if (isIbexPriceSession(date)) return date;
    }
    return null;
}
