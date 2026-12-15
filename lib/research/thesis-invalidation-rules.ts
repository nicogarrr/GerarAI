/**
 * Criterios de invalidación MEDIBLES de la tesis (métrica, operador, umbral).
 *
 * Mismo vocabulario que data-engine/app/services/thesis_invalidation_rules.py:
 * el backend los guarda en la última versión de la tesis y el evaluador de
 * alertas avisa cuando uno se cumple. Funciones puras, sin dependencias de
 * Next, para poder probarlas con node --test.
 */

export type InvalidationOperator = '>' | '<' | '>=' | '<=' | '==' | '!=';

export type ThesisInvalidationRule = {
  metric: string;
  operator: InvalidationOperator;
  threshold: number;
  description?: string | null;
};

export const CUSTOM_METRIC_PREFIX = 'metrica:';

export const INVALIDATION_METRICS: ReadonlyArray<{ value: string; label: string; percent: boolean; hint: string }> = [
  { value: 'precio', label: 'Precio', percent: false, hint: 'Último cierre, en la divisa de cotización.' },
  {
    value: 'margen_seguridad_pct',
    label: 'Margen de seguridad (%)',
    percent: true,
    hint: 'Compara el último cierre válido con el valor esperado por acción de la tesis. Ej.: < -10 se cumple si el cierre supera en más del 10 % el valor esperado.',
  },
  {
    value: 'variacion_desde_tesis_pct',
    label: 'Variación desde la tesis (%)',
    percent: true,
    hint: 'Precio de hoy frente al precio con el que se generó la tesis.',
  },
  {
    value: CUSTOM_METRIC_PREFIX,
    label: 'Métrica financiera…',
    percent: false,
    hint: 'Nombre de la métrica calculada (p. ej. roic, gross_margin). Umbral en su unidad: 0,08 = 8 %.',
  },
];

export const INVALIDATION_OPERATORS: ReadonlyArray<{ value: InvalidationOperator; label: string }> = [
  { value: '<', label: '<' },
  { value: '<=', label: '≤' },
  { value: '>', label: '>' },
  { value: '>=', label: '≥' },
  { value: '==', label: '=' },
  { value: '!=', label: '≠' },
];

const OPERATOR_TEXT: Record<string, string> = { '>': '>', '<': '<', '>=': '≥', '<=': '≤', '==': '=', '!=': '≠' };

export function isPercentMetric(metric: string): boolean {
  return INVALIDATION_METRICS.some((item) => item.value === metric && item.percent);
}

/** Etiqueta y ayuda de cada métrica en inglés (Ajustes → Idioma). */
const INVALIDATION_METRICS_EN: Record<string, { label: string; hint: string }> = {
  precio: { label: 'Price', hint: 'Latest close, in the trading currency.' },
  margen_seguridad_pct: {
    label: 'Margin of safety (%)',
    hint: 'Expected value of the thesis vs. today’s price. E.g. < -10 = trading 10% above the expected value.',
  },
  variacion_desde_tesis_pct: {
    label: 'Change since the thesis (%)',
    hint: 'Today’s price vs. the price when the thesis was generated.',
  },
  [CUSTOM_METRIC_PREFIX]: {
    label: 'Financial metric…',
    hint: 'Name of the computed metric (e.g. roic, gross_margin). Threshold in its unit: 0.08 = 8%.',
  },
};

/** Las métricas del selector en el idioma de la interfaz (mismo `value`). */
export function invalidationMetrics(locale: 'es' | 'en' = 'es'): ReadonlyArray<{ value: string; label: string; percent: boolean; hint: string }> {
  if (locale !== 'en') return INVALIDATION_METRICS;
  return INVALIDATION_METRICS.map((item) => ({ ...item, ...(INVALIDATION_METRICS_EN[item.value] ?? {}) }));
}

export function invalidationMetricLabel(metric: string, locale: 'es' | 'en' = 'es'): string {
  if (metric.startsWith(CUSTOM_METRIC_PREFIX)) return metric.slice(CUSTOM_METRIC_PREFIX.length).trim();
  const known = invalidationMetrics(locale).find((item) => item.value === metric);
  return known ? known.label.replace(' (%)', '').toLowerCase() : metric;
}

/**
 * Decimales del umbral: 2 como mínimo y los que haga falta hasta 8, como la
 * etiqueta del backend. Con 2 fijos, «ROIC < 0,075» se veía «< 0,08», igual
 * que el criterio 0,08.
 * Excepción: un umbral de PRECIO se muestra siempre con 2 decimales, la
 * precisión del activo («precio > 3,19591436» se veía en /alerts sin
 * redondear; verificado en vivo 2026-12-11). Solo cambia la etiqueta: el
 * evaluador usa el número guardado sin redondear.
 */
const THRESHOLD_DIGITS = { minimumFractionDigits: 2, maximumFractionDigits: 8 } as const;
const PRICE_THRESHOLD_DIGITS = { minimumFractionDigits: 2, maximumFractionDigits: 2 } as const;

