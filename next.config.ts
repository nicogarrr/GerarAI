import type { NextConfig } from "next";
import { readFileSync } from "node:fs";
import { join } from "node:path";

function readPackageVersion(): string {
    try {
        const pkg = JSON.parse(readFileSync(join(process.cwd(), "package.json"), "utf8")) as { version?: unknown };
        return typeof pkg.version === "string" ? pkg.version.trim() : "";
    } catch {
        return "";
    }
}

function readBuildSha(): string {
    // Preserve Vercel precedence when valid; an empty/malformed placeholder
    // must not mask Oracle's pinned build or be truncated into a different SHA.
    for (const source of [process.env.VERCEL_GIT_COMMIT_SHA, process.env.APP_BUILD_SHA]) {
        const sha = source?.trim();
        if (sha && /^[0-9a-f]{40}$/i.test(sha)) return sha;
    }
    return '';
}

// Descubrimiento para agentes (RFC 8288): dónde viven el catálogo de
// APIs (RFC 9727), el OpenAPI importable y el índice llms.txt.
const AGENT_DISCOVERY_LINK =
    '</.well-known/api-catalog>; rel="api-catalog", ' +
    '</api/v1/openapi.json?format=raw>; rel="service-desc"; ' +
    'type="application/vnd.oai.openapi+json;version=3.1", ' +
    '</llms.txt>; rel="describedby"; type="text/plain"';

