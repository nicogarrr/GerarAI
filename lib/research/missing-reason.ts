import { metricLabel } from '@/lib/research/metric-labels';

/**
 * Motivo de un sin-dato con las claves internas que lo acompañan vueltas
 * legibles. Ninguna clave cruda (holding_company_discount, net_debt…)
 * llega a pantalla: cada token snake_case pasa por metricLabel.
 *
 * El backend (fair_value_service._insufficient_reason) termina el motivo con
 * «faltan net_debt, fx_rate:TWD/USD.» / «missing …»: esa cola además
 * concuerda el verbo con el número («falta» / «faltan»). El resto del texto
 * pasa tal cual salvo las claves: nunca se inventa ni se quita información.
 */
const KEY = /^[a-z][a-z0-9_]*(?::[A-Za-z]{3}\/[A-Za-z]{3})?$/;
// Clave interna suelta en mitad de frase, con su sufijo FX opcional.
const INLINE_KEY = /\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?:\:[A-Za-z]{3}\/[A-Za-z]{3})?\b/g;

// «Deuda neta» → «deuda neta» en mitad de la frase; siglas («EBITDA», «FCF») intactas.
const midSentence = (label: string) =>
  /^[A-ZÁÉÍÓÚ][a-záéíóúñ]/.test(label) ? label[0].toLowerCase() + label.slice(1) : label;

function humanizeInlineKeys(text: string, locale: 'es' | 'en'): string {
  return text.replace(INLINE_KEY, (key) => midSentence(metricLabel(key, locale)));
}

export function readableMissingReason(text: string | null | undefined, locale: 'es' | 'en' = 'es'): string {
  if (!text) return '';
  const m = /(^|[\s:(])(faltan|missing) ([^.]+)\.?$/.exec(text);
  if (!m) return humanizeInlineKeys(text, locale);
  const items = m[3].split(/,\s*/).map((s) => s.trim()).filter(Boolean);
  if (!items.length || !items.every((s) => KEY.test(s))) return humanizeInlineKeys(text, locale);
  const labels = items.map((s) => midSentence(metricLabel(s, locale)));
  const verb = m[2] === 'missing' ? 'missing' : labels.length === 1 ? 'falta' : 'faltan';
  const joiner = locale === 'en' || m[2] === 'missing' ? ' and ' : ' y ';
  const list = labels.length > 1 ? `${labels.slice(0, -1).join(', ')}${joiner}${labels.at(-1)}` : labels[0];
  return `${humanizeInlineKeys(text.slice(0, m.index), locale)}${m[1]}${verb} ${list}.`;
}
