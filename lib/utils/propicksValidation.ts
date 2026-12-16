// @ts-expect-error TS5097: la extensión .ts explícita la exige node --experimental-strip-types.
import { createTranslator } from '../i18n/translate.ts';

const t = createTranslator('es');

/**
 * Validadores ProPicks: anti-datos-futuros y anti-alucinación.
 *
 * Módulo puro (sin I/O): puede ejecutarse tanto en el servidor como en el
 * test `scripts/propicks-guard.test.ts` con node --experimental-strip-types.
 * Los textos de diagnóstico viven en los diccionarios i18n (ratchet de copy).
 *
 * Reglas:
 *  - R1 (as_of): todo pick declara `asOf` (ISO) <= ahora. Ningún cálculo puede
 *    usar datos con timestamp posterior al corte.
 *  - R2 (trazabilidad): cada motivo de confianza referencia `metric`, esa clave
 *    existe en `facts` y el valor coincide (tolerancia numérica). Además el texto
 *    del motivo contiene el valor, para que lo mostrado sea verificable.
 *  - R3 (números mostrados): currentPrice/targetPrice/upsidePotential son
 *    coherentes con `facts` (upside = (target-price)/price*100 ± 0.5).
 *  - R4 (score): el score general reproduce la fórmula documentada en
 *    SCORING_WEIGHTS con tolerancia ±1 (redondeo). CRITERIO ÚNICO de datos
 *    ausentes (mismo que el embudo backend): la categoría sin datos NO vale
 *    50 neutro; se excluye y los pesos se renormalizan sobre las categorías
 *    con datos, declarando la cobertura. Por debajo del mínimo de cobertura
 *    el score no es comparable y debe declararse insuficiente en facts.
 *  - R5 (overlays): cada overlay externo vuelca su valor en `facts` como
 *    `ov_<metric>` (mismo valor ±0.51) y su `detail` contiene el valor,
 *    para que lo mostrado sea verificable.
 */

/** Pesos canónicos del scoring general. Debe coincidir con SCORING_WEIGHTS. */
export const PROPICKS_SCORING_WEIGHTS = {
    value: 0.15,
    growth: 0.20,
    profitability: 0.25,
    cashFlow: 0.15,
    momentum: 0.10,
    debtLiquidity: 0.15,
} as const;

export type ScoreCategoryKey = keyof typeof PROPICKS_SCORING_WEIGHTS;

/**
 * Cobertura mínima (fracción del peso total con datos) para que un score
 * renormalizado sea comparable con uno de cobertura completa. Mismo umbral
 * que el embudo backend (MIN_SCORE_COVERAGE_RATIO en
 * propicks_funnel_service.py): por debajo, el score se declara insuficiente
 * y no sostiene confianza ni ranking comparable.
 */
export const MIN_SCORE_COVERAGE_RATIO = 0.6;

/**
 * Flags en `facts` que marcan una categoría sin datos (espejo de
 * NEUTRAL_FACT_FLAGS en lib/propicks/category-display.ts; el guard
 * propicks-category-neutral-copy-guard exige que coincidan). La categoría
 * marcada se muestra n/d y queda FUERA del score general: su 50 interno es
 * solo un placeholder de forma, nunca un dato ni un neutro que puntúe.
 */
export const SCORE_NEUTRAL_FACT_FLAGS: Record<ScoreCategoryKey, string[]> = {
    value: ['valoracion_neutral_sin_datos'],
    growth: ['crecimiento_neutral_sin_datos'],
    profitability: ['moat_neutral_sin_datos'],
    cashFlow: ['fcf_neutral_sin_datos'],
    momentum: ['momentum_neutral_sin_datos'],
    debtLiquidity: ['deuda_neutral_sin_datos', 'deuda_neutral_banco'],
};

