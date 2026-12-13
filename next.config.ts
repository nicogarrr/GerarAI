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
        optimizePackageImports: ['lucide-react', 'recharts'], // Tree-shake large dependencies
        serverActions: {
            // 4mb: Vercel Hobby corta el body de las server actions en ~4.5 MB;
            // un límite mayor solo cambia el error local por un fallo silencioso
            // en producción. La UI avisa al elegir archivos > 4 MB
            // (components/forms/FileUploadInput.tsx).
            bodySizeLimit: '4mb',
        },
    },
    
    // SHA del build para los informes de errores del navegador (el backend descarta
    // ChunkLoadError de builds viejos comparando con su APP_BUILD_SHA).
    env: {
        NEXT_PUBLIC_BUILD_SHA: (process.env.VERCEL_GIT_COMMIT_SHA ?? process.env.APP_BUILD_SHA ?? '').slice(0, 40),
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

    // Headers for better caching and security
    async redirects() {
        return [
            { source: '/research/settings', destination: '/settings', permanent: true },
            { source: '/movers', destination: '/screener?vista=subidas', permanent: true },
            // /stocks/[symbol] ya redirige a /research/[symbol]; el índice /stocks daba 404.
            // La lista principal de acciones es «Explorar acciones» (/screener).
            { source: '/stocks', destination: '/screener', permanent: true },
            { source: '/methodology', destination: '/metodologia', permanent: true },
            // Carteras se fusiona en Inversores (decisión de Nico, 2026-10-20): la ruta vieja redirige.
            { source: '/inversores/carteras', destination: '/inversores', permanent: true },
            // /inversores/mas-compradas y /inversores/solape pasan a ser vistas
            // de Movimientos 13F (/ownership). Decision de Nico (WhatsApp 2026-10-20 00:59):
            // fusionar las pestañas del hub Inversores/Senales de 10 a 4.
            { source: '/inversores/mas-compradas', destination: '/ownership?vista=mas-compradas', permanent: true },
            { source: '/inversores/solape', destination: '/ownership?vista=solape', permanent: true },
            // Canales y Vídeos retirados (Nico, 2026-12-13): canales era una
            // lista estática sin uso y vídeos salía vacío en 34 de 37
            // inversores. Los enlaces viejos (con ?inversor= incluido, la
            // query se descarta) aterrizan en destinos vivos, no en 404.
            { source: '/inversores/canales', destination: '/inversores/aprender', permanent: true },
            { source: '/inversores/videos', destination: '/inversores', permanent: true },
            // /research/sources duplicaba el inventario e importacion de
            // documentos que ya viven en la pestana Fuentes de cada ficha
            // (Nico, 2026-12-13: innecesaria). Enlaces viejos a Research.
            { source: '/research/sources', destination: '/research', permanent: true },
        ];
    },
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
