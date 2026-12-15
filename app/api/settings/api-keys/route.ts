import { NextResponse } from 'next/server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { jsonBody, researchRequest } from '@/lib/research/client';
import { AppError } from '@/lib/types/errors';
import type { ApiKeysList, CreatedApiKey } from '@/lib/settings/api-keys';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

/**
 * Gestión de claves de la API pública con la sesión del usuario: el backend
 * resuelve tenant/usuario de la firma HMAC, así que una clave solo puede
 * crearse, listarse y revocarse para la propia cuenta.
 */
function errorResponse(error: unknown) {
    const status = error instanceof AppError ? error.statusCode : 502;
    const message =
        error instanceof Error ? error.message : 'No se pudo completar la operación.';
    return NextResponse.json(
        { error: { code: 'api_keys_error', message } },
        { status, headers: { 'Cache-Control': 'no-store' } },
    );
}

export async function GET() {
    try {
        await requireAuthenticatedUser();
        const payload = await researchRequest<{ data: ApiKeysList }>(
            '/api/settings/api-keys',
        );
        return NextResponse.json(payload.data, {
            headers: { 'Cache-Control': 'no-store' },
        });
    } catch (error) {
        return errorResponse(error);
    }
}

export async function POST(request: Request) {
    try {
        await requireAuthenticatedUser();
        const body = await request.json().catch(() => null);
        if (!body || typeof body !== 'object') {
            return NextResponse.json(
                { error: { code: 'validation_error', message: 'Cuerpo JSON no válido.' } },
                { status: 422, headers: { 'Cache-Control': 'no-store' } },
            );
        }
        const payload = await researchRequest<{ data: CreatedApiKey }>(
            '/api/settings/api-keys',
            { method: 'POST', body: jsonBody(body) },
        );
        return NextResponse.json(payload.data, {
            status: 201,
            headers: { 'Cache-Control': 'no-store' },
        });
    } catch (error) {
        return errorResponse(error);
    }
}
