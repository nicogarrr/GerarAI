import { NextResponse } from 'next/server';
import { headers } from 'next/headers';

import { searchPublicCompanies } from '@/lib/market/public-search';
import { clientIp, hashIp } from '@/lib/access-request-ip';

/**
 * Búsqueda pública de empresas: `GET /api/public/search?q=AAPL`.
 *
 * Sin sesión y sin identidad de tenant: es el buscador de la landing. La
 * cuota gratuita de Finnhub (60 req/min compartida por toda la app) se
 * protege con un límite por IP (20 req/min) y con la caché de 30 min del
 * cliente público; sin límite, un visitante podría agotar la cuota del
 * buscador autenticado.
 *
 * shortcut: límite en memoria del proceso (no compartido entre instancias
 * ni reinicios); revisarlo si el frontend pasa a varias instancias.
 */
export const dynamic = 'force-dynamic';

const WINDOW_MS = 60_000;
const MAX_REQUESTS_PER_WINDOW = 20;

const hits = new Map<string, { count: number; resetAt: number }>();

function rateLimited(ipHash: string, now: number): boolean {
  const entry = hits.get(ipHash);
  if (!entry || now >= entry.resetAt) {
    hits.set(ipHash, { count: 1, resetAt: now + WINDOW_MS });
    return false;
  }
  entry.count += 1;
  return entry.count > MAX_REQUESTS_PER_WINDOW;
}

export async function GET(request: Request) {
  const h = await headers();
  const ipHash = hashIp(
    clientIp(h.get('x-forwarded-for'), h.get('x-real-ip')),
    process.env.BETTER_AUTH_SECRET ?? '',
  );
  if (rateLimited(ipHash, Date.now())) {
    return NextResponse.json({ status: 'error', results: [], error: 'rate_limited' }, { status: 429 });
  }
  const q = new URL(request.url).searchParams.get('q') ?? '';
  if (q.length < 2 || q.length > 120) {
    return NextResponse.json({ status: 'ok', results: [] });
  }
  const result = await searchPublicCompanies(q);
  return NextResponse.json(result, { status: result.status === 'error' ? 503 : 200 });
}
