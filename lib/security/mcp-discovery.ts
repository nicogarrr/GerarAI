import { createTranslator } from '@/lib/i18n/translate';

/**
 * Contenido de `/.well-known/mcp.json`: discovery público del servidor
 * MCP de solo lectura, para que un cliente (o un agente) encuentre el
 * endpoint, el transporte y cómo autenticarse sin raspar la landing.
 *
 * Solo metadatos: ninguna clave, ningún dato de cuenta y ninguna lista
 * de herramientas (esa depende de los scopes de cada clave y la da
 * `tools/list` ya autenticado). Sin sandbox anónimo: el OpenAPI y la
 * documentación son públicos, los datos exigen clave propia.
 *
 * Módulo puro, como security-txt: la ruta lo sirve y el guard de
 * paridad lo prueba sin levantar Next.
 */

export const MCP_ENDPOINT = 'https://gerarai.es/api/mcp';
export const MCP_PROTOCOL_VERSIONS = ['2024-11-05', '2025-03-26', '2025-06-18'] as const;

export function buildMcpDiscovery(): Record<string, unknown> {
    // El JSON de discovery es una representación pública cacheada; el
    // idioma no depende de las cabeceras ni de las cookies de la petición.
    const t = createTranslator('es');
    return {
        name: 'gerarai-solo-lectura',
        title: t('security.mcpDiscovery.title'),
        description: t('security.mcpDiscovery.description'),
        version: '2',
        endpoint: MCP_ENDPOINT,
        transport: {
            type: 'streamable-http',
            method: 'POST',
            note: t('security.mcpDiscovery.transportNote'),
            protocolVersions: [...MCP_PROTOCOL_VERSIONS],
        },
        authentication: {
            type: 'api-key',
            headers: ['Authorization: Bearer <clave>', 'X-API-Key: <clave>'],
            createKeyAt: 'https://gerarai.es/settings/conexiones',
            note: t('security.mcpDiscovery.authenticationNote'),
        },
        readOnly: true,
        cors: {
            enabled: false,
            note: t('security.mcpDiscovery.corsNote'),
        },
        sandbox: null,
        links: {
            developers: 'https://gerarai.es/developers',
            openapi: 'https://gerarai.es/api/v1/openapi.json?format=raw',
            documentation: 'https://github.com/nicogarrr/GerarAI/blob/main/docs/MCP_SOLO_LECTURA.md',
        },
    };
}
