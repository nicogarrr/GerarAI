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
    return {
        name: 'gerarai-solo-lectura',
        title: 'GerarAI (solo lectura)',
        description:
            'Servidor MCP de solo lectura de GerarAI: empresas, valoración, '
            + 'tesis, watchlist, screener, comunidad y cartera de la cuenta '
            + 'dueña de la clave. Investigación, no asesoramiento financiero.',
        version: '2',
        endpoint: MCP_ENDPOINT,
        transport: {
            type: 'streamable-http',
            method: 'POST',
            note: 'JSON-RPC 2.0 sin lote ni SSE: initialize, ping, tools/list y tools/call. Cuerpo máximo 64 KB.',
            protocolVersions: [...MCP_PROTOCOL_VERSIONS],
        },
        authentication: {
            type: 'api-key',
            headers: ['Authorization: Bearer <clave>', 'X-API-Key: <clave>'],
            createKeyAt: 'https://gerarai.es/settings/conexiones',
            note: 'La misma clave de la API pública v1; sus scopes deciden qué herramientas se anuncian. Sin clave válida: 401 JSON-RPC (-32001).',
        },
        readOnly: true,
        cors: {
            enabled: false,
            note: 'Sin CORS: conecta desde tu cliente MCP o tu servidor, nunca con la clave en código de navegador.',
        },
        sandbox: null,
        links: {
            developers: 'https://gerarai.es/developers',
            openapi: 'https://gerarai.es/api/v1/openapi.json?format=raw',
            documentation: 'https://github.com/nicogarrr/GerarAI/blob/main/docs/MCP_SOLO_LECTURA.md',
        },
    };
}
