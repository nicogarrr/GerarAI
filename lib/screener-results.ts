import { formatCompact, formatMarketCap, formatNumber, formatPercent, naFor } from '@/lib/format';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { metricLabel } from '@/lib/research/metric-labels';
import { metricUnit } from '@/lib/screener-metrics';

/** Operador del backend con su símbolo legible (>= -> ≥). */
export function formatScreenOperator(operator: string): string {
  return ({ '>=': '≥', '<=': '≤', '!=': '≠', '==': '=' } as Record<string, string>)[operator] ?? operator;
}

/** Ranking is a metric value, often serialized Decimal, not an ordinal rank. */
export function formatScreenRank(value: string | number | null, formula?: string | null, locale: Locale = DEFAULT_LOCALE): string {
  if (value === null || value === '' || !Number.isFinite(Number(value))) return naFor(locale);
  if (formula?.trim() === 'market_cap') {
    return formatCompact(value, { maximumFractionDigits: 2 }, undefined, locale);
  }
  // Ranking por una métrica ratio (margen de seguridad, márgenes, yield):
  // mismo formato acotado que el criterio, nunca el decimal crudo del
  // backend («-7,766» se lee como cifra imposible en la columna).
  const metric = formula?.trim();
  if (metric && metricUnit(metric) === 'ratio') {
    return formatScreenCriterionValue(value, metric, locale);
  }
  return formatNumber(value, { maximumFractionDigits: 4 }, undefined, locale);
}

/** Valor real con el que la empresa cumple el criterio del filtro (Decimal serializado). */
export function formatScreenCriterionValue(
  value: string | number | null | undefined,
  metric?: string | null,
  locale: Locale = DEFAULT_LOCALE,
  // Divisa real del hecho (A19, left_unit del backend): una métrica
  // monetaria va en la divisa de reporte de la empresa, no en USD.
  factUnit?: string | null,
): string {
  if (value === null || value === undefined || value === '' || !Number.isFinite(Number(value))) return naFor(locale);
  const unit = metric ? metricUnit(metric) : 'number';
  if (unit === 'ratio') {
    // Extremos acotados al mostrar: el valor de filtrado/ranking sigue
    // siendo el real del backend (y la fila ya lleva «valor
    // extraordinario» cuando supera la plausibilidad), pero un margen de
    // -779,50 % o una rentabilidad por dividendo del 200,73 % en pantalla
    // se leen como cifras imposibles, no como dato. Mismo criterio que el
    // margen de seguridad (≤ -100 %): márgenes y yield se acotan a ±100 %.
    // Guarda general del margen de seguridad: fuera de la banda
    // 0,2x-5x (margen < -400 % o > +80 %, p. ej. -1.546 %) el
    // porcentaje no es calculable como señal: N/D, nunca acotado a
    // «≤ -100 %»/«≥ +80 %» como si el extremo fuera un dato.
    if (metric === 'margen_seguridad' && (Number(value) < -4 * (1 + 1e-9) || Number(value) > 0.8 * (1 + 1e-9))) {
      return naFor(locale);
    }
    const bounded = metric === 'margen_seguridad'
      || metric === 'dividend_yield_ttm'
      || (metric !== null && metric !== undefined && /^(gross|operating|net|fcf)_margin(_5y)?$/.test(metric));
    if (bounded && Number(value) < -1) {
      return `≤ ${formatPercent(-1, { fromRatio: true, digits: 2 }, undefined, locale)}`;
    }
    if (bounded && metric !== 'margen_seguridad' && Number(value) > 1) {
      return `≥ ${formatPercent(1, { fromRatio: true, digits: 2 }, undefined, locale)}`;
    }
    return formatPercent(Number(value), { fromRatio: true, digits: 2 }, undefined, locale);
  }
  if (unit === 'multiple') return `${formatNumber(value, { maximumFractionDigits: 2 }, undefined, locale)}×`;
  if (unit === 'usd') {
    // Sin toUpperCase: «GBp» (peniques) no es «GBP» (libras); formatMarketCap
    // ya distingue la subunidad y normaliza el resto de códigos.
    return factUnit && /^[A-Za-z]{3}$/.test(factUnit.trim())
      ? formatMarketCap(value, factUnit.trim(), undefined, locale)
      : formatCompact(value, { maximumFractionDigits: 2 }, undefined, locale);
  }
  return formatNumber(value, { maximumFractionDigits: 4 }, undefined, locale);
}

/** Etiqueta legible de la métrica de un criterio (gross_margin -> Margen bruto). */
export function screenCriterionMetricLabel(metric: string, locale: Locale = DEFAULT_LOCALE): string {
  return metricLabel(metric, locale);
}

/**
 * Operando derecho del criterio tal como lo escribió el usuario («0.4»):
 * número -> formato es-ES («0,4»); nombre de métrica -> etiqueta legible.
 */
export function formatScreenCriterionRight(
  value: string | null | undefined,
  metric?: string | null,
  locale: Locale = DEFAULT_LOCALE,
): string {
  if (value === null || value === undefined || value.trim() === '') return naFor(locale);
  const trimmed = value.trim();
  if (!Number.isFinite(Number(trimmed))) return metricLabel(trimmed, locale);
  const unit = metric ? metricUnit(metric) : 'number';
  if (unit === 'ratio') return formatPercent(Number(trimmed), { fromRatio: true, digits: 2 }, undefined, locale);
  if (unit === 'multiple') return `${formatNumber(trimmed, { maximumFractionDigits: 2 }, undefined, locale)}×`;
  if (unit === 'usd') return formatCompact(trimmed, { maximumFractionDigits: 2 }, undefined, locale);
  return formatNumber(trimmed, { maximumFractionDigits: 4 }, undefined, locale);
}

/**
 * Fórmula de ranking para la insignia de resultados: si es una métrica
 * conocida, solo su etiqueta legible (el slug interno entre paréntesis,
 * «Margen neto (net_margin)», es ruido de código en una pantalla de
 * producto); una fórmula libre («roic - wacc») se muestra tal cual,
 * nunca reinterpretada.
 */
export function screenRankingFormulaLabel(formula: string, locale: Locale = DEFAULT_LOCALE): string {
  const trimmed = formula.trim();
  if (trimmed === '') return naFor(locale);
  return metricLabel(trimmed, locale);
}

/** Campos sin dato (missing_fields) con etiqueta legible, no el slug técnico. */
export function screenMissingFieldsLabel(fields: string[], locale: Locale = DEFAULT_LOCALE): string {
  return fields.map((field) => metricLabel(field, locale)).join(', ');
}

/**
 * Entrada del aviso «sin coincidencias por falta de dato»: la métrica con su
 * etiqueta legible (nunca el slug técnico) y el recuento en formato es-ES.
 * La página de filtro guardado mostraba el slug crudo (`wacc`) en este aviso
 * mientras el resto de la pantalla ya usaba etiquetas («WACC»).
 */
export function screenMissingDataEntry(field: string, count: number, companyCount: number, locale: Locale = DEFAULT_LOCALE): string {
  const n = formatNumber(count, { maximumFractionDigits: 0 }, undefined, locale);
  const total = formatNumber(companyCount, { maximumFractionDigits: 0 }, undefined, locale);
  if (locale === 'en') return `${metricLabel(field, locale)} (no data in ${n} of ${total} companies)`;
  return `${metricLabel(field)} (sin dato en ${n} de ${total} empresas)`;
}
