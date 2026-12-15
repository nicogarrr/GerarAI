/**
 * Reglas puras del panel «¿Por qué esta decisión es defendible?».
 *
 * Viven fuera del componente para poder probarlas sin cargar los diccionarios
 * i18n del servidor y para que el criterio real/inferido sea uno solo.
 */
export type DefensibilityCatalyst = {
    label?: string | null;
    date?: string | null;
    source?: string | null;
    estimated?: boolean | null;
    confirmed?: boolean | null;
};

export type DefensibilityVerdict = 'strong' | 'partial' | 'weak';

const INFERRED_SOURCES = new Set(['sec_filing_cadence', 'financial_facts_filing_cadence', 'earnings_cadence', 'dividend_cadence']);

export function isInferredCatalyst(catalyst: DefensibilityCatalyst): boolean {
    return catalyst.estimated === true || INFERRED_SOURCES.has(String(catalyst.source ?? ''));
}

export function summarizeDefensibility(
    catalysts: DefensibilityCatalyst[],
    valuationPublishable: boolean | null | undefined,
): {
    real: DefensibilityCatalyst[];
    inferred: DefensibilityCatalyst[];
    verdict: DefensibilityVerdict;
} {
    const real = catalysts.filter((item) => !isInferredCatalyst(item));
    const inferred = catalysts.filter(isInferredCatalyst);
    if (valuationPublishable === true && real.length > 0) {
        return { real, inferred, verdict: 'strong' };
    }
    if (valuationPublishable === true) {
        return { real, inferred, verdict: 'partial' };
    }
    return { real, inferred, verdict: 'weak' };
}
