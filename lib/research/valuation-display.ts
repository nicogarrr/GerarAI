/**
 * Presentación de la valoración del motor (vista «Valoración» de la ficha).
 * Funciones puras y defensivas: la traza del motor es un dict libre; un
 * campo ausente degrada a null (la vista omite la línea), nunca se inventa.
 */
import { formatNumber, formatPercent } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import type { TranslationKey } from '@/lib/i18n/t';

/** Motivos de no publicación: claves i18n (research.valuationText.blockers.*).
 *  «traceable_wacc» como blocker significa que FALTA (el token suelto se leía
 *  como «WACC con fuente trazable», justo lo contrario). */
const BLOCKER_LABEL_KEYS: Record<string, TranslationKey> = {
  traceable_wacc: 'research.valuationText.blockers.traceableWacc',
  forecast_is_not_the_driver: 'research.valuationText.blockers.forecastIsNotTheDriver',
  inferred_fcf_margin_target: 'research.valuationText.blockers.inferredFcfMarginTarget',
  scenario_set_missing: 'research.valuationText.blockers.scenarioSetMissing',
  consenso_sin_conciliar: 'research.valuationText.blockers.consensusUnreconciled',
  impulsor_material_sin_tratar: 'research.valuationText.blockers.materialDriverUntreated',
  inventario_impulsores_no_verificable: 'research.valuationText.blockers.driverInventoryUnverified',
  declared_input_default: 'research.valuationText.blockers.declaredInputDefault',
  inferred_sector_input: 'research.valuationText.blockers.inferredSectorInput',
};

export function blockerLabel(id: string, locale: 'es' | 'en' = 'es'): string {
  const key = BLOCKER_LABEL_KEYS[id];
  return key ? createTranslator(locale)(key) : id;
}

/** Procedencia del WACC usado por el motor (resolve_rates del backend). */
export function waccSourceLabel(source: string | null | undefined, locale: Locale = 'es'): string | null {
  if (!source) return null;
  const t = createTranslator(locale);
  switch (source) {
    case 'calculated_metric': return t('research.valuationText.waccSource.calculated_metric');
    case 'inferred_input': return t('research.valuationText.waccSource.inferred_input');
    case 'declared_input': return t('research.valuationText.waccSource.declared_input');
    case 'tag_default': return t('research.valuationText.waccSource.tag_default');
    case 'market_cap_band': return t('research.valuationText.waccSource.market_cap_band');
    default: return source;
  }
}

type ReverseDcfLike = {
  status?: string;
  required_revenue_growth?: number | null;
  out_of_bounds?: boolean;
  fcf_margin?: number | null;
  wacc?: number | null;
};

// Dos decimales: un margen FCF del 1,07 % no se puede redondear a «1,1 %»
// (el contexto de la cifra es justamente ese segundo decimal).
const pct = (value: number | null | undefined, locale: Locale = 'es') =>
  value == null || !Number.isFinite(value) ? null : formatPercent(value, { digits: 2 }, undefined, locale);

/** DCF inverso en una frase; null cuando el motor no devolvió nada que contar. */
export function reverseDcfText(reverse: ReverseDcfLike | null | undefined, locale: Locale = 'es'): string | null {
  if (!reverse || typeof reverse !== 'object') return null;
  const t = createTranslator(locale);
  const status = reverse.status ?? (reverse.required_revenue_growth != null ? 'ok' : null);
  if (status === 'ok') {
    const growth = pct(reverse.required_revenue_growth, locale);
    if (!growth) return null;
    const margin = pct(reverse.fcf_margin, locale);
    const wacc = pct(reverse.wacc, locale);
    const basis = margin && wacc ? t('research.valuationText.reverseBasis', { margin, wacc }) : '';
    return t('research.valuationText.reverseOk', { growth, basis });
  }
  if (status === 'out_of_bounds') return t('research.valuationText.reverseOutOfBounds');
  if (status === 'not_applicable') return t('research.valuationText.reverseNotApplicable');
  return null;
}

type TraceLike = {
  scenarios?: unknown;
  periods?: Record<string, string | null> | undefined;
  wacc?: unknown;
  wacc_source?: unknown;
  terminal_source?: unknown;
  revenue_base?: unknown;
};

function baseAssumptions(trace: TraceLike): { fcf_margin?: unknown; revenue_growth?: unknown; terminal_growth?: unknown } {
  const scenarios = trace.scenarios as Record<string, { definition?: { assumptions?: Record<string, unknown> } }> | undefined;
  return scenarios?.base?.definition?.assumptions ?? {};
}

