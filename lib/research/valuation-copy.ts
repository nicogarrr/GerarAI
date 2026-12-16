import { translateMessage } from '@/lib/i18n/translate';

/** Fixed engine labels are translated by their complete source text; free-form evidence passes through. */
const SUMMARY_REASON_KEYS = [
  'researchShared.valuationSummary.backendReasons.missingScore',
  'researchShared.valuationSummary.backendReasons.noVerifiedPoints',
  'researchShared.valuationSummary.backendReasons.outsideScenarios',
  'researchShared.valuationSummary.backendReasons.unclassified',
  'researchShared.valuationSummary.backendReasons.modelNotApplicable',
  'researchShared.valuationSummary.backendReasons.yearsMissing',
  'researchShared.valuationSummary.backendReasons.stalePeriod',
  'researchShared.valuationSummary.backendReasons.accountingNotice',
  'researchShared.valuationSummary.backendReasons.earlyRevenueNotice',
  'researchShared.valuationSummary.backendReasons.savedModel',
  'researchShared.valuationSummary.backendReasons.noFairValue',
  'researchShared.valuationSummary.backendReasons.valuationEngine',
  'researchShared.valuationSummary.backendReasons.indicativeEngine',
  'researchShared.valuationSummary.backendReasons.quarantined',
] as const;

export function valuationSummaryText(text: string, locale: 'es' | 'en' = 'es'): string {
  if (locale !== 'en' || !text) return text;
  const reasonKey = SUMMARY_REASON_KEYS.find((key) => translateMessage('es', key) === text);
  if (reasonKey) return translateMessage('en', reasonKey);
  const thesis = /^Tesis publicada v(\d+)( \(antigua\))?$/.exec(text);
  if (thesis) return `Published thesis v${thesis[1]}${thesis[2] ? ' (old)' : ''}`;
  return text;
}
