/**
 * Presentación de los identificadores internos de fuentes y evidencia
 * (tipos, niveles, estados, tipos de entidad). Los textos viven en i18n
 * (researchShared.sourceLabels.*, es/en); aquí solo está el mapa
 * id → clave (source-label-keys.ts). Los ids desconocidos se humanizan
 * (guiones bajos -> espacios) en vez de mostrarse en crudo.
 * Solo cambia la presentación; nunca modifica claves ni cifras de la fuente.
 */
import type { TranslateFn } from '@/lib/i18n/translate';
import type { TranslationKey } from '@/lib/i18n/t';
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { ENTITY_TYPE_KEY_LABELS, EVIDENCE_STATUS_KEY_LABELS, SOURCE_KEY_LABELS, SOURCE_TIER_KEY_LABELS } from './source-label-keys.ts';

function labelFor(keys: Record<string, TranslationKey>, value: string, t: TranslateFn): string {
  // Object.hasOwn: ids como 'constructor' o 'toString' NO heredan del prototipo.
  return Object.hasOwn(keys, value) ? t(keys[value]) : value.replaceAll('_', ' ');
}

export function sourceDisplay(value: string, t: TranslateFn): string {
  return labelFor(SOURCE_KEY_LABELS, value, t);
}

export function sourceTierDisplay(value: string, t: TranslateFn): string {
  return labelFor(SOURCE_TIER_KEY_LABELS, value, t);
}

export function entityTypeDisplay(value: string, t: TranslateFn): string {
  return labelFor(ENTITY_TYPE_KEY_LABELS, value, t);
}

export function evidenceStatusDisplay(value: string, t: TranslateFn): string {
  return labelFor(EVIDENCE_STATUS_KEY_LABELS, value, t);
}
