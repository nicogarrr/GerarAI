'use client';

import { useState } from 'react';
import type { HistoricalStressReport, StressWindow } from '@/types/historical-stress';
import { useT, useFormat } from '@/lib/i18n/client';
import type { TranslateFn as TFunction } from '@/lib/i18n/translate';
import type { Formatters } from '@/lib/format';

type StressReasonKey =
    | 'history_gaps'
    | 'provider_error'
    | 'no_safe_symbol'
    | 'currency_mismatch'
    | 'currency_unverified'
    | 'incomplete_portfolio';

const REASON_LABEL_KEYS: Record<StressReasonKey, string> = {
    history_gaps: 'portfolio.stress.reason_history_gaps',
    provider_error: 'portfolio.stress.reason_provider_error',
    no_safe_symbol: 'portfolio.stress.reason_no_safe_symbol',
    currency_mismatch: 'portfolio.stress.reason_currency_mismatch',
    currency_unverified: 'portfolio.stress.reason_currency_unverified',
    incomplete_portfolio: 'portfolio.stress.reason_incomplete_portfolio',
};
const REASON_KEYS = Object.keys(REASON_LABEL_KEYS) as StressReasonKey[];

function WindowCard({ window, ti, f, wide = false }: { window: StressWindow; ti: TFunction; f: Formatters; wide?: boolean }) {
    const day = (value?: string | null) => (value ? f.formatMarketDate(value) : ti('portfolio.stress.noData'));
    const reasonKey: StressReasonKey = REASON_KEYS.includes(window.reason as StressReasonKey)
        ? (window.reason as StressReasonKey)
        : 'incomplete_portfolio';
    // Con 3 ventanas (2008/2020/2022) la última quedaba a media anchura
    // con la otra mitad vacía en md (2 columnas): ocupa la fila entera
    // hasta xl, donde ya hay 3 columnas.
    return <article className={`min-w-0 break-words rounded-xl border border-gray-800 bg-surface-1 p-4${wide ? ' md:col-span-2 xl:col-span-1' : ''}`}>
        <h3 className="text-xl font-semibold text-gray-100">{window.year}</h3>
        {window.status === 'SIN_DATOS' ? <div className="mt-3 text-sm text-gray-400">
            <p className="text-gray-400">{ti(REASON_LABEL_KEYS[reasonKey] as Parameters<TFunction>[0])}</p>
            {window.missing_tickers?.length ? <p className="mt-2 break-words">{ti('portfolio.stress.noHistoryFor', { tickers: window.missing_tickers.join(', ') })}</p> : null}
        </div> : <>
            <dl className="mt-3 space-y-3 text-sm">
                <div className="flex justify-between gap-2"><dt className="text-gray-400">{ti('portfolio.stress.yearReturn')}</dt><dd>{f.formatPercent(window.return)}</dd></div>
                <div className="flex justify-between gap-2"><dt className="text-gray-400">{ti('portfolio.stress.maxDrawdown')}</dt><dd className="text-red-300">{f.formatPercent(window.max_drawdown)}</dd></div>
                <div className="flex justify-between gap-2"><dt className="text-gray-400">{ti('portfolio.stress.peakTrough')}</dt><dd className="text-right">{day(window.peak_date)}<br />{day(window.trough_date)}</dd></div>
                <div className="flex justify-between gap-2"><dt className="text-gray-400">{ti('portfolio.stress.recoveryFromPeak')}</dt><dd className="text-right"><span className="break-words">{window.recovery_date ? ti('portfolio.stress.recoveryDays', { days: window.recovery_days ?? '' }) : window.recovery_status === 'history_gaps' ? ti('portfolio.stress.recoveryUnverified') : ti('portfolio.stress.recoveryNone')}</span><br /><span className="break-words">{window.recovery_date ? day(window.recovery_date) : ti('portfolio.stress.recoveryUntil', { date: day(window.last_observation) })}</span></dd></div>
            </dl>
            {window.attribution?.contributions.length ? <div className="mt-4 border-t border-gray-800 pt-3">
                <h4 className="text-xs font-semibold text-gray-300">{ti('portfolio.stress.contributionsTitle')}</h4>
                <ul className="mt-2 space-y-1 text-xs">
                    {window.attribution.contributions.map(c => <li className="flex justify-between gap-2" key={c.ticker}>
                        <span className="text-gray-400">{c.ticker} · {f.formatPercent(c.weight)}</span>
                        <span className={c.contribution === null ? 'text-gray-400' : c.contribution < 0 ? 'text-red-300' : 'text-emerald-300'}>
                            {c.contribution === null ? ti('portfolio.stress.contributionNoData') : ti('portfolio.stress.contributionValue', { contribution: f.formatPercent(c.contribution), own: f.formatPercent(c.return) })}
                        </span>
                    </li>)}
                </ul>
                <p className="mt-2 text-xs text-gray-500">{window.attribution.complete
                    ? ti('portfolio.stress.contributionsSum', { sum: f.formatPercent(window.attribution.sum_contributions) })
                    : ti('portfolio.stress.contributionsIncomplete', { tickers: window.attribution.sin_datos.join(', ') })}</p>
            </div> : null}
            {((window.return ?? 0) < -1) || (window.attribution?.contributions.some((c) => c.contribution !== null && c.contribution < -1) ?? false) ? (
                <p className="mt-3 text-xs text-gray-400">{ti('portfolio.intelligence.rmStressBelowMinus100')}</p>
            ) : null}
            <p className="mt-4 border-t border-gray-800 pt-3 text-xs text-gray-500">{ti('portfolio.stress.rangeSessions', {
                start: day(window.start_date),
                end: day(window.end_date),
                sessions: typeof window.observations === 'number'
                    ? window.observations === 1 ? ti('portfolio.stress.sessionOne') : ti('portfolio.stress.sessionMany', { n: window.observations })
                    : ti('portfolio.stress.sessionsUnavailable'),
            })}</p>
        </>}
    </article>;
}

