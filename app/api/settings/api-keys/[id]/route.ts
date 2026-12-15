import { NextResponse } from 'next/server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';
import { AppError } from '@/lib/types/errors';
import type { ApiKeyInfo } from '@/lib/settings/api-keys';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

/** Revocar una clave propia (el backend acota por tenant de la sesión). */
export async function DELETE(
    _request: Request,
    { params }: { params: Promise<{ id: string }> },
) {
    try {
        await requireAuthenticatedUser();
        const { id } = await params;
        if (!/^\d+$/.test(id)) {
            return NextResponse.json(
                { error: { code: 'validation_error', message: 'Id de clave no válido.' } },
                { status: 422, headers: { 'Cache-Control': 'no-store' } },
            );
        }
        const payload = await researchRequest<{ data: { key: ApiKeyInfo } }>(
            `/api/settings/api-keys/${id}`,
            { method: 'DELETE' },
        );
        return NextResponse.json(payload.data, {
            headers: { 'Cache-Control': 'no-store' },
        });
    } catch (error) {
        const status = error instanceof AppError ? error.statusCode : 502;
        const message =
            error instanceof Error ? error.message : 'No se pudo revocar la clave.';
        return NextResponse.json(
            { error: { code: 'api_keys_error', message } },
            { status, headers: { 'Cache-Control': 'no-store' } },
        );
    }
}
