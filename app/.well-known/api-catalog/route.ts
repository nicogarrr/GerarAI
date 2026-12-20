import { buildApiCatalog } from '@/lib/security/api-catalog';

/**
 * Catálogo de APIs públicas (/.well-known/api-catalog, RFC 9727).
 * Sin sesión y sin datos: solo dónde vive la descripción de cada API
 * (OpenAPI de la v1, discovery del MCP) y su documentación. El tipo
 * `application/linkset+json` es el que el RFC asigna a este recurso;
 * servirlo como JSON genérico lo haría invisible para las herramientas
 * que buscan el catálogo por su tipo.
 */
export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

export function GET() {
    return Response.json(buildApiCatalog(), {
        headers: {
            'Content-Type': 'application/linkset+json',
            'Cache-Control': 'public, max-age=86400',
        },
    });
}
