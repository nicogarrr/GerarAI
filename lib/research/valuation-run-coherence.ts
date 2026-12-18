import type { CanonicalFairValue } from '@/lib/research/fair-value';

/**
 * Una sola corrida por tarjeta (re-test 18-dic-2026): el margen de
 * seguridad de la ficha sale de la lectura canónica (valor justo/base de
 * esa misma corrida, FairValueCard), así que la invalidación que se pinta
 * junto a él tiene que ser la de ESA corrida. Antes la tarjeta mezclaba
 * margen canónico (motor o tesis nueva) con la invalidación guardada en
 * la tesis mostrada, que puede ser de otra versión: dos corridas en la
 * misma caja sin decirlo.
 *
 * Regla general, sin excepciones por empresa:
 * - Sin lectura canónica, margen e invalidación son ambos de la tesis
 *   mostrada: misma corrida.
 * - Con lectura canónica de la tesis, solo es la misma corrida si la
 *   versión coincide con la tesis mostrada.
 * - Con lectura canónica del motor (publicable u orientativo), la
 *   invalidación de la tesis no es de esa corrida: no se pinta en la
 *   tarjeta de decisión (sigue en la sección de la tesis, fechada).
 */
export function invalidationFromSameRun(
  thesisVersion: number | null | undefined,
  canonical: CanonicalFairValue | null | undefined,
): boolean {
  if (!canonical) return true;
  return canonical.source === 'tesis'
    && typeof thesisVersion === 'number'
    && canonical.thesis_version === thesisVersion;
}
