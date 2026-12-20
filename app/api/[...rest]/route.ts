import { randomUUID } from 'node:crypto';
import { NextResponse } from 'next/server';
import { DEFAULT_LOCALE } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';

const t = createTranslator(DEFAULT_LOCALE);

/**
 * Red de seguridad para rutas de API inexistentes. Sin ella, Next sirve el
 * not-found HTML de las páginas y un cliente de API (sondas, el backend,
 * integraciones) recibe kilobytes de HTML en vez de un error parseable.
 * Las rutas reales (app/api/<ruta>/route.ts) tienen prioridad sobre esta
 * catch-all, así que solo responde a lo que no existe.
 *
 * La forma es la del contrato público v1 ({error: {code, message,
 * request_id}}), la misma que ya responde la raíz /api/v1: antes esta
 * catch-all era el último sitio con el {error: "…"} viejo, sin code ni
 * request_id, y quien probaba una ruta previsible pero inexistente
 * (/api/openapi.json, /api/docs, /api/v2/…) no recibía ni un puntero a
 * dónde vive el contrato real. Los enlaces son los canónicos públicos
 * (los mismos de llms.txt, agent-tools.json y el discovery MCP): solo
 * metadatos, ningún dato sin clave.
 */
export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

function notFound() {
    const requestId = randomUUID().replaceAll('-', '').slice(0, 16);
    return NextResponse.json(
        {
            error: {
                code: 'not_found',
                message: t('errors.relay.publicRootNotFound'),
                request_id: requestId,
            },
            links: {
                developers: 'https://gerarai.es/developers',
                openapi: 'https://gerarai.es/api/v1/openapi.json?format=raw',
                mcp_discovery: 'https://gerarai.es/.well-known/mcp.json',
                mcp_endpoint: 'https://gerarai.es/api/mcp',
                api_catalog: 'https://gerarai.es/.well-known/api-catalog',
                llms_full: 'https://gerarai.es/llms-full.txt',
            },
        },
        {
            status: 404,
            headers: { 'Cache-Control': 'no-store', 'X-Request-Id': requestId },
        },
    );
}

// HEAD lo atiende el propio Next reutilizando GET. Se declaran los métodos
// habituales: sin ellos una ruta inexistente diría 405 como si existiera.
export { notFound as GET, notFound as POST, notFound as PUT, notFound as PATCH, notFound as DELETE };
