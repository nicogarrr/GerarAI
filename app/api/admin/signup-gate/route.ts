import { NextRequest, NextResponse } from 'next/server';

import { verifyAdminListToken } from '@/lib/auth/account-approval';
import { readSwitchMode, writeSwitchMode } from '@/lib/auth/signup-gate-store';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

/**
 * Kill switch de la autoaprobacion de altas, sin deploy. Mismo token HMAC de
 * administracion que el listado de pendientes (enlace del correo de aviso).
 *
 *   GET  ?token=...                 -> {"mode": "auto" | "pending" | null}
 *   POST ?token=...  {"mode":"pending"}  -> las altas nuevas vuelven a pending
 *   POST ?token=...  {"mode":"auto"}     -> vuelven a poder autoaprobarse
 *                                           (solo si ALLOW_AUTO_APPROVE=true)
 *
 * No toca cuentas ya creadas. Respuestas sin cache.
 */
const NO_STORE = { 'Cache-Control': 'no-store' };

function authorized(request: NextRequest): boolean {
    return verifyAdminListToken(request.nextUrl.searchParams.get('token'), process.env.BETTER_AUTH_SECRET);
}

export async function GET(request: NextRequest) {
    if (!authorized(request)) return NextResponse.json({ error: 'invalid_token' }, { status: 400, headers: NO_STORE });
    return NextResponse.json({ mode: await readSwitchMode(0) }, { headers: NO_STORE });
}

export async function POST(request: NextRequest) {
    if (!authorized(request)) return NextResponse.json({ error: 'invalid_token' }, { status: 400, headers: NO_STORE });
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
