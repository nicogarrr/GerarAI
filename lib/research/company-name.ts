/**
 * Nombres de empresa rotos (A12-vivo): en /inicio llegó a pintarse
 * «CSL default.aspx.» como título de posición — un nombre de fichero/URL del
 * master de empresas (o de Finnhub) como si fuera el nombre de la empresa.
 * El frontend no puede arreglar el master, pero sí puede no publicar el
 * nombre roto: se muestra el símbolo y «Nombre no disponible», y al dar de
 * alta una entrada no se persiste el nombre roto como `company`.
 *
 * Deliberadamente NO se marca como roto un nombre legal con «.com»
 * («Amazon.com, Inc.» es un nombre real): solo se detectan fragmentos de
 * fichero/URL que un nombre de empresa nunca contiene.
 */
const BROKEN_NAME_PATTERNS: RegExp[] = [
    // Fragmento de fichero: default.aspx, index.html, informe.pdf…
    /\.(?:aspx?|html?|php|jsp|cgi|cfm|pdf|docx?|xlsx?|csv|xml|json)\b/i,
    // URL completa o relativa.
    /:\/\//,
    /[\\/]/,
    // Dominio pegado al nombre.
    /\bwww\./i,
];

export function isBrokenCompanyName(name: string | null | undefined): boolean {
    if (name === null || name === undefined) return true;
    const trimmed = name.trim();
    if (trimmed.length === 0) return true;
    return BROKEN_NAME_PATTERNS.some((pattern) => pattern.test(trimmed));
}

/** Nombre publicable de una empresa: el del master, o el símbolo si es roto. */
export function displayCompanyName(name: string | null | undefined, symbol: string): string {
    return isBrokenCompanyName(name) ? symbol : (name as string).trim();
}
