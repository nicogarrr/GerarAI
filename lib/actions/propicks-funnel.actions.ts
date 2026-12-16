'use server';

/**
 * ProPicks desde el embudo determinista (F1/F2): la pagina /propicks lee el
 * ultimo run persistido en el backend en vez de evaluar ~70 tickers en vivo
 * contra Finnhub (path viejo: rate limit/timeout en serverless -> F11).
 *
 * Veracidad: cada categoria se deriva de metricas reales del run con escalas
 * fijas documentadas aqui; el score general reproduce PROPICKS_SCORING_WEIGHTS
 * por construccion (regla R4 del guard). Nada se inventa: CRITERIO UNICO de
 * datos ausentes, el mismo del embudo backend: la categoria sin datos se
 * marca en `facts`, se muestra n/d y queda FUERA del score general (los pesos
 * se renormalizan sobre las categorias con datos y la cobertura se declara
 * en facts; bajo el minimo, cobertura_score_insuficiente). El 50 interno de
 * una categoria ausente es solo placeholder de forma: no puntua.
 */

import { researchRequest } from '@/lib/research/client';
import { isValidRunDate } from '@/lib/propicks/run-date';
import { AppError } from '@/lib/types/errors';
import { getGrade } from '@/lib/utils/grade-scale';
import { moatChecksToScore, MOAT_V2_MAX_CHECKS } from '@/lib/propicks/moat-scale';
import { missingScoreCategories, renormalizedCategoryScore } from '@/lib/utils/propicksValidation';
import type { ConfidenceReason, ProPick } from '@/lib/actions/proPicks.actions';
import { backendMessageForRequest } from '@/lib/research/backend-error-locale';

interface FunnelRunSummary {
  id: number;
  as_of: string;
  status: string;
  universe_size: number;
  passed_count: number;
  top_n: number;
  /** Selección publicada por otro tenant, en solo lectura. */
  shared?: boolean;
}

interface FunnelCandidate {
  company_id: number;
  ticker: string;
  name: string;
  sector: string;
  currency: string;
  passed: boolean;
  rank: number | null;
  score: number | null;
  failed_gates: string[];
  metrics: Record<string, number | null>;
  coverage: Record<string, string>;
  current_price: number | null;
  price_as_of: string | null;
}

interface FunnelRunDetail extends FunnelRunSummary {
  candidates: FunnelCandidate[];
}

export interface FunnelPicksResult {
  picks: ProPick[];
  runId: number;
  runAsOf: string;
  universeSize: number;
  passedCount: number;
  shared: boolean;
}

/** Ultimo run completado con sus candidatos (passed, ordenados por rank). */
export async function getLatestFunnelPicks(): Promise<FunnelPicksResult | null> {
  const runs = await researchRequest<FunnelRunSummary[]>('/api/propicks/runs?limit=5', { fast: true });
  if (!Array.isArray(runs)) throw new AppError('PROPICKS_INVALID_RUNS', 'RESEARCH_API_ERROR', 502);
  const completed = runs.filter((run) => run.status === 'completed');
  if (completed.some((run) => !isValidRunDate(run.as_of))) throw new AppError('PROPICKS_INVALID_CUTOFF', 'RESEARCH_API_ERROR', 502);
  // El motor ordena por as_of: un reproceso puede tener id mayor y
  // utilizar datos anteriores. El id solo desempata cortes simultáneos.
  const latest = completed.sort((a, b) => Date.parse(b.as_of) - Date.parse(a.as_of) || b.id - a.id)[0];
  if (!latest) return null;
  const detail = await researchRequest<FunnelRunDetail>(`/api/propicks/runs/${latest.id}?only_passed=true`, { fast: true });
  if (detail?.id !== latest.id || detail.status !== 'completed' || !Array.isArray(detail.candidates)
      || !isValidRunDate(detail.as_of) || Date.parse(detail.as_of) !== Date.parse(latest.as_of)) {
    throw new AppError('PROPICKS_INCONSISTENT_RUN', 'RESEARCH_API_ERROR', 502);
  }
  const ranked = detail.candidates
    .filter((c) => c.passed && c.rank !== null)
    .sort((a, b) => (a.rank ?? 0) - (b.rank ?? 0));
  return {
    picks: ranked.map((c) => funnelCandidateToProPick(c, detail.as_of)),
    runId: detail.id,
    runAsOf: detail.as_of,
    universeSize: detail.universe_size,
    passedCount: detail.passed_count,
    shared: Boolean(latest.shared || detail.shared),
  };
}

/** Ejecuta el embudo completo ahora (POST /api/propicks/runs) y devuelve el run creado. */
export async function generateFunnelRunNow(): Promise<FunnelRunSummary | { error: string }> {
  try {
    return await researchRequest<FunnelRunSummary>('/api/propicks/runs', { method: 'POST' });
  } catch (error) {
    console.error('generateFunnelRunNow error:', error);
    return { error: error instanceof Error ? await backendMessageForRequest(error.message) : 'No se pudo generar la selección.' };
  }
}

