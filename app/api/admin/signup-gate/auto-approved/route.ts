import { NextRequest, NextResponse } from 'next/server';

import { GATE_ADMIN_NO_STORE as NO_STORE, denyGateAdmin } from '@/lib/auth/signup-gate-admin';
import { listAutoApproved, revokeAutoApproved, type RevokeResult } from '@/lib/auth/signup-gate-store';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

/**
 * Cuentas autoaprobadas en las ultimas 24 h y su revocacion.
 *
 * Mismo token que el interruptor (`Authorization: Bearer gate.<exp>.<firma>`, ver
 * scripts/mint-signup-gate-token.mjs). Solo se pueden revocar cuentas que la
 * puerta aprobo en esas 24 h: ni cuentas manuales ni las de siempre.
 *
 *   GET                                       -> {"accounts": [{userId,email,name,approvedAt,accountStatus}]}
 *   POST application/json {"userId":"<id>"}  -> la cuenta pasa a `rejected` y se cierran sus sesiones
 *                                              (200 con `warning` si no se pudo marcar aplicada su aprobacion;
 *                                              503 sin tocar la cuenta si no se pudo registrar la decision)
 *
 * Limite conocido: una cookie de sesion con cache puede seguir valiendo unos minutos
 * tras cerrar la sesion en Mongo.
 */
const STATUS: Record<Exclude<RevokeResult, 'revoked' | 'revoked_record_not_finalized'>, number> = {
    invalid_id: 400,
    not_auto_approved: 404,
    not_found: 404,
    not_active: 409,
};

export async function GET(request: NextRequest) {
    const refused = await denyGateAdmin(request);
    if (refused) return refused;
    try {
        return NextResponse.json({ accounts: await listAutoApproved() }, { headers: NO_STORE });
    } catch {
        return NextResponse.json({ error: 'unavailable' }, { status: 503, headers: NO_STORE });
    }
}

export async function POST(request: NextRequest) {
    const refused = await denyGateAdmin(request);
    if (refused) return refused;
    if (!(request.headers.get('content-type') ?? '').toLowerCase().startsWith('application/json')) {
        return NextResponse.json({ error: 'unsupported_media_type' }, { status: 415, headers: NO_STORE });
    }
    const body: unknown = await request.json().catch(() => null);
    const userId = (body as { userId?: unknown } | null)?.userId;
    try {
        const result = await revokeAutoApproved(userId);
        if (result === 'revoked') return NextResponse.json({ revoked: true, userId }, { headers: NO_STORE });
        if (result === 'revoked_record_not_finalized') {
            return NextResponse.json({ revoked: true, userId, warning: 'approval_record_not_finalized' }, { headers: NO_STORE });
        }
        return NextResponse.json({ error: result }, { status: STATUS[result], headers: NO_STORE });
    } catch {
        return NextResponse.json({ error: 'unavailable' }, { status: 503, headers: NO_STORE });
    }
}
