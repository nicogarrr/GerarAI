/** Tipos de la respuesta de GET /api/recommendations/{ticker} (solo lectura). */

/**
 * Presupuesto de la lectura de recomendaciones (lote de hasta 60 tickers,
 * puntuados en secuencia en el motor): 30 s sin reintento de timeout, como
 * deep-value/radar. Con el presupuesto global (15 s + reintento) el
 * esqueleto declaraba el error a los 15 s mientras el servidor seguía
 * trabajando y el usuario veía un fallo que no era tal. Este mismo valor
 * es el plazo del esqueleto de /recomendaciones (loading.tsx) y el timeout
 * del cliente del motor (lib/research/client.ts): una sola fuente para que
 * cliente y servidor no vuelvan a desalinearse.
 */
export const RECOMMENDATIONS_TIMEOUT_MS = 30_000;
export const RECOMMENDATIONS_TIMEOUT_SECONDS = RECOMMENDATIONS_TIMEOUT_MS / 1000;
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
  confidence_cap_reason?: 'stale_fair_value' | 'not_publishable' | 'fair_value_not_plausible' | null;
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

/** Solo los campos visibles: no enviar al navegador el análisis completo de cada empresa. */
export function rankingItem(rec: Recommendation) {
  const {
    ticker, verdict, verdict_label, score, score_max, confidence, score_components,
    confidence_blocks_present, confidence_blocks_total, confidence_cap, confidence_cap_reason, upside_pct, what,
  } = rec;
  return {
    ticker, verdict, verdict_label, score, score_max, confidence, score_components,
    confidence_blocks_present, confidence_blocks_total, confidence_cap, confidence_cap_reason, upside_pct, what,
    missing_data: rec.missing_data.slice(0, 1),
    // publishable viaja a la vista: sin él el ranking pintaba potencial
    // y 35/35 de valoración junto a «no publicable» sin poder saberlo.
    fair_value: rec.fair_value
      ? { thesis_version: rec.fair_value.thesis_version, publishable: rec.fair_value.publishable }
      : null,
  };
}

export type RankingItem = ReturnType<typeof rankingItem>;

/** Resumen de un horizonte vencido (GET /api/recommendations/history). */
export interface RecommendationHorizonSummary {
  samples: number;
  distinct_companies: number;
  few_samples: boolean;
  median_realized_return: number | null;
  excess_samples: number;
  excess_distinct_companies: number;
  median_excess_return: number | null;
  beat_benchmark_rate: number | null;
  beat_benchmark_rate_ci95: [number, number] | null;
  negative_rate: number | null;
  negative_rate_ci95: [number, number] | null;
}

/**
 * Validación histórica del motor: qué pasó después de cada veredicto a
 * 3M/6M/12M frente a SPY (solo muestras vencidas, mismas fechas y base de
 * precios). `pending` = hay fotos diarias pero ningún horizonte vencido;
 * `no_data` = aún no hay fotos. Nunca se rellena una cifra que no existe.
 */
export interface RecommendationHistory {
  status: 'ready' | 'pending' | 'no_data';
  snapshots: number;
  first_snapshot_date: string | null;
  last_snapshot_date: string | null;
  first_maturity_date: string | null;
  benchmark_ticker: string;
  engine_versions: string[];
  min_samples: number;
  by_verdict: Record<string, Record<string, RecommendationHorizonSummary>>;
  by_score_bucket: Record<string, Record<string, RecommendationHorizonSummary>>;
  note: string;
}
