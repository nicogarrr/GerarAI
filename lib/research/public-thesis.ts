import 'server-only';

export type PublicThesis = {
  company: { name: string; ticker: string; currency: string | null };
  version: number;
  published_at: string | null;
  rating: string;
  current_price: number | null;
  bear_value: number | null;
  base_value: number | null;
  bull_value: number | null;
  expected_value: number | null;
  margin_of_safety: number | null;
  executive_summary: string;
  hypothesis: string | null;
  catalysts: Array<{ label?: string | null; date?: string | null; source?: string | null; estimated?: boolean | null }> | null;
  invalidation_criteria: string[] | null;
  thesis_markdown: string;
  data_confidence_score: number;
  source_coverage_score: number;
};

const BACKEND_URL = process.env.FMP_BACKEND_URL ?? 'http://localhost:8000';
const TOKEN_PATTERN = /^gts_[A-Za-z0-9_-]{20,80}$/;

/** Tesis publica por token. `null` para token invalido, revocado o no publicable. */
export async function getPublicThesis(
  token: string,
  forwardedFor?: string | null,
): Promise<PublicThesis | null> {
  if (!TOKEN_PATTERN.test(token)) return null;
  // La IP real la ve el frontend, no el backend: sin reenviarla, el limite
  // por IP del backend agrupa TODAS las visitas a tesis publicas en la IP
  // del contenedor frontend (60/min globales: al agotarse, cada enlace
  // compartido responde 404 para todo el mundo). Se reenvia solo la ultima
  // entrada de X-Forwarded-For (la anade Caddy), mismo patron que el feed
  // ICS (#8063); el backend solo la acepta de peers en forwarded_allow_ips.
  const response = await fetch(
    `${BACKEND_URL}/api/thesis/share/${encodeURIComponent(token)}`,
    {
      cache: 'no-store',
      signal: AbortSignal.timeout(10_000),
      ...(forwardedFor ? { headers: { 'X-Forwarded-For': forwardedFor } } : {}),
    },
  ).catch(() => null);
  if (!response?.ok) return null;
  return (await response.json()) as PublicThesis;
}
