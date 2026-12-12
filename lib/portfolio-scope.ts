/**
 * Ámbito visible de la cartera (discrepancia A23, 12-dic-2026): dos
 * recorridos con sesión vieron la misma Cartera con neto 5.722,77 € y
 * 40.884,52 € y la misma distribución (ASTS 58,6 %). En código no hay
 * selector de cuenta ni de cartera: el total suma TODAS las filas de
 * posiciones y caja del tenant (todas sus carteras), y no existe
 * restricción única (tenant, cartera, empresa) en `positions`, así que
 * filas duplicadas de la misma empresa se suman en silencio y escalan el
 * total conservando la distribución. La pantalla no decía ni el ámbito ni
 * cuántas filas sumaba, así que dos ámbitos/estados distintos parecían una
 * divergencia de una sola cifra.
 *
 * Este helper detecta los símbolos con más de una fila para que la UI lo
 * declare junto al total en vez de publicarlo como si fuera una sola
 * posición por empresa.
 */
export function duplicateHoldingSymbols(holdings: ReadonlyArray<{ symbol: string }>): string[] {
    const counts = new Map<string, number>();
    for (const holding of holdings) {
        const symbol = holding.symbol.trim().toUpperCase();
        if (!symbol) continue;
        counts.set(symbol, (counts.get(symbol) ?? 0) + 1);
    }
    return [...counts.entries()]
        .filter(([, count]) => count > 1)
        .map(([symbol]) => symbol)
        .sort();
}
