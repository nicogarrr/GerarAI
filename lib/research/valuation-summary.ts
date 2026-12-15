import { translateMessage } from '@/lib/i18n/translate';
import { chartPriceUnit } from '@/lib/market/chart-price-units';
import { metricLabel } from '@/lib/research/metric-labels';
import { EXTREME_NONPUBLISHABLE_QUARANTINE_REASON_EN, EXTREME_NONPUBLISHABLE_QUARANTINE_REASON_ES, FAIR_VALUE_RATIO_BAND } from '@/lib/research/valuation-calibration';

/** «¿Con qué frecuencia lo consiguieron?» (data-engine app/services/estimate_base_rates.share_reaching). */
export type BaseRateCheck = { share: number | null; bound?: '=' | '<' | '>' | string | null; growth?: number | null; horizon_years?: number | null; n?: number | null; group?: string | null; formula?: string | null; reason?: string | null };
/** Sufijo de la clave i18n (reachEq | reachLt | reachGt) y la fracción, o null si no hay cifra (N/D). */
export function baseRateReach(check: BaseRateCheck | null | undefined): { key: 'reachEq' | 'reachLt' | 'reachGt'; share: number } | null {
  if (!check || typeof check.share !== 'number' || !Number.isFinite(check.share)) return null;
  const key = check.bound === '<' ? 'reachLt' : check.bound === '>' ? 'reachGt' : 'reachEq';
  return { key, share: check.share };
}
/** Motivo del N/D de la tasa base del DCF inverso (valuation_summary._reverse_base_rate_check), o null si hay cifra o no hay motivo. */
export function reverseBaseRateMissing(check: BaseRateCheck | null | undefined, locale: 'es' | 'en' = 'es'): string | null {
  if (!check || baseRateReach(check) || typeof check.reason !== 'string' || !check.reason.trim()) return null;
  const reason = check.reason.trim();
  if (locale !== 'en') return reason;
  const horizon = /^la tasa base mide plazos de (.+) años y el DCF inverso usa (\d+): no se compara un plazo distinto$/.exec(reason);
  if (horizon) return `the base rate measures horizons of ${horizon[1].replace(/ y /g, ' and ')} years and the reverse DCF uses ${horizon[2]}: a different horizon is not compared`;
  return valuationSummaryText(reason, locale);
}
export type HealthEvidence = { fact_id: number; metric: string; value: number; unit: string; period_end: string; source_url: string; source_type: string };
export type FinancialHealth = {
  status: string; reason?: string; period_end?: string; notice: string;
  /** 'early_revenue': aún sin ingresos relevantes; Piotroski/Altman se leen con ese contexto. */
  context?: string;
  piotroski: { score: number | null; evaluated: number; total: number; partial?: boolean; methodology_url: string; signals: { id: string; label: string; formula: string; point: number | null; missing_input: string | null; evidence: HealthEvidence[] }[] };
  altman: { status: string; score: number | null; variant: string; reason?: string; methodology_url: string; evidence?: HealthEvidence[]; context?: string };
};
export type ValuationSummary = {
  ticker: string;
  fair_value: { value: number | null; currency: string | null; label: string; as_of: string | null; publishable: boolean; stale: boolean; reason?: string | null; missing_inputs?: string[]; warnings?: string[] };
  inference_pending?: boolean;
  reverse_dcf: { status: string; required_revenue_growth: number | null; as_of: string | null; source: string; market_price: number | null; model_version_id: number | null; reason?: string | null; base_rate_check?: BaseRateCheck | null };
  health: FinancialHealth;
  /** Empresa que quema caja: tasas base medidas (data-engine app/valuation/cash_burn_base_rate.py). */
  base_rate?: { message_es?: string | null; message_en?: string | null } | null;
};

/** Una línea informativa junto al valor justo; no cambia la cifra. */
export function baseRateText(rate: ValuationSummary['base_rate'], locale: string): string | null {
  if (!rate) return null;
  const text = locale === 'en' ? rate.message_en ?? rate.message_es : rate.message_es;
  return typeof text === 'string' && text ? text : null;
}

