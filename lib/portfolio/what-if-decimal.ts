// Las acciones transportan números por JSON. Validar antes de Number evita
// aceptar sintaxis no decimal o cambiar en silencio el dato que se simula.
export function whatIfDecimal(input: string, precision: 4 | 6): number | null {
    const raw = input.trim().replace(',', '.');
    if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(raw)) return null;
    const [whole, fraction = ''] = raw.replace(/^[+-]?0*/, '').split('.');
    const decimals = fraction.replace(/0+$/, '');
    // WhatIfRequest: decimal(20,6); WhatIfScenarioRequest: decimal(10,4).
    if (whole.length > (precision === 6 ? 14 : 6) || decimals.length > precision) return null;
    const normalized = (whole || '0') + (decimals ? '.' + decimals : '');
    const value = Number(raw);
    return String(Math.abs(value)) === normalized ? value : null;
}

/**
 * Cantidad por defecto válida para el simulador: la posición tal cual puede
 * traer más de 6 decimales o notación científica y el propio formulario la
 * rechazaba («debe ser positiva») sin que el usuario tocara nada. Se recorta
 * a 6 decimales sin superar lo poseído; si no queda nada positivo, vacío.
 */
export function whatIfDefaultQuantity(quantity: number): string {
    if (!Number.isFinite(quantity) || quantity <= 0) return '';
    const floored = Math.floor(quantity * 1e6) / 1e6;
    if (floored <= 0) return '';
    const text = floored.toFixed(6).replace(/\.?0+$/, '');
    return whatIfDecimal(text, 6) !== null && Number(text) <= quantity ? text : '';
}