/** Categorías sin datos según los flags declarados en facts. */
export function missingScoreCategories(
    facts: Record<string, number | string>,
): ScoreCategoryKey[] {
    return (Object.keys(PROPICKS_SCORING_WEIGHTS) as ScoreCategoryKey[])
        .filter((key) => SCORE_NEUTRAL_FACT_FLAGS[key].some((flag) => facts[flag] === 'si'));
}

export interface RenormalizedScore {
    /** Score 0-100 renormalizado; 0 si ninguna categoría tiene datos. */
    score: number;
    /** Fracción del peso total cubierta por categorías con datos (0-1). */
    coveredWeight: number;
    /** coveredWeight >= MIN_SCORE_COVERAGE_RATIO. */
    sufficient: boolean;
    presentCategories: ScoreCategoryKey[];
    missingCategories: ScoreCategoryKey[];
}

/**
 * Score general con el criterio único: renormalizar los pesos sobre las
 * categorías con datos (nunca imputar 50 a la ausente, que premiaría a una
 * empresa floja y castigaría a una buena según el resto, inventando un dato).
 */
export function renormalizedCategoryScore(
    categoryScores: Record<ScoreCategoryKey, number>,
    missingCategories: readonly ScoreCategoryKey[],
): RenormalizedScore {
    const missing = new Set(missingCategories);
    const keys = Object.keys(PROPICKS_SCORING_WEIGHTS) as ScoreCategoryKey[];
    const presentCategories = keys.filter((key) => !missing.has(key));
    const coveredWeight = presentCategories
        .reduce((sum, key) => sum + PROPICKS_SCORING_WEIGHTS[key], 0);
    const weighted = presentCategories
        .reduce((sum, key) => sum + categoryScores[key] * PROPICKS_SCORING_WEIGHTS[key], 0);
    return {
        score: coveredWeight > 0 ? Math.round(weighted / coveredWeight) : 0,
        coveredWeight: Math.round(coveredWeight * 1000) / 1000,
        sufficient: coveredWeight >= MIN_SCORE_COVERAGE_RATIO,
        presentCategories,
        missingCategories: keys.filter((key) => missing.has(key)),
    };
}

export interface ConfidenceReasonLike {
    text: string;
    metric: string;
    value: number | string;
}

/** Overlay externo mínimo validable (estructural: admite campos extra del módulo de señales). */
export interface OverlayLike {
    metric: string;
    value: number | string;
    /** Debe contener el valor (R5). Opcional en el tipo para tolerar shapes externos; la regla lo exige. */
    detail?: string;
}

export interface PickLike {
    symbol: string;
    asOf: string;
    facts: Record<string, number | string>;
    confidenceReasons: ConfidenceReasonLike[];
    currentPrice?: number;
    targetPrice?: number;
    upsidePotential?: number;
    score: number;
    categoryScores: Record<string, number>;
    overlays?: OverlayLike[];
}

export interface PickIssue {
    symbol: string;
    rule: 'R1-as_of' | 'R2-trazabilidad' | 'R3-numeros' | 'R4-score' | 'R5-overlays';
    message: string;
}

const SKEW_MS = 5 * 60 * 1000; // tolerancia de reloj

/**
 * Formas en texto aceptadas del valor de un motivo: la cruda («50.2») y la
 * es-ES («50,2», también con separador de miles). La UI enseña las cifras en
 * formato español; R2 exige que el valor siga siendo visible y verificable.
 */
export function valueTextVariants(value: number | string): string[] {
    const raw = String(value);
    if (typeof value !== 'number' || !Number.isFinite(value)) return [raw];
    const es = new Intl.NumberFormat('es-ES', { maximumFractionDigits: 2 }).format(value);
    return es === raw ? [raw] : [raw, es];
}

function sameValue(fact: number | string, value: number | string): boolean {
    if (typeof fact === 'string' || typeof value === 'string') {
        return String(fact) === String(value);
    }
    return Math.abs(fact - value) <= 0.51;
}