/**
 * Margin of safety is the discount to VALUE, (V-P)/V, not upside (V-P)/P.
 * Only evaluable inside the engine plausibility band V/P in [0.2, 5]
 * (same band as screener context metrics, valuation levels and
 * recommendations): outside it the fair value is not a readable signal
 * (AMD -779,5 % at 0,11x, PRM +96 % at 27x) and the card shows a discreet
 * dash with the reason behind the (i), never "No evaluable" in large.
 * Inside the band the margin can still pass -100 % (price over twice
 * fair value, CRM -128 %): like the watchlist row/card reading
 * (fairValueReading), that is not a presentable percentage either —
 * the surface shows the fair-value/price multiple instead, so no
 * margin is returned at ratio <= 0.5x. One rule at the root, not a
 * «≤ -100 %» on the company page beside a multiple in the watchlist.
 *
 * An indicative (non-publishable) fair value yields NO margin: the audit
 * of 15-dic-2026 found very negative margins printed right beside
 * "Valoración no publicable", read as a decision signal. The indicative
 * figure itself stays visible, labelled; the margin/potential derived
 * from it does not. One publishable flag (the canonical reading) gates
 * every derived percentage.
 */
export function safetyMargin(price: number | null, currency: string | null, fair: ValuationSummary['fair_value']): number | null {
  // Publicable pero antiguo (stale) tampoco da margen «actual»: la misma
  // puerta en Vistazo, tarjeta de valor justo y decisión, para que una
  // superficie no calcule lo que otra declara N/D (MSFT 15-dic-2026).
  if (!fair.publishable || fair.stale) return null;
  if (!fair.value || !Number.isFinite(fair.value) || fair.value <= 0 || price == null || !Number.isFinite(price) || price <= 0) return null;
  // Unidad, no solo divisa: «GBp» (peniques) no es «GBP». Comparar en
  // mayúsculas igualaba 1.500 p con un valor justo de 15 £ (margen −9.900 %).
  // El precio se pasa a la unidad mayor; el valor justo debe venir ya en ella.
  const quoteUnit = chartPriceUnit(currency);
  const fairUnit = chartPriceUnit(fair.currency);
  if (!quoteUnit || !fairUnit || fairUnit.divisor !== 1 || quoteUnit.currency !== fairUnit.currency) return null;
  const major = price / quoteUnit.divisor;
  const ratio = fair.value / major;
  if (ratio < FAIR_VALUE_RATIO_BAND.min * (1 - 1e-9) || ratio > FAIR_VALUE_RATIO_BAND.max * (1 + 1e-9)) return null;
  if (ratio <= 0.5) return null;
  return (fair.value - major) / fair.value;
}

/** Margen ya calculado (tesis, ProPicks, histórico): solo es señal dentro
 *  de la banda 0,2x–5x, es decir margen en [-400 %, +80 %]. Fuera (AMD
 *  -779,5 %, PRM +96 % a 27x) no se publica el porcentaje. */
export function plausibleSafetyMargin(margin: number | null | undefined): number | null {
  if (typeof margin !== 'number' || !Number.isFinite(margin)) return null;
  if (margin < -4 * (1 + 1e-9) || margin > 0.8 * (1 + 1e-9)) return null;
  return margin;
}

/** Potencial (V-P)/P en % ya calculado: banda 0,2x–5x = [-80 %, +400 %].
 *  Fuera (PRM +2.606 %) no se publica. */
export function plausibleUpsidePct(pct: number | null | undefined): number | null {
  if (typeof pct !== 'number' || !Number.isFinite(pct)) return null;
  if (pct < -80 * (1 + 1e-9) || pct > 400 * (1 + 1e-9)) return null;
  return pct;
}

/** Display floor for a safety margin: below -100 % it reads "≤ -100 %". */
export const SAFETY_MARGIN_DISPLAY_FLOOR = -1;
export function boundedSafetyMargin(margin: number): { value: number; capped: boolean } {
  return margin < SAFETY_MARGIN_DISPLAY_FLOOR
    ? { value: SAFETY_MARGIN_DISPLAY_FLOOR, capped: true }
    : { value: margin, capped: false };
}

/**
 * El backend (financial_health.py) señala el dato que falta como «métrica:FYaaaa»
 * («total_assets:FY2024»). Se muestra con la etiqueta española y el ejercicio;
 * los motivos que ya vienen redactados («periodos no comparables») pasan tal cual.
 */
const MISSING_EN: Record<string, string> = {
  'periodos no comparables': 'periods not comparable',
  'divisas no comparables': 'currencies not comparable',
  'denominador no positivo': 'non-positive denominator',
};

export function healthMissingLabel(raw: string, locale: 'es' | 'en' = 'es'): string {
  const text = raw.trim();
  const dated = /^([a-z][a-z0-9_]*):FY(\d{4})$/.exec(text);
  if (dated) return locale === 'en' ? `${metricLabel(dated[1], 'en')} (FY ${dated[2]})` : `${metricLabel(dated[1])} (ejercicio ${dated[2]})`;
  if (/^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$/.test(text)) return metricLabel(text, locale);
  if (locale === 'en' && MISSING_EN[text]) return MISSING_EN[text];
  return raw;
}

