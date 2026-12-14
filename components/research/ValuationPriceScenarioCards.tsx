import { Stat } from '@/components/ui/stat';
import { createFormatters, formatMarketDate } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { readDatedModelPrice, readScenarioMoney } from '@/lib/research/valuation-display';

export function ValuationPriceScenarioCards({ price, trace, locale, guidance = false, priceOnly = false }: {
  price: number | null;
  trace: Record<string, unknown> | null | undefined;
  locale: Locale;
  guidance?: boolean;
  priceOnly?: boolean;
}) {
  const fmt = createFormatters(locale);
  const t = createTranslator(locale);
  const modelPrice = readDatedModelPrice(price, trace);
  const scenarios = readScenarioMoney(trace?.valuation_units);
  const basis = scenarios ? t(scenarios.shareBasis === 'adr' ? 'research.ficha.dcfReconciliationPerAdr' : 'research.ficha.dcfReconciliationPerShare') : null;
  const money = (key: 'bear' | 'base' | 'bull') => scenarios ? fmt.formatMoney(scenarios.values[key], scenarios.currency) : fmt.na;
  return <>
    {!guidance || priceOnly ? <Stat size="sm" data-testid="model-price" label={modelPrice
      ? t('research.ficha.modelPriceAt', { date: formatMarketDate(modelPrice.date, { day: 'numeric', month: 'short', year: 'numeric' }, undefined, locale) })
      : t('research.ficha.modelPriceNoDate')} value={modelPrice ? fmt.formatMoney(modelPrice.value, modelPrice.currency) : fmt.na} /> : null}
    {!priceOnly ? <>
      <Stat size="sm" data-testid="scenario-bear" label={t(guidance ? 'research.ficha.bearGuidance' : 'research.ficha.bear')} hint={basis} value={money('bear')} />
      <Stat size="sm" data-testid="scenario-base" label={t(guidance ? 'research.ficha.baseGuidance' : 'research.ficha.base')} hint={basis} value={money('base')} />
      <Stat size="sm" data-testid="scenario-bull" label={t(guidance ? 'research.ficha.bullGuidance' : 'research.ficha.bull')} hint={basis} value={money('bull')} />
    </> : null}
  </>;
}
