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

/**
 * Plazo del esqueleto de la página completa: antes de puntuar hay que leer
 * el universo (cartera + watchlist, lecturas rápidas de 8 s con un reintento
 * de timeout en el cliente: hasta ~17 s en frío) y después el lote (30 s).
 * Con el plazo del lote a secas el esqueleto declaraba el error a los 30 s
 * mientras la página seguía trabajando, y sin plazo se percibía eterno.
 * 50 s acota la espera con reintento manual y queda bajo el presupuesto de
 * página de 60 s; el shell (título e histórico) pinta desde el principio
 * por streaming, el esqueleto es solo del ranking.
 */
export const RECOMMENDATIONS_PAGE_TIMEOUT_MS = 50_000;
export const RECOMMENDATIONS_PAGE_TIMEOUT_SECONDS = RECOMMENDATIONS_PAGE_TIMEOUT_MS / 1000;

/**
 * Plazo del servidor para el ranking: vence ANTES que el esqueleto cliente
 * (50 s) y sustituye el Suspense por el error visible con reintento aunque
 * la hidratación del cliente esté atascada (el temporizador de
 * TimedFallback necesita JS; este no). Cubre el peor caso legítimo
 * (universo en frío ~17 s + lote 30 s) y corta lecturas del universo que
 * se alargan página a página sin límite propio. La lectura subyacente no
 * se cancela en el motor, pero el lote no se reintenta solo: solo el
 * reintento manual del usuario relanza, ya con el error a la vista.
 */
export const RECOMMENDATIONS_SERVER_DEADLINE_MS = 48_000;

/** Plazo del panel histórico: su Suspense no tiene esqueleto (fallback
 *  nulo), así que sin plazo una lectura colgada era invisible para siempre. */
export const RECOMMENDATIONS_HISTORY_DEADLINE_MS = 25_000;

export type DeadlineOutcome<T> =
  | { status: 'ok'; value: T }
  | { status: 'timeout' }
  | { status: 'error'; error: unknown };

/** Ejecuta `work` con plazo duro: nunca rechaza y nunca espera de más. */
export async function withRecommendationsDeadline<T>(
  work: () => Promise<T>,
  timeoutMs: number,
): Promise<DeadlineOutcome<T>> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const deadline = new Promise<DeadlineOutcome<T>>((resolve) => {
    timer = setTimeout(() => resolve({ status: 'timeout' }), timeoutMs);
  });
  const attempt: Promise<DeadlineOutcome<T>> = Promise.resolve()
    .then(work)
    .then(
      (value) => ({ status: 'ok' as const, value }),
      (error: unknown) => ({ status: 'error' as const, error }),
    );
  try {
    return await Promise.race([attempt, deadline]);
  } finally {
    if (timer !== undefined) clearTimeout(timer);
  }
}

export interface RecommendationSource {
  kind: string;
  label: string;
  detail?: string;
  url?: string;
  /** Fecha declarada por la fuente (ISO); ausente = no declarada. */
  as_of?: string | null;
  /** Periodo declarado (p. ej. «2026-Q3»); ausente = no declarado. */
  period?: string | null;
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
  confidence_cap_reason?:
    | 'stale_fair_value' | 'not_publishable' | 'fair_value_not_plausible'
    | 'model_discrepancy' | 'wide_scenario_range' | 'model_warnings'
    | 'estimated_inputs' | 'extreme_upside' | null;
  /** Calidad de la señal 0-100 (valoración/analistas/noticias/insider/
   *  institucional/DCA), separada de la completitud de datos. */
  quality_score?: number | null;
  /** Completitud 0-100: bloques de datos presentes. No es probabilidad. */
  completeness_score?: number | null;
  score_groups?: Record<string, { points: number; max: number; score: number }>;
  /** Filtros que impiden «estudiar», en orden de embudo. */
  study_blockers?: string[];
  study_blocker_reason?: string | null;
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
    /** Dentro de la banda 0,2x-5x; null si no hay cifra comparable. */
    plausible?: boolean | null;
    /** Rango de escenarios de la misma lectura que da la cifra. */
    scenario_range?: { low: number; high: number } | null;
    /** La cifra canónica cae fuera de su propio rango: discrepancia
     *  declarada, no se promedia y no sostiene «estudiar». */
    model_discrepancy?: boolean;
  } | null;
  price: number | null;
  /** Fecha de sesión del precio si la API la declara (ausente/null = no
   *  declarada, nunca inventada). */
  price_as_of?: string | null;
  /** Fecha de la tesis si la API la declara. */
  thesis_as_of?: string | null;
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
  /** Fecha del lote cacheado en el motor; stale = copia fechada en refresco. */
  as_of?: string;
  stale?: boolean;
  /** Frío: el motor calcula en fondo y esta respuesta no esperó al lote. */
  pending?: boolean;
  /** items es un avance útil pero incompleto del lote en curso. */
  partial?: boolean;
  computed?: number;
  total?: number;
  /** Sin copia que servir y sin cálculo en marcha: no es «sin datos». */
  unavailable?: boolean;
}

