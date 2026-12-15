/**
 * Hueco precio ↔ valor justo: UNA convención canónica, dos lecturas con
 * nombre propio que nunca se mezclan (auditoría 15-dic-2026).
 *
 * El mismo cociente V/P se publicaba con dos fórmulas sin declararlas:
 * NVDA +66,3 % en el screener frente a +196,8 % en recomendaciones. No
 * era un error de cálculo: 66,3 % es el descuento sobre el valor justo
 * y 196,8 % el potencial desde el precio, y ambas cifras salen del
 * mismo V/P ≈ 2,97. Sin la fórmula en la etiqueta se leían como dos
 * cifras distintas con el mismo nombre.
 *
 * Definiciones canónicas (V = valor justo, P = precio comparable):
 * - Margen de seguridad = (V − P) / V. Descuento sobre el valor justo;
 *   acotado por arriba al +100 %. Es la métrica del screener
 *   (`margen_seguridad`, convención backend `discount_to_value_v1`) y
 *   de la tesis/ficha. Su precio es el último cierre persistido y
 *   admite valor orientativo con confianza menor.
 * - Potencial hasta valor justo = (V − P) / P. Subida desde el precio;
 *   sin cota superior. Es la cifra de recomendaciones e Inicio, solo
 *   con valor publicable y vigente; Inicio usa precio en vivo y
 *   recomendaciones el precio a fecha de sesión, así que el mismo
 *   potencial puede diferir unos puntos entre ambas (UBER +167 %
 *   frente a +158,7 %): cada superficie declara su precio y su fecha.
 *
 * Conversión exacta: potencial = margen / (1 − margen);
 * margen = potencial / (1 + potencial). Si un margen y un potencial
 * publicados no reconcilian por esta conversión (AAPL −67,5 % frente a
 * −74 %: cocientes V/P 0,60 frente a 0,26), no son la misma lectura:
 * difieren el valor justo o el precio de entrada (p. ej. orientativo
 * en el screener frente a publicable en recomendaciones) y la
 * confianza de la comparación baja; nunca se promedian ni se elige
 * una en silencio.
 */

export const SAFETY_MARGIN_CONVENTION = 'discount_to_value_v1';
export const SAFETY_MARGIN_FORMULA = '(V - P) / V';
export const UPSIDE_CONVENTION = 'upside_from_price_v1';
export const UPSIDE_FORMULA = '(V - P) / P';

/** Etiquetas canónicas con la fórmula: el nombre solo no basta. */
export const FAIR_VALUE_GAP_LABELS = {
  es: {
    safetyMargin: 'margen de seguridad (descuento sobre valor justo, (V−P)/V)',
    upside: 'potencial hasta valor justo ((V−P)/P)',
  },
  en: {
    safetyMargin: 'margin of safety (discount to fair value, (V−P)/V)',
    upside: 'upside to fair value ((V−P)/P)',
  },
} as const;

const finite = (value: unknown): value is number =>
  typeof value === 'number' && Number.isFinite(value);

/** Potencial (V−P)/P equivalente a un margen (V−P)/V, o null si no es legible. */
export function upsideFromSafetyMargin(margin: number | null | undefined): number | null {
  if (!finite(margin) || margin >= 1) return null;
  return margin / (1 - margin);
}

/** Margen (V−P)/V equivalente a un potencial (V−P)/P, o null si no es legible. */
export function safetyMarginFromUpside(upside: number | null | undefined): number | null {
  if (!finite(upside) || upside <= -1) return null;
  return upside / (1 + upside);
}

/** Cociente V/P implícito en un margen de seguridad (V−P)/V. */
export function ratioFromSafetyMargin(margin: number | null | undefined): number | null {
  if (!finite(margin) || margin >= 1) return null;
  return 1 / (1 - margin);
}

/** Cociente V/P implícito en un potencial (V−P)/P. */
export function ratioFromUpside(upside: number | null | undefined): number | null {
  if (!finite(upside) || upside <= -1) return null;
  return 1 + upside;
}

export type FairValueGapReconciliation = {
  /** true si ambas cifras describen el mismo V/P (salvo redondeo/precio). */
  consistent: boolean;
  /** V/P implícito en el margen publicado, o null si no es legible. */
  marginRatio: number | null;
  /** V/P implícito en el potencial publicado, o null si no es legible. */
  upsideRatio: number | null;
  /** Diferencia relativa entre cocientes (0 = idénticos), o null. */
  ratioGap: number | null;
};

/**
 * Reconcilia un margen y un potencial publicados del mismo ticker.
 * Tolerancia por defecto 5 % relativo de cociente: absorbe redondeo a
 * un decimal y el movimiento del precio entre el cierre del screener
 * y el precio en vivo/de sesión de las otras superficies. Por encima,
 * las entradas (valor justo o precio) son distintas: discrepancia
 * declarada y confianza baja en la comparación, no una cifra única.
 */
