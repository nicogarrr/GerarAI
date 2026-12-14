/**
 * Qué rutas exigen cookie de sesión en el middleware.
 *
 * Vive en un módulo puro (sin alias `@/`, sin APIs de Next/Node) para que el
 * guard `scripts/middleware-guard.test.ts` pruebe la decisión real y no una
 * expresión regular sobre el código fuente.
 *
 * El `matcher` del middleware es deliberadamente más ancho que esta lista:
 * también cubre las páginas públicas y `/api/*` para que TODAS las
 * respuestas HTML lleven la CSP con nonce. La decisión de sesión es esta.
 *
 * La lista es de rutas AUTENTICADAS conocidas (primer segmento de cada
 * carpeta de `app/(root)/`), no de públicas: una ruta que no existe no
 * exige sesión, así Next responde su 404 real en vez de redirigir a
 * /sign-in (antes cualquier URL inventada expulsaba al visitante al login
 * y el 404 solo se veía con sesión). Añadir una página a `app/(root)/`
 * exige añadir su primer segmento aquí; el layout de `(root)` sigue
 * exigiendo sesión válida en servidor, así que olvidar el segmento no
 * abre la página, solo pierde el corte temprano del middleware.
 */
const AUTHENTICATED_SEGMENTS = new Set([
    'alerts',
    'calendar',
    'comparador',
    'comunidad',
    'corporate-actions',
    'cripto',
    'cuellos',
    'dca',
    'deals',
    'discover',
    'export',
    'inicio',
    'insider',
    'inversores',
    'knowledge',
    'knowledge-graph',
    'macro-calendar',
    'mercados',
    'moderacion',
    'ownership',
    'paper-trading',
    'plan',
    'politicos',
    'portfolio',
    'propicks',
    'recomendaciones',
    'research',
    'risk',
    'screener',
    'screeners',
    'search',
    'security',
    'settings',
    'stocks',
    'taxes',
    'temas',
    'track-record',
    'watchlist',
]);

export function requiresSession(pathname: string): boolean {
    // Cada handler de API se autentica solo; una redirección del middleware
    // rompería los clientes de API.
    if (pathname.startsWith('/api/')) return false;
    // Enlaces públicos con token (tesis /t/, lista compartida /l/): el
    // token de la URL es la única credencial.
    if (pathname.startsWith('/t/') || pathname.startsWith('/l/')) return false;
    const segment = pathname.split('/')[1] ?? '';
    return AUTHENTICATED_SEGMENTS.has(segment);
}
