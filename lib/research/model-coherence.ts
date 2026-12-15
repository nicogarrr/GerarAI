import type { Locale } from '@/lib/i18n/locale';
import type { DataDepthResponse } from '@/lib/research/data-depth';
import type { CanonicalFairValue } from '@/lib/research/fair-value';
import type { MarginTrendResponse } from '@/lib/research/margin-trend';

/**
 * Coherencia visible de la ficha (intermedio/experto): UNA cifra canónica o
 * discrepancia declarada con motivo, confianza derivada de lo que la lectura
 * ya declara (nunca un % de calibración inventado), retraso por dato,
 * completitud explicada sección a sección y riesgo de márgenes bruto →
 * operativo → neto. Todo es cálculo puro sobre datos ya cargados: cero
 * peticiones extra, una sola pasada, sin estado cliente.
 */

const DAY_MS = 86_400_000;

export function ageInDays(iso: string | null | undefined, now: Date): number | null {
  if (!iso) return null;
  const parsed = Date.parse(/^\d{4}-\d{2}-\d{2}$/.test(iso) ? `${iso}T00:00:00Z` : iso);
  if (!Number.isFinite(parsed)) return null;
  const days = Math.floor((now.getTime() - parsed) / DAY_MS);
  return days < 0 ? null : days;
}

export type ConfidenceLevel = 'high' | 'medium' | 'limited' | 'none';
export type DelayLevel = 'today' | 'recent' | 'lagging' | 'old' | 'undated';
export type CoherenceReason =
  | 'publishable' | 'indicative' | 'stale' | 'undated' | 'lagging'
  | 'estimated-inputs' | 'warnings' | 'missing-inputs'
  | 'value-outside-range' | 'wide-range' | 'no-value';

export type FairValueCoherence = {
  confidence: ConfidenceLevel;
  delay: DelayLevel;
  ageDays: number | null;
  /** Ancho bajista–alcista sobre la cifra canónica, en %; null sin rango. */
  rangeWidthPct: number | null;
  /** true si la cifra canónica cae fuera de su propio rango de escenarios:
   *  discrepancia que se declara, no se esconde ni se promedia. */
  discrepancy: boolean;
  reasons: CoherenceReason[];
};

/** Umbrales declarados (no calibración estadística): un rango que duplica la
 *  cifra es incertidumbre alta; >90 días sin refrescar es dato antiguo. */
export const WIDE_RANGE_PCT = 100;
export const LAGGING_DAYS = 31;
export const OLD_DAYS = 91;

export function assessFairValueCoherence(
  reading: CanonicalFairValue,
  now: Date = new Date(),
): FairValueCoherence {
  const hasValue = typeof reading.value === 'number'
    && Number.isFinite(reading.value) && reading.value > 0;
  const ageDays = ageInDays(reading.as_of, now);
  const delay: DelayLevel = ageDays === null ? 'undated'
    : ageDays === 0 ? 'today'
    : ageDays < LAGGING_DAYS ? 'recent'
    : ageDays < OLD_DAYS ? 'lagging' : 'old';
  const range = reading.scenario_range
    && Number.isFinite(reading.scenario_range.low)
    && Number.isFinite(reading.scenario_range.high)
    && reading.scenario_range.low > 0
    && reading.scenario_range.low < reading.scenario_range.high
    ? reading.scenario_range : null;
  const rangeWidthPct = hasValue && range
    ? ((range.high - range.low) / (reading.value as number)) * 100 : null;
  const discrepancy = hasValue && range !== null
    && ((reading.value as number) < range.low || (reading.value as number) > range.high);

  const reasons: CoherenceReason[] = [];
  if (!hasValue) reasons.push('no-value');
  else reasons.push(reading.publishable ? 'publishable' : 'indicative');
  if (reading.stale) reasons.push('stale');
  if (delay === 'undated' && hasValue) reasons.push('undated');
  if (delay === 'lagging' || delay === 'old') reasons.push('lagging');
  if ((reading.estimated_inputs ?? []).filter(Boolean).length > 0) reasons.push('estimated-inputs');
  if (Array.isArray(reading.warnings) && reading.warnings.length > 0) reasons.push('warnings');
  if ((reading.missing_inputs ?? []).filter(Boolean).length > 0) reasons.push('missing-inputs');
  if (discrepancy) reasons.push('value-outside-range');
  if (rangeWidthPct !== null && rangeWidthPct > WIDE_RANGE_PCT) reasons.push('wide-range');

  // Penalización transparente y reproducible: cada motivo resta lo mismo
  // para cualquier empresa; el nivel se puede rehacer a mano desde la lista.
  const penalties = reasons.filter((r) => r !== 'publishable').length
    + (reading.publishable ? 0 : 1);
  const confidence: ConfidenceLevel = !hasValue ? 'none'
    : penalties === 0 ? 'high'
    : penalties === 1 ? 'medium' : 'limited';
  return { confidence, delay, ageDays, rangeWidthPct, discrepancy, reasons };
}

