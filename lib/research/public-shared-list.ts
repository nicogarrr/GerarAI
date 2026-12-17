import 'server-only';

import { fetchPublicShare, isPublicShareLimited, type PublicShareRead } from './public-share-fetch';

import type { components } from '@/lib/research/openapi.generated';

export type PublicSharedList = components['schemas']['SharedListOut'];

const BACKEND_URL = process.env.FMP_BACKEND_URL ?? 'http://localhost:8000';
const TOKEN_PATTERN = /^gls_[A-Za-z0-9_-]{20,80}$/;

/** Lista compartible pública por token. `null` si no existe o fue revocada.
 * Mismo patrón que la tesis pública: se reenvía la última IP de
 * X-Forwarded-For para que el límite por IP no agrupe todas las visitas. */
export async function getPublicSharedList(
  token: string,
  forwardedFor?: string | null,
): Promise<PublicShareRead<PublicSharedList>> {
  if (!TOKEN_PATTERN.test(token)) return null;
  const list = await fetchPublicShare<PublicSharedList>(
    `${BACKEND_URL}/api/community/lists/by-token/${encodeURIComponent(token)}`,
    forwardedFor,
    (list) => typeof list.title === 'string' && Array.isArray(list.items)
      && list.items.every((item) => typeof item?.symbol === 'string'),
  );
  // Un 200 con una revocación explícita tampoco debe mostrar la instantánea.
  return list && list !== 'offline' && !isPublicShareLimited(list) && list.revoked ? null : list;
}
