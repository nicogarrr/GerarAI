// @ts-expect-error TS5097: node --experimental-strip-types requires the extension.
import { overlapText } from '../ownership/overlap-text.ts';
// @ts-expect-error TS5097: node --experimental-strip-types requires the extension.
import { createTranslator } from '../i18n/translate.ts';
// @ts-expect-error TS5097: node --experimental-strip-types requires the extension.
import { createFormatters } from '../format.ts';
import type { TranslationKey } from '@/lib/i18n/t';

/**
 * Insiders (Form 4) y fondos 13F de un ticker para la ficha (conexión 10b).
 *
 * Tipos del endpoint /api/insider/ownership-signals y su traducción a líneas
 * en español. Funciones puras, sin dependencias, para poder probarlas con
 * node --test.
 */

export type InsiderSide = { trades: number; insiders: number; shares: number; value: number | null; value_missing?: number; planned_10b5_1?: number };

export type InsiderOwnershipBlock =
  | {
      status: 'ok';
      window_days: number;
      source: string;
      buys: InsiderSide;
      sells: InsiderSide;
      net_value: number | null;
      cluster_buying: boolean;
      last_date: string | null;
      reading: string;
    }
  | { status: 'sin_datos' | 'pendiente'; detail?: string; window_days?: number; source?: string };

export type HolderChange = 'new' | 'increased' | 'decreased' | 'unchanged' | 'closed';

export type HoldersOwnershipBlock =
  | {
      status: 'ok';
      source: string;
      holders_count: number;
      managers_with_data: number;
      report_date: string | null;
      total_value_usd: number | null;
      changes: { new: number; increased: number; decreased: number; closed: number };
      top_holders: { name: string; value_usd: number | null; change: HolderChange | null }[];
      exited: string[];
      limitations: string[];
    }
  | { status: 'sin_datos' | 'pendiente'; detail?: string; source?: string };

export type OwnershipSignals = { ticker: string; insider: InsiderOwnershipBlock; holders: HoldersOwnershipBlock };

export type OwnershipTone = 'positivo' | 'negativo' | 'neutro';

// Etiquetas de cambio 13F: viven en lib/i18n/messages/{es,en}/ownership.json
// (ownership.signals.change.*); aquí solo el mapa enum -> clave tipada.
const CHANGE_KEYS: Record<HolderChange, TranslationKey> = {
  new: 'ownership.signals.change.new',
  increased: 'ownership.signals.change.increased',
  decreased: 'ownership.signals.change.decreased',
  unchanged: 'ownership.signals.change.unchanged',
  closed: 'ownership.signals.change.closed',
};

/** Idioma de las líneas: «es» (por defecto) o «en». */
export type OwnershipLocale = 'es' | 'en';

const usdEn = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 });

/** Importe en USD con formato es-ES («113.100 US$») o en-US («$113,100»). */
export function ownershipMoney(value: number | null | undefined, locale: OwnershipLocale = 'es'): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return 'N/D';
  if (locale === 'en') return usdEn.format(value);
  // es-ES: la unidad va separada con espacio («0 US$», no «0US$»). Intl la
  // emite con un NBSP que algunas extracciones pegan a la cifra;
  // se compone a mano para que el espacio sea explícito en
  // cualquier ICU.
  return `${new Intl.NumberFormat('es-ES', { maximumFractionDigits: 0 }).format(value)} US$`;
}

export function holderChangeLabel(change: HolderChange | null | undefined, locale: OwnershipLocale = 'es'): string {
  const t = createTranslator(locale);
  if (!change || !Object.hasOwn(CHANGE_KEYS, change)) return t('ownership.signals.noComparison');
  return t(CHANGE_KEYS[change]);
}

/** Tono del bloque insider: compras en grupo o netas = positivo; ventas netas = negativo. */
export function insiderTone(block: InsiderOwnershipBlock): OwnershipTone {
  if (block.status !== 'ok') return 'neutro';
  if (block.cluster_buying || (block.net_value !== null && block.net_value > 0)) return 'positivo';
  if (block.net_value !== null && block.net_value < 0) return 'negativo';
  return 'neutro';
}

