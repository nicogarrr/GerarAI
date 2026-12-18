import type { TranslateFn } from '@/lib/i18n/translate';

/**
 * Motivo honesto de la ausencia de MWRR/XIRR, compartido por Inicio,
 * Cartera (titular) e Historial (tearsheet): la misma cifra titular no
 * puede llevar tres explicaciones distintas ni un «—» mudo en una
 * pantalla y el motivo en otra. El backend declara `reason`/`days` en
 * el tearsheet; aquí solo se traduce, nunca se inventa una causa.
 */
const REASON_KEYS: Record<string, Parameters<TranslateFn>[0]> = {
    sin_tramo_continuo: 'portfolio.tearsheetExtra.performanceReasons.noContinuousStretch',
    sin_foto_base: 'portfolio.tearsheetExtra.performanceReasons.noBaseSnapshot',
    tramo_sin_duracion: 'portfolio.tearsheetExtra.performanceReasons.noDuration',
    divisa_base_cambiante: 'portfolio.tearsheetExtra.performanceReasons.currencyChanged',
    flujos_ambiguos: 'portfolio.tearsheetExtra.performanceReasons.ambiguousFlows',
    flujo_desconocido: 'portfolio.tearsheetExtra.performanceReasons.unknownFlow',
    foto_incompleta: 'portfolio.tearsheetExtra.performanceReasons.incompleteSnapshot',
    caja_antigua: 'portfolio.tearsheetExtra.performanceReasons.staleCash',
    posiciones_sin_valorar: 'portfolio.tearsheetExtra.performanceReasons.unvaluedPositions',
    nav_inicial_no_positivo: 'portfolio.tearsheetExtra.performanceReasons.nonPositiveStart',
    xirr_varias_raices: 'portfolio.tearsheetExtra.performanceReasons.multipleRoots',
    xirr_raiz_no_verificable: 'portfolio.tearsheetExtra.performanceReasons.unverifiedRoots',
    xirr_sin_raiz: 'portfolio.tearsheetExtra.performanceReasons.noRoot',
    // Motivos que el motor ya emitía y caían al genérico «faltan fotos»:
    // cada uno dice qué hay que corregir para poder calcularlo.
    retornos_desalineados: 'portfolio.tearsheetExtra.performanceReasons.misalignedReturns',
    retorno_no_finito: 'portfolio.tearsheetExtra.performanceReasons.nonFiniteReturn',
    fechas_no_crecientes: 'portfolio.tearsheetExtra.performanceReasons.nonIncreasingDates',
    flujo_no_finito: 'portfolio.tearsheetExtra.performanceReasons.nonFiniteFlow',
};

/** Fragmento del motivo («no hay un tramo continuo…»), sin etiqueta. */
export function headlineReturnReasonText(
    t: TranslateFn,
    reason: string | null | undefined,
    days: number | null | undefined,
): string {
    if (reason === 'tramo_corto_sin_anualizar' && days !== null && days !== undefined) {
        return t('portfolio.tearsheetExtra.performanceShort', { days });
    }
    return t((reason && REASON_KEYS[reason]) || 'portfolio.tearsheetExtra.performanceReasons.unavailable');
}

/** Línea compacta completa: «MWRR/XIRR no calculable todavía: {motivo}». */
export function headlineReturnUnavailableText(
    t: TranslateFn,
    reason: string | null | undefined,
    days: number | null | undefined,
): string {
    return t('portfolio.tearsheetExtra.performanceMissing', {
        labels: t('portfolio.tearsheetExtra.mwrrLabel'),
        reason: headlineReturnReasonText(t, reason, days),
    });
}
