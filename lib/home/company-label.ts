import { isBrokenCompanyName } from '@/lib/research/company-name';

/**
 * «Nombre (TICKER)» para las filas de decisión de Inicio: una persona que
 * empieza no sabe qué es «NVDA»; el nombre de la empresa ya viene en el
 * dato y es lo que reconoce. Reglas honestas:
 * - sin nombre o nombre roto (fragmento de fichero/URL del master, la
 *   guarda compartida isBrokenCompanyName: «CSL default.aspx.») → solo el
 *   símbolo, como antes; nunca se publica el placeholder;
 * - nombre igual al símbolo (placeholder «NVDA») → solo el símbolo, sin
 *   duplicarlo entre paréntesis;
 * - nombre que ya termina en «(TICKER)» → se deja tal cual, sin repetirlo.
 * Un nombre legal con «.com» («Amazon.com, Inc.») es válido y se publica.
 * Nunca se inventa un nombre: el paréntesis solo acompaña al que trae el dato.
 */
export function companyTickerLabel(name: unknown, symbol: string): string {
    // La caché local de watchlist valida símbolo y números pero NO el tipo
    // del nombre: una copia antigua puede traer un nombre no-string. Antes
    // de tocar el valor se exige string; si no, solo el símbolo (la fila
    // existía precisamente para mostrar datos aunque falte lo demás).
    if (typeof name !== 'string') return symbol;
    if (isBrokenCompanyName(name)) return symbol;
    const clean = name.trim();
    const upperSymbol = symbol.toUpperCase();
    if (clean.toUpperCase() === upperSymbol) return symbol;
    if (clean.toUpperCase().endsWith(`(${upperSymbol})`)) return clean;
    return `${clean} (${symbol})`;
}
