// @ts-expect-error Explicit TS extension for strip-types guards.
import { frameworkTerm } from './framework-terms.ts';
// @ts-expect-error Explicit TS extension for strip-types guards.
import { METRIC_LABELS } from './metric-labels.ts';

// @ts-expect-error Explicit TS extension for strip-types guards.
import { t as esT } from '../i18n/t.ts';

/** Only known standalone identifiers. Never rewrite code blocks, URLs or prose. */
export function thesisCodeLabel(value: string): string {
  const labels: Record<string, string> = {
    insufficient_data: 'datos insuficientes', quema_de_caja: esT('researchShared.cashBurn.badge'), unknown: 'sin determinar',
    unassigned: 'sin asignar', preview_only: 'solo vista previa',
    fact_anchored_sensitivity: 'sensibilidad anclada a datos',
    'n/a': 'no disponible', fiscal_year: 'ejercicio fiscal',
    free_cash_flow_or_fcf_margin: 'flujo de caja libre o margen FCF',
    normalized_fcf_margin: 'margen FCF normalizado',
    revenue_history_two_periods: 'ingresos reportados de dos periodos',
    traceable_wacc: 'WACC trazable', draft: 'borrador',
    draft_failed_audit: 'borrador sin auditoría superada',
    estimacion_llm: 'estimación del modelo',
    // Códigos de publicación/confianza del motor: nunca en crudo en la ficha.
    not_publishable: 'valoración no publicable aún',
    valuation_not_publishable: 'valoración no publicable aún',
    thesis_not_publishable: 'tesis no publicable aún',
    model_not_publishable: 'modelo no publicable aún',
    thesis_not_published: 'tesis sin publicar',
    no_thesis: 'sin tesis',
    no_fair_value: 'sin valor justo',
    stale_fair_value: 'valor justo desactualizado',
    fair_value_not_plausible: 'valor justo fuera de rango plausible',
    not_plausible: 'fuera de rango plausible',
    model_discrepancy: 'los modelos no coinciden',
    wide_scenario_range: 'rango de escenarios muy amplio',
    model_warnings: 'avisos del modelo',
    estimated_inputs: 'datos estimados',
    currency_mismatch: 'divisas no comparables',
    upside_out_of_band: 'potencial fuera de rango',
    incoherent: 'señales incoherentes',
    publishable: 'publicable',
  };
  if (!/^[a-z][a-z0-9_/]*$/.test(value)) return value;
  return (Object.hasOwn(labels, value) ? labels[value] : null) ?? (Object.hasOwn(METRIC_LABELS, value) ? METRIC_LABELS[value] : null) ?? frameworkTerm(value) ?? value;
}
