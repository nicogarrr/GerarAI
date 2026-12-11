import { cache } from 'react';

import { researchRequest } from '@/lib/research/client';
import type { components } from '@/lib/research/openapi.generated';

export type CompanyDividends = components['schemas']['CompanyDividendsOut'];
export type CompanyDividendRecord = CompanyDividends['records'][number];

/** Salto brusco entre dos pagos consecutivos del historial (el más reciente). */
export type DividendJump = {
  from: CompanyDividendRecord;
  to: CompanyDividendRecord;
};

/**
 * Salto brusco en el dividendo por acción (ronda A11, datos-coherencia):
 * NVDA pasó de 0,01 US$ (11 mar 2026) a 0,25 US$ (4 jun 2026) sin ningún
 * aviso en la UI, y la rentabilidad bailaba entre 0,41 % y 0,80 % según
 * la fuente. Recorre los pares consecutivos del historial (del más
 * reciente al más antiguo, misma divisa): un cambio de 2x o más, al alza
 * o a la baja, es un salto que hay que declarar, no un dato más de la
 * tabla. `null` = sin salto. No ordena por importe: el historial ya
 * viene cronológico, pero se ordena por fecha ex por si acaso.
 */
export function dividendJumpNotice(
  records: CompanyDividends['records'] | null | undefined,
): DividendJump | null {
  if (!records || records.length < 2) return null;
  const sorted = [...records]
    .filter((record) => Number.isFinite(record.amount) && record.amount > 0 && record.ex_date)
    .sort((a, b) => b.ex_date.localeCompare(a.ex_date));
  for (let i = 0; i + 1 < sorted.length; i += 1) {
    const to = sorted[i];
    const from = sorted[i + 1];
    if (to.currency !== from.currency) continue;
    const ratio = to.amount / from.amount;
    if (ratio >= 2 || ratio <= 0.5) return { from, to };
  }
  return null;
}

/**
 * Historial de dividendos declarados de una empresa para el tenant activo.
 * Solo lo que ya esta ingerido en `dividend_records`; null = la lectura fallo,
 * no "la empresa no paga". Un historial vacio llega con `count: 0`.
 */
export const getCompanyDividends = cache(async (ticker: string): Promise<CompanyDividends | null> => {
  try {
    return await researchRequest<CompanyDividends>(
      `/api/companies/${encodeURIComponent(ticker)}/dividends`,
      { timeoutMs: 14000 },
    );
  } catch {
    return null;
  }
});