type RevenueBaseLike = {
  basis?: unknown;
  value?: unknown;
  period_end?: unknown;
};

/** La base de ingresos que alimenta el DCF (resolve_revenue_base del
 *  backend): el valor llega SIN unidad ni escala en la traza, así que se
 *  muestra como número tal cual con su base y su fecha, nunca como dinero. */
export function revenueBaseText(trace: TraceLike | null | undefined, locale: Locale = 'es'): string | null {
  if (!trace || typeof trace !== 'object') return null;
  const raw = trace.revenue_base;
  if (!raw || typeof raw !== 'object') return null;
  const base = raw as RevenueBaseLike;
  if (typeof base.value !== 'number' || !Number.isFinite(base.value)) return null;
  const t = createTranslator(locale);
  const basis = base.basis === 'ttm'
    ? t('research.valuationText.revenueBaseTtm')
    : base.basis === 'annual'
      ? t('research.valuationText.revenueBaseAnnual')
      : typeof base.basis === 'string' && base.basis ? base.basis : null;
  const value = formatNumber(base.value, { maximumFractionDigits: 0 }, undefined, locale);
  const period = typeof base.period_end === 'string' && base.period_end ? base.period_end : null;
  return t('research.valuationText.revenueBase', {
    value,
    basis: basis ?? t('research.valuationText.revenueBaseUnknownBasis'),
    period: period ?? t('research.valuationText.revenueBaseUnknownPeriod'),
  });
}

/** «Supuestos del escenario base: margen FCF 1,07 % (periodo FY2025) ·
 *  crecimiento de ingresos 7 % · WACC 9 % (…)». null si no hay nada que decir. */
export function baseAssumptionsText(trace: TraceLike | null | undefined, locale: Locale = 'es'): string | null {
  if (!trace || typeof trace !== 'object') return null;
  const t = createTranslator(locale);
  const assumptions = baseAssumptions(trace);
  const parts: string[] = [];
  const margin = typeof assumptions.fcf_margin === 'number' ? pct(assumptions.fcf_margin, locale) : null;
  if (margin) {
    const period = trace.periods?.fcf_margin ?? trace.periods?.free_cash_flow ?? null;
    parts.push(period
      ? t('research.valuationText.marginPeriod', { value: margin, period })
      : t('research.valuationText.margin', { value: margin }));
  }
  const growth = typeof assumptions.revenue_growth === 'number' ? pct(assumptions.revenue_growth, locale) : null;
  if (growth) parts.push(t('research.valuationText.growth', { value: growth }));
  // El crecimiento terminal es el supuesto que más mueve el DCF y en vivo
  // no se veía en ningún sitio (el DCF usaba CAGR 45,0 % y margen FCF
  // 44,77 % sin decir de dónde salían; auditoría A12, 11-dic-2026). Su
  // fuente usa el mismo vocabulario que la del WACC (resolve_rates).
  const terminalGrowth = typeof assumptions.terminal_growth === 'number' ? pct(assumptions.terminal_growth, locale) : null;
  if (terminalGrowth) {
    const source = waccSourceLabel(typeof trace.terminal_source === 'string' ? trace.terminal_source : null, locale);
    parts.push(source
      ? t('research.valuationText.terminalGrowthWithSource', { value: terminalGrowth, source })
      : t('research.valuationText.terminalGrowth', { value: terminalGrowth }));
  }
  const revenueBase = revenueBaseText(trace, locale);
  if (revenueBase) parts.push(revenueBase);
  const waccValue = typeof trace.wacc === 'number' ? pct(trace.wacc, locale) : null;
  if (waccValue) {
    const source = waccSourceLabel(typeof trace.wacc_source === 'string' ? trace.wacc_source : null, locale);
    parts.push(source
      ? t('research.valuationText.waccWithSource', { value: waccValue, source })
      : t('research.valuationText.wacc', { value: waccValue }));
  }
  if (parts.length === 0) return null;
  return t('research.valuationText.assumptions', { parts: parts.join(' · ') });
}

type ScenarioWarning = {
  id?: string;
  value?: number;
  reference?: number;
  reference_low?: number;
  reference_high?: number;
};

/** Avisos de supuestos de escenarios declarados fuera de la referencia general
 *  (decisión 4-nov-2026: con fuente no se rechaza ni se oculta; se avisa). */