/** Nota 0-100 declarada y sana, o null: un 9999 cacheado no se pinta. */
export function saneScore100(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 100
    ? Math.round(value)
    : null;
}

/** Solo los campos visibles: no enviar al navegador el análisis completo de cada empresa. */
export function rankingItem(rec: Recommendation) {
  const {
    ticker, verdict, verdict_label, score, score_max, confidence, score_components,
    confidence_blocks_present, confidence_blocks_total, confidence_cap, confidence_cap_reason, upside_pct, what,
    quality_score, completeness_score, study_blockers, study_blocker_reason,
  } = rec;
  return {
    ticker, verdict, verdict_label, score, score_max, confidence, score_components,
    confidence_blocks_present, confidence_blocks_total, confidence_cap, confidence_cap_reason, upside_pct, what,
    quality_score: saneScore100(quality_score),
    completeness_score: saneScore100(completeness_score),
    study_blockers: Array.isArray(study_blockers)
      ? study_blockers.filter((b): b is string => typeof b === 'string').slice(0, 8)
      : [],
    study_blocker_reason: typeof study_blocker_reason === 'string' ? study_blocker_reason : null,
    missing_data: rec.missing_data.slice(0, 1),
    // La puerta viaja a la vista: sin publishable/stale/plausible el
    // ranking pintaba potencial y 35/35 de valoración junto a «no
    // publicable» sin poder saberlo.
    fair_value: rec.fair_value
      ? {
          thesis_version: rec.fair_value.thesis_version,
          publishable: rec.fair_value.publishable,
          stale: rec.fair_value.stale,
          plausible: rec.fair_value.plausible ?? null,
          scenario_range: rec.fair_value.scenario_range ?? null,
          model_discrepancy: rec.fair_value.model_discrepancy === true,
          // Fecha de sesión/valoración declarada: sin ella el potencial
          // no se puede situar en el tiempo y la fila lo dice.
          as_of: rec.fair_value.as_of ?? null,
        }
      : null,
    price_as_of: rec.price_as_of ?? null,
    thesis_as_of: rec.thesis_as_of ?? null,
  };
}

export type RankingItem = ReturnType<typeof rankingItem>;

/**
 * Fecha declarada utilizable (precio, valor justo, tesis): solo un día de
 * calendario real `YYYY-MM-DD` (con hora opcional) no futuro —con un día de
 * tolerancia por husos— se enseña o sostiene una puerta. Una fecha presente
 * pero imposible («2026-02-30», «9999-01-01», texto libre) no es una fecha:
 * se lee como no declarada, nunca se pinta tal cual ni da vigencia.
 */
export function declaredIsoDate(value: unknown, now: Date = new Date()): string | null {
  if (typeof value !== 'string') return null;
  const match = /^(\d{4})-(\d{2})-(\d{2})(?:[T ].*)?$/.exec(value.trim());
  if (!match) return null;
  const [, y, m, d] = match;
  const date = new Date(Date.UTC(Number(y), Number(m) - 1, Number(d)));
  if (
    date.getUTCFullYear() !== Number(y) ||
    date.getUTCMonth() !== Number(m) - 1 ||
    date.getUTCDate() !== Number(d) ||
    Number(y) < 1990
  ) return null;
  const tomorrow = new Date(now.getTime() + 24 * 60 * 60 * 1000);
  const limit = tomorrow.toISOString().slice(0, 10);
  const iso = `${y}-${m}-${d}`;
  return iso <= limit ? iso : null;
}

/** Una fecha presente pero inválida/futura cierra; ausente no inventa nada. */
function declaredDateIsUsable(value: unknown): boolean {
  return value === null || value === undefined || declaredIsoDate(value) !== null;
}

/**
 * Sin duplicados por empresa: la misma compañía con otra capitalización
 * («aapl»/«AAPL») o repetida por una respuesta antigua cuenta una vez en
 * resumen, embudo, ranking y copia guardada. Gana la primera aparición.
 */