const clamp = (n: number, lo = 0, hi = 100) => Math.max(lo, Math.min(hi, n));
const round1 = (n: number) => Math.round(n * 10) / 10;
// Reject malformed payloads rather than coercing strings, and ensure unit
// conversions and the largest intermediate scoring multipliers stay finite.
function verifiedNumber(value: unknown, min = -Infinity, max = Infinity): number | null {
  return typeof value === 'number' && value >= min && value <= max && Number.isFinite(value * 10_000)
    ? value : null;
}
const pct = (ratio: number) => round1(ratio * 100);
/** Cifras de los motivos en formato es-ES (coma decimal), igual que el resto de la UI. */
const esNum = (n: number) => new Intl.NumberFormat('es-ES', { maximumFractionDigits: 1 }).format(n);

/**
 * Mapeo honesto candidato del embudo -> ProPick.
 *
 * Escalas de categoria (0-100, deterministas, documentadas):
 *  - profitability: quality_moat_score_v2 es un recuento de criterios (0-8): se escala a 0-100 (moatChecksToScore).
 *  - value: 50 + 50*tanh((cfroi_approx - wacc) / 0,12): spread +6pp -> 73,
 *    +12pp -> 88, +24pp -> 98. La escala lineal anterior saturaba a 100
 *    con spread >= +10pp y casi todo el top salía «Valor 100» sin
 *    discriminar (auditoría 15-dic-2026).
 *    La UI lo etiqueta «Rentabilidad sobre coste del capital»: mide rentabilidad del capital menos su coste,
 *    no valoracion por multiplos. Los factores observacionales (factors-v0) no entran aqui.
 *  - growth/cashFlow/momentum/debtLiquidity: misma forma tanh, centrada en
 *    el antiguo 50 (CAGR 0, margen FCF 12,5 %, momentum 0, deuda 2x) y con
 *    el antiguo 100 como asíntota práctica (~88), no como techo: las escalas
 *    lineales dejaban todo el top empatado a 100 junto a categorías N/D.
 *    Ninguna categoría continua pinta 0 ni 100 (tope 0,1-99,9); solo
 *    profitability puede dar 100, porque es un recuento cerrado (8/8).
 *    Momentum sin dato (runs anteriores al F2) queda fuera del score y
 *    marcado; bancos (sin deuda neta/EBITDA aplicable) igual. Ojo al sesgo:
 *    el RANKING del embudo no pondera valoracion (yield) ni momentum —es un
 *    ranking de calidad/crecimiento y puede liderar una empresa cara—; el
 *    momentum de esta tarjeta solo entra en el score general mostrado, y la
 *    valoracion solo desempata empates exactos del embudo (ver metodologia).
 */