/** Tono 13F: más entradas/aumentos que salidas/reducciones = positivo. */
export function holdersTone(block: HoldersOwnershipBlock): OwnershipTone {
  if (block.status !== 'ok') return 'neutro';
  const up = block.changes.new + block.changes.increased;
  const down = block.changes.decreased + block.changes.closed;
  if (up > down) return 'positivo';
  if (down > up) return 'negativo';
  return 'neutro';
}

/**
 * Textos del backend (ticker_ownership_signals.py e investor_overlap.py) que
 * llegan solo en castellano: la lectura del bloque insider y el motivo de un
 * bloque sin datos. En inglés se traducen; en castellano, y con un texto que
 * no se reconoce, pasan tal cual.
 */
const TEXT_EN: Record<string, string> = {
  'Compras en grupo de insiders (3 o más)': 'Cluster buying by insiders (3 or more)',
  'Compras netas de insiders': 'Net insider buying',
  'Ventas netas de insiders': 'Net insider selling',
  'Sin balance claro de insiders': 'No clear insider balance',
  'Sin CUSIP verificado para cruzar los 13F (emisor no estadounidense o identidad pendiente).':
    'No verified CUSIP to cross-check 13F filings (non-US issuer or identity pending).',
  'Aún no hay 13F sincronizados de los gestores revisados en tu cuenta. Se actualizan automáticamente cada lunes por la mañana.':
    'No 13F filings from the reviewed managers are synced to your account yet. They update automatically every Monday morning.',
  'No se pudo leer este bloque ahora mismo.': 'This block could not be read right now.',
  'Identidad en conflicto: la referencia no corresponde al ticker.': 'Conflicting identity: the reference does not match the ticker.',
  'Identidad en conflicto: los ISIN registrados no coinciden.': 'Conflicting identity: the recorded ISINs do not match.',
  'Referencia CUSIP inválida.': 'Invalid CUSIP reference.',
  'Identidad en conflicto: CUSIP e ISIN de la referencia.': "Conflicting identity: the reference's CUSIP and ISIN.",
  'Identidad en conflicto: CUSIP de referencia e ISIN de cartera.': 'Conflicting identity: reference CUSIP and portfolio ISIN.',
  'ISIN registrado sin CUSIP derivable verificado.': 'Recorded ISIN without a verified derivable CUSIP.',
  'ISIN de referencia sin CUSIP derivable verificado.': 'Reference ISIN without a verified derivable CUSIP.',
};

const NO_TRADES_RE = /^Sin compras ni ventas de insiders en mercado abierto \(Form 4\) persistidas para (.+) en los últimos (\d+) días\.$/;
const NOT_IN_UNIVERSE_RE = /^(.+) no está en el universo de empresas: sin cruce 13F\.$/;

/** Lectura o motivo del backend en el idioma de la pantalla. */
export function ownershipText(text: string, locale: OwnershipLocale = 'es'): string {
  if (locale !== 'en') return text;
  if (text === createTranslator('es')('ownership.netAmountMissing')) return createTranslator(locale)('ownership.netAmountMissing');
  if (Object.hasOwn(TEXT_EN, text)) return TEXT_EN[text];
  const noTrades = NO_TRADES_RE.exec(text);
  if (noTrades) return `No open-market insider buys or sells (Form 4) stored for ${noTrades[1]} in the last ${noTrades[2]} days.`;
  const notInUniverse = NOT_IN_UNIVERSE_RE.exec(text);
  if (notInUniverse) return `${notInUniverse[1]} is not in the company universe: no 13F cross-check.`;
  return overlapText(text, locale);
}

