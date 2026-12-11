import { createFormatters, roundForMoneyDisplay } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import type { DcfReconciliationView } from '@/lib/research/valuation-display';

export function DcfReconciliationExplanation({ view, locale }: { view: DcfReconciliationView; locale: Locale }) {
  const t = createTranslator(locale);
  const fmt = createFormatters(locale);
  const money = (value: number) => fmt.formatMoney(value, view.currency);
  const scenario = (entry: { value: number; weight: number }) => `${fmt.formatPercent(entry.weight, { fromRatio: true, digits: 2 })} × ${money(entry.value)}`;
  const gap = view.verifiedBase === null ? null : roundForMoneyDisplay(view.official) - roundForMoneyDisplay(view.verifiedBase);
  return <div className="mt-1 space-y-1 text-xs leading-5 text-gray-400">
    <p>{view.baseRelation === 'same' ? t('research.ficha.dcfReconciliationSame') : gap === 0
      ? t('research.ficha.dcfReconciliationSameDisplayed')
      : gap !== null ? t(gap > 0 ? 'research.ficha.dcfReconciliationAbove' : 'research.ficha.dcfReconciliationBelow', { amount: money(Math.abs(gap)) })
      : t('research.ficha.dcfReconciliationWeighted')}</p>
    {view.weights ? <p>{t('research.ficha.dcfReconciliationBreakdown', { bear: scenario(view.weights.bear), base: scenario(view.weights.base), bull: scenario(view.weights.bull) })}</p> : null}
  </div>;
}
