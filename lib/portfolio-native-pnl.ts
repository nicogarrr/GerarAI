/**
 * G/P en divisa nativa cuando el signo de la G/P en divisa base la contradice
 * (ej. la acción sube en USD pero la G/P en EUR es negativa). Solo usa campos
 * reales del backend (unrealized_pnl_native y cost_basis_native); si falta
 * alguno o las divisas coinciden, devuelve null y no se muestra nada.
 */
export type NativePnl = { amount: number; percent: number | null; currency: string };

export function nativePnlIfContradicts(input: {
  gain: number | null;
  gainKnown: boolean;
  nativeGain: number | null | undefined;
  nativeCost: number | null | undefined;
  nativeCurrency: string;
  baseCurrency: string;
}): NativePnl | null {
  const { gain, gainKnown, nativeGain, nativeCost, nativeCurrency, baseCurrency } = input;
  if (!gainKnown || gain === null || nativeGain == null || !Number.isFinite(nativeGain)) return null;
  if (!nativeCurrency || !baseCurrency || nativeCurrency === baseCurrency) return null;
  // Se compara lo que SE VE: ambos importes se pintan con 2 decimales
  // (formatMoney), así que un 0,004 sale «0,00». Declarar contradicción
  // contra un cero en pantalla es mentir: se redondea a céntimos antes de
  // mirar los signos (y -0 cuenta como 0).
  // Intl redondea el medio ALEJÁNDOSE de cero (-0,005 se pinta «-0,01») y
  // Math.round(-0,5) da -0: con Math.round a secas un -0,005 pintado como
  // «-0,01» se trataría como cero. Se redondea sobre el valor absoluto.
  const shownGain = Math.sign(gain) * Math.round(Math.abs(gain) * 100) / 100;
  const shownNative = Math.sign(nativeGain) * Math.round(Math.abs(nativeGain) * 100) / 100;
  if (shownGain === 0 || shownNative === 0) return null;
  if (shownGain > 0 === shownNative > 0) return null;
  const percent = nativeCost != null && Number.isFinite(nativeCost) && nativeCost > 0 ? (nativeGain / nativeCost) * 100 : null;
  return { amount: nativeGain, percent, currency: nativeCurrency };
}
