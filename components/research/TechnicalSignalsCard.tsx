'use client';

import { useMemo, useState } from 'react';
import { useFormat, useT } from '@/lib/i18n/client';
import type { TechnicalBar } from '@/lib/market/technical';
import { MIN_CLOSED_BARS_FOR_SIGNALS, buildTechnicalCard, technicalContradiction, technicalEventKey, type TechnicalBalance, type TechnicalCardPeriod } from '@/lib/market/technical-card';

const VISIBLE_EVENTS = 5;
const BALANCE_KEYS = {
    bullish: 'research.chart.techBalanceBullish',
    bearish: 'research.chart.techBalanceBearish',
    even: 'research.chart.techBalanceEven',
    none: 'research.chart.techBalanceNone',
} as const satisfies Record<TechnicalBalance, string>;

/** Fecha de mercado de hoy (AAAA-MM-DD, UTC): la vela de hoy puede moverse y no emite. */
function todayIso(): string {
    return new Date().toISOString().slice(0, 10);
}

/**
 * Tarjeta «Señales técnicas»: eventos alcistas/bajistas fechados del Diario y
 * el Semanal, con las velas diarias ya cargadas (coste 0, sin peticiones).
 * Móvil primero: una columna, objetivos táctiles de 44 px, sin tablas.
 */
export default function TechnicalSignalsCard({ bars, today }: { bars: readonly TechnicalBar[]; today?: string }) {
    const t = useT();
    const { formatMarketDate } = useFormat();
    const [period, setPeriod] = useState<TechnicalCardPeriod>('daily');
    const [expanded, setExpanded] = useState(false);
    const card = useMemo(() => buildTechnicalCard(bars, today ?? todayIso()), [bars, today]);
    const view = card[period];
    const { summary } = view;
    const shown = expanded ? summary.events : summary.events.slice(0, VISIBLE_EVENTS);
    const contradiction = technicalContradiction(card);
    const balanceShort = (balance: TechnicalBalance) =>
        t(balance === 'bullish' ? 'research.fichaSintesis.techBullishShort' : 'research.fichaSintesis.techBearishShort');
    const windowLabel = t(period === 'daily' ? 'research.chart.techWindowDaily' : 'research.chart.techWindowWeekly', { count: view.windowUsed });
    return (
        <section className="border-t border-gray-800 p-3 sm:p-5" data-testid="technical-signals" aria-label={t('research.chart.techAria')}>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-gray-200">{t('research.chart.techTitle')}</h2>
                <div className="inline-flex rounded-lg border border-gray-800 p-1" role="group" aria-label={t('research.chart.techPeriodAria')}>
                    {(['daily', 'weekly'] as const).map((value) => (
                        <button key={value} type="button" aria-pressed={period === value} onClick={() => { setPeriod(value); setExpanded(false); }}
                            className={`min-h-11 min-w-20 rounded-md px-3 text-xs transition ${period === value ? 'bg-teal-400/10 font-semibold text-teal-300' : 'text-gray-400 hover:bg-gray-800 hover:text-gray-200'}`}>
                            {t(value === 'daily' ? 'research.chart.techDaily' : 'research.chart.techWeekly')}
                        </button>
                    ))}
                </div>
            </div>
            {view.state === 'no-data' ? (
                <p className="text-xs text-gray-400" data-testid="technical-signals-nodata">
                    {t('research.chart.techNoData', { min: MIN_CLOSED_BARS_FOR_SIGNALS, count: summary.confirmedBars })}
                </p>
            ) : (
                <div className="space-y-3 text-xs text-gray-400">
                    <div>
                        <p className="text-sm font-semibold text-gray-100" data-testid="technical-signals-balance">{t(BALANCE_KEYS[view.balance])}</p>
                        <p className="mt-1 text-gray-500">{t('research.chart.techCounts', { bullish: summary.bullish, bearish: summary.bearish })} · {windowLabel}</p>
                    </div>
                    {summary.events.length > 0 ? (
                        <ul className="space-y-2" data-testid="technical-signals-list">
                            {shown.map((event) => (
                                <li key={`${event.date}-${event.kind}`} className="flex min-w-0 items-start gap-2 border-b border-gray-800 pb-2">
                                    <span className={`mt-0.5 shrink-0 rounded px-1.5 py-0.5 text-xs font-semibold ${event.direction === 'alcista' ? 'bg-teal-400/10 text-teal-300' : 'bg-rose-400/10 text-rose-300'}`}>
                                        {t(event.direction === 'alcista' ? 'research.chart.techBullish' : 'research.chart.techBearish')}
                                    </span>
                                    <span className="min-w-0 flex-1 leading-5 text-gray-300">{t(technicalEventKey(event))}</span>
                                    <time className="shrink-0 tabular-nums text-gray-500" dateTime={event.date}>{formatMarketDate(event.date)}</time>
                                </li>
                            ))}
                        </ul>
                    ) : null}
                    {summary.events.length > VISIBLE_EVENTS ? (
                        <button type="button" aria-expanded={expanded} onClick={() => setExpanded((open) => !open)} className="inline-flex min-h-11 min-w-11 items-center text-xs text-teal-300 underline">
                            {expanded ? t('research.chart.techShowLess') : t('research.chart.techShowAll', { count: summary.events.length })}
                        </button>
                    ) : null}
                    {view.shortHistory ? <p className="text-gray-400/90" data-testid="technical-signals-short">{t('research.chart.techShortHistory', { count: summary.confirmedBars })}</p> : null}
                    {summary.observedUntil ? <p className="text-gray-500">{t('research.chart.techObserved', { date: formatMarketDate(summary.observedUntil) })}</p> : null}
                </div>
            )}
            {contradiction ? (
                <p role="note" className="mt-3 text-xs leading-5 text-gray-300" data-testid="technical-signals-contradiction">
                    {t('research.fichaSintesis.techContradiction', {
                        daily: balanceShort(contradiction.dailyBalance),
                        dailyBullish: contradiction.dailyBullish,
                        dailyBearish: contradiction.dailyBearish,
                        dailyDate: formatMarketDate(contradiction.dailyObservedUntil),
                        weekly: balanceShort(contradiction.weeklyBalance),
                        weeklyBullish: contradiction.weeklyBullish,
                        weeklyBearish: contradiction.weeklyBearish,
                        weeklyDate: formatMarketDate(contradiction.weeklyObservedUntil),
                    })}
                </p>
            ) : null}
            <p className="mt-3 text-xs leading-5 text-gray-500">{t('research.chart.techNote')}</p>
        </section>
    );
}
