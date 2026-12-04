import { NextRequest, NextResponse } from 'next/server';

import { hashIp } from '@/lib/access-request-ip';
import { verifyGateAdminToken } from '@/lib/auth/signup-gate';
import { gateClientIp } from '@/lib/auth/signup-gate-hook';
import { incrementCounter, readSwitchMode, writeSwitchMode } from '@/lib/auth/signup-gate-store';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

/**
 * Kill switch de la autoaprobacion de altas, sin deploy.
 *
 * Auth: `Authorization: Bearer gate.<expira>.<firma>` (token con alcance propio,
 * 24 h; se emite con `node scripts/mint-signup-gate-token.mjs`). NO va en la
 * URL (los logs de acceso la guardarian) y NO es el token del listado de pendientes.
 *
 *   GET                                  -> {"mode": "auto" | "pending" | null}
 *   POST application/json {"mode":"pending"} -> las altas nuevas vuelven a pending
 *   POST application/json {"mode":"auto"}    -> pueden volver a autoaprobarse
 *                                               (solo con ALLOW_AUTO_APPROVE=true)
 *
 * Limite: 10 intentos fallidos por IP y minuto (429). No toca cuentas ya creadas.
 */
const NO_STORE = { 'Cache-Control': 'no-store' };
const MAX_FAILED_PER_MINUTE = 10;

function bearer(request: NextRequest): string | null {
    const header = request.headers.get('authorization') ?? '';
    return header.startsWith('Bearer ') ? header.slice(7).trim() : null;
}

/** null = autorizado; si no, la respuesta de rechazo (con limite de intentos fallidos). */
async function deny(request: NextRequest): Promise<NextResponse | null> {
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

export async function GET(request: NextRequest) {
    const refused = await deny(request);
    if (refused) return refused;
    return NextResponse.json({ mode: await readSwitchMode(0) }, { headers: NO_STORE });
}

export async function POST(request: NextRequest) {
    const refused = await deny(request);
    if (refused) return refused;
    if (!(request.headers.get('content-type') ?? '').toLowerCase().startsWith('application/json')) {
        return NextResponse.json({ error: 'unsupported_media_type' }, { status: 415, headers: NO_STORE });
    }
    const body: unknown = await request.json().catch(() => null);
    const mode = (body as { mode?: unknown } | null)?.mode;
    if (mode !== 'auto' && mode !== 'pending') {
        return NextResponse.json({ error: 'invalid_mode' }, { status: 400, headers: NO_STORE });
    }
    try {
        await writeSwitchMode(mode);
    } catch {
        return NextResponse.json({ error: 'unavailable' }, { status: 503, headers: NO_STORE });
    }
    return NextResponse.json({ mode }, { headers: NO_STORE });
}
