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
 * se descarta, como hacía `redirects()` (p. ej. `?inversor=` en canales),
 * salvo en los alias en español de abajo (`PRESERVE_QUERY`): son nombres
 * que la gente teclea o comparte con parámetros vivos del destino
 * (`/laboratorio?empresa=MSFT`, `/explorar?vista=...`), y perderlos
 * aterrizaba en la vista por defecto en vez de en la pedida. Los alias
 * públicos de lectura y acceso solo arrastran el idioma válido (`lang`).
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
    // La ayuda vive en /help (nombre histórico); en español la gente teclea
    // /ayuda y recibía 404 (auditoría experto 2026-12-15). Sin enlaces
    // internos a /ayuda: es alias tecleado/compartido, como /login.
    '/ayuda': '/help',
    '/register': '/sign-up',
    '/signup': '/sign-up',
    // El laboratorio de estrategias vive en /propicks/estrategias; el
    // Cerebro enlazaba a /strategy-lab (nombre del módulo del motor),
    // que no es una ruta de página y devolvía 404.
    '/strategy-lab': '/propicks/estrategias',
    // Nombres en inglés que enlazaban la portada, el Cerebro y enlaces ya
    // compartidos: las páginas viven con nombre en español y estas cinco
    // URL respondían 404 en producción (auditoría 2026-12-14). 308 al
    // destino real, antes del gating: sin sesión el destino protegido
    // sigue pidiendo entrar en /sign-in con ?next= al destino español.
    '/13f': '/ownership',
    '/themes': '/temas',
    '/bottlenecks': '/cuellos',
    '/crypto': '/cripto',
    // «Mis filtros» es la pestaña de filtros guardados del screener
    // (/screeners redirige allí); directo, sin doble salto.
    '/screener/filtros': '/screener?tab=filtros',
    // Alias en español tecleados/compartidos (auditoría 2026-12-15): las
    // páginas viven con nombre en inglés (/portfolio, /discover) y el
    // laboratorio cuelga de cartera; /cartera, /explorar y /laboratorio
    // daban 404. 308 antes del gating, como el resto: sin sesión el
    // destino protegido sigue pidiendo entrar con ?next= al destino real.
    '/cartera': '/portfolio',
    '/explorar': '/discover',
    '/laboratorio': '/portfolio/laboratorio',
    // Mismo hueco en acceso y alertas (re-auditoría 2026-12-16 sobre
    // producción 66f5e79d): /login, /register y /ayuda ya tenían alias,
    // pero teclear /registro, /entrar, /acceso o /alertas en español
    // devolvía 404. Destinos reales: /sign-up, /sign-in y /alerts.
    '/registro': '/sign-up',
    '/entrar': '/sign-in',
    '/acceso': '/sign-in',
    '/alertas': '/alerts',
    // Descubrimiento API/MCP (auditoría pública 2026-12-17): las rutas
    // canónicas existen (/developers, /api/v1/openapi.json?format=raw,
    // /.well-known/mcp.json, POST /api/mcp), pero las que un agente, un
    // directorio o una persona prueban primero respondían 404 —HTML en
    // /openapi.json, /docs o /mcp, y el JSON viejo de la catch-all en
    // /api/openapi.json o /api/docs—. Alias 308 al destino canónico, sin
    // abrir datos: el OpenAPI y el discovery ya son públicos y el MCP
    // sigue exigiendo clave propia en su POST.
    '/openapi.json': '/api/v1/openapi.json?format=raw',
    '/api/openapi.json': '/api/v1/openapi.json?format=raw',
    '/api/v1/openapi': '/api/v1/openapi.json?format=raw',
    '/.well-known/openapi.json': '/api/v1/openapi.json?format=raw',
    '/.well-known/mcp': '/.well-known/mcp.json',
    '/api/docs': '/developers',
    '/api-docs': '/developers',
    '/docs': '/developers',
    '/docs/api': '/developers',
    '/swagger': '/developers',
    '/redoc': '/developers',
};

/** Alias cuya query pertenece al destino y viaja con la redirección. */
const PRESERVE_QUERY: ReadonlySet<string> = new Set(['/cartera', '/explorar', '/laboratorio', '/alertas']);

/** Alias públicos: conservan la elección de idioma sin arrastrar otros parámetros. */
const PRESERVE_LANGUAGE: ReadonlySet<string> = new Set([
    '/ayuda', '/methodology', '/login', '/register', '/signup', '/registro', '/entrar', '/acceso',
]);

/**
 * Prefijos históricos con un segmento dinámico: el Cerebro emitía
 * `/companies/<ticker>` e `/investors/<slug>` (nombres del motor) como
 * URL de fuente, pero las fichas viven en `/research/<ticker>` e
 * `/inversores/<slug>`. Esos enlaces ya quedaron guardados en
 * conversaciones y avisos, así que el destino viejo redirige al real
 * en vez de responder 404. El segmento se valida y se recodifica: el
 * destino siempre es una ruta interna de un solo segmento.
 */
const LEGACY_PREFIX_REDIRECTS: Readonly<Record<string, string>> = {
    '/companies/': '/research/',
    '/investors/': '/inversores/',
};

const SAFE_SEGMENT = /^[A-Za-z0-9][A-Za-z0-9._~-]*$/;

export function legacyRedirect(pathname: string, search = '', method = 'GET'): string | null {
    // Barra final tecleada (/cartera/): mismo alias, sin depender de que
    // Next normalice antes de llegar al middleware.
    const normalized = pathname.length > 1 && pathname.endsWith('/') ? pathname.slice(0, -1) : pathname;
    // /mcp es el único alias que depende del método: quien lo abre en el
    // navegador busca qué es y cómo conectarse (discovery público), y un
    // cliente MCP mal configurado que hace POST ahí debe llegar al
    // endpoint real —el 308 conserva método, cuerpo y cabeceras en el
    // mismo origen, y la clave la sigue validando el backend—.
    if (normalized === '/mcp') {
        const verb = method.toUpperCase();
        return verb === 'GET' || verb === 'HEAD' ? '/.well-known/mcp.json' : '/api/mcp';
    }
    const exact = LEGACY_REDIRECTS[normalized];
    if (exact) {
        if (PRESERVE_QUERY.has(normalized) && search.startsWith('?') && search.length > 1) {
            return exact.includes('?') ? `${exact}&${search.slice(1)}` : `${exact}${search}`;
        }
        if (PRESERVE_LANGUAGE.has(normalized)) {
            const locale = new URLSearchParams(search).get('lang');
            if (locale === 'es' || locale === 'en') return `${exact}?lang=${locale}`;
        }
        return exact;
    }
    for (const [prefix, target] of Object.entries(LEGACY_PREFIX_REDIRECTS)) {
        if (!pathname.startsWith(prefix)) continue;
        const segment = pathname.slice(prefix.length);
        if (!SAFE_SEGMENT.test(segment)) return null;
        return `${target}${encodeURIComponent(segment)}`;
    }
    return null;
}
