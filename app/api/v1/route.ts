import { randomUUID } from 'node:crypto';
import { NextResponse } from 'next/server';
import { DEFAULT_LOCALE } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';

const t = createTranslator(DEFAULT_LOCALE);

/**
 * Raíz de la API pública v1 (GET /api/v1). No es un endpoint de datos: sin
 * esta ruta caía en la catch-all genérica de /api y respondía el error
 * viejo {error: "…"} sin code ni request_id, rompiendo el contrato que
 * /developers promete para toda la v1. Responde el error estándar con
 * puntero a la documentación, para cualquier método.
 */
function notFound() {
    const requestId = randomUUID().replaceAll('-', '').slice(0, 16);
    return NextResponse.json(
        {
            error: {
                code: 'not_found',
                message: t('errors.relay.publicRootNotFound'),
                request_id: requestId,
            },
        },
        {
            status: 404,
            headers: {
                Allow: 'GET, HEAD',
                'Cache-Control': 'no-store',
                'X-Request-Id': requestId,
            },
        },
    );
}

export { notFound as GET, notFound as POST, notFound as PUT, notFound as PATCH, notFound as DELETE };

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';
