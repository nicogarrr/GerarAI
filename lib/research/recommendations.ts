/** Tipos de la respuesta de GET /api/recommendations/{ticker} (solo lectura). */
export interface RecommendationSource {
  kind: string;
  label: string;
  detail?: string;
  url?: string;
}

export type RecommendationVerdict = 'estudiar' | 'vigilar' | 'no_prioritaria' | 'sin_base';

export interface Recommendation {
  ticker: string;
  verdict: RecommendationVerdict;
  verdict_label: string;
  score: number | null;
  score_max: number;
  confidence: number;
  upside_pct: number | null;
  fair_value: {
    value: number | null;
    currency: string | null;
    source: string | null;
    rule: string | null;
    stale: boolean;
    publishable: boolean;
    as_of: string | null;
    thesis_version: number | null;
    reason: string | null;
  } | null;
  price: number | null;
  what: string;
  why: string[];
  risks: string[];
  invalidators: string[];
  sources: RecommendationSource[];
  missing_data: string[];
  disabled_sources: string[];
  disclaimer: string;
  language: string;
}