/** R1: el corte temporal es válido y no está en el futuro. */
export function validateNoFutureData(pick: PickLike, now: Date = new Date()): PickIssue[] {
    const issues: PickIssue[] = [];
    if (!pick.asOf) {
        issues.push({ symbol: pick.symbol, rule: 'R1-as_of', message: t('propicks.validation.missingAsOf') });
        return issues;
    }
    const asOf = new Date(pick.asOf);
    if (Number.isNaN(asOf.getTime())) {
        issues.push({ symbol: pick.symbol, rule: 'R1-as_of', message: t('propicks.validation.invalidAsOf', { asOf: pick.asOf }) });
        return issues;
    }
    if (asOf.getTime() > now.getTime() + SKEW_MS) {
        issues.push({
            symbol: pick.symbol,
            rule: 'R1-as_of',
            message: t('propicks.validation.futureAsOf', { asOf: pick.asOf }),
        });
    }
    return issues;
}

/** R2: cada motivo de confianza es trazable a facts. */
export function validateReasonsTraceable(pick: PickLike): PickIssue[] {
    const issues: PickIssue[] = [];
    if (!Array.isArray(pick.confidenceReasons) || pick.confidenceReasons.length < 2) {
        issues.push({
            symbol: pick.symbol,
            rule: 'R2-trazabilidad',
            message: t('propicks.validation.minReasons'),
        });
        return issues;
    }
    for (const reason of pick.confidenceReasons) {
        if (!(reason.metric in pick.facts)) {
            issues.push({
                symbol: pick.symbol,
                rule: 'R2-trazabilidad',
                message: t('propicks.validation.reasonMetricMissing', { text: reason.text, metric: reason.metric }),
            });
            continue;
        }
        if (!sameValue(pick.facts[reason.metric], reason.value)) {
            issues.push({
                symbol: pick.symbol,
                rule: 'R2-trazabilidad',
                message: t('propicks.validation.reasonValueMismatch', { text: reason.text, value: reason.value, metric: reason.metric, factValue: String(pick.facts[reason.metric]) }),
            });
        }
        if (!valueTextVariants(reason.value).some((variant) => reason.text.includes(variant))) {
            issues.push({
                symbol: pick.symbol,
                rule: 'R2-trazabilidad',
                message: t('propicks.validation.reasonValueHidden', { text: reason.text, value: reason.value }),
            });
        }
    }
    return issues;
}

/** R3: los números mostrados derivan de facts/quotes. */
export function validateNumbersTraceable(pick: PickLike): PickIssue[] {
    const issues: PickIssue[] = [];
    const price = pick.facts['price'];
    if (pick.currentPrice !== undefined && pick.currentPrice > 0) {
        if (typeof price !== 'number' || Math.abs(pick.currentPrice - price) > Math.max(0.5, price * 0.02)) {
            issues.push({
                symbol: pick.symbol,
                rule: 'R3-numeros',
                message: t('propicks.validation.priceMismatch', { currentPrice: pick.currentPrice, price }),
            });
        }
    }
    const target = pick.facts['targetMean'];
    if (pick.targetPrice !== undefined && pick.targetPrice > 0) {
        if (typeof target !== 'number' || Math.abs(pick.targetPrice - target) > Math.max(0.5, target * 0.02)) {
            issues.push({
                symbol: pick.symbol,
                rule: 'R3-numeros',
                message: t('propicks.validation.targetMismatch', { targetPrice: pick.targetPrice, target }),
            });
        }
    }
    if (
        pick.upsidePotential !== undefined &&
        pick.currentPrice !== undefined && pick.currentPrice > 0 &&
        pick.targetPrice !== undefined && pick.targetPrice > 0
    ) {
        const expected = ((pick.targetPrice - pick.currentPrice) / pick.currentPrice) * 100;
        if (Math.abs(pick.upsidePotential - expected) > 0.5) {
            issues.push({
                symbol: pick.symbol,
                rule: 'R3-numeros',
                message: `upsidePotential (${pick.upsidePotential}) ≠ calculado (${expected.toFixed(2)})`,
            });
        }
    }
    return issues;
}

