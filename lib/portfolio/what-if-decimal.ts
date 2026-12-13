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
