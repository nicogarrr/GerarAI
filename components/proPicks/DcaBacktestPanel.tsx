'use client';

import { useId, useRef, useState } from 'react';
import { useLocale, useT } from '@/lib/i18n/client';
import { dcaEngineText } from '@/lib/dca/engine-text';
import { Loader2, Play, TrendingUp } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { InfoTip } from '@/components/ui/info-tip';
import DcaHitRatesCard from '@/components/watchlist/DcaHitRatesCard';
import { getDcaBacktest } from '@/lib/actions/dca-signals.actions';
import { dcaReasonText } from '@/lib/dca/reason-text';
import { dcaCurrencyUnit, dcaPrice } from '@/lib/dca/format';
import { formatMarketDate, parseLocalizedNumberDetailed } from '@/lib/format';
import type { DcaBacktest, DcaBacktestPlan } from '@/lib/dca/types';
import { intlLocale, type Locale } from '@/lib/i18n/locale';

/** «valorado al cierre de oct 2026» solo si el mes ha cerrado; si no, el último cierre con su fecha. */
export function valuationLabel(
    result: Pick<DcaBacktest, 'valued_at_period' | 'valued_at_date' | 'valued_month_complete'>,
    locale: Locale = 'es',
): string {
    const en = locale === 'en';
    if (result.valued_month_complete === false && result.valued_at_date) {
        const date = formatMarketDate(result.valued_at_date, undefined, undefined, locale);
        return en
            ? `valued at the latest available close (${date}, month in progress)`
            : `valorado al último cierre disponible (${date}, mes en curso)`;
    }
    return en
        ? `valued at the close of ${result.valued_at_period ?? 'n/a'}`
        : `valorado al cierre de ${result.valued_at_period ?? 'N/D'}`;
}

/** Mes actual en «YYYY-MM»: «Hasta» no puede quedar vacío por defecto
    (auditoría 7, hallazgo 14). Vacío equivalía a «hasta lo último» en el
    backend, pero el formulario enseñaba un campo sin valor. */
function currentMonth(): string {
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
}

/** Formatos numéricos del panel en el idioma elegido (es-ES por defecto). */
function panelFormats(locale: Locale) {
    const tag = locale === 'en' ? 'en-US' : 'es-ES';
    const num = new Intl.NumberFormat(tag, { maximumFractionDigits: 2, minimumFractionDigits: 2 });
    const pct = (v: number | null | undefined, sign = false) =>
        v === null || v === undefined
            ? '—'
            : new Intl.NumberFormat(tag, {
                  style: 'percent',
                  maximumFractionDigits: 1,
                  minimumFractionDigits: 1,
                  signDisplay: sign ? 'always' : 'auto',
              }).format(v);
    const pp = (v: number | null | undefined) =>
        v === null || v === undefined ? '—' : `${v >= 0 ? '+' : ''}${num.format(v * 100)} pp`;
    return { pct, pp };
}

function Row({ label, plans, render }: { label: string; plans: DcaBacktestPlan[]; render: (p: DcaBacktestPlan) => string }) {
    return (
        <tr className="border-t border-gray-700/60 transition-colors hover:bg-surface-2/40">
            <th scope="row" className="py-1.5 pr-3 text-left font-normal text-gray-400">
                {label}
            </th>
            {plans.map((p) => (
                <td key={p.key} className="py-1.5 pr-3 text-right tabular-nums text-gray-100">
                    {render(p)}
                </td>
            ))}
        </tr>
    );
}

/**
 * Backtest por ticker: DCA plano frente a DCA por niveles (Fórmula Nico v1) y
 * frente a niveles con presupuesto fijo. Mismo motor que las señales diarias,
 * sin look-ahead (veredicto con el cierre del mes y compra al primer cierre del
 * mes siguiente). Histórico e hipotético: no es asesoramiento.
 */
export type DcaRequestState = 'idle' | 'pending' | 'reload';