export default function HistoricalStressView({ report }: { report: HistoricalStressReport }) {
    const ti = useT();
    const f = useFormat();
    const day = (value?: string | null) => (value ? f.formatMarketDate(value) : ti('portfolio.stress.noData'));
    const [requestedPage, setPage] = useState(0);
    const size = 5;
    const issues = report.mode === 'portfolio' ? report.weight_issues : undefined;
    const weightsBlocked = Boolean(issues?.short_positions?.length || issues?.missing_valuations?.length || issues?.mixed_bases?.length);
    // Un corto sin tramo largo no tiene una serie que mostrar en este escenario.
    // Ya figura con su causa arriba: no atribuirlo a un fallo del proveedor.
    const companies = issues?.short_positions?.length
        ? report.companies.filter(company => !company.windows.length || !company.windows.every(window => window.reason === 'short_position'))
        : report.companies;
    const pages = Math.ceil(companies.length / size);
    // El filtro puede reducir el informe sin desmontar esta vista.
    const page = Math.min(requestedPage, Math.max(0, pages - 1));
    return <div className="min-w-0 space-y-6">
        {report.mode === 'portfolio' && <section aria-label={ti('portfolio.stress.portfolioLabel')}>
            <h2 className="mb-3 font-semibold text-gray-100">{ti('portfolio.stress.currentPortfolio')}</h2>
            <p className="mb-4 text-sm text-gray-400">{ti('portfolio.stress.portfolioNote')}</p>
            {weightsBlocked ? (
                <div className="break-words rounded-xl border border-gray-800 p-4 text-sm">
                    <p className="font-medium text-gray-100">{ti('portfolio.stress.weightsUnavailable')}</p>
                    <ul className="mt-2 space-y-1 text-gray-400">
                        {issues?.short_positions?.length ? <li>{ti('portfolio.stress.shortPositions', { tickers: issues.short_positions.join(', ') })}</li> : null}
                        {issues?.missing_valuations?.length ? <li>{ti('portfolio.stress.missingValuations', { tickers: issues.missing_valuations.join(', ') })}</li> : null}
                        {issues?.mixed_bases?.length ? <li>{ti('portfolio.stress.mixedBases', { tickers: issues.mixed_bases.join(', ') })}</li> : null}
                    </ul>
                </div>
            ) : (
                <div className="grid min-w-0 gap-3 md:grid-cols-2 xl:grid-cols-3">{report.portfolio.map((window, index) => <WindowCard key={window.year} window={window} ti={ti} f={f} wide={report.portfolio.length % 2 === 1 && index === report.portfolio.length - 1} />)}</div>
            )}
        </section>}
        {report.companies.length === 0 && <p className="rounded-xl border border-gray-800 p-5 text-gray-400">{ti('portfolio.stress.noPositions')}</p>}
        {companies.slice(page * size, (page + 1) * size).map(company => <section key={company.ticker} aria-label={company.ticker}>
            <h2 className="mb-3 font-semibold text-teal-300">{company.ticker}{!weightsBlocked && company.weight !== null ? ti('portfolio.stress.weightSuffix', { weight: f.formatPercent(company.weight) }) : ''}</h2>
            <div className="grid min-w-0 gap-3 md:grid-cols-2 xl:grid-cols-3">{company.windows.map((window, index) => <WindowCard key={window.year} window={window} ti={ti} f={f} wide={company.windows.length % 2 === 1 && index === company.windows.length - 1} />)}</div>
            <p className="mt-2 text-xs text-gray-500">
                {company.source_url ? <a className="inline-flex min-h-11 min-w-11 items-center text-teal-300 underline" href={company.source_url} target="_blank" rel="noopener noreferrer">{company.source}</a> : company.source} · {ti('portfolio.stress.adjustedClose')} · {company.currency ?? ti('portfolio.stress.currencyNoData')} · {ti('portfolio.stress.fetched', { date: day(company.fetched_at) })}
                {!weightsBlocked && company.weight !== null && company.weight_as_of ? ti('portfolio.stress.weightAsOf', { date: day(company.weight_as_of) }) : ''}
            </p>
        </section>)}
        {pages > 1 && <nav aria-label={ti('portfolio.stress.paginationLabel')} className="flex flex-wrap items-center justify-between gap-3 text-sm">
            <button className="min-h-11 min-w-11 rounded border border-gray-700 px-3 py-2 disabled:opacity-40" disabled={page === 0} onClick={() => setPage(page - 1)}>{ti('portfolio.stress.previous')}</button>
            <span>{page + 1} / {pages}</span>
            <button className="min-h-11 min-w-11 rounded border border-gray-700 px-3 py-2 disabled:opacity-40" disabled={page + 1 >= pages} onClick={() => setPage(page + 1)}>{ti('portfolio.stress.next')}</button>
        </nav>}
        <details className="rounded-xl border border-gray-800 p-4 text-sm text-gray-400"><summary className="min-h-11 cursor-pointer py-3">{ti('portfolio.stress.methodTitle')}</summary>
            <p className="mt-3">{ti('portfolio.stress.methodWindows')}</p>
            <p className="mt-2">{ti('portfolio.stress.methodLimits')}</p>
        </details>
    </div>;
}