export function scenarioWarningLines(trace: unknown, locale: Locale = 'es'): string[] {
  const set = (trace as { scenario_set?: { scenarios?: unknown } } | null | undefined)?.scenario_set;
  const scenarios = set?.scenarios;
  if (!Array.isArray(scenarios)) return [];
  const t = createTranslator(locale);
  const lines: string[] = [];
  for (const scenario of scenarios as { name?: unknown; warnings?: ScenarioWarning[] }[]) {
    const name = typeof scenario.name === 'string' ? scenario.name : '?';
    for (const warning of scenario.warnings ?? []) {
      const value = pct(warning.value, locale);
      if (warning.id === 'growth_outside_reference' && value) {
        lines.push(t('research.valuationText.scenarioWarnings.growthOutsideReference', {
          name, value,
          low: pct(warning.reference_low, locale) ?? 'N/D',
          high: pct(warning.reference_high, locale) ?? 'N/D',
        }));
      } else if (warning.id === 'margin_above_reference' && value) {
        lines.push(t('research.valuationText.scenarioWarnings.marginAboveReference', {
          name, value,
          reference: pct(warning.reference, locale) ?? 'N/D',
        }));
      }
    }
  }
  return lines;
}

/** Notas N/D de escenarios (bear/base/bull/expected) en orden estable. */
export function scenarioNotesList(notes: Record<string, string> | null | undefined): string[] {
  if (!notes || typeof notes !== 'object') return [];
  const order = ['bear', 'base', 'bull', 'expected'];
  return order.filter((key) => typeof notes[key] === 'string' && notes[key]).map((key) => notes[key]);
}

type ScenarioKey = 'bear' | 'base' | 'bull';
export type ScenarioMoney = { currency: string; shareBasis: 'ordinary_share' | 'adr'; values: Record<ScenarioKey, number | null> };

const isMajorCurrency = (value: unknown): value is string => typeof value === 'string' && /^[A-Z]{3}$/.test(value) && value !== 'GBX';

export function readScenarioMoney(raw: unknown): ScenarioMoney | null {
  if (!raw || typeof raw !== 'object') return null;
  const { currency, share_basis: shareBasis, scenarios } = raw as Record<string, unknown>;
  if (!isMajorCurrency(currency) || (shareBasis !== 'ordinary_share' && shareBasis !== 'adr') || !scenarios || typeof scenarios !== 'object') return null;
  const source = scenarios as Record<string, unknown>;
  const scenario = (key: ScenarioKey) => finitePositive(source[key]) ? source[key] : null;
  return { currency, shareBasis, values: { bear: scenario('bear'), base: scenario('base'), bull: scenario('bull') } };
}

