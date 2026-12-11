/**
 * Veredicto de valoración en una frase: precio contra valor estimado.
 *
 * Solo PRESENTACIÓN: no cambia la metodología. El valor estimado es el
 * valor justo canónico (tesis publicada > motor publicable > tesis antigua >
 * motor orientativo, `lib/research/fair-value.ts`); el precio es el último
 * precio en vivo de la ficha. La distancia es (V − P) / P en tanto por uno:
 * cuánto le falta (o le sobra) al precio para llegar al valor estimado.
 *
 * Umbrales ±15 %: el mismo corte de «upside ≥ 15 %» que el motor de
 * recomendaciones usa para «estudiar» (docs/recomendaciones-motor.md). No es
 * una recomendación de compra/venta: «barata» solo dice que el precio está
 * por debajo del valor estimado por el modelo propio, y el banner lo aclara
 * junto al aviso de que esto es investigación, no asesoramiento financiero.
 */
export type ValuationVerdictKind = 'barata' | 'razonable' | 'cara' | 'sin_datos';

/** Upside (V − P) / P a partir del cual el precio se lee «barata». */
export const VALUATION_VERDICT_CHEAP_UPSIDE = 0.15;
/** Upside (V − P) / P por debajo del cual el precio se lee «cara». */
export const VALUATION_VERDICT_EXPENSIVE_UPSIDE = -0.15;

export type ValuationVerdict = {
  kind: ValuationVerdictKind;
  /** (V − P) / P en tanto por uno; null sin precio válido o sin valor. */
  upside: number | null;
};

export function valuationVerdict({
  price,
  fairValue,
}: {
  price: number | null | undefined;
  fairValue: number | null | undefined;
}): ValuationVerdict {
  if (typeof price !== 'number' || !Number.isFinite(price) || price <= 0) {
    return { kind: 'sin_datos', upside: null };
  }
  if (typeof fairValue !== 'number' || !Number.isFinite(fairValue) || fairValue <= 0) {
    return { kind: 'sin_datos', upside: null };
  }
  const upside = (fairValue - price) / price;
  if (upside >= VALUATION_VERDICT_CHEAP_UPSIDE) return { kind: 'barata', upside };
  if (upside <= VALUATION_VERDICT_EXPENSIVE_UPSIDE) return { kind: 'cara', upside };
  return { kind: 'razonable', upside };
}
