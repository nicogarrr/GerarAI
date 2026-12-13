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
 */

/**
 * Páginas que no exigen sesión. Son las mismas que el antiguo `matcher`
 * excluía del gating.
 */
const PUBLIC_PATHS = new Set([
    '/',
    '/precios',
    '/metodologia',
    '/help',
    '/estado',
    '/privacidad',
    '/terminos',
    // Enlazada desde privacidad y términos: sin esto el enlace legal
    // expulsaba al visitante sin cuenta a /sign-in (auditoría r34).
    '/cookies',
    '/sign-in',
    '/sign-up',
    // Pantalla de estado tras el alta (autoSignIn=false) o el acceso
    // rechazado: la cuenta pendiente/rechazada NUNCA tiene sesión, así que
    // exigir cookie aquí la redirigía a /sign-in en bucle.
    '/cuenta-pendiente',
    '/forgot-password',
    '/reset-password',
    // RFC 9116: el canal de reporte responsable se lee sin sesion.
    '/.well-known/security.txt',
]);

export function requiresSession(pathname: string): boolean {
    // Cada handler de API se autentica solo; una redirección del middleware
    // rompería los clientes de API.
    if (pathname.startsWith('/api/')) return false;
    // Enlace público de tesis: el token de la URL es la única credencial.
    if (pathname.startsWith('/t/')) return false;
    return !PUBLIC_PATHS.has(pathname);
}
