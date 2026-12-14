import 'server-only';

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
): Promise<PublicSharedList | null> {
  if (!TOKEN_PATTERN.test(token)) return null;
  const response = await fetch(
    `${BACKEND_URL}/api/community/lists/by-token/${encodeURIComponent(token)}`,
    {
      cache: 'no-store',
      signal: AbortSignal.timeout(10_000),
      ...(forwardedFor ? { headers: { 'X-Forwarded-For': forwardedFor } } : {}),
    },
  ).catch(() => null);
  if (!response?.ok) return null;
  return (await response.json()) as PublicSharedList;
}
