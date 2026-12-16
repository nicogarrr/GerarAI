// @ts-expect-error Explicit TS extension for strip-types guards.
import { frameworkTerm } from './framework-terms.ts';
// @ts-expect-error Explicit TS extension for strip-types guards.
import { METRIC_LABELS, metricLabel } from './metric-labels.ts';

// @ts-expect-error Explicit TS extension for strip-types guards.
import { translateMessage } from '../i18n/translate.ts';
import type { TranslationKey } from '../i18n/t.ts';
import type { Locale } from '../i18n/locale.ts';

const CODE_KEYS: Record<string, TranslationKey> = {
  insufficient_data: 'researchShared.codeLabel.insufficientData',
  unknown: 'researchShared.codeLabel.unknown',
  unassigned: 'researchShared.codeLabel.unassigned',
  preview_only: 'researchShared.codeLabel.previewOnly',
  fact_anchored_sensitivity: 'researchShared.codeLabel.factAnchoredSensitivity',
  'n/a': 'researchShared.codeLabel.notAvailable',
  fiscal_year: 'researchShared.codeLabel.fiscalYear',
  free_cash_flow_or_fcf_margin: 'researchShared.codeLabel.fcfOrMargin',
  normalized_fcf_margin: 'researchShared.codeLabel.normalizedFcfMargin',
  revenue_history_two_periods: 'researchShared.codeLabel.revenueHistoryTwoPeriods',
  traceable_wacc: 'researchShared.codeLabel.traceableWacc',
  draft: 'researchShared.codeLabel.draft',
  draft_failed_audit: 'researchShared.codeLabel.draftFailedAudit',
  estimacion_llm: 'researchShared.codeLabel.llmEstimate',
  not_publishable: 'researchShared.codeLabel.notPublishable',
  valuation_not_publishable: 'researchShared.codeLabel.valuationNotPublishable',
  thesis_not_publishable: 'researchShared.codeLabel.thesisNotPublishable',
  model_not_publishable: 'researchShared.codeLabel.modelNotPublishable',
  thesis_not_published: 'researchShared.codeLabel.thesisNotPublished',
  no_thesis: 'researchShared.codeLabel.noThesis',
  no_fair_value: 'researchShared.codeLabel.noFairValue',
  stale_fair_value: 'researchShared.codeLabel.staleFairValue',
  fair_value_not_plausible: 'researchShared.codeLabel.fairValueNotPlausible',
  not_plausible: 'researchShared.codeLabel.notPlausible',
  model_discrepancy: 'researchShared.codeLabel.modelDiscrepancy',
  wide_scenario_range: 'researchShared.codeLabel.wideScenarioRange',
  model_warnings: 'researchShared.codeLabel.modelWarnings',
  estimated_inputs: 'researchShared.codeLabel.estimatedInputs',
  currency_mismatch: 'researchShared.codeLabel.currencyMismatch',
  upside_out_of_band: 'researchShared.codeLabel.upsideOutOfBand',
  incoherent: 'researchShared.codeLabel.incoherent',
  publishable: 'researchShared.codeLabel.publishable',
  quema_de_caja: 'researchShared.cashBurn.badge',
};

/** Only known standalone identifiers. Never rewrite code blocks, URLs or prose. */
export function thesisCodeLabel(value: string, locale: Locale = 'es'): string {
  if (!/^[a-z][a-z0-9_/]*$/.test(value)) return value;
  if (Object.hasOwn(CODE_KEYS, value)) return translateMessage(locale, CODE_KEYS[value]);
  if (Object.hasOwn(METRIC_LABELS, value)) return metricLabel(value, locale);
  return frameworkTerm(value, locale) ?? value;
}
