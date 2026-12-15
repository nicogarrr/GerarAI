import 'server-only';

// null significa que el recurso no está publicado. Un fallo de transporte o
// un límite de peticiones no permiten deducir que el enlace se haya revocado.
export type PublicShareRead<T> = T | null | 'offline' | 'limited';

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
    if (response.status === 429) return 'limited';
    if (!response.ok) return 'offline';
    const data: T = await response.json();
    return data && typeof data === 'object' && usable(data) ? data : 'offline';
  } catch {
    // No exponer ni el token de la URL ni el texto de un proxy/servidor.
    return 'offline';
  }
}
