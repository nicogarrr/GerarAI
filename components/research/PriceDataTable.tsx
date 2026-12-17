import { useId, useState, type ReactNode } from 'react';
import { useFormat, useT } from '@/lib/i18n/client';
import type { CompanyChartBar } from '@/lib/actions/company-chart.actions';
import { hasOHLC } from '@/lib/market/technical';

const PAGE_SIZE = 30;

type Observations = { bars: CompanyChartBar[]; currency: string; hourly: boolean };

// Keep the canvas optional: render no rows until requested, then one page even for Máx.
export function PriceDataTable({ children, ...data }: Observations & { children: ReactNode }) {
    const t = useT();
    const id = useId();
    const [expanded, setExpanded] = useState(false);
    return <>
        <div className="mt-1 flex flex-wrap items-center justify-between gap-x-3">
            <p className="text-xs text-gray-400">{children}</p>
            <button type="button" aria-expanded={expanded} aria-controls={id} onClick={() => setExpanded(!expanded)}
                className="min-h-11 rounded px-1 text-xs font-medium text-teal-300 underline underline-offset-4 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-teal-300">
                {t(expanded ? 'research.chart.hideTable' : 'research.chart.viewTable')}
            </button>
        </div>
        <div id={id} hidden={!expanded}>{expanded ? <ObservationPage {...data} /> : null}</div>
    </>;
}

function ObservationPage({ bars, currency, hourly }: Observations) {
    const t = useT();
    const { formatMarketDate, formatNumber } = useFormat();
    const [page, setPage] = useState(0);
    const end = bars.length - page * PAGE_SIZE;
    const rows = bars.slice(Math.max(0, end - PAGE_SIZE), end).reverse();
    const title = t('research.chart.observedTable', { currency });
    const na = t('common.na');
    const showOHLC = bars.some(hasOHLC);
    // Máx. 4 decimales como formatPrice: con 8, un cierre salía
    // «123,12345678» en crudo en la tabla de observaciones.
    const price = (value: number | null | undefined) => formatNumber(value, {
        minimumFractionDigits: 2, maximumFractionDigits: 4,
        ...(value && Math.abs(value) < 0.01 ? { maximumSignificantDigits: 6 } : {}),
    });
    function time(bar: CompanyChartBar, short = false) {
        const utc = hourly && bar.timestamp != null ? new Date(bar.timestamp * 1000).toISOString() : null;
        return { dateTime: utc ?? bar.date, label: formatMarketDate(bar.date, short ? { year: '2-digit', month: '2-digit', day: '2-digit' } : undefined) + (utc ? ' ' + utc.slice(11, 16) : '') };
    }
    return <>
        {bars.length > PAGE_SIZE && (
            <select className="my-1 min-h-11 max-w-full rounded-lg border border-gray-700 bg-surface-1 px-2 text-base text-gray-200 sm:text-sm"
                aria-label={t('research.chart.tableRange')} value={page} onChange={(e) => setPage(Number(e.target.value))}>
                {Array.from({ length: Math.ceil(bars.length / PAGE_SIZE) }, (_, index) => {
                    const last = bars.length - index * PAGE_SIZE - 1;
                    const first = Math.max(0, last + 1 - PAGE_SIZE);
                    return <option key={index} value={index}>{time(bars[first], true).label} – {time(bars[last], true).label}</option>;
                })}
            </select>
        )}
        <p className="mb-2 mt-1 text-xs text-gray-400">{title} {t('research.chart.tableCoverage')}</p>
        <div key={page} role="region" aria-label={title} tabIndex={0}
            className="max-h-64 overflow-auto rounded-lg border border-gray-800 focus-visible:ring-2 focus-visible:ring-teal-300">
            <table className="w-full whitespace-nowrap text-right text-xs tabular-nums text-gray-200 [&_td]:px-2 [&_th]:p-2">
                <caption className="sr-only">{title}</caption>
                <thead className="sticky top-0 z-10 bg-surface-1 text-gray-300">
                    <tr>
                        <th scope="col" className="sticky left-0 bg-surface-1 text-left">{t('common.labels.date')}{hourly ? ' (UTC)' : ''}</th>
                        <th scope="col">{t('research.chart.price')} ({currency})</th>
                        <th scope="col">{t('research.chart.tableVolume')}</th>
                        {showOHLC ? <>
                            <th scope="col">{t('research.headerQuote.open')}</th>
                            <th scope="col">{t('research.headerQuote.high')}</th>
                            <th scope="col">{t('research.headerQuote.low')}</th>
                        </> : null}
                    </tr>
                </thead>
                <tbody>
                    {rows.map(bar => {
                        const { dateTime, label } = time(bar);
                        const ohlc = hasOHLC(bar);
                        return <tr key={dateTime} className="border-t border-gray-800">
                            <th scope="row" className="sticky left-0 bg-surface-1 text-left font-normal"><time dateTime={dateTime}>{label}</time></th>
                            <td>{price(bar.close)}</td>
                            <td>{bar.volume != null && Number.isFinite(bar.volume) && bar.volume >= 0 ? formatNumber(bar.volume) : na}</td>
                            {showOHLC ? <>
                                <td>{ohlc ? price(bar.open) : na}</td>
                                <td>{ohlc ? price(bar.high) : na}</td>
                                <td>{ohlc ? price(bar.low) : na}</td>
                            </> : null}
                        </tr>;
                    })}
                </tbody>
            </table>
        </div>
    </>;
}