/** Número en es-ES con 2 a 8 decimales (coma decimal). `maximumFractionDigits` recorta el tope (2 para precios). */
export function formatThresholdEs(value: number, percent: boolean, maximumFractionDigits: number = 8): string {
  const text = new Intl.NumberFormat('es-ES', { ...THRESHOLD_DIGITS, maximumFractionDigits }).format(value);
  return percent ? `${text} %` : text;
}

/** Número en inglés con 2 a 8 decimales (punto decimal, «%» pegado). `maximumFractionDigits` recorta el tope (2 para precios). */
function formatThresholdEn(value: number, percent: boolean, maximumFractionDigits: number = 8): string {
  const text = new Intl.NumberFormat('en-US', { ...THRESHOLD_DIGITS, maximumFractionDigits, useGrouping: false }).format(value);
  return percent ? `${text}%` : text;
}

export function describeInvalidationRule(rule: ThesisInvalidationRule, locale: 'es' | 'en' = 'es'): string {
  const percent = isPercentMetric(rule.metric);
  // Precio: 2 decimales. Porcentaje y métrica financiera: hasta 8 (un
  // «ROIC < 0,075» o un «-12,345 %» no se pueden redondear a 2 sin mentir).
  const maxDigits = rule.metric === 'precio' ? PRICE_THRESHOLD_DIGITS.maximumFractionDigits : THRESHOLD_DIGITS.maximumFractionDigits;
  const threshold = locale === 'en' ? formatThresholdEn(rule.threshold, percent, maxDigits) : formatThresholdEs(rule.threshold, percent, maxDigits);
  return `${invalidationMetricLabel(rule.metric, locale)} ${OPERATOR_TEXT[rule.operator] ?? rule.operator} ${threshold}`;
}

/** Acepta coma o punto decimal ("−10,5", "0.08"). null si no es un número finito. */
export function parseThreshold(raw: string): number | null {
  const cleaned = raw.trim().replace(/\u2212/g, '-').replace(/\s/g, '').replace(',', '.');
  if (!/^[-+]?\d+(\.\d+)?$/.test(cleaned)) return null;
  const value = Number(cleaned);
  return Number.isFinite(value) ? value : null;
}

/** Normaliza lo que devuelve la API (lista JSON sin tipar) a reglas válidas. */
export function coerceInvalidationRules(raw: unknown): ThesisInvalidationRule[] {
  if (!Array.isArray(raw)) return [];
  const rules: ThesisInvalidationRule[] = [];
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue;
    const record = item as Record<string, unknown>;
    const operator = String(record.operator ?? '');
    const threshold = typeof record.threshold === 'number' ? record.threshold : parseThreshold(String(record.threshold ?? ''));
    if (typeof record.metric !== 'string' || !Object.hasOwn(OPERATOR_TEXT, operator) || threshold === null) continue;
    rules.push({
      metric: record.metric,
      operator: operator as InvalidationOperator,
      threshold,
      description: typeof record.description === 'string' ? record.description : null,
    });
  }
  return rules;
}

export type InvalidationRuleView = { label: string; description: string | null };

/**
 * Vista de lectura de TODAS las reglas guardadas, en el idioma de la interfaz.
 * La estructurada se describe localizada («margen de seguridad ≤ -10,00 %»,
 * nunca la clave cruda «margen_seguridad_pct»); su descripción del usuario va
 * aparte y solo si aporta algo distinto de la etiqueta. Lo legado en texto
 * (string o solo descripción) se conserva tal cual: ninguna regla desaparece
 * de la memoria por no encajar en el formato medible.
 */
export function invalidationRuleViews(raw: unknown, locale: 'es' | 'en' = 'es'): InvalidationRuleView[] {
  if (!Array.isArray(raw)) return [];
  const views: InvalidationRuleView[] = [];
  for (const item of raw) {
    if (typeof item === 'string') {
      if (item.trim()) views.push({ label: item.trim(), description: null });
      continue;
    }
    if (!item || typeof item !== 'object') continue;
    const record = item as Record<string, unknown>;
    const rawDescription = record.description ?? record.descripcion ?? record.detail;
    const description = typeof rawDescription === 'string' && rawDescription.trim() ? rawDescription.trim() : null;
    const [rule] = coerceInvalidationRules([item]);
    if (rule) {
      const label = describeInvalidationRule(rule, locale);
      views.push({ label, description: description && description !== label ? description : null });
    } else if (description) {
      views.push({ label: description, description: null });
    } else {
      const parts = [record.metric ?? record.metric_key, record.operator ?? record.condition, record.threshold ?? record.value]
        .filter((part) => part !== null && part !== undefined && String(part).trim() !== '');
      if (parts.length) views.push({ label: parts.map(String).join(' '), description: null });
    }
  }
  return views;
}
