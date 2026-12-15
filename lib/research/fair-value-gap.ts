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
