/** A missing upstream decimal is not 0; accept only finite decimal values. */
export function macroIndicatorNumber(raw: unknown): number | null {
    if (typeof raw === 'number') return Number.isFinite(raw) ? raw : null;
    if (typeof raw !== 'string' || !/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(raw.trim())) return null;
    const value = Number(raw);
    return Number.isFinite(value) ? value : null;
}