export function readDatedModelPrice(value: unknown, trace: Record<string, unknown> | null | undefined) {
  const date = trace?.price_as_of;
  const currency = trace?.price_currency;
  if (trace?.price_status !== 'ok' || !finitePositive(value) || !isMajorCurrency(currency) || typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return null;
  const instant = new Date(`${date}T00:00:00.000Z`);
  if (!Number.isFinite(+instant) || instant.toISOString().slice(0, 10) !== date) return null;
  return { value, currency, date };
}

export type DcfReconciliationView = {
  official: number;
  currency: string;
  shareBasis: 'ordinary_share' | 'adr';
  range: readonly [number, number] | null;
  baseRelation: 'same' | 'different' | 'unavailable';
  verifiedBase: number | null;
  weights: Record<ScenarioKey, { value: number; weight: number }> | null;
};

const finitePositive = (value: unknown): value is number =>
  typeof value === 'number' && Number.isFinite(value) && value > 0;

/** Read only the publication-safe projection, never raw engine trace values. */
export function dcfReconciliationView(reconciliation: unknown): DcfReconciliationView | null {
  if (!reconciliation || typeof reconciliation !== 'object') return null;
  const { engine, display } = reconciliation as { engine?: unknown; display?: unknown };
  if (engine !== 'standard_dcf' || !display || typeof display !== 'object') return null;
  const { official_fair_value: official, currency, share_basis: shareBasis, base_value: base, scenario_range: rawRange } = display as Record<string, unknown>;
  if (!finitePositive(official) || !isMajorCurrency(currency) ||
      (shareBasis !== 'ordinary_share' && shareBasis !== 'adr')) return null;
  const range = Array.isArray(rawRange) && rawRange.length === 2 &&
    finitePositive(rawRange[0]) && finitePositive(rawRange[1]) && rawRange[0] <= rawRange[1]
    ? [rawRange[0], rawRange[1]] as const : null;
  const projection = display as Record<string, unknown>;
  const equivalent = (a: number, b: number) => Math.abs(a - b) <= 1e-9 * Math.max(1, Math.abs(a), Math.abs(b));
  const suppliedDifference = projection.difference_from_base;
  const verifiedBase = finitePositive(base) && typeof suppliedDifference === 'number' && Number.isFinite(suppliedDifference) &&
    equivalent(suppliedDifference, official - base) ? base : null;
  const rawWeights = projection.weighted_scenarios;
  let weights: DcfReconciliationView['weights'] = null;
  if (rawWeights && typeof rawWeights === 'object') {
    const source = rawWeights as Record<string, unknown>;
    const entries = (['bear', 'base', 'bull'] as const).map((key) => {
      const data = source[key] as { value?: unknown; weight?: unknown } | null | undefined;
      const value = data?.value, weight = data?.weight;
      return finitePositive(value) && typeof weight === 'number' && Number.isFinite(weight) && weight >= 0 && weight <= 1
        ? { value, weight } : null;
    });
    const [bear, baseScenario, bull] = entries;
    if (bear && baseScenario && bull && finitePositive(base) && equivalent(baseScenario.value, base) &&
        equivalent(bear.weight + baseScenario.weight + bull.weight, 1) &&
        equivalent(bear.value * bear.weight + baseScenario.value * baseScenario.weight + bull.value * bull.weight, official)) {
      weights = { bear, base: baseScenario, bull };
    }
  }
  return {
    official, currency, shareBasis, range, verifiedBase, weights,
    baseRelation: !finitePositive(base) ? 'unavailable' : official === base ? 'same' : 'different',
  };
}

export type DcfSensitivityView = {
  /** WACC por columna (mismo orden en todas las filas). */
  waccs: number[];
  rows: Array<{ growth: number; cells: Array<{ value: number | null; base: boolean }> }>;
};

/** Tabla de sensibilidad del DCF (WACC × crecimiento de ingresos) que el
 *  motor ya calcula (standard_dcf: grid 3×3 alrededor del caso base) y la
 *  ficha no pintaba. null si el grid falta, está incompleto o es
 *  incoherente (columnas de WACC distintas entre filas): nunca se inventa
 *  una celda. La celda base es la central (índice medio), no una
 *  comparación de flotantes contra los supuestos. */
export function dcfSensitivityView(sensitivity: unknown): DcfSensitivityView | null {
  if (!sensitivity || typeof sensitivity !== 'object') return null;
  const rows = (sensitivity as { rows?: unknown }).rows;
  if (!Array.isArray(rows) || rows.length === 0) return null;
  const parsed: Array<{ growth: number; waccs: number[]; values: Array<number | null> }> = [];
  for (const row of rows as unknown[]) {
    if (!row || typeof row !== 'object') return null;
    const { revenue_growth: growth, values } = row as { revenue_growth?: unknown; values?: unknown };
    if (typeof growth !== 'number' || !Number.isFinite(growth)) return null;
    if (!Array.isArray(values) || values.length === 0) return null;
    const waccs: number[] = [];
    const cellValues: Array<number | null> = [];
    for (const cell of values as unknown[]) {
      if (!cell || typeof cell !== 'object') return null;
      const { wacc, value_per_share: value } = cell as { wacc?: unknown; value_per_share?: unknown };
      if (typeof wacc !== 'number' || !Number.isFinite(wacc)) return null;
      if (value !== null && (typeof value !== 'number' || !Number.isFinite(value))) return null;
      waccs.push(wacc);
      cellValues.push(value);
    }
    parsed.push({ growth, waccs, values: cellValues });
  }
  const waccs = parsed[0].waccs;
  if (!parsed.every((row) => row.waccs.length === waccs.length && row.waccs.every((wacc, i) => wacc === waccs[i]))) return null;
  const baseRow = Math.floor(parsed.length / 2);
  const baseCol = Math.floor(waccs.length / 2);
  return {
    waccs,
    rows: parsed.map((row, i) => ({
      growth: row.growth,
      cells: row.values.map((value, j) => ({ value, base: i === baseRow && j === baseCol })),
    })),
  };
}
