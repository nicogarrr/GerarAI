/** Contrato del motor de screeners del backend (criterios y filas de
 *  resultado). Lo comparten la acción del motor (screener.actions) y la de
 *  pantallas guardadas (research-tools.actions), que antes copiaban los
 *  tipos campo a campo. */

/** Universo del screener: todo el motor o solo Seguimiento (watchlist). */
export type ScreenUniverse = 'all' | 'watchlist';

export type ScreenCriterion = {
  left: string;
  operator: '>' | '>=' | '<' | '<=' | '==' | '!=';
  right: string;
};

export type EngineScreenRow = {
  company_id: number;
  ticker: string;
  name: string;
  matched: boolean;
  rank_value: string | null;
  coverage_percent: number;
  confidence: string;
  latest_data_at: string | null;
  /** Dato más viejo que entra en la fila (A19): la frescura real del
   *  criterio más antiguo, no solo la del más reciente. */
  oldest_data_at?: string | null;
  missing_fields: string[];
  /** Puntuación transversal 0-100 (P9): percentil orientado por criterio
   *  sobre el universo evaluado, sin imputar ausencias. `score_0_100` es
   *  null si puntúan menos de la mitad de los criterios orientables. */
  pro_score?: {
    score_0_100: number | null;
    coverage: number;
    scored_criteria: number;
    total_criteria: number;
  } | null;
};

/** Fila de una pantalla guardada: la del motor más el detalle por criterio. */
export type ScreenResultRow = EngineScreenRow & {
  criteria: Array<ScreenCriterion & {
    left_value?: string;
    /** Divisa/unidad real del hecho evaluado (A19). */
    left_unit?: string;
    right_value?: string;
    passed: boolean;
    missing_fields?: string[];
    status?: string;
    /** Valor mas alla de lo plausible para su metrica (metric_plausibility.py):
     *  sigue cumpliendo y visible; la UI lo etiqueta «valor extraordinario». */
    extraordinary?: boolean;
  }>;
};

export type ScreenResult = {
  criteria: ScreenCriterion[];
  ranking_formula: string | null;
  ranking_direction: string;
  /** Universo evaluado; ausente en respuestas anteriores a la opción. */
  universe?: ScreenUniverse;
  company_count: number;
  match_count: number;
  metrics_without_data?: string[];
  new_match_company_ids?: number[];
  results: ScreenResultRow[];
};

export type EngineScreenResult = {
  criteria: ScreenCriterion[];
  ranking_formula: string | null;
  ranking_direction: string;
  universe?: ScreenUniverse;
  company_count: number;
  match_count: number;
  new_match_company_ids?: number[];
  results: EngineScreenRow[];
};
