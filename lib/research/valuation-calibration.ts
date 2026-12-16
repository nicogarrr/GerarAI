/**
 * Calibración de la valoración: una banda y una reconciliación, en un solo
 * sitio, para que cada pantalla no declare su propia versión.
 *
 * Auditoría 15-dic-2026: la watchlist enseñaba múltiplos extremos
 * (12,5x / 0,08x) como insignia roja —se leen como señal, no como aviso—,
 * el DCF y el DCF inverso concluían en direcciones opuestas sin que nadie
 * lo declarara, el WACC de metodología (banda 8,5 %) convivía con el del
 * modelo (NVDA 15,7 %, CAPM) sin puente, y cada superficie pintaba
 * probabilidades de escenario de una fuente distinta sin nombrarla.
 * La convención margen/potencial vive en fair-value-gap (PR #9215); esto
 * es la otra mitad: banda, acuerdo entre modelos y confianza declarada.
 */

/**
 * Banda de plausibilidad valor justo / precio. Fuera de [0,2x, 5x] la
 * cifra no es una señal legible (unidad, base de acciones o supuestos
 * rotos): se degrada a orientación sin margen ni potencial, y el
 * múltiplo crudo no se pinta como titular. Dentro, [2x, 5x] y
 * [0,2x, 0,5x] es «revisar»: margen presentable pero extremo.
 * Misma banda que el motor (guardrails) y el screener.
 */
export const FAIR_VALUE_RATIO_BAND = { min: 0.2, max: 5 } as const;
export const FAIR_VALUE_REVIEW_RATIO = { low: 0.5, high: 2 } as const;

export type FairValueBand = 'ok' | 'review' | 'extreme' | 'unknown';

export function fairValueBand(ratio: number | null | undefined): FairValueBand {
  if (typeof ratio !== 'number' || !Number.isFinite(ratio) || ratio <= 0) return 'unknown';
  if (ratio < FAIR_VALUE_RATIO_BAND.min * (1 - 1e-9) || ratio > FAIR_VALUE_RATIO_BAND.max * (1 + 1e-9)) {
    return 'extreme';
  }
  if (ratio >= FAIR_VALUE_REVIEW_RATIO.high || ratio <= FAIR_VALUE_REVIEW_RATIO.low) return 'review';
  return 'ok';
}

/** Fuera de banda no hay porcentaje derivado publicable, venga de donde venga. */
export function ratioOutsideBand(ratio: number | null | undefined): boolean {
  return fairValueBand(ratio) === 'extreme';
}

/**
 * Cuarentena general (auditoría 15-dic-2026): una cifra EXTREMA (fuera de
 * 0,2x–5x) y NO publicable no se enseña como número en ninguna superficie,
 * ni etiquetada «orientativo»: se retiene con este motivo hasta recalcularla
 * con datos trazables. Dentro de banda el orientativo sigue visible
 * etiquetado, y el extremo publicable/revisado sigue visible con su aviso
 * (sin margen ni potencial). Misma regla en backend
 * (fair_value_service.choose) y en cada raíz del frontend.
 */
export function isExtremeNonPublishable(
  publishable: boolean | null | undefined,
  ratio: number | null | undefined,
): boolean {
  return publishable !== true && ratioOutsideBand(ratio);
}

/**
 * La misma cuarentena en la raíz que lee `/fair-value`: el backend marca
 * el extremo con `plausibility_warning`, pero una respuesta de caché o de
 * un backend anterior puede traer la cifra sin retener. Sin ratio legible
 * el aviso manda igual (no se puede demostrar que esté dentro de banda);
 * con ratio dentro de banda, o con cifra publicable revisada, la lectura
 * sigue visible etiquetada y sin porcentaje derivado.
 */
export function isQuarantinedFairValue(
  publishable: boolean | null | undefined,
  plausibilityWarning: { ratio_to_price?: number | null } | null | undefined,
): boolean {
  if (publishable === true || !plausibilityWarning) return false;
  const ratio = plausibilityWarning.ratio_to_price;
  return typeof ratio !== 'number' || !Number.isFinite(ratio) || ratioOutsideBand(ratio);
}

export type DcfReverseAgreement = {
  state: 'aligned' | 'in_line' | 'partial' | 'conflict' | 'unknown';
  /** Dirección conjunta cuando hay acuerdo; null si no la hay. */
  direction: 'cheap' | 'expensive' | null;
  /** Confianza en la conclusión conjunta: el conflicto la baja, no se oculta. */
  confidence: 'normal' | 'low' | null;
  /** (valor base − precio) / precio; null sin datos comparables. */
  valueGap: number | null;
  /** Crecimiento exigido − crecimiento base, en tanto por uno. */
  growthGap: number | null;
};

/**
 * Zonas muertas declaradas: ±0,5 % de brecha valor/precio (la misma que
 * «qué hace falta creer» usa para «en línea») y ±0,5 pp de crecimiento
 * (redondeo de supuestos mostrados a un decimal y precio de sesión
 * distinta entre corridas). Dentro de la zona muerta no hay señal.
 */
export const AGREEMENT_VALUE_DEADBAND = 0.005;
export const AGREEMENT_GROWTH_DEADBAND = 0.005;

