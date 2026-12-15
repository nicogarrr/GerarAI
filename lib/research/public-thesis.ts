import 'server-only';

import { fetchPublicShare, type PublicShareRead } from './public-share-fetch';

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
): Promise<PublicShareRead<PublicThesis>> {
  if (!TOKEN_PATTERN.test(token)) return null;
  return fetchPublicShare<PublicThesis>(
    `${BACKEND_URL}/api/thesis/share/${encodeURIComponent(token)}`,
    forwardedFor,
    (thesis) => typeof thesis.company?.ticker === 'string'
      && typeof thesis.company.name === 'string' && typeof thesis.rating === 'string',
  );
}
