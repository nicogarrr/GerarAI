/**
 * Solape entre pares de ETF/fondos a partir del look-through ya calculado.
 *
 * El backend declara, por empresa repetida, qué fondos la traen y con qué
 * peso dentro de cada fondo (`weight_pct`, del fichero oficial del emisor).
 * Una empresa común a dos fondos aparece siempre en esa lista (dos vías),
 * así que el solape del par es la suma, por empresa común, del menor de los
 * dos pesos: la parte de ambos fondos que es literalmente la misma empresa.
 *
 * Es una cota sobre las posiciones incluidas: si un fondo solo declara parte
 * de sus posiciones (cobertura < 100 %), el solape real puede ser mayor,
 * nunca menor. Sin empresas comunes no se inventa un 0 %: el par no aparece.
 */
export type EtfOverlapSource = { fund: string; weight_pct: number };
export type EtfOverlapRow = { ticker: string; sources: EtfOverlapSource[] };
export type EtfFundPairOverlap = {
  fundA: string;
  fundB: string;
  /** Empresas presentes en ambos fondos, en las posiciones incluidas. */
  common: number;
  /** Solape en % del fondo (suma de mínimos), sobre posiciones incluidas. */
  overlapPct: number;
};

export function etfFundPairOverlaps(
  overlaps: readonly EtfOverlapRow[] | null | undefined,
): EtfFundPairOverlap[] {
  const pairs = new Map<string, EtfFundPairOverlap>();
  for (const row of overlaps ?? []) {
    // Un mismo fondo no se cuenta dos veces en la misma empresa: si el
    // payload lo repitiera, manda el peso mayor (lectura prudente).
    const byFund = new Map<string, number>();
    for (const source of row.sources ?? []) {
      const fund = String(source.fund ?? '').trim().toUpperCase();
      const pct = source.weight_pct;
      if (!fund || typeof pct !== 'number' || !Number.isFinite(pct) || pct <= 0 || pct > 100) continue;
      byFund.set(fund, Math.max(pct, byFund.get(fund) ?? 0));
    }
    const funds = [...byFund.keys()].sort();
    for (let i = 0; i < funds.length; i += 1) {
      for (let j = i + 1; j < funds.length; j += 1) {
        const fundA = funds[i];
        const fundB = funds[j];
        const key = `${fundA}|${fundB}`;
        const pair = pairs.get(key) ?? { fundA, fundB, common: 0, overlapPct: 0 };
        pair.common += 1;
        pair.overlapPct += Math.min(byFund.get(fundA) ?? 0, byFund.get(fundB) ?? 0);
        pairs.set(key, pair);
      }
    }
  }
  return [...pairs.values()].sort(
    (a, b) => b.overlapPct - a.overlapPct || a.fundA.localeCompare(b.fundA) || a.fundB.localeCompare(b.fundB),
  );
}
