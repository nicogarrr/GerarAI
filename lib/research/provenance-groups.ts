// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { translateMessage } from '../i18n/translate.ts';
import type { TranslationKey } from '../i18n/t.ts';
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { METRIC_LABELS } from './metric-labels.ts';
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { METRIC_LABELS_EN } from './metric-labels-en.ts';
export type ProvenanceGroup = 'reportado' | 'sin_verificar' | 'calculado' | 'supuesto';

export const PROVENANCE_GROUPS: ReadonlyArray<{ key: ProvenanceGroup; title: string }> = [
  { key: 'reportado', title: 'Reportado' },
  { key: 'sin_verificar', title: 'Reportado, fuente sin verificar' },
  { key: 'calculado', title: 'Calculado de reportados' },
  { key: 'supuesto', title: 'Supuestos del modelo' },
];

/** dato = cifra reportada con cita; derivado = cálculo sobre cifras reportadas;
 *  el resto (política, usuario, estimación) es un supuesto del modelo. */
export function provenanceGroup(label: string | null | undefined, verified = true): ProvenanceGroup {
  if (label === 'dato') return verified ? 'reportado' : 'sin_verificar';
  if (label === 'derivado') return 'calculado';
  return 'supuesto';
}

const BASIS: ReadonlyArray<[RegExp, TranslationKey]> = [
  [/^median of latest annual FCF margins$/i, 'researchShared.provenanceBasis.medianFcf'],
  [/^latest annual FCF margin \(monotonic 3-year trend; median would be stale\)$/i, 'researchShared.provenanceBasis.lastFcf'],
  [/^annual revenue CAGR across available history$/i, 'researchShared.provenanceBasis.revenue'],
  [/^diluted share count CAGR across available history$/i, 'researchShared.provenanceBasis.shares'],
  [/^diluted share count CAGR$/i, 'researchShared.provenanceBasis.sharesCagr'],
];

/** Date normaliza 31 de abril a 1 de mayo. La fuente no dijo eso:
 *  si el calendario no cuadra, se conserva el identificador original. */
function readPeriod(period: string) {
    const m = /^(\d{4})-(\d{2})-(\d{2}):(FY|Q[1-4]|TTM|H[12])$/.exec(period.trim());
    if (!m || m[1] === '0000') return null;
    const day = m[0].slice(0, 10);
    const end = new Date(day + 'T00:00:00Z');
    if (!Number.isFinite(end.getTime()) || end.toISOString().slice(0, 10) !== day) return null;
    return { m, end };
}

/** Periodo guardado como dato estructurado («2025-09-27:FY») pintado en
 *  español natural: ni ISO ni sufijo crudo en la UI (visto en prod con AAPL,
 *  19-oct-2026: «Reportado, período 2025-09-27:FY»). Solo cambia la
 *  presentación; el dato almacenado no se toca. */
