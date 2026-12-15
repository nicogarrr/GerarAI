// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { formatCompanyName, naFor } from './format.ts';
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { DEFAULT_LOCALE, type Locale } from './i18n/locale.ts';

/**
 * Nombre de empresa siempre visible junto al ticker (auditoría 15-dic-2026:
 * filas con solo el ticker, sin saber qué empresa es).
 *
 * - Nombre real: formateado legible («COCA-COLA CO» → «Coca-Cola Co»).
 * - Sin nombre, o nombre = el propio ticker (el proveedor no lo declaró):
 *   N/D explícito, nunca el ticker repetido como si fuera el nombre ni un
 *   hueco vacío que parece un fallo de carga.
 */
export function companyDisplayName(
  name: string | null | undefined,
  symbol: string | null | undefined,
  locale: Locale = DEFAULT_LOCALE,
): string {
  const raw = (name ?? '').trim();
  if (!raw) return naFor(locale);
  if (symbol && raw.toUpperCase() === symbol.trim().toUpperCase()) return naFor(locale);
  return formatCompanyName(raw, locale);
}
