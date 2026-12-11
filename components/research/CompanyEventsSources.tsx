import { refreshCompanySplits } from '@/lib/actions/company-events.actions';
import { CompanyEventsPanel } from '@/components/research/CompanyEventsPanel';
import { LatestIrResults } from '@/components/research/LatestIrResults';
import type { Locale } from '@/lib/i18n/locale';
import type { CompanyEventsHub } from '@/lib/research/company-events';

export function CompanyEventsSources({ ticker, today, locale, hub }: {
    ticker: string; today: string; locale: Locale; hub: CompanyEventsHub;
}) {
    return <>
        <CompanyEventsPanel data={hub} locale={locale} ticker={ticker} refreshSplitsAction={refreshCompanySplits.bind(null, ticker)} />
        <LatestIrResults ticker={ticker} today={today} locale={locale} />
    </>;
}
