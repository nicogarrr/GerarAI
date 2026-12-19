/**
 * Fichas públicas de empresa (`/empresa/[ticker]`): subconjunto curado e
 * indexable sin sesión, preparación del escaparate tipo FindMyMoat.
 *
 * Por qué una lista cerrada y no cualquier ticker: una ficha pública sin
 * datos con fuente sería una página fina generada en masa (mala para el
 * buscador y para el visitante). Solo entran compañías que GerarAI ya
 * sigue de cerca; el resto responde 404 público y su ficha completa sigue
 * en `/research/[ticker]`, tras sesión.
 *
 * Qué NO lleva este módulo: cifras, puntuaciones de foso ni valoración.
 * La única compañía con datos públicos ya verificados en el repo es
 * Microsoft, en el ejemplo SEC de `/ejemplo` (`lib/demo/msft-example.ts`);
 * para las demás la ficha declara qué analiza GerarAI y enlaza la
 * metodología y el ejemplo, sin inventar números. Cuando una compañía
 * tenga datos públicos con fuente y fecha, se añade aquí su referencia
 * explícita, no una cifra suelta.
 *
 * Módulo puro (sin alias `@/`, sin APIs de Next/Node), como
 * `lib/public/public-pages.ts`: lo consumen la página, el sitemap y los
 * tests sin arrastrar el shell público.
 */

export interface PublicCompany {
    ticker: string;
    /** Nombre público de la compañía tal como ya consta en el repo. */
    name: string;
    /** True solo si hay un ejemplo público con datos y fuente enlazable. */
    hasPublicExample: boolean;
}

export const PUBLIC_COMPANIES: readonly PublicCompany[] = [
    { ticker: 'MSFT', name: 'Microsoft Corporation', hasPublicExample: true },
    { ticker: 'UBER', name: 'Uber Technologies', hasPublicExample: false },
    { ticker: 'ASTS', name: 'AST SpaceMobile', hasPublicExample: false },
    { ticker: 'NVDA', name: 'NVIDIA', hasPublicExample: false },
    { ticker: 'BN', name: 'Brookfield', hasPublicExample: false },
] as const;

/** Ruta canónica pública de una ficha: ticker en mayúsculas. */
export function publicCompanyPath(ticker: string): string {
    return `/empresa/${ticker.toUpperCase()}`;
}

/** Compañía curada para un ticker de URL, o null si no es pública. */
export function findPublicCompany(ticker: string): PublicCompany | null {
    const normalized = ticker.toUpperCase();
    return PUBLIC_COMPANIES.find((company) => company.ticker === normalized) ?? null;
}

const PUBLIC_COMPANY_PATH = /^\/empresa\/([^/]+)$/;

// La reescritura a la página de error vuelve a pasar por middleware:
// se reconoce el contexto en la ruta interna, no por una cabecera previa.
export const PUBLIC_COMPANY_NOT_FOUND_PATH = '/404';
export const PUBLIC_COMPANY_NOT_FOUND_CONTEXT = 'empresa';

export function isPublicCompanyNotFound(requestedPath: string): boolean {
    const [path, search] = requestedPath.split('?');
    return path === PUBLIC_COMPANY_NOT_FOUND_PATH
        && new URLSearchParams(search).get('context') === PUBLIC_COMPANY_NOT_FOUND_CONTEXT;
}

function companyOnPath(match: RegExpExecArray): PublicCompany | null {
    try {
        return findPublicCompany(decodeURIComponent(match[1]));
    } catch {
        return null;
    }
}

/** Solo rutas de ficha pública individual que no corresponden a una empresa curada. */
export function isUnlistedPublicCompanyPath(pathname: string): boolean {
    const match = PUBLIC_COMPANY_PATH.exec(pathname);
    return match !== null && companyOnPath(match) === null;
}

/**
 * Redirección canónica de una ficha pública, o null si no toca.
 *
 * `/empresa/msft` servía la misma ficha que `/empresa/MSFT` con 200
 * (duplicado indexable; el canónico de la metadata ayudaba, pero la URL
 * pedida seguía viva). El middleware responde 308 a la forma canónica
 * antes de renderizar. Los tickers no curados no se redirigen: el
 * middleware sirve el límite raíz en la misma URL para que el 404
 * contenga HTML visible aun antes de hidratar (Next 16.4.6).
 */
export function publicCompanyCanonicalRedirect(pathname: string): string | null {
    const match = PUBLIC_COMPANY_PATH.exec(pathname);
    if (!match) return null;
    const company = companyOnPath(match);
    if (!company) return null;
    const canonical = publicCompanyPath(company.ticker);
    return pathname === canonical ? null : canonical;
}
