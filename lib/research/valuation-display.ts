/**
 * Presentación de la valoración del motor (vista «Valoración» de la ficha).
 * Funciones puras y defensivas: la traza del motor es un dict libre; un
 * campo ausente degrada a null (la vista omite la línea), nunca se inventa.
 */
import { formatPercent } from '@/lib/format';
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
  sector_engine_fallback: 'research.valuationText.blockers.sectorEngineFallback',
  inferred_assumptions: 'research.valuationText.blockers.inferredAssumptions',
};

export function blockerLabel(id: string, locale: 'es' | 'en' = 'es'): string {
  const key = BLOCKER_LABEL_KEYS[id];
  // Un bloqueo nuevo del motor se declara en genérico, nunca con su id crudo.
  return key ? createTranslator(locale)(key)
    : createTranslator(locale)('research.valuationText.blockers.unknown');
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
    default: return null; // procedencia desconocida: se omite, no se pinta el enum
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
// (el contexto de la cifra es justamente ese segundo decimal). Y un
// margen no nulo nunca se trunca a «0,00 %»: se añaden decimales hasta
// que la primera cifra significativa se ve (0,004 % no es 0 %).
const pct = (value: number | null | undefined, locale: Locale = 'es') => {
  if (value == null || !Number.isFinite(value)) return null;
  const percent = Math.abs(value * 100);
  const digits = percent === 0 || percent >= 0.01
    ? 2
    : Math.min(6, Math.ceil(-Math.log10(percent)));
  return formatPercent(value, { digits }, undefined, locale);
};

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
};