const nextConfig: NextConfig = {
    distDir: process.env.NEXT_DIST_DIR ?? '.next',
    // pdfkit carga sus fuentes base 14 desde node_modules en runtime. Si el
    // bundler lo mete en un chunk de Next, `path.dirname(require.resolve())`
    // deja de existir en standalone y el PDF de tesis responde 500 con
    // «Cannot load the standard font Helvetica». Mantenerlo externo conserva
    // su paquete y sus standard-fonts en la imagen final.
    serverExternalPackages: ['pdfkit'],
    devIndicators: false,
    outputFileTracingIncludes: { '/temas': ['./data/theme-fundamentals/*.json'] },
    /* Performance optimizations */
    compress: false, // Caddy owns response compression in the VM.
    poweredByHeader: false,
    productionBrowserSourceMaps: false, // Disable source maps in production for smaller bundle
    
    // Configuración vacía para Turbopack (Next.js 16+)
    // Necesario para evitar error de build con config webpack legacy
    turbopack: {},
    
    // Optimize images
    images: {
        /*
         * Las miniaturas de noticias llegan de CDNs arbitrarios (Finnhub
         * `banner_image`, Alpha Vantage, NewsAPI `urlToImage`, MarketAux), no de
         * un unico host. Con la lista cerrada en `i.ibb.co` el optimizador
         * respondia 400 y las miniaturas no se veian. `unoptimized` lo ocultaba
         * a costa de servir el original a full resolucion para un thumbnail de
         * 128px: peor LCP y peor CLS de lo que academia.
         *
         * El riesgo SSRF sigue acotado: Next bloquea por defecto las IPs
         * locales y privadas (`images.dangerouslyAllowLocalIP` sigue en false)
         * y limita las redirecciones a 3.
         */
        remotePatterns: [
            {
                protocol: 'https',
                hostname: '**',
                port: '',
                pathname: '/**',
            },
        ],
        formats: ['image/webp', 'image/avif'], // Modern formats for better performance
        // A17: sin minimumCacheTTL el optimizador revalida cada variante
        // casi al momento (defecto 60 s): la primera transformacion de
        // cada tamano cuesta ~1,4 s extra sobre el suelo (medido A16,
        // TTFB frio 2,21 s) y se repite en cuanto expira. Las fuentes
        // (miniaturas de noticias y capturas de landing) no cambian bajo
        // la misma URL en el dia; 24 h de suelo y el navegador/CDN
        // revalidan despues. Si una captura se sustituye con el mismo
        // nombre, el cambio tarda como mucho ese dia en verse.
        minimumCacheTTL: 86400,
        deviceSizes: [640, 750, 828, 1080, 1200, 1920, 2048, 3840],
        imageSizes: [16, 32, 48, 64, 96, 128, 256, 384],
    },
    
    // Optimize bundling
    experimental: {
        // Retardo de navegacion (retest dd8df1b4): desde Next 15 la cache
        // de router del cliente para paginas dinamicas vale 0 s, asi que
        // CADA clic del menu (tambien volver a una pantalla vista hace
        // 5 s: Inicio -> Cartera -> Inicio) pedia el RSC entero al
        // servidor y la pantalla anterior se quedaba hasta el primer
        // trozo. Con 30 s (el defecto de Next 14) revisitar una ruta
        // recien vista es instantaneo y sin peticion; pasado el plazo se
        // vuelve a pedir. No es cache de datos de servidor: una server
        // action que revalida (revalidatePath/updateTag) o un
        // router.refresh() vacian esta cache, y los paneles con
        // cotizacion en vivo ya se refrescan al montar. Las cifras
        // llevan su fecha/hora de dato, nunca se presentan como de
        // ahora si vienen de esta ventana.
        staleTimes: { dynamic: 30 },
        optimizePackageImports: ['lucide-react', 'recharts'], // Tree-shake large dependencies
        serverActions: {
            // 16mb: producción propia (gerarai.es), sin el corte de ~4,5 MB
            // de Vercel Hobby. El backend acepta documentos de hasta 15 MB
            // (MAX_DOCUMENT_BYTES); 16 MB deja margen al multipart para que
            // un archivo de 15 MB llegue y sea el backend quien decida. La
            // UI avisa al elegir archivos > 15 MB (FileUploadInput.tsx).
            bodySizeLimit: '16mb',
        },
    },
    
    // SHA del build para los informes de errores del navegador (el backend descarta
    // ChunkLoadError de builds viejos comparando con su APP_BUILD_SHA).
    env: {
        NEXT_PUBLIC_BUILD_SHA: readBuildSha(),
        // Fuente única para la versión visible de la aplicación.
        NEXT_PUBLIC_APP_VERSION: readPackageVersion(),
    },

    typescript: {
        ignoreBuildErrors: false, // Habilitar verificación de TypeScript
    },
    
    // Docker needs standalone output; Vercel packages Next.js itself.
    ...(process.env.VERCEL ? {} : { output: 'standalone' as const }),
    
    // CSP: la fija el middleware (`middleware.ts` + `lib/security/csp.ts`)
    // con un nonce por petición, así `script-src` ya no lleva 'unsafe-inline'
    // en producción. No puede vivir aquí: una cabecera estática no puede
    // noncear los scripts inline de bootstrap/RSC que inyecta Next (sin nonce
    // la app no hidrata), y una CSP aquí SUMARÍA una segunda política a la
    // del middleware (el navegador exige cumplir ambas). 'unsafe-inline' en
    // style-src lo necesitan los estilos inline de React/Tailwind.

    // Las redirecciones de rutas históricas viven en el middleware
    // (lib/routing/legacy-redirects.ts): `redirects()` aquí respondía antes
    // del middleware y sin cabeceras de seguridad (sin HSTS ni CSP).
    async headers() {
        return [
            {
                // A17: capturas de la landing (public/landing/*.png, ~97 KB
                // la mayor) salian con max-age=0: cada visita anonima las
                // revalidaba contra el origen pagando el suelo TTFB entero.
                // Son activos versionados por despliegue, no datos: un dia
                // de cache con revalidacion en segundo plano una semana.
                source: '/landing/:path*',
                headers: [
                    {
                        key: 'Cache-Control',
                        value: 'public, max-age=86400, stale-while-revalidate=604800'
                    },
                ],
            },
            {
                // Iconos y portada social (public/assets/**): mismo trato
                // que las capturas de la landing. Sin esto cada visita
                // revalidaba los iconos contra el origen.
                source: '/assets/:path*',
                headers: [
                    {
                        key: 'Cache-Control',
                        value: 'public, max-age=86400, stale-while-revalidate=604800'
                    },
                ],
            },
            {
                // La portada, su versión inglesa y /developers anuncian
                // el descubrimiento en cabecera, sin raspar el HTML.
                source: '/',
                headers: [{ key: 'Link', value: AGENT_DISCOVERY_LINK }],
            },
            {
                source: '/:page(en|developers)',
                headers: [{ key: 'Link', value: AGENT_DISCOVERY_LINK }],
            },
            {
                source: '/:path*',
                headers: [
                    {
                        key: 'X-DNS-Prefetch-Control',
                        value: 'on'
                    },
                    {
                        key: 'X-Frame-Options',
                        value: 'SAMEORIGIN'
                    },
                    {
                        key: 'X-Content-Type-Options',
                        value: 'nosniff'
                    },
                    {
                        key: 'Referrer-Policy',
                        value: 'strict-origin-when-cross-origin'
                    },
                    {
                        // Solo se apagan capacidades que la app no usa en
                        // ningun sitio (verificado por barrido A17: sin
                        // PaymentRequest/USB/Bluetooth/Serial/HID/MIDI ni
                        // captura de pantalla). fullscreen NO se toca: los
                        // videos de YouTube incrustados lo necesitan.
                        key: 'Permissions-Policy',
                        value: 'camera=(), microphone=(), geolocation=(), payment=(), usb=(), bluetooth=(), serial=(), hid=(), midi=(), display-capture=()'
                    },
                    {
                        // Aísla el contexto de navegación: una ventana abierta
                        // desde otro origen no conserva window.opener.
                        key: 'Cross-Origin-Opener-Policy',
                        value: 'same-origin'
                    },
                    {
                        key: 'Strict-Transport-Security',
                        value: 'max-age=63072000; includeSubDomains; preload'
                    },
                ],
            },
        ];
    },
};

export default nextConfig;
