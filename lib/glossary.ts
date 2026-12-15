/**
 * Glosario educativo de GerarAI.
 *
 * Cada entrada explica un concepto de inversión/valoración en 2-3 líneas
 * didácticas. El texto vive en el área i18n `glossary`
 * (lib/i18n/messages/<locale>/glossary.json); este módulo solo tipa y
 * resuelve claves a través del traductor. Se consume desde tooltips
 * (components/GlossaryTerm) y desde /metodologia, para que el usuario
 * aprenda inversión con la app.
 */

// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { GLOSSARY_KEYS, type GlossaryKeyMapEntry } from './glossary-keys.generated.ts';
// Import de tipo: se borra al transpilar, no necesita directiva.
import type { TranslateFn } from './i18n/translate.ts';

export type GlossaryKey =
  | 'dcf'
  | 'wacc'
  | 'cfroi'
  | 'reverse_dcf'
  | 'moat'
  | 'margen_seguridad'
  | 'look_ahead'
  | 'owner_earnings'
  | 'tam'
  | 'sam'
  | 'som'
  | 'bear'
  | 'base'
  | 'bull'
  | 'roic'
  | 'var'
  | 'drawdown'
  | 'sharpe'
  | 'moat_network_effects'
  | 'moat_switching_costs'
  | 'moat_cost_advantage'
  | 'moat_scale_economies'
  | 'moat_distribution'
  | 'moat_brand'
  | 'moat_regulation'
  | 'moat_data'
  | 'moat_ecosystem'
  | 'moat_capital_barrier'
  | 'moat_process_advantage'
  | 'valor_justo'
  | 'deuda_neta'
  | 'per'
  | 'bpa'
  | 'payout'
  | 'dividend_yield'
  | 'peso_cartera'
  | 'ganancia_perdida'
  | 'beta'
  | 'capitalizacion'
  | 'flujo_caja_libre';

export interface GlossaryEntry {
  /** Etiqueta visible corta (se muestra en el tooltip como título). */
  term: string;
  /** Definición didáctica en 2-3 líneas. */
  short: string;
  /** De dónde sale la cifra y qué fecha mirar. Solo cifras clave. */
  source?: string;
  /** Qué aporta el foso (1 línea). Solo entradas moat_*. */
  advantages?: string;
  /** Fragilidad principal del foso (1 línea). Solo entradas moat_*. */
  disadvantages?: string;
  /** Ejemplo genérico ilustrativo; no afirma hechos de empresas reales. Solo entradas moat_*. */
  example?: string;
}

/** Entrada del glosario resuelta con el traductor del locale activo. */
export function glossaryEntry(key: GlossaryKey, t: TranslateFn): GlossaryEntry {
  const map: GlossaryKeyMapEntry = GLOSSARY_KEYS[key];
  return {
    term: t(map.term),
    short: t(map.short),
    ...(map.source ? { source: t(map.source) } : {}),
    ...(map.advantages ? { advantages: t(map.advantages) } : {}),
    ...(map.disadvantages ? { disadvantages: t(map.disadvantages) } : {}),
    ...(map.example ? { example: t(map.example) } : {}),
  };
}

/** Mapea la clave canónica del backend (moat_framework.MOAT_CATEGORIES y afines) a su clave de glosario. */
export const moatGlossaryKey: Record<string, GlossaryKey> = {
  network_effects: 'moat_network_effects',
  switching_costs: 'moat_switching_costs',
  cost_advantage: 'moat_cost_advantage',
  scale_economies: 'moat_scale_economies',
  distribution: 'moat_distribution',
  intangible_assets: 'moat_brand',
  regulatory_barriers: 'moat_regulation',
  data_advantage: 'moat_data',
  ecosystem_lock_in: 'moat_ecosystem',
  capital_intensity_barrier: 'moat_capital_barrier',
  process_advantage: 'moat_process_advantage',
  // Claves cortas que persiste moat_service (MOAT_CATEGORIES del backend).
  brand: 'moat_brand',
  scale: 'moat_scale_economies',
  regulation: 'moat_regulation',
  data: 'moat_data',
  ecosystem: 'moat_ecosystem',
  capital_barrier: 'moat_capital_barrier',
};

/** Etiqueta para una clave de moat del backend, con el traductor del locale activo; fallback legible si llega una clave desconocida. */
export function moatLabel(type: string, t: TranslateFn): string {
  const key = Object.hasOwn(moatGlossaryKey, type) ? moatGlossaryKey[type] : undefined;
  return key ? t(GLOSSARY_KEYS[key].term).replace('Moat: ', '') : type.replaceAll('_', ' ');
}
