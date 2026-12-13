/**
 * Redirecciones permanentes de rutas históricas, aplicadas por el middleware.
 *
 * Vivían en `redirects()` de `next.config.ts`, pero Next responde esas
 * redirecciones ANTES del middleware y sin aplicar `headers()`: en producción
 * (medido 2026-12-13, main-531f0847) salían sin HSTS, sin CSP y sin ninguna
 * cabecera de seguridad. En el middleware la respuesta lleva la CSP con
 * nonce y Next sí aplica `headers()` (igual que la redirección a /sign-in).
 *
 * Módulo puro (sin alias `@/`, sin APIs de Next/Node) para que
 * `scripts/middleware-guard.test.ts` pruebe el mapa real. La query original
 * se descarta, como hacía `redirects()` (p. ej. `?inversor=` en canales).
 */
const LEGACY_REDIRECTS: Readonly<Record<string, string>> = {
    '/research/settings': '/settings',
    '/movers': '/screener?vista=subidas',
    // /stocks/[symbol] ya redirige a /research/[symbol]; el índice /stocks daba 404.
    // La lista principal de acciones es «Explorar acciones» (/screener).
    '/stocks': '/screener',
    '/methodology': '/metodologia',
    // Carteras se fusiona en Inversores (decisión de Nico, 2026-10-20): la ruta vieja redirige.
    '/inversores/carteras': '/inversores',
    // /inversores/mas-compradas y /inversores/solape pasan a ser vistas
    // de Movimientos 13F (/ownership). Decision de Nico (WhatsApp 2026-10-20 00:59):
    // fusionar las pestañas del hub Inversores/Senales de 10 a 4.
    '/inversores/mas-compradas': '/ownership?vista=mas-compradas',
    '/inversores/solape': '/ownership?vista=solape',
    // Canales y Vídeos retirados (Nico, 2026-12-13): canales era una
    // lista estática sin uso y vídeos salía vacío en 34 de 37
    // inversores. Los enlaces viejos aterrizan en destinos vivos, no en 404.
    '/inversores/canales': '/inversores/aprender',
    '/inversores/videos': '/inversores',
    // Alias de acceso que la gente teclea: sin esto caían en el gating de
    // sesión (/sign-in?next=%2Flogin) y tras entrar aterrizaban en un 404.
    '/login': '/sign-in',
    '/register': '/sign-up',
    '/signup': '/sign-up',
};

export function legacyRedirect(pathname: string): string | null {
    return LEGACY_REDIRECTS[pathname] ?? null;
}
