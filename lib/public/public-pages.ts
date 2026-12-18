import type { Metadata } from 'next';

/**
 * Fuente única de las rutas públicas indexables y de su presentación SEO.
 *
 * Antes cada superficie declaraba su propia lista y se desincronizaron:
 * /ejemplo y /estado declaraban `robots: index` pero no estaban en el
 * sitemap, /precios y /ejemplo no estaban en el `allow` de robots.txt, y
 * robots.txt no bloqueaba buena parte del árbol autenticado actual
 * (/inicio, /comunidad, /mercados…) ni los enlaces compartidos con token
 * (/l/, /t/). Sitemap y robots leen de aquí para no volver a divergir.
 */
export const INDEXABLE_PUBLIC_ROUTES = [
    { path: '/', changeFrequency: 'weekly', priority: 0.9 },
    { path: '/en', changeFrequency: 'weekly', priority: 0.8 },
    { path: '/demo', changeFrequency: 'monthly', priority: 0.7 },
    { path: '/ejemplo', changeFrequency: 'monthly', priority: 0.6 },
    // /precios existe siempre: beta gratuita sin planes mientras el cobro
    // no esté activo (lib/config/pricing.ts), planes con el flag encendido.
    { path: '/precios', changeFrequency: 'monthly', priority: 0.8 },
    { path: '/developers', changeFrequency: 'monthly', priority: 0.6 },
    { path: '/metodologia', changeFrequency: 'monthly', priority: 0.7 },
    // Puerta pública de la comunidad: normas, moderación y conteos
    // agregados. El hub con sesión (/comunidad) sigue bloqueado abajo;
    // esta ruta más larga gana en robots por regla más específica.
    { path: '/comunidad-de-tesis', changeFrequency: 'weekly', priority: 0.7 },
    { path: '/help', changeFrequency: 'monthly', priority: 0.5 },
    { path: '/estado', changeFrequency: 'daily', priority: 0.4 },
] as const;

/** Rutas que robots.txt permite rastrear (las legales van noindex en meta). */
export const ROBOTS_ALLOWED_PUBLIC_ROUTES = [
    '/',
    '/en',
    '/demo',
    '/ejemplo',
    // Fichas públicas de empresa (/empresa/[ticker], subconjunto curado en
    // lib/public/public-companies.ts): rastreables como el resto del árbol
    // público; /research y /stocks siguen bloqueados abajo.
    '/empresa',
    // Ficheros para agentes/directorios (public/): rastreables a propósito.
    '/llms.txt',
    '/agent-tools.md',
    '/agent-tools.json',
    '/developers',
    '/metodologia',
    '/comunidad-de-tesis',
    '/help',
    '/estado',
    '/precios',
    '/privacidad',
    '/terminos',
    '/cookies',
] as const;

/**
 * Árbol autenticado (`app/(root)`) y enlaces con token: nunca rastreables.
 * La regla más específica gana sobre `allow: '/'`.
 */
export const ROBOTS_DISALLOWED_ROUTES = [
    '/api/',
    '/_next/',
    // Acceso: formularios y ajustes de cuenta.
    '/sign-in',
    '/sign-up',
    '/forgot-password',
    '/reset-password',
    '/security',
    '/settings',
    // Enlaces compartidos con token: contenido de un usuario concreto.
    '/l/',
    '/t/',
    // Espacio de trabajo autenticado (grupo de rutas `(root)`).
    '/inicio',
    '/hoy',
    '/research',
    '/portfolio',
    '/propicks',
    '/screener',
    '/screeners',
    '/alerts',
    '/insider',
    '/knowledge',
    '/knowledge-graph',
    '/ownership',
    '/corporate-actions',
    '/calendar',
    '/macro-calendar',
    '/movers',
    '/mercados',
    '/temas',
    '/taxes',
    '/plan',
    '/risk',
    '/export',
    '/watchlist',
    '/stocks',
    '/comparador',
    '/comunidad',
    '/cripto',
    '/cuellos',
    '/dca',
    '/deals',
    '/discover',
    '/inversores',
    '/moderacion',
    '/paper-trading',
    '/politicos',
    '/recomendaciones',
    '/search',
    '/track-record',
] as const;

/**
 * Metadatos completos de una página pública: título, descripción, canónico
 * y tarjeta social (Open Graph + Twitter) de ESA página.
 *
 * Sin esto, cada subpágina heredaba la tarjeta genérica del layout raíz
 * (título y descripción de la portada, sin URL propia): compartir
 * /metodologia o /ejemplo enseñaba el texto de la landing.
 */