export type CompletenessSection = 'financials' | 'prices' | 'transcripts';
export type DataCompleteness = {
  /** Secciones con datos sobre el total medido; el % es ese cociente, sin
   *  pesos ocultos, y cada hueco se nombra. */
  present: number;
  total: number;
  pct: number;
  missing: CompletenessSection[];
  /** Retraso del último precio guardado y del último ejercicio, en días. */
  priceAgeDays: number | null;
  financialsAgeDays: number | null;
};

export function assessDataCompleteness(
  data: DataDepthResponse,
  now: Date = new Date(),
): DataCompleteness {
  const sections: [CompletenessSection, boolean][] = [
    ['financials', data.financials.status === 'ok' && data.financials.fiscal_years > 0],
    ['prices', data.prices.status === 'ok' && data.prices.days > 0],
    ['transcripts', data.transcripts.status === 'ok' && data.transcripts.count > 0],
  ];
  const missing = sections.filter(([, ok]) => !ok).map(([name]) => name);
  const present = sections.length - missing.length;
  return {
    present,
    total: sections.length,
    pct: Math.round((present / sections.length) * 100),
    missing,
    priceAgeDays: ageInDays(data.prices.last_date, now),
    financialsAgeDays: data.financials.last_fiscal_year
      ? ageInDays(`${data.financials.last_fiscal_year}-12-31`, now) : null,
  };
}

export type MarginRiskLevel = 'low' | 'medium' | 'high' | 'unknown';
export type MarginRiskReason =
  | 'net-negative' | 'net-thin' | 'net-compressing' | 'gross-compressing'
  | 'operating-to-net-gap' | 'gross-to-net-gap' | 'missing-margins' | 'healthy';
export type MarginRisk = {
  level: MarginRiskLevel;
  closeDate: string | null;
  grossPct: number | null;
  operatingPct: number | null;
  netPct: number | null;
  /** Brecha bruto→neto y operativo→neto en puntos: cuánto se queda por el
   *  camino (gastos, intereses, impuestos y otros) antes del beneficio. */
  grossToNetPp: number | null;
  operatingToNetPp: number | null;
  reasons: MarginRiskReason[];
};

const finite = (v: number | null | undefined): v is number =>
  typeof v === 'number' && Number.isFinite(v);

export function assessMarginRisk(data: MarginTrendResponse): MarginRisk {
  // Último cierre por fecha, no el primero de la lista: el orden del backend
  // no es contrato y el riesgo que importa es el más reciente.
  let latest: MarginTrendResponse['series'][number] | null = null;
  for (const close of data.series) {
    if (!latest || close.date > latest.date) latest = close;
  }
  if (!latest) {
    return {
      level: 'unknown', closeDate: null, grossPct: null, operatingPct: null,
      netPct: null, grossToNetPp: null, operatingToNetPp: null,
      reasons: ['missing-margins'],
    };
  }
  const gross = latest.margins.gross_margin;
  const operating = latest.margins.operating_margin;
  const net = latest.margins.net_margin;
  const grossPct = finite(gross?.pct) ? gross.pct : null;
  const operatingPct = finite(operating?.pct) ? operating.pct : null;
  const netPct = finite(net?.pct) ? net.pct : null;
  const grossToNetPp = grossPct !== null && netPct !== null ? grossPct - netPct : null;
  const operatingToNetPp = operatingPct !== null && netPct !== null
    ? operatingPct - netPct : null;

  const reasons: MarginRiskReason[] = [];
  if (grossPct === null || operatingPct === null || netPct === null) {
    reasons.push('missing-margins');
  }
  if (netPct !== null && netPct <= 0) reasons.push('net-negative');
  else if (netPct !== null && netPct < 5) reasons.push('net-thin');
  if (finite(net?.change_pp) && net.change_pp <= -2) reasons.push('net-compressing');
  if (finite(gross?.change_pp) && gross.change_pp <= -2) reasons.push('gross-compressing');
  if (operatingToNetPp !== null && operatingToNetPp >= 10) reasons.push('operating-to-net-gap');
  if (grossToNetPp !== null && grossToNetPp >= 40) reasons.push('gross-to-net-gap');
  if (reasons.length === 0) reasons.push('healthy');

  const level: MarginRiskLevel = netPct === null && grossPct === null ? 'unknown'
    : reasons.includes('net-negative') || reasons.length >= 3 ? 'high'
    : reasons.includes('healthy') ? 'low' : 'medium';
  return {
    level, closeDate: latest.date, grossPct, operatingPct, netPct,
    grossToNetPp, operatingToNetPp, reasons,
  };
}

/* Texto llano bilingüe junto a la lógica (mismo patrón que
 * scenario-notes-text): sin claves nuevas en research.json. */