export default function DcaBacktestPanel({ defaultSymbol = 'UBER', requestState, onRequestState, unavailable = false, unavailableNote }: {
    defaultSymbol?: string;
    requestState?: DcaRequestState;
    onRequestState?: (state: DcaRequestState) => void;
    unavailable?: boolean;
    /** Por qué «Ejecutar» está deshabilitado: sin él, el botón apagado
        mientras corre el walk-forward no decía nada (en vivo, 2026-12-11). */
    unavailableNote?: string;
}) {
    const [symbol, setSymbol] = useState(defaultSymbol);
    const [start, setStart] = useState('2016-01');
    const [end, setEnd] = useState(() => currentMonth());
    const [base, setBase] = useState('100');
    const [result, setResult] = useState<DcaBacktest | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [baseError, setBaseError] = useState<string | null>(null);
    const [rangeError, setRangeError] = useState<string | null>(null);
    const [localRequest, setLocalRequest] = useState<DcaRequestState>('idle');
    const state = requestState ?? localRequest;
    const setRequest = onRequestState ?? setLocalRequest;
    const pending = state === 'pending';
    const timedOut = state === 'reload';
    const [unexpectedError, setUnexpectedError] = useState(false);
    const inFlight = useRef(false);
    const unavailableNoteId = useId();
    const t = useT();
    const locale = useLocale();
    const { pct, pp } = panelFormats(locale);

    const run = async (event: React.FormEvent) => {
        event.preventDefault();
        if (inFlight.current || state !== 'idle' || unavailable) return;
        // «YYYY-MM» ordena como texto: un inicio posterior al final no se envía
        // (el backend respondía 422 y la tabla anterior seguía en pantalla).
        if (start && end && start > end) {
            setRangeError(t('propicks.dcaBacktest.rangeError'));
            return;
        }
        setRangeError(null);
        // La aportación es dinero: nunca se reinterpreta en silencio
        // (Number(base) || 100 convertía «abc», «0» o «-50» en 100 sin avisar).
        const parsed = parseLocalizedNumberDetailed(base, locale);
        if (!parsed.ok) {
            setBaseError(
                parsed.error === 'ambiguous'
                    ? t('propicks.dcaBacktest.baseAmbiguous')
                    : t('propicks.dcaBacktest.basePositive'),
            );
            return;
        }
        if (parsed.value <= 0) {
            setBaseError(t('propicks.dcaBacktest.basePositive'));
            return;
        }
        setBaseError(null);
        const baseAmount = parsed.value;
        inFlight.current = true;
        setRequest('pending');
        setResult(null);
        setError(null);
        setUnexpectedError(false);
        let timer: ReturnType<typeof setTimeout> | undefined;
        let needsReload = false;
        try {
            const timeout = new Promise<null>((resolve) => {
                timer = setTimeout(() => resolve(null), 45_000);
            });
            const outcome = await Promise.race([
                getDcaBacktest({ symbol, start: start || undefined, end: end || undefined, base: baseAmount }),
                timeout,
            ]);
            if (outcome === null) {
                // Next queues actions in the document; a plain navigation
                // leaves that queue without claiming the first action stopped.
                needsReload = true;
                return;
            }
            setResult(outcome.data);
            setError(outcome.error);
        } catch {
            setUnexpectedError(true);
        } finally {
            clearTimeout(timer);
            inFlight.current = false;
            setRequest(needsReload ? 'reload' : 'idle');
        }
    };

    // Importes con el formato de la app («12.000,00 US$»), el mismo helper que las vistas DCA de la watchlist.
    const unit = dcaCurrencyUnit(result);
    const money = (v: number | null | undefined): string => dcaPrice(v, result, locale) ?? '—';
    const plans = result?.plans ?? [];
    // La comparacion principal debe ser con el mismo dinero (vivo A12: la
    // tabla enfrentaba 17.300 € aportados por niveles contra 8.000 € del
    // plano). El presupuesto fijo va primero; plano y niveles despues, en
    // el orden en que los sirve el backend. Solo reordena la vista: no
    // cambia ningun calculo.
    const planOrder: Record<string, number> = { fixed_budget: 0, plain: 1, levels: 2 };
    const orderedPlans = [...plans].sort((a, b) => (planOrder[a.key] ?? 99) - (planOrder[b.key] ?? 99));
    const levels = plans.find((p) => p.key === 'levels');
    const fixed = plans.find((p) => p.key === 'fixed_budget');

    return (
        <Card className="w-full min-w-0 overflow-hidden p-4 sm:p-6" data-testid="dca-backtest">
            <div className="mb-4">
                <div className="mb-2 flex items-center gap-3">
                    <TrendingUp aria-hidden="true" className="h-6 w-6 text-teal-400" />
                    <h3 className="flex items-center gap-1 text-xl font-bold text-gray-100">{t('propicks.dcaBacktest.title')}<InfoTip label={t('propicks.dcaBacktest.title')}><p>{t('propicks.dcaBacktest.formula')}</p></InfoTip></h3>
                </div>
                {/* Una indicación donde se decide: experimental visible;
                    la fórmula, tras la (i) del título. */}
                <p role="note" className="mb-2 rounded border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-100">
                    {t('propicks.dcaBacktest.experimental')}
                </p>
            </div>
            {unavailable && unavailableNote && (
                <p id={unavailableNoteId} role="note" className="mb-4 text-xs text-gray-400">{unavailableNote}</p>
            )}
            <form onSubmit={run} className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-5">
                <label className="text-xs text-gray-400">
                    Ticker
                    <input
                        value={symbol}
                        disabled={pending || timedOut}
                        onChange={(e) => { setResult(null); setSymbol(e.target.value.toUpperCase()); }}
                        className="mt-1 min-h-11 w-full rounded-lg border border-gray-700/80 bg-surface-2 px-2.5 py-1.5 text-base text-gray-100 transition-colors focus-visible:border-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:min-h-9 sm:text-sm"
                        required
                        maxLength={24}
                    />
                </label>
                <label className="text-xs text-gray-400">
                    {t('propicks.dcaBacktest.from')} ({t('propicks.dcaBacktest.monthHint')})
                    <input type="month" lang={intlLocale(locale)} value={start} disabled={pending || timedOut} onChange={(e) => { setResult(null); setStart(e.target.value); }} className="mt-1 min-h-11 w-full rounded-lg border border-gray-700/80 bg-surface-2 px-2.5 py-1.5 text-base tabular-nums text-gray-100 transition-colors focus-visible:border-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:min-h-9 sm:text-sm" />
                </label>
                <label className="text-xs text-gray-400">
                    {t('propicks.dcaBacktest.to')} ({t('propicks.dcaBacktest.monthHint')})
                    <input type="month" lang={intlLocale(locale)} value={end} min={start || undefined} disabled={pending || timedOut} onChange={(e) => { setResult(null); setEnd(e.target.value); }} aria-invalid={rangeError !== null} aria-describedby={rangeError ? 'dca-range-error' : undefined} className="mt-1 min-h-11 w-full rounded-lg border border-gray-700/80 bg-surface-2 px-2.5 py-1.5 text-base tabular-nums text-gray-100 transition-colors focus-visible:border-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:min-h-9 sm:text-sm" />
                    {rangeError && (
                        <span id="dca-range-error" role="alert" className="mt-1 block text-xs text-red-400">
                            {rangeError}
                        </span>
                    )}
                </label>
                <label className="text-xs text-gray-400">
                    {t('propicks.dcaBacktest.base')}
                    <input type="text" inputMode="decimal" value={base} disabled={pending || timedOut} onChange={(e) => { setResult(null); setBase(e.target.value); }} aria-invalid={baseError !== null} aria-describedby={baseError ? 'dca-base-error' : undefined} className="mt-1 min-h-11 w-full rounded-lg border border-gray-700/80 bg-surface-2 px-2.5 py-1.5 text-base tabular-nums text-gray-100 transition-colors focus-visible:border-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:min-h-9 sm:text-sm" />
                    {baseError && (
                        <span id="dca-base-error" role="alert" className="mt-1 block text-xs text-red-400">
                            {baseError}
                        </span>
                    )}
                </label>
                <div className="flex items-end">
                    <Button type="submit" disabled={pending || timedOut || unavailable || !symbol.trim()} aria-busy={pending} aria-describedby={unavailable && unavailableNote ? unavailableNoteId : undefined} className="w-full min-h-11 bg-teal-600 hover:bg-teal-500">
                        {pending ? <Loader2 aria-hidden="true" className="mr-2 h-4 w-4 animate-spin" /> : <Play aria-hidden="true" className="mr-2 h-4 w-4" />}
                        {pending ? t('propicks.dcaBacktest.running') : t('propicks.dcaBacktest.run')}
                    </Button>
                </div>
            </form>

            {error && <p className="text-sm text-red-400" role="alert">{t('propicks.dcaBacktest.error', { error })}</p>}
            {unexpectedError && <p className="text-sm text-red-400" role="alert">{t('propicks.dcaBacktest.unexpectedError')}</p>}
            {timedOut && (
                <div className="mb-3 space-y-2">
                    <p className="text-sm text-red-400" role="alert">{t('propicks.dcaBacktest.timeout')}</p>
                    <Button asChild variant="outline" className="min-h-11 whitespace-normal">
                        <a href="/propicks?tab=backtest">{t('propicks.tabs.backtestReload')}</a>
                    </Button>
                </div>
            )}
            {result && !result.available && <p className="text-sm text-gray-400">{dcaReasonText(result.reason, locale) ?? t('propicks.dcaBacktest.notEnoughData')}</p>}

            {result?.available && (
                <div className="space-y-5">
                    <p className="text-xs text-gray-500">
                        {t('propicks.dcaBacktest.summary', { symbol: result.symbol, first: result.first_signal ?? '—', last: result.last_signal ?? '—', months: result.months })} · {valuationLabel(result, locale)}
                        {unit ? ` · ${t('propicks.dcaBacktest.pricesIn', { unit })}` : ''} · {t('propicks.dcaBacktest.formulaVersion', { version: result.params_version ?? '—' })}
                    </p>
                    <p className="text-xs text-gray-500">{t('propicks.dcaBacktest.fixedFirstNote')}</p>
                    <div className="scroll-affordance-x overflow-x-auto" role="region" tabIndex={0} aria-label={t('propicks.dcaBacktest.caption')}>
                        <table className="w-full min-w-[520px] text-sm">
                            <caption className="sr-only">{t('propicks.dcaBacktest.caption')}</caption>
                            <thead>
                                <tr className="border-b border-gray-700/60 text-xs uppercase tracking-wide text-gray-500">
                                    <th scope="col" className="pb-2 text-left font-medium">{t('propicks.dcaBacktest.metric')}</th>
                                    {orderedPlans.map((p) => (
                                        <th key={p.key} scope="col" className="pb-2 pr-3 text-right font-medium">
                                            {dcaEngineText(p.label, t)}
                                        </th>
                                    ))}
                                </tr>
                            </thead>
                            <tbody>
                                <Row label={t('propicks.dcaBacktest.invested')} plans={orderedPlans} render={(p) => money(p.invested)} />
                                <Row label={t('propicks.dcaBacktest.finalValue')} plans={orderedPlans} render={(p) => money(p.final_value)} />
                                <Row label={t('propicks.dcaBacktest.irr')} plans={orderedPlans} render={(p) => pct(p.irr)} />
                                <Row label={t('propicks.dcaBacktest.avgCost')} plans={orderedPlans} render={(p) => money(p.avg_cost)} />
                                <Row label={t('propicks.dcaBacktest.maxDrawdown')} plans={orderedPlans} render={(p) => pct(p.max_drawdown)} />
                                <Row label={t('propicks.dcaBacktest.worstUnrealized')} plans={orderedPlans} render={(p) => pct(p.worst_unrealized)} />
                                <Row label={t('propicks.dcaBacktest.cashLeft')} plans={orderedPlans} render={(p) => (p.cash_left ? money(p.cash_left) : '—')} />
                            </tbody>
                        </table>
                    </div>
                    <ul className="space-y-1 text-xs tabular-nums text-gray-400">
                        {levels && (
                            <li>
                                {t('propicks.dcaBacktest.levelsNote', { irr: pp(levels.irr_vs_plain), shares: pct(levels.shares_per_money_vs_plain, true) })}
                            </li>
                        )}
                        {fixed && (
                            <li>
                                {t('propicks.dcaBacktest.fixedNote', { value: pct(fixed.value_vs_plain, true) })}
                            </li>
                        )}
                    </ul>
                    {result.levels.length > 0 && (
                        <div className="flex flex-wrap gap-2 text-xs">
                            {result.levels.map((l) => (
                                <span key={l.level} className="rounded border border-gray-700/70 bg-surface-2/60 px-2 py-1 tabular-nums text-gray-300">
                                    <span aria-hidden="true" className="mr-1 inline-block h-2 w-2 rounded-full" style={{ backgroundColor: l.color }} />
                                    {t('propicks.dcaBacktest.levelMonths', { label: dcaEngineText(l.label, t), months: l.months })}
                                </span>
                            ))}
                        </div>
                    )}
                    <DcaHitRatesCard data={result.hit_rates} scope="range" ti={t} locale={locale} />
                    <p className="text-xs text-gray-500">{dcaReasonText(result.disclaimer, locale)}</p>
                </div>
            )}
        </Card>
    );
}
