// Ruta relativa con extensión .ts: este módulo se importa desde tests con node --test.
// @ts-expect-error TS5097
import { thesisScenarioDisplay, type ValuationBasis } from './listed-share-values.ts';

/**
 * Histórico del valor justo: cómo ha cambiado el valor esperado de la tesis
 * entre versiones PUBLICADAS. Solo versiones publicadas (un borrador no es
 * una cifra que el usuario haya podido usar para decidir) y solo cifras
 * persistidas: una versión sin valor esperado positivo es N/D, nunca se
 * rellena con el valor de otra versión ni se reconstruye en el cliente.
 * La base por acción es la de cada versión (listed_share_values si el
 * backend la persistió); el margen frente al precio de entonces solo se
 * calcula cuando esa base es verificable, igual que en FairValueCard.
 */
export type FairValueHistoryVersion = {
  version: number;
  status: string;
  created_at: string;
  expected_value?: number | string | null;
  bear_value?: number | string | null;
  base_value?: number | string | null;
  bull_value?: number | string | null;
  current_price?: number | string | null;
  valuation_basis?: ValuationBasis;
};

export type FairValueHistoryPoint = {
  version: number;
  createdAt: string;
  /** Valor esperado por acción cotizada; null = N/D en esa versión. */
  value: number | null;
  /** Precio que usó el modelo al generar la versión; null si no consta. */
  price: number | null;
  /** Cambio del valor frente a la versión publicada anterior (fracción). */
  change: number | null;
  /** Margen de entonces: (valor − precio) / valor, misma convención que la tarjeta. */
  margin: number | null;
  /** Sufijo de base (« (por ADR, ×2)», « (base por acción no verificada)») o ''. */
  basisLabel: string;
};

function positive(value: number | string | null | undefined): number | null {
  const parsed = typeof value === 'string' ? Number(value) : value;
  return typeof parsed === 'number' && Number.isFinite(parsed) && parsed > 0 ? parsed : null;
}

/** La base es verificable si hay valores listados o si no hay ratio ADR que convertir. */
function basisVerified(basis: ValuationBasis): boolean {
  if (!basis) return false;
  if (basis.listed_share_values) return true;
  const ratio = basis.adr_ratio;
  return !(typeof ratio === 'number' && Number.isFinite(ratio) && ratio > 0 && ratio !== 1);
}

/**
 * Puntos del histórico, de la versión publicada más reciente a la más
 * antigua. El cambio se mide contra la versión publicada inmediatamente
 * anterior: si esa era N/D, el cambio es N/D (no se salta en silencio a
 * una versión más vieja fingiendo continuidad).
 */
export function buildFairValueHistory(
  versions: FairValueHistoryVersion[],
  locale: 'es' | 'en' = 'es',
): FairValueHistoryPoint[] {
  const published = versions
    .filter((entry) => entry.status === 'published')
    .sort((a, b) => b.version - a.version);
  const points: FairValueHistoryPoint[] = published.map((entry) => {
    const display = thesisScenarioDisplay(
      {
        bear: entry.bear_value ?? null,
        base: entry.base_value ?? null,
        bull: entry.bull_value ?? null,
        expected: entry.expected_value ?? null,
      },
      entry.valuation_basis,
      locale,
    );
    const value = positive(display.values.expected);
    const price = positive(entry.current_price);
    return {
      version: entry.version,
      createdAt: entry.created_at,
      value,
      price,
      change: null,
      // Margen solo dentro de la banda de plausibilidad 0,2x-5x (la misma
      // del potencial en Cartera/Inicio): con un valor publicado a 0,11x el
      // precio el margen salía -809 % y a 27x +96 %, cifras extremas que se
      // leían como señal. El valor y su cambio sí se enseñan (son el dato
      // publicado); el derivado no se publica fuera de banda.
      margin: value !== null && price !== null && basisVerified(entry.valuation_basis)
        && value / price >= 0.2 * (1 - 1e-9) && value / price <= 5 * (1 + 1e-9)
        ? (value - price) / value
        : null,
      basisLabel: display.label,
    };
  });
  for (let index = 0; index < points.length; index += 1) {
    const point = points[index];
    const previous = points[index + 1];
    if (point && previous && point.value !== null && previous.value !== null) {
      point.change = point.value / previous.value - 1;
    }
  }
  return points;
}
