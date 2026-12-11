/**
 * Cliente público de Finnhub (sin sesión): solo para las rutas públicas
 * (`/api/public/*`, landing y ficha pública `/empresa/[ticker]`).
 *
 * NO reutiliza `lib/upstream/finnhub.ts:fetchJSON` a propósito: ese helper
 * exige `requireAuthenticatedUser()` para que nadie convierta un fetch con
 * URL arbitraria en un endpoint público (SSRF). Aquí la URL no es arbitraria:
 * el host sale de `FINNHUB_BASE_URL` (entorno, por defecto finnhub.io) y el
 * path es fijo por función; la entrada del usuario solo viaja como parámetro
 * `q`/`symbol` codificado. No se envía ninguna identidad de tenant ni se lee
 * ningún dato de usuario: Finnhub es un proveedor público de mercado.
 *
 * La cuota gratuita de Finnhub (60 req/min compartida por toda la app) es el
 * motivo del límite por IP de la ruta pública y de la caché de búsqueda
 * (30 min): sin sesión no hay a quién atribuir el gasto, así que el gasto se
 * acota en la ruta, no aquí.
 */
import { withFetchDeadline } from '@/lib/upstream/fetch-deadline';
import { ExternalAPIError, RateLimitError } from '@/lib/types/errors';
import { redactUrl } from '@/lib/upstream/redact';
import { env } from '@/lib/env';

export type PublicFinnhubSearchResult = {
  symbol: string;
  description: string;
  displaySymbol?: string;
  type: string;
};

export type PublicFinnhubProfile = {
  ticker?: string;
  name?: string;
  exchange?: string;
  currency?: string;
  country?: string;
  logo?: string;
  weburl?: string;
};

export type PublicFinnhubQuote = {
  /** Último precio. */
  c: number;
  /** Variación del día en moneda. */
  d: number | null;
  /** Variación del día en %. */
  dp: number | null;
  /** Máximo del día. */
  h: number | null;
  /** Mínimo del día. */
  l: number | null;
  /** Cierre anterior. */
  pc: number | null;
  /** Momento de la cotización (epoch s). */
  t: number | null;
};

async function fetchPublicFinnhubJSON<T>(
  path: string,
  params: Record<string, string>,
  revalidateSeconds: number,
  timeoutMs: number,
): Promise<T> {
  const token = env.FINNHUB_API_KEY;
  if (!token) {
    // Finnhub es opcional: sin clave no hay proveedor público.
    throw new ExternalAPIError('Finnhub API key is not configured', 'finnhub');
  }
  const url = new URL(`${env.FINNHUB_BASE_URL}${path}`);
  for (const [key, value] of Object.entries(params)) url.searchParams.set(key, value);
  url.searchParams.set('token', token);
  const safeUrl = redactUrl(url.toString());
  return withFetchDeadline(async (signal) => {
    const res = await fetch(url.toString(), {
      cache: 'force-cache',
      next: { revalidate: revalidateSeconds },
      signal,
    });
    if (!res.ok) {
      if (res.status === 429) throw new RateLimitError(`API rate limit reached for ${safeUrl}`);
      throw new ExternalAPIError(`Failed to fetch ${safeUrl}: ${res.status} ${res.statusText}`, 'finnhub', {
        status: res.status,
      });
    }
    const contentType = res.headers.get('content-type') ?? '';
    if (!contentType.includes('application/json')) {
      throw new ExternalAPIError('Finnhub returned a non-JSON response', 'finnhub');
    }
    return (await res.json()) as T;
  }, timeoutMs);
}

/** Búsqueda de símbolos por ticker o nombre (`/search` de Finnhub). */
export async function searchPublicFinnhub(query: string): Promise<PublicFinnhubSearchResult[]> {
  const data = await fetchPublicFinnhubJSON<{ result?: PublicFinnhubSearchResult[] }>(
    '/search',
    { q: query },
    1800,
    3500,
  );
  return Array.isArray(data?.result) ? data.result : [];
}

/** Perfil público de una empresa (`/stock/profile2` de Finnhub). */
export async function fetchPublicFinnhubProfile(symbol: string): Promise<PublicFinnhubProfile | null> {
  const data = await fetchPublicFinnhubJSON<PublicFinnhubProfile>('/stock/profile2', { symbol }, 3600, 3500);
  if (!data || typeof data !== 'object' || !data.name) return null;
  return data;
}

/** Cotización pública (`/quote` de Finnhub). */
export async function fetchPublicFinnhubQuote(symbol: string): Promise<PublicFinnhubQuote | null> {
  const data = await fetchPublicFinnhubJSON<PublicFinnhubQuote>('/quote', { symbol }, 60, 3500);
  if (!data || typeof data !== 'object' || typeof data.c !== 'number' || !Number.isFinite(data.c) || data.c <= 0) {
    return null;
  }
  return data;
}