/**
 * R4: el score reproduce la fórmula documentada (pesos canónicos, ±1 por
 * redondeo) renormalizada sobre las categorías con datos: las marcadas sin
 * datos en facts no entran (su 50 placeholder no puntúa). Con cobertura por
 * debajo del mínimo, la insuficiencia debe venir declarada en facts.
 */
export function validateScoreFormula(pick: PickLike): PickIssue[] {
    const c = pick.categoryScores;
    const keys = Object.keys(PROPICKS_SCORING_WEIGHTS) as ScoreCategoryKey[];
    for (const key of keys) {
        if (typeof c[key] !== 'number' || !Number.isFinite(c[key])) {
            return [{ symbol: pick.symbol, rule: 'R4-score', message: t('propicks.validation.categoryNotNumeric', { key }) }];
        }
    }
    const result = renormalizedCategoryScore(
        c as Record<ScoreCategoryKey, number>,
        missingScoreCategories(pick.facts),
    );
    const issues: PickIssue[] = [];
    if (Math.abs(pick.score - result.score) > 1) {
        issues.push({
            symbol: pick.symbol,
            rule: 'R4-score',
            message: t('propicks.validation.scoreMismatch', { score: pick.score, expected: result.score, coverage: result.coveredWeight }),
        });
    }
    if (!result.sufficient && pick.facts['cobertura_score_insuficiente'] !== 'si') {
        issues.push({
            symbol: pick.symbol,
            rule: 'R4-score',
            message: t('propicks.validation.coverageBelowMin', { coverage: result.coveredWeight, min: MIN_SCORE_COVERAGE_RATIO }),
        });
    }
    return issues;
}

/** R5: cada overlay externo vuelca su valor en facts (clave `ov_<metric>`, sin duplicar el prefijo si la métrica ya lo trae) y lo muestra en `detail`. */
export function validateOverlays(pick: PickLike): PickIssue[] {
    const issues: PickIssue[] = [];
    for (const overlay of pick.overlays ?? []) {
        if (!overlay || typeof overlay.metric !== 'string' || overlay.metric.length === 0) {
            issues.push({
                symbol: pick.symbol,
                rule: 'R5-overlays',
                message: t('propicks.validation.overlayNoMetric'),
            });
            continue;
        }
        // Misma normalización que overlayFactsKey en proPicks.actions.ts.
        const key = overlay.metric.startsWith('ov_') ? overlay.metric : `ov_${overlay.metric}`;
        if (!(key in pick.facts)) {
            issues.push({
                symbol: pick.symbol,
                rule: 'R5-overlays',
                message: t('propicks.validation.overlayFactMissing', { metric: overlay.metric, key, value: String(overlay.value) }),
            });
        } else if (!sameValue(pick.facts[key], overlay.value)) {
            issues.push({
                symbol: pick.symbol,
                rule: 'R5-overlays',
                message: t('propicks.validation.overlayValueMismatch', { metric: overlay.metric, value: String(overlay.value), key, factValue: String(pick.facts[key]) }),
            });
        }
        if (typeof overlay.detail !== 'string' || !overlay.detail.includes(String(overlay.value))) {
            issues.push({
                symbol: pick.symbol,
                rule: 'R5-overlays',
                message: t('propicks.validation.overlayDetailHidden', { metric: overlay.metric, value: String(overlay.value) }),
            });
        }
    }
    return issues;
}

/** Ejecuta las 5 reglas sobre una lista de picks. Vacío = todo válido. */
export function validatePicks(picks: PickLike[], now: Date = new Date()): PickIssue[] {
    return picks.flatMap((pick) => [
        ...validateNoFutureData(pick, now),
        ...validateReasonsTraceable(pick),
        ...validateNumbersTraceable(pick),
        ...validateScoreFormula(pick),
        ...validateOverlays(pick),
    ]);
}
