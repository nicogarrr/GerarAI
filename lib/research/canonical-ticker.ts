import { legacySectionFallback } from '@/lib/research/research-views';

/**
 * Un ticker con sufijo de mercado (SAN.MC, ASML.AS, AENA.MC) es la misma
 * empresa que su ticker base cuando el backend lo resuelve a ese base
 * (company_resolver: el match exacto siempre gana, el sufijo es solo
 * fallback). La ficha del ticker con sufijo no tiene identidad de mercado
 * verificada (precio N/D), asi que se redirige a la ficha canonica.
 *
 * Solo redirige si lo resuelto es EXACTAMENTE el prefijo antes del punto:
 * tickers reales con punto (BRK.B) y cualquier resolucion distinta no se tocan.
 */
export function canonicalRedirectTicker(requested: string, resolved: string | null | undefined): string | null {
    const req = requested.trim().toUpperCase();
    const res = (resolved ?? '').trim().toUpperCase();
    if (!res || res === req) return null;
    // Clase de acción US con el separador de Yahoo/SEC (BRK-B) o el de
    // NYSE/prensa (BRK/B): el master usa punto (BRK.B). Si lo resuelto es el
    // MISMO ticker con el otro separador, la ficha canónica es la del
    // master. Solo se prueba la variante contra lo resuelto: nunca se
    // fabrica identidad.
    if (/^[A-Z0-9]{1,5}[-/][AB]$/.test(req) && req.replace(/[-/]/, '.') === res) return res;
    const dot = req.lastIndexOf('.');
    if (dot <= 0) return null;
    return req.slice(0, dot) === res ? res : null;
}

// Solo los parámetros de navegación que lee la ficha. Los valores repetidos
// llegan como arrays en Next y no forman parte de su contrato de valores únicos.
const COMPANY_QUERY_KEYS = [
    'view', 'docPage', 'docTitle', 'chat', 'pagina', 'ia_status', 'ia_page',
    'metrics', 'years', 'periodicity', 'sotp',
] as const;

export function canonicalResearchCompanyHref(ticker: string, query: Record<string, unknown>): string {
    const search = new URLSearchParams();
    for (const key of COMPANY_QUERY_KEYS) {
        const value = query[key];
        if (typeof value === 'string') search.set(key, value);
    }
    const section = legacySectionFallback(typeof query.section === 'string' ? query.section : null);
    if (section) search.set('section', section);
    return `/research/${encodeURIComponent(ticker)}${search.size ? `?${search}` : ''}`;
}
