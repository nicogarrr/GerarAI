import type { PortfolioHolding } from '@/lib/actions/portfolio.actions';
// @ts-expect-error TS5097
import { createTranslator } from '../i18n/translate.ts';

// Qué mostrar de una posición en Inicio. El valor convertido y el coste son
// disponibilidades distintas: sin base de coste no hay rentabilidad (N/D), pero
// el valor sigue siendo válido si su conversión existe.
export type HoldingDisplayInput = {
    cost: number | null;
    value: number | null;
    /** Si viaja y es null no hay G/P que pintar aunque haya coste. */
    gainPercent?: number | null;
    valueMissing: boolean;
    fxMissing: boolean;
    quoteMissing?: boolean;
    /** `last_sell`: sin cotización, la G/P estimada desde una venta ejecutada
     *  es la misma que pinta Cartera/ficha/informe (A22). */
    pnlBasis?: 'last_sell' | null;
    /** Valoración en suspensión: el `value` que viaja es el último guardado,
     *  no una cotización vigente; nunca se muestra como valor (A21). */
    valuationHold?: { reason: string; effectiveDate: string | null } | null;
    /** Coste en revisión: la G/P por posición es N/D (como en Cartera). */
    costReviewMessage?: string | null;
};

export type HoldingDisplayMode = 'gain' | 'value' | 'na';

export function holdingDisplayMode(h: HoldingDisplayInput): HoldingDisplayMode {
    // En suspensión no hay precio vigente: Cartera pinta la etiqueta de
    // suspensión y excluye la posición del total; Inicio mostraba el valor
    // guardado (rancio) con su peso sobre un total que ya la excluía (A21).
    if (h.valuationHold) return 'na';
    const estimatedFromSale = h.quoteMissing === true && h.pnlBasis === 'last_sell';
    // gainPercent no finito (NaN/Infinity de un cálculo roto) no es G/P:
    // Inicio lo pintaba como rentabilidad en vez de caer al valor/N/D,
    // mientras Cartera (holdingGainKnown) sí exige Number.isFinite.
    if (h.cost !== null && Number.isFinite(h.cost) && h.cost > 0 && h.gainPercent !== null && (h.gainPercent === undefined || Number.isFinite(h.gainPercent)) && !h.valueMissing && !h.fxMissing && (!h.quoteMissing || estimatedFromSale) && !h.costReviewMessage) return 'gain';
    // Una posición corta puede estar valorada con un importe firmado negativo.
    if (!h.valueMissing && h.value !== null && Number.isFinite(h.value) && h.value !== 0) return 'value';
    return 'na';
}

/**
 * G/P mostrable: la MISMA regla que pinta la fila (sin coste, sin cotización o
 * sin conversión la G/P es N/D). `gainPercent` es null sin coste, así que una
 * posición con G/P N/D no se ordena como 0 %
 * en medio de las reales en «Mejor/Peor rentabilidad».
 */
export function holdingGainKnown(h: PortfolioHolding): boolean {
  // Sin cotización posterior, una venta ejecutada sí es una marca observable:
  // la G/P se muestra como estimación, no como N/D. Una compra sola sigue
  // siendo desconocida (daría un 0 falso).
  const estimatedFromSale = h.quoteMissing === true && h.pnlBasis === 'last_sell';
  // Coste en revisión o valoración en suspensión: G/P N/D aunque el backend
  // traiga coste/ganancia (average_cost presente con estado no-ok). Inicio
  // (holdingDisplayMode) y los totales ya la excluían; la fila la pintaba
  // en verde/rojo como verificada, cifra distinta en la misma cartera.
  return !h.costReviewMessage && !h.valuationHold && !h.valueMissing && !h.fxMissing && (!h.quoteMissing || estimatedFromSale) && h.cost !== null && h.cost > 0 && h.gain !== null && Number.isFinite(h.gain) && h.gainPercent !== null && Number.isFinite(h.gainPercent);
}

/** Texto visible de una valoración en suspensión: motivo y fecha, nunca un 0 como cotización. */
export function valuationHoldLabel(hold: { reason: string; effectiveDate: string | null }, locale: 'es' | 'en' = 'es'): string {
    const t = createTranslator(locale);
    const parts = hold.effectiveDate ? hold.effectiveDate.split('-') : null;
    const date = parts ? (locale === 'en' ? `${parts[1]}/${parts[2]}/${parts[0]}` : [...parts].reverse().join('/')) : null;
    return date ? t('portfolio.valuationHold.withDate', { date }) : t('portfolio.valuationHold.noDate');
}
