/**
 * Registro de rutas de página que existen en `app/` (patrones con
 * segmentos dinámicos `[x]`), para que el middleware distinga «ruta
 * autenticada» de «ruta que no existe».
 *
 * Antes el gating era por lista blanca de públicas: todo lo demás exigía
 * sesión, así que una URL inventada sin cookie recibía un 307 a
 * /sign-in en vez del 404 real (medido en producción 2026-12-14:
 * /ruta-que-no-existe-xyz123 -> 307 /sign-in?next=...). Tras iniciar
 * sesión aterrizaba en el 404, pero para un visitante, un monitor o un
 * buscador la ruta inexistente parecía una página privada.
 *
 * Con este registro, `requiresSession` solo protege rutas conocidas no
 * públicas; lo desconocido pasa al enrutador de Next, que responde su
 * 404 (app/not-found.tsx) con o sin sesión. No abre ningún dato: una
 * ruta que no existe no renderiza nada privado.
 *
 * La lista se mantiene a mano porque el middleware (edge) no puede leer
 * el sistema de ficheros, pero NO puede desincronizarse en silencio:
 * `tests/unit/routes/known-routes.test.ts` recorre `las page.tsx de app/` y
 * exige igualdad exacta con esta lista. Si añades una página, el test
 * te dice que la registres aquí (y si es pública, también en
 * lib/auth/session-gate.ts).
 *
 * Módulo puro (sin alias `@/`, sin APIs de Next/Node), como
 * session-gate, para que los guards de scripts/ lo prueben tal cual.
 */
export const KNOWN_ROUTE_PATTERNS: readonly string[] = [
    '/',
    '/alerts',
    '/calendar',
    '/calendar/dividendos',
    '/calendar/ipos',
    '/calendar/resultados',
    '/calendar/suscripcion',
    '/comparador',
    '/comunidad',
    '/comunidad-de-tesis',
    '/comunidad/inversor/[username]',
    '/cookies',
    '/corporate-actions',
    '/cripto',
    '/cuellos',
    '/cuenta-pendiente',
    '/dca',
    '/deals',
    '/deals/[id]',
    '/demo',
    '/developers',
    '/discover',
    '/ejemplo',
    '/empresa/[ticker]',
    '/en',
    '/estado',
    '/export',
    '/forgot-password',
    '/help',
    '/hoy',
    '/inicio',
    '/insider',
    '/inversores',
    '/inversores/[slug]',
    '/inversores/aprender',
    '/inversores/cartas',
    '/inversores/cartas/[id]',
    '/inversores/conceptos',
    '/inversores/conceptos/[slug]',
    '/knowledge',
    '/knowledge-graph',
    '/l/[token]',
    '/macro-calendar',
    '/mercados',
    '/metodologia',
    '/moderacion',
    '/ownership',
    '/paper-trading',
    '/plan',
    '/politicos',
    '/portfolio',
    '/portfolio/intelligence',
    '/portfolio/laboratorio',
    '/portfolio/riesgo',
    '/portfolio/stress',
    '/portfolio/what-if',
    '/precios',
    '/privacidad',
    '/propicks',
    '/propicks/estrategias',
    '/recomendaciones',
    '/resumenes',
    '/research',
    '/research/[ticker]',
    '/research/[ticker]/decision-lessons',
    '/research/[ticker]/driver-assumptions',
    '/research/[ticker]/filings',
    '/research/[ticker]/financial-terminal',
    '/research/[ticker]/foro',
    '/research/[ticker]/informe',
    '/research/[ticker]/management-credibility',
    '/research/[ticker]/share-capital',
    '/research/[ticker]/shorts',
    '/research/[ticker]/tesis',
    '/research/assistant',
    '/research/moat-ranking',
    '/research/news',
    '/research/sources',
    '/reset-password',
    '/risk',
    '/screener',
    '/screener/backtest',
    '/screener/fosos',
    '/screeners',
    '/screeners/[screenId]',
    '/search',
    '/security',
    '/settings',
    '/settings/conexiones',
    '/settings/dca',
    '/settings/dca-alertas',
    '/settings/fiscalidad',
    '/settings/ia',
    '/settings/perfil',
    '/sign-in',
    '/sign-up',
    '/stocks/[symbol]',
    '/t/[token]',
    '/taxes',
    '/taxes/cosecha',
    '/temas',
    '/terminos',
    '/track-record',
    '/watchlist',
];

/** Rutas de metadatos/fichero que Next sirve fuera de `page.tsx`. */
const KNOWN_FILE_ROUTES = new Set([
    '/.well-known/api-catalog',
    '/.well-known/mcp.json',
    '/.well-known/security.txt',
    '/favicon.ico',
    '/icon.svg',
    '/manifest.webmanifest',
    '/robots.txt',
    '/sitemap.xml',
    '/sw.js',
]);

function matchesPattern(pattern: string, segments: readonly string[]): boolean {
    const parts = pattern.split('/').filter(Boolean);
    if (parts.length !== segments.length) return false;
    return parts.every((part, i) =>
        part.startsWith('[') && part.endsWith(']') ? segments[i].length > 0 : part === segments[i],
    );
}

/** ¿Existe esta ruta como página (o fichero de metadatos) de la app? */
export function isKnownRoute(pathname: string): boolean {
    // Next normaliza la barra final (/portfolio/ -> /portfolio); la
    // decisión de sesión debe ver la misma ruta que verá el enrutador.
    const normalized = pathname.length > 1 && pathname.endsWith('/') ? pathname.slice(0, -1) : pathname;
    if (KNOWN_FILE_ROUTES.has(normalized)) return true;
    const segments = normalized.split('/').filter(Boolean);
    return KNOWN_ROUTE_PATTERNS.some((pattern) => matchesPattern(pattern, segments));
}