const finitePositive = (value: unknown): value is number =>
  typeof value === 'number' && Number.isFinite(value) && value > 0;
const finite = (value: unknown): value is number =>
  typeof value === 'number' && Number.isFinite(value);

/**
 * Reconciliación DCF ↔ DCF inverso.
 *
 * Con los mismos WACC, margen y precio, las dos lecturas son la misma
 * desigualdad vista desde los dos lados: valor base > precio equivale a
 * crecimiento exigido < crecimiento base. Cuando salen opuestas
 * (DCF «barato» y reverse «exigente», o al revés) los inputs no son los
 * mismos —otra corrida, otro WACC/margen, otro precio— y publicar las
 * dos conclusiones sin decirlo es la discrepancia de la auditoría.
 * El conflicto se declara y la confianza conjunta baja; nunca se elige
 * en silencio una de las dos.
 */
export function dcfReverseAgreement(input: {
  baseValue?: number | null;
  price?: number | null;
  requiredGrowth?: number | null;
  baseGrowth?: number | null;
}): DcfReverseAgreement {
  const { baseValue, price, requiredGrowth, baseGrowth } = input;
  if (!finitePositive(baseValue) || !finitePositive(price) || !finite(requiredGrowth) || !finite(baseGrowth)) {
    return { state: 'unknown', direction: null, confidence: null, valueGap: null, growthGap: null };
  }
  const valueGap = (baseValue - price) / price;
  const growthGap = requiredGrowth - baseGrowth;
  // Señal DCF: +1 barato, −1 caro. Señal reverse: exigente = caro (−1).
  const dcfSignal = valueGap > AGREEMENT_VALUE_DEADBAND ? 1 : valueGap < -AGREEMENT_VALUE_DEADBAND ? -1 : 0;
  const reverseSignal = growthGap > AGREEMENT_GROWTH_DEADBAND ? -1 : growthGap < -AGREEMENT_GROWTH_DEADBAND ? 1 : 0;
  if (dcfSignal !== 0 && reverseSignal !== 0 && dcfSignal !== reverseSignal) {
    return { state: 'conflict', direction: null, confidence: 'low', valueGap, growthGap };
  }
  if (dcfSignal === 0 && reverseSignal === 0) {
    return { state: 'in_line', direction: null, confidence: 'normal', valueGap, growthGap };
  }
  const direction = (dcfSignal || reverseSignal) > 0 ? 'cheap' : 'expensive';
  const state = dcfSignal !== 0 && reverseSignal !== 0 ? 'aligned' : 'partial';
  return { state, direction, confidence: 'normal', valueGap, growthGap };
}

export type CrossEngineReconciliation = {
  state: 'aligned' | 'review' | 'conflict' | 'unknown';
  /** Valor del motor secundario / valor justo canónico; null sin comparables. */
  ratio: number | null;
  /** (secundario − canónico) / canónico; null sin comparables. */
  gap: number | null;
  confidence: 'normal' | 'low' | null;
};

/**
 * Reconciliación entre motores (auditoría 15-dic-2026, caso UBER): el
 * ponderado del motor TIR (~50) convivía en la ficha con el valor justo
 * canónico DCF (~160) sin puente: dos «valores justos» rivales y el lector
 * no sabía cuál manda. Regla general, sin excepciones por ticker: el
 * canónico (tesis vigente > motor publicable, fair_value_service) es la
 * única cifra oficial de ficha/Inicio/cartera/watchlist/screener; el
 * secundario es una lectura de escenarios a la tasa exigida. Dentro de
 * ±25 % se declara acuerdo; entre 25 % y 2x/0,5x, diferencia a revisar;
 * fuera de [0,5x, 2x] (la misma banda «revisar» de fairValueBand) hay
 * conflicto declarado y confianza baja: nunca se promedian ni se elige
 * en silencio. Sin misma divisa/base por acción no hay comparación.
 */
export const CROSS_ENGINE_ALIGNED_RATIO = { low: 0.8, high: 1.25 } as const;

export function crossEngineReconciliation(input: {
  canonicalValue?: number | null;
  secondaryValue?: number | null;
  sameCurrencyAndBasis?: boolean;
}): CrossEngineReconciliation {
  const { canonicalValue, secondaryValue, sameCurrencyAndBasis } = input;
  if (!finitePositive(canonicalValue) || !finitePositive(secondaryValue) || sameCurrencyAndBasis === false) {
    return { state: 'unknown', ratio: null, gap: null, confidence: null };
  }
  const ratio = secondaryValue / canonicalValue;
  const gap = ratio - 1;
  if (ratio < FAIR_VALUE_REVIEW_RATIO.low || ratio > FAIR_VALUE_REVIEW_RATIO.high) {
    return { state: 'conflict', ratio, gap, confidence: 'low' };
  }
  if (ratio >= CROSS_ENGINE_ALIGNED_RATIO.low && ratio <= CROSS_ENGINE_ALIGNED_RATIO.high) {
    return { state: 'aligned', ratio, gap, confidence: 'normal' };
  }
  return { state: 'review', ratio, gap, confidence: 'normal' };
}
