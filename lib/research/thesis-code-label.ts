// @ts-expect-error Explicit TS extension for strip-types guards.
import { frameworkTerm } from './framework-terms.ts';
// @ts-expect-error Explicit TS extension for strip-types guards.
import { METRIC_LABELS } from './metric-labels.ts';

// @ts-expect-error Explicit TS extension for strip-types guards.
import { t as esT } from '../i18n/t.ts';

/** Only known standalone identifiers. Never rewrite code blocks, URLs or prose. */
export function thesisCodeLabel(value: string): string {
  const labels: Record<string, string> = {
    quema_de_caja: esT('researchShared.cashBurn.badge'),
    insufficient_data: esT('researchShared.codeLabel.insufficientData'),
    unknown: esT('researchShared.codeLabel.unknown'),
    unassigned: esT('researchShared.codeLabel.unassigned'),
    preview_only: esT('researchShared.codeLabel.previewOnly'),
    fact_anchored_sensitivity: esT('researchShared.codeLabel.factAnchoredSensitivity'),
    'n/a': esT('researchShared.codeLabel.notAvailable'),
    fiscal_year: esT('researchShared.codeLabel.fiscalYear'),
    free_cash_flow_or_fcf_margin: esT('researchShared.codeLabel.fcfOrMargin'),
    normalized_fcf_margin: esT('researchShared.codeLabel.normalizedFcfMargin'),
    revenue_history_two_periods: esT('researchShared.codeLabel.revenueHistoryTwoPeriods'),
    traceable_wacc: esT('researchShared.codeLabel.traceableWacc'),
    draft: esT('researchShared.codeLabel.draft'),
    draft_failed_audit: esT('researchShared.codeLabel.draftFailedAudit'),
    estimacion_llm: esT('researchShared.codeLabel.llmEstimate'),
    not_publishable: esT('researchShared.codeLabel.notPublishable'),
    valuation_not_publishable: esT('researchShared.codeLabel.valuationNotPublishable'),
    thesis_not_publishable: esT('researchShared.codeLabel.thesisNotPublishable'),
    model_not_publishable: esT('researchShared.codeLabel.modelNotPublishable'),
    thesis_not_published: esT('researchShared.codeLabel.thesisNotPublished'),
    no_thesis: esT('researchShared.codeLabel.noThesis'),
    no_fair_value: esT('researchShared.codeLabel.noFairValue'),
    stale_fair_value: esT('researchShared.codeLabel.staleFairValue'),
    fair_value_not_plausible: esT('researchShared.codeLabel.fairValueNotPlausible'),
    not_plausible: esT('researchShared.codeLabel.notPlausible'),
    model_discrepancy: esT('researchShared.codeLabel.modelDiscrepancy'),
    wide_scenario_range: esT('researchShared.codeLabel.wideScenarioRange'),
    model_warnings: esT('researchShared.codeLabel.modelWarnings'),
    estimated_inputs: esT('researchShared.codeLabel.estimatedInputs'),
    currency_mismatch: esT('researchShared.codeLabel.currencyMismatch'),
    upside_out_of_band: esT('researchShared.codeLabel.upsideOutOfBand'),
    incoherent: esT('researchShared.codeLabel.incoherent'),
    publishable: esT('researchShared.codeLabel.publishable'),
  };
  if (!/^[a-z][a-z0-9_/]*$/.test(value)) return value;
  return (Object.hasOwn(labels, value) ? labels[value] : null) ?? (Object.hasOwn(METRIC_LABELS, value) ? METRIC_LABELS[value] : null) ?? frameworkTerm(value) ?? value;
}
