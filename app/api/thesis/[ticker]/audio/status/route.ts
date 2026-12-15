import { withAuthErrors } from '@/lib/auth/route-auth';
import { NextRequest, NextResponse } from 'next/server';
import { researchIdentityHeaders } from '@/lib/auth/research-identity';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';

const BACKEND_URL = process.env.FMP_BACKEND_URL;
const STATES = new Set(['ready', 'pending', 'missing', 'error']);

/** `error` confirma una síntesis fallida; lo que no se puede comprobar es `unavailable`. */
async function getHandler(request: NextRequest, { params }: { params: Promise<{ ticker: string }> }) {
  await requireAuthenticatedUser();
  const { ticker } = await params;
  if (!/^(?!\.+$)[A-Za-z0-9.^=-]{1,15}$/.test(ticker)) {
    return NextResponse.json({ error: 'Ticker no valido' }, { status: 400 });
  }
  if (!BACKEND_URL) {
    return NextResponse.json({ state: 'unavailable' }, { status: 503 });
  }
  const path = `/api/thesis/${encodeURIComponent(ticker.toUpperCase())}/audio/status`;
  const identity = await researchIdentityHeaders({ method: 'GET', path });
  try {
    const rawVersion = request.nextUrl.searchParams.get('version');
    const query = rawVersion && /^\d{1,6}$/.test(rawVersion) ? `?version=${rawVersion}` : '';
    const upstream = await fetch(`${BACKEND_URL}${path}${query}`, {
      headers: identity,
      cache: 'no-store',
      // A16 rendimiento: el cliente sondea cada 5 s mientras se genera;
      // sin plazo, un sondeo colgado bloqueaba el bucle para siempre y
      // el estado nunca llegaba a ready/error.
      signal: AbortSignal.timeout(15_000),
    });
    if (!upstream.ok) return NextResponse.json({ state: 'unavailable' }, { status: 502 });
    const body = (await upstream.json()) as { state?: string; key?: string | null };
    // An explicit missing + null is the only proof nothing is published.
    if (body.state === 'missing' && body.key === null) return NextResponse.json({ state: 'missing', hasKey: false });
    if (!body.state || !STATES.has(body.state) || typeof body.key !== 'string' || !body.key.trim()) {
      return NextResponse.json({ state: 'unavailable' });
    }
    return NextResponse.json({ state: body.state, hasKey: true });
  } catch {
    return NextResponse.json({ state: 'unavailable' }, { status: 502 });
  }
}

export const GET = withAuthErrors(getHandler);