/** Líneas legibles del bloque insider (o su motivo si no hay datos). */
export function insiderLines(block: InsiderOwnershipBlock, locale: OwnershipLocale = 'es'): string[] {
  const t = createTranslator(locale);
  if (block.status !== 'ok') return [block.detail ? ownershipText(block.detail, locale) : t('ownership.signals.noInsiderData')];
  const amount = (side: InsiderSide) => {
    const missing = side.value_missing ?? 0;
    if (missing > 0 || side.value == null) return missing > 0 ? t('ownership.amountMissing', { n: missing }) : 'N/D';
    return ownershipMoney(side.value, locale);
  };
  const planned = block.sells.planned_10b5_1 ?? 0;
  const plannedSuffix = planned ? t('ownership.signals.plannedSuffix', { planned }) : '';
  const lastTrade = block.last_date ? t('ownership.signals.lastTradeSuffix', { date: createFormatters(locale).formatMarketDate(block.last_date) }) : '';
  const buysNoun = t(block.buys.insiders === 1 ? 'ownership.signals.insiderNounOne' : 'ownership.signals.insiderNounMany');
  const sellsNoun = t(block.sells.insiders === 1 ? 'ownership.signals.insiderNounOne' : 'ownership.signals.insiderNounMany');
  return [
    t('ownership.signals.insiderBuys', { trades: block.buys.trades, insiders: block.buys.insiders, insiderNoun: buysNoun, amount: amount(block.buys) }),
    t('ownership.signals.insiderSells', { trades: block.sells.trades, insiders: block.sells.insiders, insiderNoun: sellsNoun, amount: amount(block.sells), planned: plannedSuffix }),
    t('ownership.signals.insiderNet', { money: ownershipMoney(block.net_value, locale), lastTrade }),
  ];
}

/** Líneas legibles del bloque 13F (o su motivo si no hay datos). */
export function holdersLines(block: HoldersOwnershipBlock, locale: OwnershipLocale = 'es'): string[] {
  const t = createTranslator(locale);
  if (block.status !== 'ok') return [block.detail ? ownershipText(block.detail, locale) : t('ownership.signals.noHoldersData')];
  const { changes } = block;
  const report = block.report_date ? t('ownership.signals.holdersReportSuffix', { date: createFormatters(locale).formatMarketDate(block.report_date) }) : '';
  const worth = block.total_value_usd ? t('ownership.signals.holdersWorthSuffix', { amount: ownershipMoney(block.total_value_usd, locale) }) : '';
  const lines = [
    t('ownership.signals.holdersSummary', { count: block.holders_count, total: block.managers_with_data, report, worth }),
    t('ownership.signals.holdersChanges', { new: changes.new, increased: changes.increased, decreased: changes.decreased, closed: changes.closed }),
  ];
  if (block.exited.length) lines.push(t('ownership.signals.holdersExited', { names: block.exited.join(', ') }));
  return lines;
}

export type OwnershipContradiction = {
  insiderTone: OwnershipTone;
  holdersTone: OwnershipTone;
  insiderWindowDays: number;
  insiderLastDate: string | null;
  holdersReportDate: string | null;
};

/**
 * Directivos (Form 4, ventana reciente) y fondos (13F trimestral con
 * retraso) en direcciones opuestas: el panel enseñaba dos insignias
 * contrarias sin decir que se contradicen ni que las fotos son de fechas
 * distintas. Devuelve la contradicción con ventana y fechas de cada
 * fuente para sintetizarla en una línea; si coinciden o falta un bloque,
 * null y no se añade ruido.
 */
export function ownershipContradiction(signals: OwnershipSignals): OwnershipContradiction | null {
  const { insider, holders } = signals;
  if (insider.status !== 'ok' || holders.status !== 'ok') return null;
  const iTone = insiderTone(insider);
  const hTone = holdersTone(holders);
  const opposite =
    (iTone === 'positivo' && hTone === 'negativo') ||
    (iTone === 'negativo' && hTone === 'positivo');
  if (!opposite) return null;
  return {
    insiderTone: iTone,
    holdersTone: hTone,
    insiderWindowDays: insider.window_days,
    insiderLastDate: insider.last_date,
    holdersReportDate: holders.report_date,
  };
}