export function publicPageMetadata({
    title,
    description,
    path,
    locale,
    indexable = true,
}: {
    title: string;
    description: string;
    path: string;
    locale: string;
    indexable?: boolean;
}): Metadata {
    const socialTitle = `${title} | GerarAI`;
    // Canónico y hreflang por idioma (auditoría públicas 2026-12-17): la
    // versión inglesa (?lang=en) declaraba canónico español, así que el
    // buscador la fusionaba con la española y nunca la indexaba; y no
    // había hreflang en ninguna pública. Las rutas inglesas fijas
    // (/en, /demo) son el canónico inglés de su pareja española
    // (/, /ejemplo): servirlas también con ?lang=en no crea otra URL.
    const FIXED_ENGLISH: Record<string, string> = { '/en': '/', '/demo': '/ejemplo' };
    const FIXED_ENGLISH_OF: Record<string, string> = { '/': '/en', '/ejemplo': '/demo' };
    const spanishPath = FIXED_ENGLISH[path] ?? path;
    const englishPath = FIXED_ENGLISH_OF[spanishPath] ?? `${spanishPath}?lang=en`;
    const canonical = locale === 'en' ? englishPath : spanishPath;
    return {
        title,
        description,
        robots: { index: indexable, follow: indexable },
        alternates: {
            canonical,
            languages: { es: spanishPath, en: englishPath, 'x-default': spanishPath },
        },
        openGraph: {
            type: 'website',
            locale: locale === 'en' ? 'en_US' : 'es_ES',
            siteName: 'GerarAI',
            url: canonical,
            title: socialTitle,
            description,
            images: [{ url: '/assets/og/cover.png', width: 1200, height: 630, alt: 'GerarAI' }],
        },
        twitter: {
            card: 'summary_large_image',
            title: socialTitle,
            description,
            images: ['/assets/og/cover.png'],
        },
    };
}

/**
 * Demo pública en el idioma de quien lee: `/ejemplo` es la ficha de
 * ejemplo en español y `/demo` su versión inglesa de idioma fijo.
 * La portada y /precios en español enlazaban a `/demo`: el visitante
 * pulsaba «Ver la demo pública» y aterrizaba en inglés (auditoría
 * 2026-12-16). Un solo sitio decide la ruta, como el resto de listas
 * públicas de este módulo.
 */
export function publicDemoPath(locale: string): '/ejemplo' | '/demo?lang=en' {
    return locale === 'en' ? '/demo?lang=en' : '/ejemplo';
}

/**
 * Enlace del shell público conservando el idioma inglés por navegación:
 * con la página en inglés, los enlaces de cabecera/pie llevan `?lang=en`
 * para que las páginas neutras concuerden (lo lee getLocale, sin tocar la
 * cookie). En español quedan limpios salvo si el usuario llegó con
 * `?lang=es`: hay que arrastrarlo si la cookie o el navegador prefieren EN.
 * `href` es una ruta pública sin consulta ni fragmento.
 */
export function publicNavHref(href: string, locale: string, requestedPath = ''): string {
    if (locale === 'en') return `${href}?lang=en`;
    const lang = new URLSearchParams(requestedPath.split('?')[1]).get('lang');
    return locale === 'es' && lang === 'es' ? `${href}?lang=es` : href;
}

/**
 * CTA principal de una página pública según sesión y alta abierta.
 *
 * Con sesión nunca se invita a crear la cuenta que ya existe: el destino es
 * el panel. Sin sesión, el texto distingue alta abierta («Crear mi cuenta»)
 * de aprobación manual («Pedir acceso»), que es el modo vigente.
 */
export function resolvePublicCta({
    signedIn,
    signUpOpen,
}: {
    signedIn: boolean;
    signUpOpen: boolean;
}): { href: string; labelKey: 'landing.header.dashboard' | 'landing.hero.ctaStart' | 'landing.hero.ctaAccess' } {
    if (signedIn) return { href: '/inicio', labelKey: 'landing.header.dashboard' };
    return {
        href: '/sign-up',
        labelKey: signUpOpen ? 'landing.hero.ctaStart' : 'landing.hero.ctaAccess',
    };
}

/**
 * Páginas que ya llevan su aviso legal junto al contenido o al CTA: repetir
 * el mismo aviso en el pie es el segundo disclaimer de la página.
 */
const PAGES_WITH_OWN_DISCLAIMER = new Set(['/', '/ejemplo', '/precios', '/en', '/demo']);

export function showPublicFooterDisclaimer(requestedPath: string): boolean {
    const path = requestedPath.split('?')[0];
    // Las fichas públicas de empresa llevan su aviso junto al CTA final.
    if (path.startsWith('/empresa/')) return false;
    return !PAGES_WITH_OWN_DISCLAIMER.has(path);
}