/**
 * Textos fijos en castellano del resumen de valoración (fair_value_service,
 * valuation_summary y financial_health del backend) en inglés para
 * Ajustes → Idioma = English. Lo que no se reconoce pasa tal cual.
 */
const SUMMARY_EN: Record<string, string> = {
  'Sector sin clasificar': 'Unclassified sector',
  'Modelo no aplicable a financieras, REIT o empresas preingresos': 'Model not applicable to financials, REITs or pre-revenue companies',
  'Sin ejercicios anuales con fuente': 'No sourced annual fiscal years',
  'Ejercicio desactualizado o fechas incoherentes': 'Outdated fiscal year or inconsistent dates',
  'Indicadores contables, no recomendación ni probabilidad de quiebra.': 'Accounting indicators, not a recommendation or a probability of bankruptcy.',
  'Indicadores contables, no recomendación ni probabilidad de quiebra. Empresa aún sin ingresos relevantes: estas notas castigan las pérdidas y las reservas negativas propias de esta etapa aunque tenga caja; míralas junto a su caja, su deuda y su financiación, no como una probabilidad de quiebra.': 'Accounting indicators, not a recommendation or a probability of bankruptcy. Company with no relevant revenue yet: these scores penalise the losses and negative retained earnings of this stage even when there is cash; read them alongside its cash, debt and funding, not as a probability of bankruptcy.',
  'Modelo fundamental persistido': 'Saved fundamental model',
  'Sin valor justo': 'No fair value',
  'Motor de valoración': 'Valuation engine',
  'Motor de valoración (orientativo)': 'Valuation engine (indicative)',
  [EXTREME_NONPUBLISHABLE_QUARANTINE_REASON_ES]: EXTREME_NONPUBLISHABLE_QUARANTINE_REASON_EN,
};

const SUMMARY_REASON_KEYS = [
  'researchShared.valuationSummary.backendReasons.missingScore',
  'researchShared.valuationSummary.backendReasons.noVerifiedPoints',
  'researchShared.valuationSummary.backendReasons.outsideScenarios',
] as const;

export function valuationSummaryText(text: string, locale: 'es' | 'en' = 'es'): string {
  if (locale !== 'en' || !text) return text;
  const reasonKey = SUMMARY_REASON_KEYS.find((key) => translateMessage('es', key) === text);
  if (reasonKey) return translateMessage('en', reasonKey);
  if (SUMMARY_EN[text]) return SUMMARY_EN[text];
  const thesis = /^Tesis publicada v(\d+)( \(antigua\))?$/.exec(text);
  if (thesis) return `Published thesis v${thesis[1]}${thesis[2] ? ' (old)' : ''}`;
  return text;
}

/** Señales Piotroski (financial_health.py) por id estable: etiqueta y fórmula en inglés. */
const PIOTROSKI_EN: Record<string, { label: string; formula: string }> = {
  roa: { label: 'Makes money from what it owns', formula: 'Adds 1 point if net income for the year is positive relative to its assets' },
  cfo: { label: 'Its activity generates cash', formula: 'Adds 1 point if operating cash flow for the year is positive' },
  delta_roa: { label: 'Earns more than last year', formula: 'Adds 1 point if return on assets improves versus the prior year' },
  accrual: { label: 'Cash backs up the earnings', formula: 'Adds 1 point if more operating cash comes in than reported earnings (quality earnings, not just accounting)' },
  leverage: { label: 'Owes less long term', formula: 'Adds 1 point if long-term debt weighs less on its assets than last year' },
  liquidity: { label: 'Can pay near-term bills more comfortably', formula: 'Adds 1 point if short-term assets cover short-term debts better than last year' },
  issuance: { label: 'Has not issued new shares', formula: 'Adds 1 point if it issued no common shares during the year (explicit filing data; issuing dilutes shareholders)' },
  margin: { label: 'Gross margin improves', formula: 'Adds 1 point if each euro sold leaves more gross profit than last year' },
  turnover: { label: 'Sells more with what it owns', formula: 'Adds 1 point if sales per euro of assets improve versus the prior year' },
};

export function piotroskiSignalText(signal: { id: string; label: string; formula: string }, locale: 'es' | 'en' = 'es'): { label: string; formula: string } {
  const en = locale === 'en' ? PIOTROSKI_EN[signal.id] : undefined;
  return en ?? { label: signal.label, formula: signal.formula };
}