function funnelCandidateToProPick(c: FunnelCandidate, runAsOf: string): ProPick {
  const m = c.metrics ?? {};
  const facts: Record<string, number | string> = {};

  const moatMetric = verifiedNumber(m.quality_moat_score_v2, 0, MOAT_V2_MAX_CHECKS);
  const moat = moatMetric !== null && Number.isInteger(moatMetric) ? moatMetric : null;
  const cfroi = verifiedNumber(m.cfroi_approx);
  const wacc = verifiedNumber(m.wacc, 0);
  const cagr = verifiedNumber(m.revenue_cagr, -1);
  const fcfMargin = verifiedNumber(m.fcf_margin_5y);
  const momentum = verifiedNumber(m.momentum_12m, -1);
  const leverage = verifiedNumber(m.net_debt_to_ebitda);
  const roic = verifiedNumber(m.roic);
  const roe5y = verifiedNumber(m.roe_5y);

  if (moat !== null) facts['quality_moat_score_v2'] = round1(moat);
  if (cfroi !== null) facts['cfroi_approx'] = round1(cfroi * 100);
  if (wacc !== null) facts['wacc'] = round1(wacc * 100);
  if (cagr !== null) facts['revenue_cagr'] = pct(cagr);
  if (fcfMargin !== null) facts['fcf_margin_5y'] = pct(fcfMargin);
  if (momentum !== null) facts['momentum_12m'] = pct(momentum);
  if (leverage !== null) facts['net_debt_to_ebitda'] = round1(leverage);
  if (roic !== null) facts['roic'] = pct(roic);
  if (roe5y !== null) facts['roe_5y'] = pct(roe5y);

  const profitability = moat !== null ? clamp(moatChecksToScore(moat)) : 50;
  if (moat === null) facts['moat_neutral_sin_datos'] = 'si';
  const soft = (x: number) => clamp(round1(50 + 50 * Math.tanh(x)), 0.1, 99.9);
  const value = cfroi !== null && wacc !== null ? soft((cfroi - wacc) / 0.12) : 50;
  if (cfroi === null || wacc === null) facts['valoracion_neutral_sin_datos'] = 'si';
  const growth = cagr !== null ? soft(cagr / 0.24) : 50;
  if (cagr === null) facts['crecimiento_neutral_sin_datos'] = 'si';
  const cashFlow = fcfMargin !== null ? soft((fcfMargin - 0.125) / 0.15) : 50;
  if (fcfMargin === null) facts['fcf_neutral_sin_datos'] = 'si';
  const momentumScore = momentum !== null ? soft(momentum / 0.6) : 50;
  if (momentum === null) facts['momentum_neutral_sin_datos'] = 'si';
  const debtLiquidity = leverage !== null ? soft((2 - leverage) / 2.5) : 50;
  if (leverage === null) facts['deuda_neutral_sin_datos'] = 'si';

  const categoryScores = {
    value,
    growth,
    profitability,
    cashFlow,
    momentum: momentumScore,
    debtLiquidity,
  };
  // Criterio unico: renormalizar sobre categorias con datos (las marcadas
  // *_neutral_sin_datos no entran; antes entraban como 50 neutro, en
  // contradiccion con el embudo backend que renormaliza). Cobertura
  // declarada en facts para que el score sea auditable (R4).
  const renormalized = renormalizedCategoryScore(categoryScores, missingScoreCategories(facts));
  const score = renormalized.score;
  facts['cobertura_score_pct'] = Math.round(renormalized.coveredWeight * 100);
  facts['categorias_con_datos'] = renormalized.presentCategories.length;
  if (!renormalized.sufficient) facts['cobertura_score_insuficiente'] = 'si';
  (Object.keys(categoryScores) as Array<keyof typeof categoryScores>).forEach((key) => {
    facts[`cat_${key}`] = categoryScores[key];
  });

  const currentPrice = verifiedNumber(c.current_price, 0) ?? 0;
  if (currentPrice > 0) {
    facts['currentPrice'] = currentPrice;
    if (c.price_as_of) facts['price_as_of'] = c.price_as_of;
  } else {
    facts['precio_pendiente'] = 'si';
  }

  // Motivos: solo metricas presentes en facts, valor incluido en el texto (R2).
  const confidenceReasons: ConfidenceReason[] = [];
  if (moat !== null) {
    confidenceReasons.push({
      metric: 'quality_moat_score_v2',
      value: facts['quality_moat_score_v2'],
      text: `Marco de calidad ${facts['quality_moat_score_v2']}/${MOAT_V2_MAX_CHECKS} criterios superados según fundamentales auditados`,
    });
  }
  if (cfroi !== null && wacc !== null) {
    // El spread pintado es la resta de las cifras pintadas (CFROI y WACC ya
    // redondeados a 1 decimal en facts): calculado desde los valores sin
    // redondear difería 0,1 de la resta visible y parecía un error de
    // cálculo (auditoría 15-dic-2026). La categoría «value» sigue usando el
    // spread sin redondear; solo la cifra mostrada reconcilia.
    const spread = round1(Number(facts['cfroi_approx']) - Number(facts['wacc']));
    facts['spread_cfroi_wacc'] = spread;
    confidenceReasons.push({
      metric: 'spread_cfroi_wacc',
      value: spread,
      text: `Rentabilidad del capital en caja ${esNum(Number(facts['cfroi_approx']))} % frente a coste del capital ${esNum(Number(facts['wacc']))} %: diferencia de ${esNum(spread)} puntos`,
    });
  }
  if (cagr !== null) {
    // Ventana real del CAGR (backend, coverage['revenue_cagr_window']):
    // la fija de 5 ejercicios, o la disponible si la empresa tiene menos
    // historia. Sin ventana (runs antiguos) no se inventa ninguna.
    const window = c.coverage?.['revenue_cagr_window'];
    confidenceReasons.push({
      metric: 'revenue_cagr',
      value: facts['revenue_cagr'],
      text: `Crecimiento anualizado de ingresos: ${esNum(Number(facts['revenue_cagr']))} %${window ? ` (${window})` : ''}`,
    });
  }
  if (fcfMargin !== null) {
    confidenceReasons.push({
      metric: 'fcf_margin_5y',
      value: facts['fcf_margin_5y'],
      text: `Margen FCF medio del ${esNum(Number(facts['fcf_margin_5y']))} % (5 años)`,
    });
  }
  const topReasons = confidenceReasons.slice(0, 3);

  // This blend measures signal strength, not the chance a pick is correct.
  // Require all six inputs used by the weighted score; a renormalized score
  // over partial coverage is declared as such, never evidence for this index.
  const hasFullCoverage = [moat, cfroi, wacc, cagr, fcfMargin, momentum, leverage].every((input) => input !== null);
  const bestCategory = Math.max(...Object.values(categoryScores));
  const confidence = hasFullCoverage ? Math.max(5, Math.min(97, Math.round(score * 0.8 + bestCategory * 0.2))) : null;

  return {
    symbol: c.ticker,
    company: c.name,
    score,
    grade: getGrade(score),
    categoryScores,
    reasons: topReasons.map((r) => r.text),
    confidenceReasons: topReasons,
    confidence,
    confidenceLevel: confidence === null ? null : confidence >= 80 ? 'Alta' : confidence >= 65 ? 'Media' : 'Baja',
    asOf: runAsOf,
    facts,
    currentPrice,
    priceAsOf: c.price_as_of ?? undefined,
    priceCurrency: c.currency || undefined,
    sector: c.sector,
    overlays: [],
  };
}
