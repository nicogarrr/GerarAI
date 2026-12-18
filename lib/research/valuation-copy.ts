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

const ENGINE_METADATA_KEYS = [
  'researchShared.valuationSummary.engineMetadata.expectedValue',
  'researchShared.valuationSummary.engineMetadata.baseScenario',
  'researchShared.valuationSummary.engineMetadata.normalizedCapex',
  'researchShared.valuationSummary.engineMetadata.multistageDcf',
  'researchShared.valuationSummary.engineMetadata.combined',
] as const;
const ENGINE_SOURCE_KEYS = [
  'researchShared.valuationSummary.backendReasons.valuationEngine',
  'researchShared.valuationSummary.backendReasons.indicativeEngine',
] as const;
const [EXPECTED_VALUE_KEY] = ENGINE_METADATA_KEYS;
const segments = (text: string) => text.split(' · ');

type EngineLabelKey = (typeof ENGINE_SOURCE_KEYS)[number] | (typeof ENGINE_METADATA_KEYS)[number];

/** Reconoce únicamente etiquetas completas del contrato, en ambos idiomas. */
function matchEngineLabel<Key extends EngineLabelKey>(text: string, keys: readonly Key[]): Key | undefined {
  const normalized = text.toLowerCase();
  return keys.find((key) => translateMessage('es', key).toLowerCase() === normalized
    || translateMessage('en', key).toLowerCase() === normalized);
}

/** La etiqueta canónica dice «valor esperado» salga de la tesis o del
 *  motor (antes solo el motor lo decía y la nota no salía en la tesis). */
export function isExpectedValueLabel(label: string): boolean {
  const [, ...metadata] = segments(label);
  return metadata.some((segment) => Boolean(matchEngineLabel(segment, [EXPECTED_VALUE_KEY])));
}

function localizedMetadataSegment(segment: string, locale: 'es' | 'en'): string {
  const key = matchEngineLabel(segment, ENGINE_METADATA_KEYS);
  return key ? translateMessage(locale, key) : segment;
}

function localizeEngineMetadata(text: string, locale: 'es' | 'en'): string {
  return segments(text).map((segment) => localizedMetadataSegment(segment, locale)).join(' · ');
}

/** Localiza los códigos exactos del motor, sin traducir notas, nombres ni cifras. */
export function valuationMethodLabelText(label: string, locale: 'es' | 'en'): string {
  const wrapped = /^DCF \((.+)\)$/.exec(label);
  return wrapped ? `DCF (${localizeEngineMetadata(wrapped[1], locale)})` : localizeEngineMetadata(label, locale);
}

export function valuationSummaryText(text: string, locale: 'es' | 'en' = 'es'): string {
  if (!text) return text;
  const [source, ...metadata] = segments(text);
  const sourceKey = matchEngineLabel(source, ENGINE_SOURCE_KEYS);
  if (sourceKey) {
    return [translateMessage(locale, sourceKey), ...metadata.map((segment) => localizedMetadataSegment(segment, locale))].join(' · ');
  }
  if (locale !== 'en') return text;
  const reasonKey = SUMMARY_REASON_KEYS.find((key) => translateMessage('es', key) === text);
  if (reasonKey) return translateMessage('en', reasonKey);
  const thesis = /^Tesis publicada v(\d+)( \(antigua\))?$/.exec(source);
  if (thesis) {
    return [`Published thesis v${thesis[1]}${thesis[2] ? ' (old)' : ''}`,
      ...metadata.map((segment) => localizedMetadataSegment(segment, locale))].join(' · ');
  }
  return text;
}