const TEXT = {
  es: {
    confidence: 'Confianza',
    high: 'alta', medium: 'media', limited: 'limitada', none: 'sin cifra',
    discrepancy: 'Discrepancia declarada: la cifra canónica cae fuera de su propio rango de escenarios; manda la cifra canónica y el rango queda como referencia, no se promedian.',
    rangeWidth: (pct: string) => `Ancho del rango: ${pct} de la cifra.`,
    reasons: {
      publishable: 'publicable', indicative: 'orientativo, no publicable',
      stale: 'marcado antiguo', undated: 'sin fecha', lagging: 'con retraso',
      'estimated-inputs': 'inputs estimados', warnings: 'avisos del modelo',
      'missing-inputs': 'faltan inputs', 'value-outside-range': 'fuera de su rango',
      'wide-range': 'rango muy ancho', 'no-value': 'sin cifra publicable',
    } as Record<CoherenceReason, string>,
    completeness: (present: number, total: number, pct: number) =>
      `Completitud: ${present} de ${total} bloques con datos (${pct} %).`,
    completenessHow: 'El porcentaje es bloques presentes sobre bloques medidos, sin pesos ocultos.',
    missingSection: (list: string) => `Falta: ${list}.`,
    sections: { financials: 'ejercicios anuales', prices: 'precios', transcripts: 'transcripciones' } as Record<CompletenessSection, string>,
    priceAge: (days: number) => days === 0 ? 'Último precio: de hoy.' : `Último precio: hace ${days} días.`,
    marginRisk: 'Riesgo de márgenes',
    riskLow: 'bajo', riskMedium: 'medio', riskHigh: 'alto', riskUnknown: 'sin datos',
    gap: (grossNet: string | null, opNet: string | null) => [
      grossNet ? `Del margen bruto al neto se quedan ${grossNet} por el camino.` : null,
      opNet ? `Del operativo al neto, ${opNet} (intereses, impuestos y otros).` : null,
    ].filter(Boolean).join(' '),
    riskReasons: {
      'net-negative': 'margen neto negativo o cero', 'net-thin': 'margen neto fino (<5 %)',
      'net-compressing': 'neto cayendo ≥2 pp', 'gross-compressing': 'bruto cayendo ≥2 pp',
      'operating-to-net-gap': 'brecha operativo→neto ≥10 pp',
      'gross-to-net-gap': 'brecha bruto→neto ≥40 pp',
      'missing-margins': 'faltan márgenes del último cierre',
      healthy: 'sin señales de compresión en el último cierre',
    } as Record<MarginRiskReason, string>,
  },
  en: {
    confidence: 'Confidence',
    high: 'high', medium: 'medium', limited: 'limited', none: 'no figure',
    discrepancy: 'Declared discrepancy: the canonical figure falls outside its own scenario range; the canonical figure rules and the range stays as reference, they are not averaged.',
    rangeWidth: (pct: string) => `Range width: ${pct} of the figure.`,
    reasons: {
      publishable: 'publishable', indicative: 'indicative, not publishable',
      stale: 'marked old', undated: 'undated', lagging: 'lagging',
      'estimated-inputs': 'estimated inputs', warnings: 'model warnings',
      'missing-inputs': 'missing inputs', 'value-outside-range': 'outside its range',
      'wide-range': 'very wide range', 'no-value': 'no publishable figure',
    } as Record<CoherenceReason, string>,
    completeness: (present: number, total: number, pct: number) =>
      `Completeness: ${present} of ${total} blocks with data (${pct}%).`,
    completenessHow: 'The percentage is present blocks over measured blocks, with no hidden weights.',
    missingSection: (list: string) => `Missing: ${list}.`,
    sections: { financials: 'annual fiscal years', prices: 'prices', transcripts: 'transcripts' } as Record<CompletenessSection, string>,
    priceAge: (days: number) => days === 0 ? 'Last price: from today.' : `Last price: ${days} days ago.`,
    marginRisk: 'Margin risk',
    riskLow: 'low', riskMedium: 'medium', riskHigh: 'high', riskUnknown: 'no data',
    gap: (grossNet: string | null, opNet: string | null) => [
      grossNet ? `${grossNet} is left on the way from gross to net margin.` : null,
      opNet ? `From operating to net, ${opNet} (interest, tax and other).` : null,
    ].filter(Boolean).join(' '),
    riskReasons: {
      'net-negative': 'net margin negative or zero', 'net-thin': 'thin net margin (<5%)',
      'net-compressing': 'net falling ≥2 pp', 'gross-compressing': 'gross falling ≥2 pp',
      'operating-to-net-gap': 'operating→net gap ≥10 pp',
      'gross-to-net-gap': 'gross→net gap ≥40 pp',
      'missing-margins': 'margins missing for the latest close',
      healthy: 'no compression signals in the latest close',
    } as Record<MarginRiskReason, string>,
  },
} as const;

export function coherenceText(locale: Locale) {
  return TEXT[locale === 'en' ? 'en' : 'es'];
}
