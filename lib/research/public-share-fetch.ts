import 'server-only';

// null significa que el recurso no está publicado. Un fallo de transporte o
// un límite de peticiones no permiten deducir que el enlace se haya revocado.
export type PublicShareLimited = { kind: 'limited'; retryAfterSeconds: number | null };
export type PublicShareRead<T> = T | null | 'offline' | PublicShareLimited;

export function isPublicShareLimited<T extends object>(read: PublicShareRead<T>): read is PublicShareLimited {
  return read !== null && typeof read === 'object' && 'kind' in read && read.kind === 'limited'
    && 'retryAfterSeconds' in read;
}

function publicShareRetryAfterSeconds(header: string | null): number | null {
  const raw = header?.trim();
  if (!raw) return null;
  const seconds = /^\d+$/.test(raw)
    ? Number(raw)
    : /^[A-Z][a-z]{2}, \d{2} [A-Z][a-z]{2} \d{4} \d{2}:\d{2}:\d{2} GMT$/.test(raw)
      ? Math.ceil((Date.parse(raw) - Date.now()) / 1000)
      : NaN;
  return Number.isSafeInteger(seconds * 1000) && seconds > 0 ? seconds : null;
}

export async function fetchPublicShare<T extends object>(
  url: string,
  forwardedFor: string | null | undefined,
  usable: (data: T) => boolean,
): Promise<PublicShareRead<T>> {
  try {
    const response = await fetch(url, {
      cache: 'no-store',
      signal: AbortSignal.timeout(10_000),
      // La página selecciona solo la última IP añadida por Caddy.
      ...(forwardedFor ? { headers: { 'X-Forwarded-For': forwardedFor } } : {}),
    });
    if ([401, 403, 404, 410].includes(response.status)) return null;
    if (response.status === 429) {
      return { kind: 'limited', retryAfterSeconds: publicShareRetryAfterSeconds(response.headers.get('Retry-After')) };
    }
    if (!response.ok) return 'offline';
    const data: T = await response.json();
    return data && typeof data === 'object' && usable(data) ? data : 'offline';
  } catch {
    // No exponer ni el token de la URL ni el texto de un proxy/servidor.
    return 'offline';
  }
}