export function periodoEs(period: string): string {
    const parsed = readPeriod(period);
    if (!parsed) return period;
    const { m, end } = parsed;
    const fecha = new Intl.DateTimeFormat('es-ES', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
        .format(end);
    if (m[4] === 'FY') return `ejercicio fiscal ${m[1]} (cierre ${fecha})`;
    if (m[4] === 'TTM') return `últimos doce meses a ${fecha}`;
    if (m[4][0] === 'Q') return `T${m[4][1]} ${m[1]} (cierre ${fecha})`;
    return `${m[4]} ${m[1]} (cierre ${fecha})`;
}

/** Texto de la base en español; sin el prefijo "dado" y sin inglés conocido. */
export function provenanceBasisEs(base: string | null | undefined): string | null {
  const clean = (base ?? '').trim().replace(/^dado\s+/i, '');
  if (!clean) return null;
  for (const [pattern, key] of BASIS) if (pattern.test(clean)) return translateMessage('es', key);
  // Claves sin etiqueta propia se humanizan («free_cash_flow» → «free cash
  // flow»), nunca se pinta el snake_case crudo.
  const metricLabelFor = (key: string): string =>
    Object.hasOwn(METRIC_LABELS, key) ? METRIC_LABELS[key].toLowerCase() : key.replace(/_/g, ' ');
  const median = /^mediana de las últimas (\d+) observaciones anuales de ([a-z_]+)$/i.exec(clean);
  if (median) {
    const count = Number(median[1]);
    // Datos guardados antes de la gramatica singular (F13): 1 -> singular, 0 -> sin observaciones.
    if (count === 1) return `Mediana de la última observación anual de ${metricLabelFor(median[2])}`;
    if (count === 0) return `Sin observaciones anuales de ${metricLabelFor(median[2])}`;
    return `Mediana de las últimas ${median[1]} observaciones anuales de ${metricLabelFor(median[2])}`;
  }
  const medianOne = /^mediana de la última observación anual de ([a-z_]+)$/i.exec(clean);
  if (medianOne) return `Mediana de la última observación anual de ${metricLabelFor(medianOne[1])}`;
  const none = /^sin observaciones anuales de ([a-z_]+)$/i.exec(clean);
  if (none) return `Sin observaciones anuales de ${metricLabelFor(none[1])}`;
  const reported = /^(.+?) reportado(?: \(periodo (.+)\))?$/.exec(clean);
  if (reported) return reported[2] ? `Reportado, ${periodoEs(reported[2])}` : 'Reportado';
  const sentence = clean.charAt(0).toUpperCase() + clean.slice(1);
  return sentence;
}

/** Periodo estructurado («2025-09-27:FY») en inglés natural, mismo criterio que periodoEs. */
export function periodEn(period: string): string {
    const parsed = readPeriod(period);
    if (!parsed) return period;
    const { m, end } = parsed;
    const date = new Intl.DateTimeFormat('en-US', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
        .format(end);
    if (m[4] === 'FY') return `fiscal year ${m[1]} (ended ${date})`;
    if (m[4] === 'TTM') return `trailing twelve months to ${date}`;
    return `${m[4]} ${m[1]} (ended ${date})`;
}

/** Base de la cifra en el idioma elegido. El texto libre que guarda el backend
 *  se pinta tal cual (solo se traducen los patrones conocidos). */
export function provenanceBasis(base: string | null | undefined, locale: 'es' | 'en' = 'es'): string | null {
  if (locale !== 'en') return provenanceBasisEs(base);
  const clean = (base ?? '').trim().replace(/^(dado|given)\s+/i, '');
  if (!clean) return null;
  for (const [pattern, key] of BASIS) if (pattern.test(clean)) return translateMessage('en', key);
  const label = (key: string): string => {
    const text = Object.hasOwn(METRIC_LABELS_EN, key) ? METRIC_LABELS_EN[key] : key.replace(/_/g, ' ');
    // «Market capitalization» va en minúscula a mitad de frase; «FCF margin» no se toca.
    return /^[A-Z][a-z]/.test(text) ? text.charAt(0).toLowerCase() + text.slice(1) : text;
  };
  const median = /^mediana de las últimas (\d+) observaciones anuales de ([a-z_]+)$/i.exec(clean);
  if (median) {
    const count = Number(median[1]);
    if (count === 1) return `Median of the latest annual observation of ${label(median[2])}`;
    if (count === 0) return `No annual observations of ${label(median[2])}`;
    return `Median of the latest ${median[1]} annual observations of ${label(median[2])}`;
  }
  const medianOne = /^mediana de la última observación anual de ([a-z_]+)$/i.exec(clean);
  if (medianOne) return `Median of the latest annual observation of ${label(medianOne[1])}`;
  const none = /^sin observaciones anuales de ([a-z_]+)$/i.exec(clean);
  if (none) return `No annual observations of ${label(none[1])}`;
  const reported = /^(.+?) reportado(?: \(periodo (.+)\))?$/.exec(clean);
  if (reported) return reported[2] ? `Reported, ${periodEn(reported[2])}` : 'Reported';
  return clean.charAt(0).toUpperCase() + clean.slice(1);
}
