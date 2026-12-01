/**
 * Cadena de fuentes de logo, en orden, para un ticker:
 *  1. FMP image-stock (pública y gratuita, por símbolo de listado).
 *  2. /api/logo/<ticker>: icono oficial de la web de la empresa, servido y
 *     cacheado por nuestra propia ruta (sin proveedores de logos de terceros).
 * Si ninguna da un logo visible, CompanyLogo pinta las iniciales (NameAvatar).
 */
export function logoSources(ticker: string): string[] {
    const raw = ticker.trim();
    if (!raw || /^[A-Z]{3}[./-][A-Z]{3}$/i.test(raw)) return [];
    const t = encodeURIComponent(raw);
    const sources = [`https://financialmodelingprep.com/image-stock/${t}.png`];
    // FMP indexa por símbolo de listado, no por el ticker maestro: los valores
    // BME que /research muestra sin sufijo (AENA, A3M, ACX, ACS) dan 404 con
    // el ticker pelado y 200 con .MC. La variante va después del ticker tal
    // cual, así que un símbolo que ya existe en FMP nunca paga la petición.
    if (/^[A-Z0-9]+$/i.test(raw)) {
        sources.push(`https://financialmodelingprep.com/image-stock/${encodeURIComponent(`${raw}.MC`)}.png`);
    }
    sources.push(`/api/logo/${t}`);
    return sources;
}

/** Fondo para un glifo claro sobre transparente (UBER, UNH, HIMS, V). */
export const DARK_LOGO_BACKGROUND = 'rgb(24, 24, 27)';
