/**
 * Contenido de `/.well-known/api-catalog` (RFC 9727): el catálogo que un
 * agente o una herramienta de descubrimiento lee para encontrar, sin
 * raspar HTML, dónde vive la descripción de cada API pública de GerarAI.
 *
 * Formato linkset (RFC 9264): cada entrada ancla una API y enlaza su
 * descripción máquina (`service-desc`: el OpenAPI importable de la v1 y
 * el discovery del MCP), su documentación humana (`service-doc`) y su
 * estado (`status`). Solo metadatos públicos: ninguna clave y ningún
 * dato de cuenta; los datos de la v1 y las herramientas MCP siguen
 * exigiendo la clave propia de cada usuario.
 *
 * Módulo puro, como mcp-discovery: la ruta lo sirve y el guard de
 * paridad lo prueba sin levantar Next.
 */

export const API_CATALOG_URL = 'https://gerarai.es/.well-known/api-catalog';
export const OPENAPI_URL = 'https://gerarai.es/api/v1/openapi.json?format=raw';

export function buildApiCatalog(): Record<string, unknown> {
    return {
        linkset: [
            {
                anchor: 'https://gerarai.es/api/v1',
                'service-desc': [
                    {
                        href: OPENAPI_URL,
                        type: 'application/vnd.oai.openapi+json;version=3.1',
                    },
                ],
                'service-doc': [
                    { href: 'https://gerarai.es/developers', type: 'text/html' },
                    {
                        href: 'https://github.com/nicogarrr/GerarAI/blob/main/docs/api-publica.md',
                        type: 'text/markdown',
                    },
                ],
                status: [{ href: 'https://gerarai.es/estado', type: 'text/html' }],
            },
            {
                anchor: 'https://gerarai.es/api/mcp',
                'service-desc': [
                    {
                        href: 'https://gerarai.es/.well-known/mcp.json',
                        type: 'application/json',
                    },
                ],
                'service-doc': [
                    { href: 'https://gerarai.es/developers', type: 'text/html' },
                    {
                        href: 'https://github.com/nicogarrr/GerarAI/blob/main/docs/MCP_SOLO_LECTURA.md',
                        type: 'text/markdown',
                    },
                ],
                status: [{ href: 'https://gerarai.es/estado', type: 'text/html' }],
            },
        ],
    };
}
