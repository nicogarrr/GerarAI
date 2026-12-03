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
