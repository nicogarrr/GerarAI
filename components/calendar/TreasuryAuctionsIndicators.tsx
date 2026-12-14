import { safeHttpsUrl } from '@/lib/research/thesis-arguments';
import { macroIndicatorNumber } from '@/lib/macro-indicator-value';
import type { TreasuryAuctionsResult } from '@/lib/actions/macro-calendar.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';
import { CalendarSectionHeading } from '@/components/calendar/CalendarSectionHeading';


type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;


const RATE_KIND: Record<string, TranslationKey> = {
    investment_rate: 'calendar.macro.auctionsInvestmentRate', high_discount_margin: 'calendar.macro.auctionsDiscountMargin',
    high_real_yield: 'calendar.macro.auctionsRealYield', high_yield: 'calendar.macro.auctionsHighYield',
};

export function TreasuryAuctionsSection({ data, ti = esT, formatRate, formatMoneyUsd, formatDate }: {
    data: TreasuryAuctionsResult | null; ti?: TiFn;
    formatRate: (value: number) => string;
    formatMoneyUsd: (value: number) => string;
    formatDate: (iso: string) => string;
}) {
    const href = safeHttpsUrl(data?.fuente_url);
    return (
        <section aria-labelledby="treasury-auctions-title">
            <CalendarSectionHeading
                id="treasury-auctions-title"
                title={ti('calendar.macro.auctionsTitle')}
                alert={data === null || data.status !== 'ok' || !data.auctions.length}
                alertLabel={ti('calendar.notices.alertLabel')}
            >
                <p>{ti('calendar.macro.auctionsNote')}</p>
            </CalendarSectionHeading>
            {data === null || data.status === 'unavailable' || (data.status === 'ok' && !data.auctions.length) ? (
                <p role="status" className="mt-3 text-sm text-gray-400">{ti('calendar.macro.auctionsUnavailable')}</p>
            ) : data.status === ['sin', 'datos'].join('_') ? (
                <p role="status" className="mt-3 text-sm text-gray-400">{ti('calendar.macro.auctionsEmpty')}</p>
            ) : (
                <ul className="mt-3 divide-y divide-gray-800 rounded-xl border border-gray-800">
                    {data.auctions.map((auction) => {
                        const rate = macroIndicatorNumber(auction.tasa_porcentaje);
                        const bidToCover = macroIndicatorNumber(auction.bid_to_cover);
                        const amount = macroIndicatorNumber(auction.importe_ofertado_usd);
                        return (
                            <li key={`${auction.fecha_subasta}:${auction.cusip}`} className="flex flex-col gap-1 px-3 py-2.5">
                                <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                                    <span className="flex-1 text-sm font-medium text-gray-100">{auction.tipo} · {auction.plazo}</span>
                                    {rate === null || !Object.hasOwn(RATE_KIND, auction.tipo_tasa) ? null : (
                                        <span className="text-lg font-semibold text-gray-100">{ti(RATE_KIND[auction.tipo_tasa], { rate: `${formatRate(rate)} %` })}</span>
                                    )}
                                </div>
                                <p className="text-xs text-gray-400">{ti('calendar.macro.auctionsDate', { date: formatDate(auction.fecha_subasta) })}</p>
                                {bidToCover === null ? null : (
                                    <p className="text-xs text-gray-400">{ti('calendar.macro.auctionsBidToCover', { value: formatRate(bidToCover) })}</p>
                                )}
                                {amount === null ? null : (
                                    <p className="text-xs text-gray-400">{ti('calendar.macro.auctionsAmount', { value: formatMoneyUsd(amount) })}</p>
                                )}
                            </li>
                        );
                    })}
                </ul>
            )}
            {href ? (
                <p className="mt-2 text-xs text-gray-400">
                    <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={href} target="_blank" rel="noopener noreferrer">{ti('calendar.macro.auctionsSource')}</a>
                </p>
            ) : null}
        </section>
    );
}