function baseAssumptions(trace: TraceLike): { fcf_margin?: unknown; revenue_growth?: unknown } {
  const scenarios = trace.scenarios as Record<string, { definition?: { assumptions?: Record<string, unknown> } }> | undefined;
  return scenarios?.base?.definition?.assumptions ?? {};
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

// Subunidades de cotización en mayúsculas (espejo de MINOR_UNITS en
// data-engine/app/valuation/currency.py; las formas mixtas GBp/ZAc/ILa ya
// caen por la regex): peniques, centavos de rand y agorot no son la
// divisa mayor. Solo excluir GBX dejaba pasar ZAC/ILA/ILX como si fueran
// ZAR/ILS y la cifra de escenarios se leía x100.
const MINOR_UNIT_CODES = new Set(['GBX', 'ZAC', 'ILA', 'ILX']);
const isMajorCurrency = (value: unknown): value is string => typeof value === 'string' && /^[A-Z]{3}$/.test(value) && !MINOR_UNIT_CODES.has(value);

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
  // Todo motor con escenarios (aseguradora, banco, SOTP, múltiplos…), no
  // solo standard_dcf: la cifra oficial es el esperado ponderado que
  // Inicio/ficha ya sirven, y el base (p. ej. 268) no debe leerse como
  // un segundo valor justo frente al oficial (238). shareholder_irr es
  // el modelo TIR de la tesis, no esta corrida de valoración.
  if (typeof engine !== 'string' || !engine || engine === 'shareholder_irr'
    || !display || typeof display !== 'object') return null;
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

/**
 * Motivos de una valoración bloqueada/no publicable, de TODAS las copias que
 * el motor deja: bloqueos e inputs en el nivel superior y en la traza, nota
 * del escenario esperado y razón/aviso. Antes Valoración solo leía
 * `trace.publication_blockers` + `missing_inputs` superior y decía
 * «bloqueada» sin razones habiendo motivos en el nivel superior (el backend
 * los declara ahí; la copia en traza es posterior y no siempre viaja).
 */
export type ValuationBlockerReasons = {
  blockers: string[];
  missingInputs: string[];
  notes: string[];
};

type ValuationLike = {
  publication_blockers?: unknown;
  missing_inputs?: unknown;
  scenario_notes?: Record<string, unknown> | null;
  valuation_notes?: unknown;
  trace?: Record<string, unknown> | null;
};

const stringList = (raw: unknown): string[] =>
  Array.isArray(raw) ? raw.map((item) => String(item).trim()).filter(Boolean) : [];

const dedupe = (items: string[]): string[] => [...new Set(items)];

export function valuationBlockerReasons(valuation: ValuationLike | null | undefined): ValuationBlockerReasons {
  if (!valuation || typeof valuation !== 'object') return { blockers: [], missingInputs: [], notes: [] };
  const trace = valuation.trace && typeof valuation.trace === 'object' ? valuation.trace : {};
  const notes: string[] = [];
  for (const container of [valuation, trace] as Record<string, unknown>[]) {
    for (const key of ['reason', 'notice']) {
      const value = container[key];
      if (typeof value === 'string' && value.trim()) notes.push(value.trim());
    }
    const scenarioNotes = container.scenario_notes;
    if (scenarioNotes && typeof scenarioNotes === 'object') {
      const expected = (scenarioNotes as Record<string, unknown>).expected;
      if (typeof expected === 'string' && expected.trim()) notes.push(expected.trim());
    }
  }
  notes.push(...stringList(valuation.valuation_notes));
  return {
    blockers: dedupe([...stringList(valuation.publication_blockers), ...stringList(trace.publication_blockers)]),
    missingInputs: dedupe([...stringList(valuation.missing_inputs), ...stringList(trace.missing_inputs)]),
    notes: dedupe(notes),
  };
}

export function hasValuationBlockerReasons(reasons: ValuationBlockerReasons): boolean {
  return reasons.blockers.length > 0 || reasons.missingInputs.length > 0 || reasons.notes.length > 0;
}

/**
 * Cuarentena canónica única: extremo no publicable fuera de la banda
 * 0,2x–5x no se pinta como cifra en NINGUNA superficie. La tarjeta del
 * Resumen ya lo aplicaba; el banner de Valoración pintaba la misma cifra
 * retenida como «Valor justo» sin cuarentena ni explicación.
 */
/** Modelo sin asignar (stub sin clasificar): no es un modelo que nombrar. */
export function isUnassignedModel(modelType: string | null | undefined): boolean {
  const model = (modelType ?? '').trim().toLowerCase();
  return model === '' || model === 'unassigned' || model === 'unknown';
}

/**
 * ¿Valoración debe reconciliar con la cifra canónica del Resumen?
 *
 * El banner solo salía con el motor bloqueado/no publicable. Quedaban dos
 * contradicciones en la misma ficha: (a) motor publicable pero escenarios
 * sin unidades verificadas (tarjetas N/D) frente al valor justo/base/margen
 * del Resumen; (b) motor publicable con base distinta de la canónica (la
 * precedencia tesis > motor da al Resumen otra base) y ambas rotuladas
 * «base» sin decir que son fuentes distintas. Si la canónica es la misma
 * corrida del motor (misma base y esperado), el banner duplicaría las
 * tarjetas y no sale. Sin canónica con cifra tampoco hay nada que
 * reconciliar aquí (la rama bloqueada ya declara el motivo).
 */
export function canonicalBannerNeeded(input: {
  canonical: {
    value?: number | null;
    base_value?: number | null;
    expected_value?: number | null;
    source?: string | null;
  } | null | undefined;
  scenarioBase: number | null | undefined;
  scenarioExpected: number | null | undefined;
}): boolean {
  const { canonical } = input;
  if (!canonical || !finitePositive(canonical.value)) return false;
  const differs = (a: number | null | undefined, b: number | null | undefined) =>
    finitePositive(a) && finitePositive(b)
    && Math.abs(a - b) > 0.001 * Math.max(Math.abs(a), Math.abs(b));
  // Sin base de escenarios legible, las tarjetas salen N/D: la canónica es
  // la única cifra y tiene que verse también en Valoración.
  if (!finitePositive(input.scenarioBase)) return true;
  if (differs(canonical.base_value, input.scenarioBase)) return true;
  if (differs(canonical.expected_value ?? canonical.value, input.scenarioExpected)) return true;
  // Misma base pero la cifra del Resumen viene de la tesis: se nombra la
  // fuente para que «base» no parezca la misma corrida.
  return canonical.source === 'tesis';
}

export function canonicalFairValueQuarantined(reading: {
  value?: number | null;
  publishable?: boolean;
  plausibility_warning?: { ratio_to_price?: number } | null;
} | null | undefined): boolean {
  if (!reading || typeof reading.value !== 'number' || !Number.isFinite(reading.value) || reading.value <= 0) return false;
  if (reading.publishable || !reading.plausibility_warning) return false;
  const ratio = reading.plausibility_warning.ratio_to_price;
  return typeof ratio !== 'number' || !Number.isFinite(ratio)
    || ratio < 0.2 * (1 - 1e-9) || ratio > 5 * (1 + 1e-9);
}