export function reconcileFairValueGap(
  margin: number | null | undefined,
  upside: number | null | undefined,
  tolerance = 0.05,
): FairValueGapReconciliation {
  const marginRatio = ratioFromSafetyMargin(margin);
  const upsideRatio = ratioFromUpside(upside);
  if (marginRatio === null || upsideRatio === null) {
    return { consistent: false, marginRatio, upsideRatio, ratioGap: null };
  }
  const ratioGap = Math.abs(marginRatio - upsideRatio) / Math.max(marginRatio, upsideRatio);
  return { consistent: ratioGap <= tolerance, marginRatio, upsideRatio, ratioGap };
}

/**
 * Guarda general de sanidad (espejo de margin_convention.py): un
 * porcentaje derivado del valor justo solo se publica si V/P está en la
 * banda 0,2x-5x. Causa raíz del «-1.546 %»: margen (V-P)/V con V
 * positivo pero diminuto frente a P (denominador casi cero). Fuera de
 * banda, o con valor/precio no positivo, no calculable con motivo en
 * llano; nunca la cifra absurda. General para toda empresa.
 */
export const FAIR_VALUE_RATIO_BAND = { min: 0.2, max: 5 } as const;
export const SAFETY_MARGIN_BAND = { min: -4, max: 0.8 } as const;
export const UPSIDE_BAND = { min: -0.8, max: 4 } as const;

export type PercentSanityReason =
  | 'non_positive_value'
  | 'non_positive_price'
  | 'ratio_out_of_band'
  | 'not_finite';

export const PERCENT_SANITY_REASONS = {
  es: {
    non_positive_value: 'el valor estimado no es positivo, así que el porcentaje no tiene lectura',
    non_positive_price: 'no hay un precio positivo comparable, así que el porcentaje no se puede calcular',
    ratio_out_of_band: 'el valor estimado queda muy lejos del precio (fuera de la banda 0,2x-5x), así que el porcentaje saldría desproporcionado y no se publica como señal',
    not_finite: 'faltan cifras comparables para calcular el porcentaje',
  },
  en: {
    non_positive_value: 'the estimated value is not positive, so the percentage has no reading',
    non_positive_price: 'there is no comparable positive price, so the percentage cannot be calculated',
    ratio_out_of_band: 'the estimated value is far from the price (outside the 0.2x-5x band), so the percentage would be disproportionate and is not published as a signal',
    not_finite: 'comparable figures are missing, so the percentage cannot be calculated',
  },
} as const;

function ratioGuard(
  value: number | null | undefined,
  price: number | null | undefined,
): { ratio: number | null; reason: PercentSanityReason | null } {
  if (!finite(value) || !finite(price)) return { ratio: null, reason: 'not_finite' };
  if (value <= 0) return { ratio: null, reason: 'non_positive_value' };
  if (price <= 0) return { ratio: null, reason: 'non_positive_price' };
  const ratio = value / price;
  if (ratio < FAIR_VALUE_RATIO_BAND.min * (1 - 1e-9) || ratio > FAIR_VALUE_RATIO_BAND.max * (1 + 1e-9)) {
    return { ratio: null, reason: 'ratio_out_of_band' };
  }
  return { ratio, reason: null };
}

/** Margen (V-P)/V publicable o { value: null, reason }: nunca un -1.546 %. */
export function guardedSafetyMargin(
  value: number | null | undefined,
  price: number | null | undefined,
): { value: number | null; reason: PercentSanityReason | null } {
  const { ratio, reason } = ratioGuard(value, price);
  return ratio === null ? { value: null, reason } : { value: 1 - 1 / ratio, reason: null };
}

/** Potencial (V-P)/P publicable o { value: null, reason }: nunca < -100 %. */
export function guardedUpside(
  value: number | null | undefined,
  price: number | null | undefined,
): { value: number | null; reason: PercentSanityReason | null } {
  const { ratio, reason } = ratioGuard(value, price);
  return ratio === null ? { value: null, reason } : { value: ratio - 1, reason: null };
}

/** Margen archivado: publicable solo dentro de [-400 %, +80 %]. */
export function guardedStoredSafetyMargin(
  margin: number | null | undefined,
): { value: number | null; reason: PercentSanityReason | null } {
  if (!finite(margin)) return { value: null, reason: 'not_finite' };
  if (margin < SAFETY_MARGIN_BAND.min * (1 + 1e-9) || margin > SAFETY_MARGIN_BAND.max * (1 + 1e-9)) {
    return { value: null, reason: 'ratio_out_of_band' };
  }
  return { value: margin, reason: null };
}

/** Potencial archivado: publicable solo dentro de [-80 %, +400 %]. */
export function guardedStoredUpside(
  upside: number | null | undefined,
): { value: number | null; reason: PercentSanityReason | null } {
  if (!finite(upside)) return { value: null, reason: 'not_finite' };
  if (upside < UPSIDE_BAND.min * (1 + 1e-9) || upside > UPSIDE_BAND.max * (1 + 1e-9)) {
    return { value: null, reason: 'ratio_out_of_band' };
  }
  return { value: upside, reason: null };
}
