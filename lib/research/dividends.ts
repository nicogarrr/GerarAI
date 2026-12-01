import { cache } from 'react';

import { researchRequest } from '@/lib/research/client';
import type { components } from '@/lib/research/openapi.generated';

export type CompanyDividends = components['schemas']['CompanyDividendsOut'];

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
