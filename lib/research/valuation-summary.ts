import { valuationSummaryText } from '@/lib/research/valuation-copy';
import { chartPriceUnit } from '@/lib/market/chart-price-units';
import { FAIR_VALUE_RATIO_BAND } from '@/lib/research/valuation-calibration';

export { valuationSummaryText };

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
export function assessSafetyMargin(price: number | null, currency: string | null, fair: ValuationSummary['fair_value']):
  | { value: number; reason: null }
  | { value: null; reason: 'stale' | 'not-publishable' | 'not-comparable' | 'outside-band' | 'below-signal-floor' } {
  // Publicable pero antiguo (stale) tampoco da margen «actual»: la misma
  // puerta en Vistazo, tarjeta de valor justo y decisión, para que una
  // superficie no calcule lo que otra declara N/D (MSFT 15-dic-2026).
  if (fair.stale) return { value: null, reason: 'stale' };
  if (!fair.publishable) return { value: null, reason: 'not-publishable' };
  if (!fair.value || !Number.isFinite(fair.value) || fair.value <= 0 || price == null || !Number.isFinite(price) || price <= 0) return { value: null, reason: 'not-comparable' };
  // Unidad, no solo divisa: «GBp» (peniques) no es «GBP». Comparar en
  // mayúsculas igualaba 1.500 p con un valor justo de 15 £ (margen −9.900 %).
  // El precio se pasa a la unidad mayor; el valor justo debe venir ya en ella.
  const quoteUnit = chartPriceUnit(currency);
  const fairUnit = chartPriceUnit(fair.currency);
  if (!quoteUnit || !fairUnit || fairUnit.divisor !== 1 || quoteUnit.currency !== fairUnit.currency) return { value: null, reason: 'not-comparable' };
  const major = price / quoteUnit.divisor;
  const ratio = fair.value / major;
  if (ratio < FAIR_VALUE_RATIO_BAND.min * (1 - 1e-9) || ratio > FAIR_VALUE_RATIO_BAND.max * (1 + 1e-9)) return { value: null, reason: 'outside-band' };
  if (ratio <= 0.5) return { value: null, reason: 'below-signal-floor' };
  return { value: (fair.value - major) / fair.value, reason: null };
}

export function safetyMargin(price: number | null, currency: string | null, fair: ValuationSummary['fair_value']): number | null {
  return assessSafetyMargin(price, currency, fair).value;
}

/**
 * Decimales para pintar un margen sin truncarlo a 0: un margen no nulo
 * (p. ej. +0,04 %) con el decimal habitual salía «0,0 %» y se leía como
 * precio = valor justo. Se añaden decimales hasta ver la primera cifra
 * significativa; el 0 exacto sigue siendo «0,0 %».
 */
export function safetyMarginPercentDigits(margin: number | null | undefined): number {
  if (typeof margin !== 'number' || !Number.isFinite(margin) || margin === 0) return 1;
  const percent = Math.abs(margin * 100);
  if (percent >= 0.05) return 1;
  return Math.min(6, Math.ceil(-Math.log10(percent)));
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

const MISSING_EN: Record<string, string> = {
  'periodos no comparables': 'periods not comparable',
  'divisas no comparables': 'currencies not comparable',
  'denominador no positivo': 'non-positive denominator',
};

export function healthMissingReasonEnglish(text: string): string | undefined {
  return MISSING_EN[text];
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
