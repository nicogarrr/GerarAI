import type { TranslateFn } from '../i18n/translate';

type InstrumentKey = Extract<Parameters<TranslateFn>[0], `labels.instrumentTypes.${string}`>;

// «PUBLIC» es un securityType OpenFIGI (el estándar que usa Finnhub).
// OpenFIGI no le da un significado de clase de activo: aparece también en
// preferentes 144A (p. ej. BBG0001JJNS5 «SANTAN 6.41 PERP», marketSector
// Pfd), así que cualquier traducción («acción», «emisión pública»…)
// inferiría semántica que la fuente no afirma. Se muestra el código crudo
// del estándar, sin traducir.
const INSTRUMENT_KEYS = new Map<string, InstrumentKey>([
  ['Common Stock', 'labels.instrumentTypes.common_stock'],
  ['Preferred Stock', 'labels.instrumentTypes.preferred_stock'],
  ['Canadian DR', 'labels.instrumentTypes.canadian_dr'],
  ['ADR', 'labels.instrumentTypes.adr'],
  ['ETF', 'labels.instrumentTypes.etf'],
  ['ETN', 'labels.instrumentTypes.etn'],
  ['ETP', 'labels.instrumentTypes.etp'],
  ['REIT', 'labels.instrumentTypes.reit'],
  ['Warrant', 'labels.instrumentTypes.warrant'],
  ['Right', 'labels.instrumentTypes.right'],
  ['Unit', 'labels.instrumentTypes.unit'],
  ['PUBLIC', 'labels.instrumentTypes.public'],
]);

export function etiquetaTipoInstrumento(value: string, locale: 'es' | 'en', t: (key: InstrumentKey) => string): string {
  const key = locale === 'es' ? INSTRUMENT_KEYS.get(value) : undefined;
  return key ? t(key) : value.replace(/_/g, ' ');
}
