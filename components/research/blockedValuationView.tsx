import type { ReactElement } from 'react';
import BlockedValuation from '@/components/research/BlockedValuation';
import CashBurnVerdict from '@/components/research/CashBurnVerdict';
import type { ResearchValuation } from '@/lib/actions/research.actions';
import type { Locale } from '@/lib/i18n/locale';
import { cashBurnEvidenceFromValuation, isCashBurn } from '@/lib/research/cash-burn';

/**
 * Valoración sin rango publicable: quema de caja es un veredicto con dato
 * reportado; insufficient_data es el hueco de datos. Cualquier otro estado
 * devuelve null y la ficha sigue con su vista normal.
 */
export function blockedValuationView({ valuation, ticker, locale }: { valuation: ResearchValuation; ticker: string; locale: Locale }): ReactElement | null {
  if (isCashBurn(valuation.status)) return <CashBurnVerdict evidence={cashBurnEvidenceFromValuation(valuation)} locale={locale} ticker={ticker} />;
  if (valuation.status === 'insufficient_data') return <BlockedValuation locale={locale} ticker={ticker} valuation={valuation} />;
  return null;
}
