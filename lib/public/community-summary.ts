import 'server-only';

/**
 * Conteos reales de la comunidad para la página pública
 * /comunidad-de-tesis: solo cifras agregadas del motor (tesis para
 * miembros, autores, comentarios visibles, perfiles abiertos).
 *
 * Fail-closed: si el motor no responde o la forma no cuadra, devuelve
 * `null` y la página no enseña cifras. Nunca se pinta un cero que no
 * venga del motor: un cero inventado diría «comunidad vacía» sin saberlo,
 * y una cifra inventada fingiría actividad que no existe.
 */
export type CommunityPublicSummary = {
  public_theses: number;
  authors: number;
  comments: number;
  public_profiles: number;
};

const BACKEND_URL = process.env.FMP_BACKEND_URL ?? 'http://localhost:8000';

function isCount(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0;
}

export async function getCommunityPublicSummary(): Promise<CommunityPublicSummary | null> {
  try {
    const response = await fetch(`${BACKEND_URL}/api/community-theses/public-summary`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(5_000),
    });
    if (!response.ok) return null;
    const data: unknown = await response.json();
    if (!data || typeof data !== 'object') return null;
    const row = data as Record<string, unknown>;
    if (
      !isCount(row.public_theses)
      || !isCount(row.authors)
      || !isCount(row.comments)
      || !isCount(row.public_profiles)
    ) {
      return null;
    }
    return {
      public_theses: row.public_theses,
      authors: row.authors,
      comments: row.comments,
      public_profiles: row.public_profiles,
    };
  } catch {
    return null;
  }
}
