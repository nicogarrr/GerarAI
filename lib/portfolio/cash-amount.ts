// Rango y precisión que acepta el backend (CashBalanceInput): ±9999999999999999.99
// con un máximo de dos decimales. Fuera de eso el motor responde 422 con un
// resumen técnico; el diálogo avisa antes con el mismo mensaje de importe inválido.
export const MAX_CASH_ABS = 9999999999999999.99;

export function isCashInRange(value: number): boolean {
    return Number.isFinite(value) && Math.abs(value) <= MAX_CASH_ABS;
}

// Dos decimales como máximo: el número ya parseado debe ser el mismo que su
// redondeo a dos decimales. Límite conocido: por encima de ~1e15 un double ya no
// distingue centésimas, así que ahí el cliente no detecta un tercer decimal y el
// backend responde 422; no es un caso realista de saldo. Compara dobles exactos (sin tolerancia absoluta,
// que rechazaba saldos válidos grandes como 1234567890,12).
export function hasAtMostTwoDecimals(value: number): boolean {
    return Number.isFinite(value) && Number(value.toFixed(2)) === value;
}

export function isStorableCash(value: number): boolean {
    return isCashInRange(value) && hasAtMostTwoDecimals(value);
}

/** Fecha del saldo de caja válida: ISO real y no futura (el backend la
 *  rechaza con 422 «as_of cannot be in the future»; el diálogo avisa antes
 *  en el idioma del usuario en vez de enseñar ese resumen técnico). */
export function isValidCashDate(asOf: string, today: string): boolean {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(asOf) || !/^\d{4}-\d{2}-\d{2}$/.test(today)) return false;
    const date = new Date(`${asOf}T00:00:00Z`);
    return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === asOf && asOf <= today;
}
