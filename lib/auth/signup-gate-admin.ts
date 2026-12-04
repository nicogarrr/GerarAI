import { NextRequest, NextResponse } from 'next/server';

import { hashIp } from '@/lib/access-request-ip';
import { verifyGateAdminToken } from '@/lib/auth/signup-gate';
import { gateClientIp } from '@/lib/auth/signup-gate-hook';
import { incrementCounter } from '@/lib/auth/signup-gate-store';

/** Autenticacion comun de los endpoints admin de la puerta de altas (token con alcance `gate`). */
export const GATE_ADMIN_NO_STORE = { 'Cache-Control': 'no-store' };
const MAX_FAILED_PER_MINUTE = 10;
const NO_STORE = GATE_ADMIN_NO_STORE;

function bearer(request: NextRequest): string | null {
    const header = request.headers.get('authorization') ?? '';
    return header.startsWith('Bearer ') ? header.slice(7).trim() : null;
}

/** null = autorizado; si no, la respuesta de rechazo (con limite de intentos fallidos). */
export async function denyGateAdmin(request: NextRequest): Promise<NextResponse | null> {
    const secret = process.env.BETTER_AUTH_SECRET;
    if (verifyGateAdminToken(bearer(request), secret)) return null;
    try {
        const ipHash = hashIp(gateClientIp(request.headers) ?? 'unknown', secret ?? '');
        const failed = await incrementCounter(`gateadmin:${ipHash}:${Math.floor(Date.now() / 60_000)}`, 5 * 60_000);
        if (failed > MAX_FAILED_PER_MINUTE) {
            return NextResponse.json({ error: 'rate_limited' }, { status: 429, headers: NO_STORE });
        }
    } catch {
        // Sin contador no se puede limitar; el rechazo sigue siendo 401.
    }
    return NextResponse.json({ error: 'unauthorized' }, { status: 401, headers: NO_STORE });
}
