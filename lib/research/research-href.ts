/**
 * Segmento de URL de un ticker, codificado UNA sola vez.
 *
 * Inicio mezclaba enlaces crudos (`/research/${symbol}`) con otros
 * pre-codificados (`encodeURIComponent(symbol)`): si el símbolo ya llegaba
 * codificado desde el backend o una alerta (`BRK%2FB`, `%5EGSPC`), el
 * segundo grupo lo volvía a codificar y la ficha recibía `BRK%252FB`
 * (URL doble codificada, ticker inexistente), mientras el primero rompía
 * con símbolos con `/`, `?` o `#`. Aquí se normaliza primero —se
 * decodifica mientras queden secuencias `%XX` válidas, con techo— y se
 * codifica una única vez al final: la función es idempotente para
 * entrada cruda, codificada o doble codificada.
 *
 * Módulo puro (sin alias ni APIs de Node): lo usan componentes cliente,
 * de servidor y el guard de `node --test`.
 */
export function encodedTickerSegment(symbol: string): string {
    let value = symbol.trim();
    for (let pass = 0; pass < 3 && /%[0-9a-fA-F]{2}/.test(value); pass += 1) {
        try {
            const decoded = decodeURIComponent(value);
            if (decoded === value) break;
            value = decoded.trim();
        } catch {
            // `%` suelto o secuencia inválida: es parte del símbolo crudo,
            // se codifica tal cual en el paso final.
            break;
        }
    }
    return encodeURIComponent(value);
}

/**
 * Enlace a la ficha `/research/<ticker>` con sufijo opcional de query o
 * ancla (`?view=tesis`, `?view=fuentes#cambios`). El sufijo lo escribe el
 * llamante con valores ya seguros; solo el segmento del ticker se
 * normaliza aquí.
 */
export function researchHref(symbol: string, suffix = ''): string {
    return `/research/${encodedTickerSegment(symbol)}${suffix}`;
}
