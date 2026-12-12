import { NextResponse } from 'next/server';

import { researchIdentityHeaders } from '@/lib/auth/research-identity';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { withAuthErrors } from '@/lib/auth/route-auth';
import { LOCALE_COOKIE, parseLocale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';

const BACKEND_URL = process.env.FMP_BACKEND_URL ?? 'http://localhost:8000';

/**
 * Proxy same-origin del ranking de fosos (JSON o CSV). El navegador no puede
 * firmar la identidad Research OS: esta route firma en servidor y retransmite
 * la respuesta del data-engine con su content-type.
 */
async function getHandler(request: Request) {
  await requireAuthenticatedUser();
  const localeCookie = request.headers.get('cookie')?.match(new RegExp(`(?:^|;\\s*)${LOCALE_COOKIE}=([^;]+)`))?.[1];
  const t = createTranslator(parseLocale(localeCookie ? decodeURIComponent(localeCookie) : undefined));
  const { searchParams } = new URL(request.url);
  const format = searchParams.get('format') === 'csv' ? 'csv' : 'json';
  const upstream = new URL(`${BACKEND_URL}/api/moat/ranking`);
  upstream.searchParams.set('format', format);
  const sector = searchParams.get('sector');
  if (sector) upstream.searchParams.set('sector', sector);
  const minConfidence = searchParams.get('min_confidence');
  if (minConfidence) upstream.searchParams.set('min_confidence', minConfidence);

  const path = `/api/moat/ranking?${upstream.searchParams.toString()}`;
  let response: Response;
  try {
    response = await fetch(upstream.toString(), {
      headers: await researchIdentityHeaders({ method: 'GET', path }),
      cache: 'no-store',
      // A16 rendimiento: era de los pocos proxies sin plazo; un backend
      // colgado dejaba la descarga (JSON/CSV) pendiente sin limite.
      signal: AbortSignal.timeout(25_000),
    });
  } catch {
    return NextResponse.json({ detail: t('errors.relay.researchEngineUnavailable') }, { status: 502 });
  }
  if (!response.ok) {
    return NextResponse.json(
      { detail: `${t('errors.relay.researchEngineUnavailable')} (${response.status})` },
      { status: response.status },
    );
  }
  // El plazo también cubre la lectura del cuerpo: si vence a mitad de la
  // descarga, arrayBuffer() rechaza y debe salir 502, no un 500 sin tratar.
  let buffer: ArrayBuffer;
  try {
    buffer = await response.arrayBuffer();
  } catch {
    return NextResponse.json({ detail: t('errors.relay.researchEngineUnavailable') }, { status: 502 });
  }
  if (format === 'csv') {
    return new NextResponse(buffer, {
      headers: {
        'content-type': 'text/csv',
        'content-disposition': 'attachment; filename="moat-ranking.csv"',
      },
    });
  }
  return new NextResponse(buffer, {
    headers: { 'content-type': response.headers.get('content-type') ?? 'application/json' },
  });
}

export const GET = withAuthErrors(getHandler);
