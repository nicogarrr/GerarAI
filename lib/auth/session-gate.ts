// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { isKnownRoute } from '../routing/known-routes.ts';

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
 * Solo se protege lo que EXISTE y no es público: una ruta desconocida no
 * exige sesión, pasa al enrutador y Next responde su 404 real. Antes todo
 * lo no listado redirigía a /sign-in (307), así que una URL inventada
 * parecía una página privada y el 404 solo aparecía tras iniciar sesión
 * (medido en producción 2026-12-14). El registro de rutas conocidas y su
 * guard anti-desincronización viven en lib/routing/known-routes.ts.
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
    // Ejemplo público de research (QA 15-dic-2026): ficha de muestra con
    // datos SEC, fuente y fecha; sin sesión y sin datos de mercado en vivo.
    '/ejemplo',
    // Landing en inglés y demo pública sin cuenta (directorios/agentes):
    // mismo criterio que /ejemplo, datos de muestra etiquetados.
    '/en',
    '/demo',
    // Documentación pública de la API (app/(public)/developers): al
    // registrarla como ruta conocida hay que declararla pública, o el
    // middleware la cerraría tras sesión (auditoría 2026-12-15, G5).
    '/developers',
    // Puerta pública de la comunidad (normas y conteos agregados): el
    // hub /comunidad sigue exigiendo sesión.
    '/comunidad-de-tesis',
    '/forgot-password',
    '/reset-password',
    // RFC 9116: el canal de reporte responsable se lee sin sesion.
    '/.well-known/security.txt',
    // Discovery MCP: metadatos públicos sin clave ni datos (la clave
    // solo viaja al POST /api/mcp, que se autentica solo).
    '/.well-known/mcp.json',
    // Catálogo de APIs (RFC 9727): punteros públicos al OpenAPI y al
    // discovery MCP, sin clave ni datos.
    '/.well-known/api-catalog',
]);

export function requiresSession(pathname: string): boolean {
    // Cada handler de API se autentica solo; una redirección del middleware
    // rompería los clientes de API.
    if (pathname.startsWith('/api/')) return false;
    // Enlaces públicos con token (tesis /t/, lista compartida /l/): el
    // token de la URL es la única credencial. Sin la exención de /l/, el
    // enlace de lista compartida expulsaba a /sign-in a quien no tenía
    // cuenta, aunque la página vive en (public) y se anuncia como pública.
    if (pathname.startsWith('/t/') || pathname.startsWith('/l/')) return false;
    // Fichas públicas de empresa (/empresa/[ticker]): solo existe el
    // subconjunto curado de lib/public/public-companies.ts; un ticker no
    // curado pasa al 404 de la página, sin abrir /research/[ticker].
    if (pathname.startsWith('/empresa/')) return false;
    if (PUBLIC_PATHS.has(pathname)) return false;
    // Ruta inexistente: no es una página privada, es un 404. Dejarla pasar
    // para que Next responda app/not-found.tsx con su código real.
    if (!isKnownRoute(pathname)) return false;
    return true;
}