export function dedupeRankingItems(items: RankingItem[]): RankingItem[] {
  const seen = new Set<string>();
  return items.filter((item) => {
    const key = typeof item?.ticker === 'string' ? item.ticker.trim().toUpperCase() : '';
    if (!key || seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

/** Resumen de un horizonte vencido (GET /api/recommendations/history). */
/**
 * Bloques de datos canónicos del motor (DATA_BLOCKS): la cobertura cuenta
 * solo estos, una vez. Un nombre inventado o repetido en una respuesta
 * antigua/cacheada no infla «X de 10 bloques», y un total declarado menor
 * que los presentes no recorta la cuenta a un «3 de 3» que miente.
 */
export const RECOMMENDATION_DATA_BLOCKS = [
  'fair_value', 'price', 'thesis', 'analysts', 'screener',
  'catalysts', 'news', 'insider_13f', 'dca', 'portfolio',
] as const;

export function coverageBlocks(
  rec: Pick<RankingItem, 'confidence_blocks_present' | 'confidence_blocks_total'>,
): { present: number; total: number } | null {
  if (!Array.isArray(rec.confidence_blocks_present)) return null;
  const canonical = new Set<string>(RECOMMENDATION_DATA_BLOCKS);
  const present = new Set(
    rec.confidence_blocks_present
      .map((block) => (typeof block === 'string' ? block.trim().toLowerCase() : ''))
      .filter((block) => canonical.has(block)),
  ).size;
  const declared = rec.confidence_blocks_total;
  // Un total absurdo («2 de 9999») hunde la cobertura: por encima de
  // un margen razonable sobre el universo canónico se lee el canónico.
  const total = Number.isInteger(declared) && (declared as number) > 0 && (declared as number) <= 20
    ? Math.max(declared as number, present)
    : Math.max(RECOMMENDATION_DATA_BLOCKS.length, present);
  return { present, total };
}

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

/**
 * Resumen histórico publicable: conteos que cuadran entre sí (empresas
 * distintas y muestras con exceso dentro de las muestras), tasas e IC95
 * dentro de 0-1 con la tasa dentro de su intervalo, y mediana de exceso /
 * tasa de acierto presentes solo si hay muestras con exceso. Una fila que
 * no cuadra no se pinta: «250 % (5/2)» no es un resultado, es una
 * respuesta rota. `few_samples` debe coincidir con empresas distintas
 * frente al mínimo declarado cuando este es válido.
 */
export function saneRecommendationHorizonSummary(
  summary: RecommendationHorizonSummary | null | undefined,
  minSamples?: number | null,
): summary is RecommendationHorizonSummary {
  if (!summary || typeof summary !== 'object') return false;
  const count = (v: unknown): v is number => Number.isInteger(v) && (v as number) >= 0;
  if (!count(summary.samples) || summary.samples === 0) return false;
  // Con muestras hay al menos una empresa: «10 muestras, 0 empresas»
  // no cuadra aunque el resto de desigualdades se cumpla.
  if (!count(summary.distinct_companies) || summary.distinct_companies === 0 ||
      summary.distinct_companies > summary.samples) return false;
  if (!count(summary.excess_samples) || summary.excess_samples > summary.samples) return false;
  if (
    !count(summary.excess_distinct_companies) ||
    (summary.excess_samples > 0 && summary.excess_distinct_companies === 0) ||
    (summary.excess_samples === 0 && summary.excess_distinct_companies !== 0) ||
    summary.excess_distinct_companies > summary.excess_samples ||
    summary.excess_distinct_companies > summary.distinct_companies
  ) return false;
  const rateOk = (v: number | null) => v === null || (Number.isFinite(v) && v >= 0 && v <= 1);
  const ciOk = (ci: [number, number] | null, rate: number | null) =>
    (ci === null) === (rate === null) &&
    (ci === null ||
    (Array.isArray(ci) && ci.length === 2 &&
      ci.every((v) => Number.isFinite(v) && v >= 0 && v <= 1) &&
      ci[0] <= ci[1] &&
      (rate === null || (rate >= ci[0] - 0.0001 && rate <= ci[1] + 0.0001))));
  if (!rateOk(summary.beat_benchmark_rate) || !ciOk(summary.beat_benchmark_rate_ci95, summary.beat_benchmark_rate)) return false;
  if (!rateOk(summary.negative_rate) || !ciOk(summary.negative_rate_ci95, summary.negative_rate)) return false;
  // Retorno realizado de una posición larga: la mediana no puede bajar
  // de -100 %; por debajo es error de datos, no un resultado extremo.
  if (
    summary.median_realized_return !== null &&
    (!Number.isFinite(summary.median_realized_return) || summary.median_realized_return < -1)
  ) return false;
  if (summary.excess_samples === 0) {
    if (
      summary.median_excess_return !== null ||
      summary.beat_benchmark_rate !== null ||
      summary.beat_benchmark_rate_ci95 !== null
    ) return false;
  } else if (
    summary.median_excess_return === null ||
    !Number.isFinite(summary.median_excess_return) ||
    summary.beat_benchmark_rate === null ||
    summary.beat_benchmark_rate_ci95 === null
  ) return false;
  // Tasas que deben poder salir de su denominador entero: 99 % con
  // 10 muestras con exceso no es una tasa, es una respuesta rota.
  const rateFromDenominator = (rate: number | null, denominator: number) => {
    if (rate === null) return denominator === 0;
    if (denominator === 0) return false;
    const successes = rate * denominator;
    return Math.abs(successes - Math.round(successes)) <= 0.02;
  };
  if (!rateFromDenominator(summary.beat_benchmark_rate, summary.excess_samples)) return false;
  // La tasa de negativos puede venir de un subconjunto con retorno
  // (filas antiguas): basta un denominador entero <= samples que la dé.
  if (summary.negative_rate === null) return false;
  const negativeDenominatorExists = Array.from(
    { length: Math.min(summary.samples, 10_000) },
    (_, i) => i + 1,
  ).some((d) => rateFromDenominator(summary.negative_rate, d));
  if (!negativeDenominatorExists) return false;
  if (summary.median_realized_return === null) return false;
  if (Number.isInteger(minSamples) && (minSamples as number) > 0) {
    if (summary.few_samples !== (summary.distinct_companies < (minSamples as number))) return false;
  } else if (summary.few_samples !== true && summary.few_samples !== false) {
    return false;
  }
  return true;
}

/**
 * Banda de cordura del potencial (valor justo 0,2x-5x el precio): fuera de
 * ella el porcentaje no es señal, es error del modelo, y no se publica.
 */
export const VALUATION_UPSIDE_BAND = { min: -0.8, max: 4 } as const;

/**
 * Potencial máximo publicable: por encima de +100 % (valor justo más del
 * doble del precio) el porcentaje exacto no se publica, no puntúa
 * valoración y no sostiene «estudiar», aunque la respuesta (antigua o
 * cacheada) traiga el +165 % dentro con su aviso de «orientativo».
 * Espejo de EXTREME_UPSIDE_MAX en el motor.
 */
export const EXTREME_UPSIDE_MAX = 1;

/**
 * Curva de cordura upside -> puntos máximos de valoración, la misma del
 * motor: el máximo (35) exige ~+100 % y por encima de ahí no hay puntos
 * ni porcentaje publicado (EXTREME_UPSIDE_MAX), porque a esa distancia lo
 * probable es error del modelo. Sin esta cota, una respuesta antigua o
 * cacheada con 35/35 junto a +166/+187 % mandaba en el top.
 */
const VALUATION_POINT_ANCHORS: ReadonlyArray<readonly [number, number]> = [
  [-0.8, 0], [-0.3, 0], [-0.15, 2], [-0.05, 6], [0, 9], [0.05, 13],
  [0.15, 20], [0.3, 26], [0.5, 30], [0.75, 33], [1, 35], [1.66, 32],
  [2.5, 29], [4, 25],
];

export function valuationPointsCap(upside: number | null | undefined): number {
  if (upside === null || upside === undefined || !Number.isFinite(upside)) return 0;
  if (upside < VALUATION_UPSIDE_BAND.min || upside > EXTREME_UPSIDE_MAX) return 0;
  for (let i = 1; i < VALUATION_POINT_ANCHORS.length; i += 1) {
    const [x1, y1] = VALUATION_POINT_ANCHORS[i];
    if (upside <= x1) {
      const [x0, y0] = VALUATION_POINT_ANCHORS[i - 1];
      return Math.round(y0 + ((y1 - y0) * (upside - x0)) / (x1 - x0));
    }
  }
  return VALUATION_POINT_ANCHORS[VALUATION_POINT_ANCHORS.length - 1][1];
}

/**
 * Puerta única de valoración (la misma del motor y del margen de la ficha):
 * solo un valor justo publicable EXPLÍCITO, vigente EXPLÍCITO y plausible
 * EXPLÍCITO, con potencial finito dentro de la banda de cordura, genera
 * potencial y puntos de valoración. Fail-closed ante respuestas antiguas o
 * cacheadas: plausible ausente/nulo, stale ausente o potencial ausente
 * cierran la puerta (antes plausible nulo la dejaba abierta y un 35/35 con
 * +166 % se pintaba junto a «no publicable» en otra superficie).
 */
export function valuationDecisionGrade(
  rec: Pick<RankingItem, 'confidence_cap_reason' | 'fair_value' | 'upside_pct'> &
    Partial<Pick<RankingItem, 'confidence' | 'confidence_cap'>>,
): boolean {
  // Topes «suaves» (rango muy ancho, avisos del modelo, inputs
  // estimados): bajan la confianza a 0,6 pero la cifra sigue siendo
  // publicable y el potencial se puede enseñar con el tope declarado.
  // La discrepancia cifra↔rango sí cierra la puerta, como stale o no
  // publicable: dos modelos que se contradicen no sostienen potencial.
  const softCap =
    rec.confidence_cap_reason === 'wide_scenario_range' ||
    rec.confidence_cap_reason === 'model_warnings' ||
    rec.confidence_cap_reason === 'estimated_inputs';
  return (
    (rec.confidence_cap_reason === null || rec.confidence_cap_reason === undefined || softCap) &&
    rec.fair_value?.model_discrepancy !== true &&
    // Un tope declarado sin motivo, o una confianza por encima de su
    // propio tope, es una respuesta incoherente: la puerta cierra en
    // vez de dejar un «estudiar» con confianza 90 % y tope 50 %. El tope
    // suave tiene que ser el suyo (0,6): otro valor es incoherente.
    (softCap
      ? rec.confidence_cap === 0.6
      : rec.confidence_cap === null || rec.confidence_cap === undefined) &&
    (rec.confidence === undefined ||
      (Number.isFinite(rec.confidence) && rec.confidence >= 0 && rec.confidence <= 1)) &&
    rec.fair_value?.publishable === true &&
    rec.fair_value.stale === false &&
    rec.fair_value.plausible === true &&
    // Fecha del valor justo presente pero imposible o futura: no hay
    // vigencia que sostenga la puerta, aunque stale diga false.
    declaredDateIsUsable(rec.fair_value.as_of) &&
    rec.upside_pct !== null &&
    Number.isFinite(rec.upside_pct) &&
    rec.upside_pct >= VALUATION_UPSIDE_BAND.min &&
    // Extremo (>+100 %): no publicable como potencial, aunque el valor
    // justo venga marcado publicable/vigente/plausible.
    rec.upside_pct <= EXTREME_UPSIDE_MAX
  );
}

/**
 * Puntos máximos por bloque (docs/recomendaciones-motor.md): suman 100 y
 * el desglose suma la puntuación. Fuente única: la barra del ranking y la
 * puntuación decisoria acotan con la misma tabla.
 */
export const SCORE_COMPONENT_MAX: Record<string, number> = {
  valoracion: 35,
  tesis: 10,
  analistas: 10,
  screener: 10,
  catalizadores: 10,
  noticias: 5,
  insider: 5,
  institucional: 5,
  dca: 5,
  cartera: 5,
};

/**
 * Confianza coherente con la cobertura declarada: es la fracción de
 * bloques presentes (con topes que solo la bajan), así que nunca puede
 * superar presentes/total. Con 0 bloques presentes una confianza del
 * 80 % no sostiene un «estudiar» aunque el resto de la puerta pase: es
 * una respuesta antigua/cacheada incoherente. Sin lista de bloques
 * (backend anterior) no hay cobertura que contrastar y no se inventa.
 * Un total declarado absurdo se lee como el canónico, como en
 * coverageBlocks; uno menor que el canónico no infla la fracción.
 */
export function confidenceCoherent(
  rec: Pick<RankingItem, 'confidence' | 'confidence_blocks_present' | 'confidence_blocks_total'>,
): boolean {
  if (!Number.isFinite(rec.confidence) || rec.confidence < 0 || rec.confidence > 1) return false;
  const coverage = coverageBlocks(rec);
  if (coverage === null) return true;
  const declared = rec.confidence_blocks_total;
  const total = Number.isInteger(declared) && (declared as number) > 0 && (declared as number) <= 20
    ? Math.max(RECOMMENDATION_DATA_BLOCKS.length, declared as number)
    : RECOMMENDATION_DATA_BLOCKS.length;
  return rec.confidence <= coverage.present / total + 0.001;
}

/** Puntos de valoración que de verdad cuentan: 0 tras la puerta cerrada y
 *  acotados por la curva de cordura si el potencial es extremo. */
export function cappedValuationPoints(rec: RankingItem): number {
  if (!valuationDecisionGrade(rec)) return 0;
  const raw = rec.score_components?.valoracion ?? 0;
  if (!Number.isFinite(raw)) return 0;
  return Math.max(0, Math.min(raw, valuationPointsCap(rec.upside_pct)));
}

/**
 * Puntuación decisoria: la que los bloques declarados ganan de verdad.
 * El desglose suma la puntuación (docs/recomendaciones-motor.md), así que
 * con desglose presente la puntuación no puede superar la suma de bloques
 * acotados a su máximo —valoración tras la puerta y la curva de cordura—:
 * 90 puntos con 30 en bloques, o 95 con todos los bloques a cero, es una
 * respuesta incoherente, no una señal. Y tampoco se resta el exceso de
 * valoración de una puntuación que ya viene por debajo del desglose
 * (20 puntos con 35 de valoración leía 0 y el ranking perdía el orden).
 * Sin desglose (backend anterior) se lee la puntuación tal cual.
 */
export function decisionScore(rec: RankingItem): number | null {
  // Puntuación imposible (NaN, negativa, por encima del máximo o máximo
  // inválido) no es una puntuación alta: es respuesta rota y se lee sin
  // puntuación, no «9999/100» mandando en el ranking.
  if (
    rec.score === null ||
    !Number.isFinite(rec.score) ||
    // La escala del motor es 0-100: un máximo 1000 convertía 90/1000
    // en «estudiar» por el umbral absoluto de puntuación.
    rec.score_max !== 100 ||
    rec.score < 0 ||
    rec.score > rec.score_max
  ) return null;
  const components = rec.score_components;
  if (!components || typeof components !== 'object' || Array.isArray(components)) {
    return rec.score;
  }
  let earned = cappedValuationPoints(rec);
  for (const [block, max] of Object.entries(SCORE_COMPONENT_MAX)) {
    if (block === 'valoracion') continue;
    const raw = components[block] ?? 0;
    earned += Number.isFinite(raw) ? Math.min(max, Math.max(0, raw)) : 0;
  }
  return Math.min(rec.score, earned);
}

/** Bloques de señal (calidad) frente a presencia/contexto: misma tabla
 *  que el motor (QUALITY_COMPONENTS). La tesis publicada o estar en
 *  cartera dicen que hay contexto, no que la señal sea buena. */
export const QUALITY_COMPONENTS = ['valoracion', 'analistas', 'noticias', 'insider', 'institucional', 'dca'] as const;

/**
 * Calidad de señal y completitud separadas, también para respuestas
 * antiguas sin los campos: calidad desde los bloques de señal (con la
 * valoración tras la puerta) y completitud desde la cobertura. Null si
 * no hay desglose ni cobertura que contrastar: no se inventa una nota.
 */
export function qualityCompleteness(
  rec: RankingItem,
): { quality: number | null; completeness: number | null } {
  let quality = saneScore100(rec.quality_score);
  if (quality === null && rec.score_components && typeof rec.score_components === 'object') {
    let points = cappedValuationPoints(rec);
    let max = SCORE_COMPONENT_MAX.valoracion;
    for (const block of QUALITY_COMPONENTS) {
      if (block === 'valoracion') continue;
      const raw = rec.score_components[block] ?? 0;
      points += Number.isFinite(raw) ? Math.min(SCORE_COMPONENT_MAX[block], Math.max(0, raw)) : 0;
      max += SCORE_COMPONENT_MAX[block];
    }
    quality = Math.round((100 * points) / max);
  }
  let completeness = saneScore100(rec.completeness_score);
  if (completeness === null) {
    const coverage = coverageBlocks(rec);
    completeness = coverage ? Math.round((100 * coverage.present) / coverage.total) : null;
  }
  return { quality, completeness };
}

/**
 * Umbrales de «estudiar» (rec-v3): espejo de STUDY_SCORE_MIN /
 * STUDY_CORROBORATION_MIN del motor. El 65 anterior suponía los 10
 * bloques cableados; analistas e institucional no lo están en el
 * adaptador, así que salían 0 para estudiar pese a potenciales altos.
 * La corroboración (puntos fuera de valoración) impide que el potencial
 * solo, más presencia suelta, baste por completitud.
 */
export const STUDY_SCORE_MIN = 50;
export const STUDY_CORROBORATION_MIN = 15;

/** Puntos que no vienen de la valoración, acotados por bloque. Sin
 *  desglose (backend anterior) no hay corroboración que contrastar y se
 *  lee la puntuación decisoria, como decisionScore. */
export function corroborationPoints(rec: RankingItem): number {
  const components = rec.score_components;
  if (!components || typeof components !== 'object' || Array.isArray(components)) {
    return decisionScore(rec) ?? 0;
  }
  let earned = 0;
  for (const [block, max] of Object.entries(SCORE_COMPONENT_MAX)) {
    if (block === 'valoracion') continue;
    const raw = components[block] ?? 0;
    earned += Number.isFinite(raw) ? Math.min(max, Math.max(0, raw)) : 0;
  }
  return earned;
}

/**
 * Veredicto coherente con la puerta y la puntuación decisoria: un
 * «estudiar» de una respuesta antigua sin valor publicable/vigente/
 * plausible, o que tras acotar la valoración cae bajo los umbrales del
 * motor (puntuación >= 50, corroboración >= 15 fuera de valoración,
 * confianza >= 0,5, potencial >= 15 %), se lee como «vigilar» en
 * conteos, embudo y fila. Investigación, no asesoramiento.
 */
export function effectiveVerdict(rec: RankingItem): RecommendationVerdict {
  // Un veredicto que esta versión no conoce (respuesta antigua o futura)
  // se lee «sin base»: si no, el resumen sumaba menos que el ranking y la
  // fila pintaba una insignia sin estilo ni etiqueta conocida.
  if (
    rec.verdict !== 'estudiar' && rec.verdict !== 'vigilar' &&
    rec.verdict !== 'no_prioritaria' && rec.verdict !== 'sin_base'
  ) return 'sin_base';
  if (rec.verdict !== 'estudiar') return rec.verdict;
  const holds =
    valuationDecisionGrade(rec) &&
    (decisionScore(rec) ?? -1) >= STUDY_SCORE_MIN &&
    corroborationPoints(rec) >= STUDY_CORROBORATION_MIN &&
    Number.isFinite(rec.confidence) &&
    rec.confidence >= 0.5 &&
    rec.confidence <= 1 &&
    // Confianza por encima de la cobertura declarada (0 bloques y
    // 80 %): no sostiene un «estudiar» de hoy.
    confidenceCoherent(rec) &&
    // Precio/tesis fechados en el futuro o con fecha imposible no
    // sostienen un «estudiar» de hoy.
    declaredDateIsUsable(rec.price_as_of) &&
    declaredDateIsUsable(rec.thesis_as_of) &&
    rec.upside_pct !== null &&
    rec.upside_pct >= 0.15;
  return holds ? 'estudiar' : 'vigilar';
}

/** Potencial por encima del +100 %: extremo y no publicable. Lo probable
 *  a esa distancia es error del modelo: la puerta lo cierra (sin % exacto,
 *  sin puntos de valoración, sin «estudiar») y la fila lo explica. */
export function isExtremeUpside(rec: Pick<RankingItem, 'upside_pct'>): boolean {
  return rec.upside_pct !== null && Number.isFinite(rec.upside_pct) && rec.upside_pct > 1;
}

export type StudyBlocker =
  | 'no_fair_value' | 'not_publishable' | 'stale' | 'not_plausible'
  | 'model_discrepancy' | 'currency_mismatch' | 'extreme_upside'
  | 'upside_out_of_band'
  | 'upside_below_15' | 'score_below_threshold' | 'confidence_below_50'
  | 'incoherent';

/** Bloqueos que el motor declara en `study_blockers` (recommendation_engine.py). */
const BACKEND_STUDY_BLOCKERS = new Set<string>([
  'no_fair_value', 'not_publishable', 'stale', 'not_plausible',
  'model_discrepancy', 'currency_mismatch', 'extreme_upside',
  'upside_below_15', 'score_below_threshold', 'confidence_below_50',
]);

/**
 * Primer filtro, en el orden del embudo, que impide «estudiar». Es el
 * motivo que la fila enseña en llano: un +166 % con confianza 70 % y
 * veredicto «vigilar» sin motivo se lee como un fallo del motor. Null si
 * la fila ya es «estudiar» o si ni siquiera hay base que explicar.
 */
export function studyBlocker(rec: RankingItem): StudyBlocker | null {
  if (effectiveVerdict(rec) === 'estudiar') return null;
  // El primer bloqueo declarado por el motor manda: recalcularlo aquí
  // perdía `no_fair_value` (sin valor justo no había motivo) y convertía
  // `currency_mismatch` en un genérico «no cuadra». Un valor desconocido
  // no se pinta crudo: se cae a la recomputación de abajo.
  const declared = Array.isArray(rec.study_blockers) ? rec.study_blockers[0] : undefined;
  if (typeof declared === 'string' && BACKEND_STUDY_BLOCKERS.has(declared)) {
    return declared as StudyBlocker;
  }
  if (!rec.fair_value) return 'no_fair_value';
  if (rec.fair_value.publishable !== true || rec.confidence_cap_reason === 'not_publishable') return 'not_publishable';
  if (rec.fair_value.stale !== false) return 'stale';
  if (rec.fair_value.plausible !== true) return 'not_plausible';
  if (rec.fair_value.model_discrepancy === true || rec.confidence_cap_reason === 'model_discrepancy') {
    return 'model_discrepancy';
  }
  if (isExtremeUpside(rec) || rec.confidence_cap_reason === 'extreme_upside') {
    return 'extreme_upside';
  }
  if (!valuationDecisionGrade(rec)) {
    return rec.upside_pct !== null && Number.isFinite(rec.upside_pct) &&
      (rec.upside_pct < VALUATION_UPSIDE_BAND.min || rec.upside_pct > VALUATION_UPSIDE_BAND.max)
      ? 'upside_out_of_band'
      : 'incoherent';
  }
  if (rec.upside_pct === null || rec.upside_pct < 0.15) return 'upside_below_15';
  if ((decisionScore(rec) ?? -1) < STUDY_SCORE_MIN || corroborationPoints(rec) < STUDY_CORROBORATION_MIN) {
    return 'score_below_threshold';
  }
  if (!Number.isFinite(rec.confidence) || rec.confidence < 0.5 || rec.confidence > 1) return 'confidence_below_50';
  return 'incoherent';
}

export interface RecommendationFunnel {
  evaluated: number;
  publishable: number;
  fresh: number;
  plausible: number;
  upside: number;
  score: number;
  confidence: number;
  study: number;
}

/**
 * Embudo secuencial del veredicto «estudiar» para explicar un cero con
 * conteos por filtro: cada paso cuenta las que superan ese filtro habiendo
 * superado los anteriores (publicable → vigente → plausible → potencial
 * ≥15 % → puntuación ≥50 con corroboración ≥15 → confianza ≥50 %).
 */
export function recommendationFunnel(rawItems: RankingItem[]): RecommendationFunnel {
  const items = dedupeRankingItems(rawItems);
  const publishable = items.filter((r) => r.fair_value?.publishable === true && r.confidence_cap_reason !== 'not_publishable');
  const fresh = publishable.filter((r) => r.fair_value?.stale === false);
  const plausible = fresh.filter((r) => r.fair_value?.plausible === true);
  // El paso de potencial es la puerta completa, no solo «≥15 %»: un
  // +2.606 % o un tope de confianza incoherente no puede llegar al final
  // del embudo y dejar un cero sin explicación (confianza N, estudiar 0).
  const upside = plausible.filter(
    (r) => valuationDecisionGrade(r) && r.upside_pct !== null && r.upside_pct >= 0.15,
  );
  const score = upside.filter(
    (r) => (decisionScore(r) ?? -1) >= STUDY_SCORE_MIN && corroborationPoints(r) >= STUDY_CORROBORATION_MIN,
  );
  const confidence = score.filter(
    (r) => Number.isFinite(r.confidence) && r.confidence >= 0.5 && r.confidence <= 1 &&
      confidenceCoherent(r) &&
      declaredDateIsUsable(r.price_as_of) && declaredDateIsUsable(r.thesis_as_of),
  );
  return {
    evaluated: items.length,
    publishable: publishable.length,
    fresh: fresh.length,
    plausible: plausible.length,
    upside: upside.length,
    score: score.length,
    confidence: confidence.length,
    // Último paso del embudo = el «para estudiar» del resumen: contar el
    // veredicto por otro camino dejaba embudos que acababan en N con
    // confianza y 0 para estudiar sin explicación.
    study: confidence.filter((r) => effectiveVerdict(r) === 'estudiar').length,
  };
}
