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
  /**
   * Desglose de puntos por bloque (claves: valoracion, tesis, analistas,
   * screener, catalizadores, noticias, insider, institucional, dca, cartera).
   * La vista de ranking lo pinta como barra de puntos por bloque. Opcional:
   * un backend anterior a esta PR no lo envía.
   */
  score_components?: Record<string, number>;
  /** Bloques de datos presentes, en el orden canónico de DATA_BLOCKS. */
  confidence_blocks_present?: string[];
  /** Número total de bloques de datos (10 en el motor actual). */
  confidence_blocks_total?: number;
  /**
   * Techo de confianza aplicable (0,6 valor justo desactualizado; 0,5 no
   * publicable) o null si no hay techo. Es un techo, no un recorte aplicado:
   * la confianza puede estar por debajo sin que el techo «muerda».
   */
  confidence_cap?: number | null;
  confidence_cap_reason?: 'stale_fair_value' | 'not_publishable' | null;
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

/** Respuesta de GET /api/recommendations?tickers=A,B (solo lectura). */
export interface RecommendationsBatchResponse {
  items: Record<string, Recommendation>;
}
