// @ts-expect-error Explicit TS extension for strip-types guards.
import { frameworkTerm } from './framework-terms.ts';
// @ts-expect-error Explicit TS extension for strip-types guards.
import { METRIC_LABELS, metricLabel } from './metric-labels.ts';

// @ts-expect-error Explicit TS extension for strip-types guards.
import { translateMessage } from '../i18n/translate.ts';
import type { TranslationKey } from '../i18n/t.ts';
import type { Locale } from '../i18n/locale.ts';

const CODE_KEYS: Record<string, TranslationKey> = {
  insufficient_data: 'researchShared.thesisCode.insufficientData',
  unknown: 'researchShared.thesisCode.unknown',
  unassigned: 'researchShared.thesisCode.unassigned',
  preview_only: 'researchShared.thesisCode.previewOnly',
  fact_anchored_sensitivity: 'researchShared.thesisCode.factAnchoredSensitivity',
  'n/a': 'researchShared.thesisCode.unavailable',
  fiscal_year: 'researchShared.thesisCode.fiscalYear',
  free_cash_flow_or_fcf_margin: 'researchShared.thesisCode.freeCashFlowOrFcfMargin',
  normalized_fcf_margin: 'researchShared.thesisCode.normalizedFcfMargin',
  revenue_history_two_periods: 'researchShared.thesisCode.revenueHistoryTwoPeriods',
  traceable_wacc: 'researchShared.thesisCode.traceableWacc',
  draft: 'researchShared.thesisCode.draft',
  draft_failed_audit: 'researchShared.thesisCode.draftFailedAudit',
  estimacion_llm: 'researchShared.thesisCode.estimacionLlm',
  not_publishable: 'researchShared.thesisCode.notPublishable',
  valuation_not_publishable: 'researchShared.thesisCode.notPublishable',
  thesis_not_publishable: 'researchShared.thesisCode.thesisNotPublishable',
  model_not_publishable: 'researchShared.thesisCode.modelNotPublishable',
  thesis_not_published: 'researchShared.thesisCode.thesisNotPublished',
  no_thesis: 'researchShared.thesisCode.noThesis',
  no_fair_value: 'researchShared.thesisCode.noFairValue',
  stale_fair_value: 'researchShared.thesisCode.staleFairValue',
  fair_value_not_plausible: 'researchShared.thesisCode.fairValueNotPlausible',
  not_plausible: 'researchShared.thesisCode.notPlausible',
  model_discrepancy: 'researchShared.thesisCode.modelDiscrepancy',
  wide_scenario_range: 'researchShared.thesisCode.wideScenarioRange',
  model_warnings: 'researchShared.thesisCode.modelWarnings',
  estimated_inputs: 'researchShared.thesisCode.estimatedInputs',
  currency_mismatch: 'researchShared.thesisCode.currencyMismatch',
  upside_out_of_band: 'researchShared.thesisCode.upsideOutOfBand',
  incoherent: 'researchShared.thesisCode.incoherent',
  publishable: 'researchShared.thesisCode.publishable',
  quema_de_caja: 'researchShared.cashBurn.badge',
};

/** Only known standalone identifiers. Never rewrite code blocks, URLs or prose. */
export function thesisCodeLabel(value: string, locale: Locale = 'es'): string {
  if (!/^[a-z][a-z0-9_/]*$/.test(value)) return value;
  if (Object.hasOwn(CODE_KEYS, value)) return translateMessage(locale, CODE_KEYS[value]);
  if (Object.hasOwn(METRIC_LABELS, value)) return metricLabel(value, locale);
  return frameworkTerm(value, locale) ?? value;
}
