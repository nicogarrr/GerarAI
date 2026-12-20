'use client';

import { useId, useRef, useState } from 'react';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import { parseLocalizedNumber } from '@/lib/i18n/parse-number';
import {
    runScreenerBacktest,
    type ScreenerBacktestMetrics,
    type ScreenerBacktestResult,
} from '@/lib/actions/screener-backtest.actions';

const METRICS = [
    { key: 'roic', direction: 'desc' as const, operator: '>=' as const, threshold: 0.1 },
    { key: 'net_margin', direction: 'desc' as const, operator: '>=' as const, threshold: 0.1 },
    { key: 'revenue_growth', direction: 'desc' as const, operator: '>=' as const, threshold: 0.05 },
    { key: 'net_debt_to_ebitda', direction: 'asc' as const, operator: '<=' as const, threshold: 2 },
    { key: 'dividend_yield_ttm', direction: 'desc' as const, operator: '>=' as const, threshold: 0.02 },
] as const;

// BacktestRequest admite hasta 1.000 pb por componente. Dos tercios del
// coste se envían como deslizamiento, por eso el máximo del total es 1.500 pb.
const MAX_COST_PER_SIDE_BPS = 1500;

/** Entero de recuento dentro de rango; texto o fuera de rango = inválido. */
function parseBacktestCount(input: string, min: number, max: number): number | null {
    const value = input.trim();
    if (!/^\d+$/.test(value)) return null;
    const n = Number(value);
    return Number.isSafeInteger(n) && n >= min && n <= max ? n : null;
}

/** Decimal sin separadores de miles: 1.234 podría ser 1,234 o 1234. */
function parseBacktestDecimal(input: string, locale: string): number | null {
    const value = input.trim();
    if (!/^-?(?:\d+|\d*[.,]\d+)$/.test(value) || /^-?[1-9]\d*[.,]\d{3}$/.test(value)) return null;
    return parseLocalizedNumber(value, locale);
}

function Sparkline({ result }: { result: ScreenerBacktestResult }) {
    const t = useT();
    const points = result.curva;
    if (points.length < 2) return null;
    const values = points.flatMap((p) => [p.neto, p.benchmark]).filter((value): value is number => value !== null);
    if (!values.length) return null;
    const min = Math.min(...values);
    const max = Math.max(...values);
    const span = max - min || 1;
    // Un hueco de dato NO se une: cada tramo contiguo es su polilínea y un
    // punto aislado es un punto; unir sobre el hueco inventaba continuidad.
    const segments = (pick: (p: (typeof points)[number]) => number | null) => {
        const out: string[][] = [];
        let current: string[] = [];
        points.forEach((p, i) => {
            const v = pick(p);
            if (v === null) {
                if (current.length > 0) out.push(current);
                current = [];
                return;
            }
            const x = (i / (points.length - 1)) * 100;
            const y = 36 - ((v - min) / span) * 32;
            current.push(`${x.toFixed(2)},${y.toFixed(2)}`);
        });
        if (current.length > 0) out.push(current);
        return out;
    };
    const series = (pick: (p: (typeof points)[number]) => number | null, stroke: string, width: number) =>
        segments(pick).map((segment, index) =>
            segment.length === 1
                ? <circle key={index} cx={segment[0].split(',')[0]} cy={segment[0].split(',')[1]} r="1.2" fill={stroke} />
                : <polyline key={index} points={segment.join(' ')} fill="none" stroke={stroke} strokeWidth={width} />,
        );
    return (
        <figure className="m-0">
            <svg viewBox="0 0 100 40" className="h-28 w-full" role="img"
                aria-label={t('screener.backtest.chartAria', { benchmark: result.supuestos.benchmark })}>
                {series((p) => p.benchmark, '#9ca3af', 0.7)}
                {series((p) => p.neto, '#2dd4bf', 0.9)}
            </svg>
            <figcaption className="flex flex-wrap items-center gap-x-4 text-xs text-gray-500">
                {points.some((p) => p.neto !== null) && <span className="inline-flex items-center gap-1.5">
                    <span aria-hidden="true" className="inline-block h-0.5 w-4 rounded bg-teal-400" />
                    {t('screener.backtest.net')}
                </span>}
                {points.some((p) => p.benchmark !== null) && <span className="inline-flex items-center gap-1.5">
                    <span aria-hidden="true" className="inline-block h-0.5 w-4 rounded bg-gray-400" />
                    {result.supuestos.benchmark}
                </span>}
            </figcaption>
        </figure>
    );
}

export default function ScreenerBacktestPanel() {
    const t = useT();
    const locale = useLocale();
    const { formatNumberForInput, formatNumber, formatPercent, formatUserDate } = useFormat();
    const validationId = useId();
    const thresholdInput = useRef<HTMLInputElement>(null);
    const costInput = useRef<HTMLInputElement>(null);
    const topNInput = useRef<HTMLInputElement>(null);
    const yearsInput = useRef<HTMLInputElement>(null);
    const [metricKey, setMetricKey] = useState<(typeof METRICS)[number]['key']>('roic');
    const [threshold, setThreshold] = useState(() => formatNumberForInput(METRICS[0].threshold));
    const [topN, setTopN] = useState('10');
    const [rebalance, setRebalance] = useState<'monthly' | 'quarterly'>('quarterly');
    const [costBps, setCostBps] = useState('15');
    const [years, setYears] = useState('10');
    const [pending, setPending] = useState(false);
    const [error, setError] = useState(false);
    const [invalidInput, setInvalidInput] = useState<'threshold' | 'cost' | 'topN' | 'years' | null>(null);
    const [result, setResult] = useState<ScreenerBacktestResult | null>(null);

    const metric = METRICS.find((m) => m.key === metricKey) ?? METRICS[0];
    // El signo explícito es solo para rentabilidades: en volatilidad o
    // drawdown un «+» forzado mentía (el drawdown ya trae su «−» propio).
    const pct = (v: number | null | undefined, signed = true) =>
        v === null || v === undefined
            ? '—'
            : formatPercent(v, { fromRatio: true, digits: 1, signDisplay: signed ? 'always' : 'auto' });
    const num = (v: number | null | undefined) =>
        v === null || v === undefined
            ? '—'
            : formatNumber(v, { minimumFractionDigits: 2, maximumFractionDigits: 2 });

    async function run() {
        setError(false);
        setResult(null);
        setInvalidInput(null);
        const thresholdValue = parseBacktestDecimal(threshold, locale);
        const cost = parseBacktestDecimal(costBps, locale);
        if (thresholdValue === null) {
            setInvalidInput('threshold');
            thresholdInput.current?.focus();
            return;
        }
        if (cost === null || cost < 0 || cost > MAX_COST_PER_SIDE_BPS) {
            setInvalidInput('cost');
            costInput.current?.focus();
            return;
        }
        // topN/años: entero dentro de rango o aviso; un «abc» convertido a
        // 10 en silencio corría un backtest distinto del pedido.
        const topNValue = parseBacktestCount(topN, 1, 50);
        if (topNValue === null) {
            setInvalidInput('topN');
            topNInput.current?.focus();
            return;
        }
        const yearsValue = parseBacktestCount(years, 1, 15);
        if (yearsValue === null) {
            setInvalidInput('years');
            yearsInput.current?.focus();
            return;
        }
        setPending(true);
        try {
            setResult(
                await runScreenerBacktest({
                    metric: metric.key,
                    operator: metric.operator,
                    threshold: thresholdValue,
                    rankingDirection: metric.direction,
                    topN: topNValue,
                    rebalance,
                    commissionBps: cost / 3,
                    slippageBps: (cost * 2) / 3,
                    years: yearsValue,
                }),
            );
        } catch {
            setError(true);
        } finally {
            setPending(false);
        }
    }

    const rows: Array<[string, (m: ScreenerBacktestMetrics) => string]> = [
        [t('screener.backtest.cagr'), (m) => pct(m.cagr)],
        [t('screener.backtest.totalReturn'), (m) => pct(m.retorno_total)],
        [t('screener.backtest.volatility'), (m) => pct(m.volatilidad_anual, false)],
        [t('screener.backtest.sharpe'), (m) => num(m.sharpe)],
        [t('screener.backtest.maxDrawdown'), (m) => pct(m.max_drawdown, false)],
    ];
    const inputClass =
        'min-h-11 w-full rounded-lg border border-gray-700 bg-surface-2 px-3 text-sm text-gray-100';
    const labelClass = 'block text-sm text-gray-400';

    const validationNotice = (
        <p id={validationId} role="alert" className="mt-1 text-sm text-red-400">
            {t('errors.backend.validationError')}
        </p>
    );

    return (
        <section className="space-y-5">
            <p className="max-w-3xl text-sm text-gray-400">{t('screener.backtest.intro')}</p>
            <fieldset
                className="grid min-w-0 gap-3 sm:grid-cols-2 lg:grid-cols-3"
                disabled={pending}
                onChange={() => { setResult(null); setError(false); setInvalidInput(null); }}
            >
                <label className={labelClass}>
                    {t('screener.backtest.metric')}
                    <select
                        className={inputClass}
                        value={metricKey}
                        onChange={(e) => {
                            const next = METRICS.find((m) => m.key === e.target.value) ?? METRICS[0];
                            setMetricKey(next.key);
                            setThreshold(formatNumberForInput(next.threshold));
                        }}
                    >
                        {METRICS.map((m) => (
                            <option key={m.key} value={m.key}>
                                {t(`screener.backtest.metrics.${m.key}`)} ({m.operator})
                            </option>
                        ))}
                    </select>
                </label>
                <div>
                    <label className={labelClass}>
                        {t('screener.backtest.threshold')}
                        <input ref={thresholdInput} className={inputClass} inputMode="decimal" aria-invalid={invalidInput === 'threshold' || undefined} aria-describedby={invalidInput === 'threshold' ? validationId : undefined} value={threshold} onChange={(e) => setThreshold(e.target.value)} />
                    </label>
                    {invalidInput === 'threshold' ? validationNotice : null}
                </div>
                <div>
                    <label className={labelClass}>
                        {t('screener.backtest.topN')}
                        <input ref={topNInput} className={inputClass} inputMode="numeric" aria-invalid={invalidInput === 'topN' || undefined} aria-describedby={invalidInput === 'topN' ? validationId : undefined} value={topN} onChange={(e) => setTopN(e.target.value)} />
                    </label>
                    {invalidInput === 'topN' ? validationNotice : null}
                </div>
                <label className={labelClass}>
                    {t('screener.backtest.rebalance')}
                    <select className={inputClass} value={rebalance} onChange={(e) => setRebalance(e.target.value as 'monthly' | 'quarterly')}>
                        <option value="quarterly">{t('screener.backtest.quarterly')}</option>
                        <option value="monthly">{t('screener.backtest.monthly')}</option>
                    </select>
                </label>
                <div>
                    <label className={labelClass}>
                        {t('screener.backtest.costBps')}
                        <input ref={costInput} className={inputClass} inputMode="decimal" aria-invalid={invalidInput === 'cost' || undefined} aria-describedby={invalidInput === 'cost' ? validationId : undefined} value={costBps} onChange={(e) => setCostBps(e.target.value)} />
                    </label>
                    {invalidInput === 'cost' ? validationNotice : null}
                </div>
                <div>
                    <label className={labelClass}>
                        {t('screener.backtest.years')}
                        <input ref={yearsInput} className={inputClass} inputMode="numeric" aria-invalid={invalidInput === 'years' || undefined} aria-describedby={invalidInput === 'years' ? validationId : undefined} value={years} onChange={(e) => setYears(e.target.value)} />
                    </label>
                    {invalidInput === 'years' ? validationNotice : null}
                </div>
            </fieldset>
            <button
                type="button"
                onClick={run}
                disabled={pending}
                className="min-h-11 rounded-lg bg-teal-600 px-4 text-sm font-medium text-white disabled:opacity-60"
            >
                {pending ? t('screener.backtest.running') : t('screener.backtest.run')}
            </button>
            {error && (
                <p role="alert" className="text-sm text-red-400">
                    {t('screener.backtest.error')}
                </p>
            )}
            {result && result.estado === 'insuficiente' && (
                <p className="text-sm text-gray-300">{result.motivo}</p>
            )}
            {result && result.estado === 'ok' && (
                <div className="space-y-4">
                    <p className="text-sm text-gray-300">
                        {result.periodos_comparados === 0
                            ? t('screener.backtest.notComparable')
                            : t('screener.backtest.summary', {
                            from: formatUserDate(result.inicio, undefined, '—'),
                            to: formatUserDate(result.fin, undefined, '—'),
                            excess: pct(result.exceso_cagr),
                            wins: result.periodos_ganados,
                            periods: result.periodos_comparados,
                        })}
                    </p>
                    {result.series_no_verificables?.strategy && (
                        <p>{t('screener.backtest.mixedStrategy')}</p>
                    )}
                    {result.series_no_verificables?.benchmark && (
                        <p>{t('screener.backtest.mixedBenchmark', { benchmark: result.supuestos.benchmark })}</p>
                    )}
                    <Sparkline result={result} />
                    <div className="overflow-x-auto">
                        <table className="w-full text-sm">
                            <caption className="sr-only">{t('screener.backtest.caption')}</caption>
                            <thead>
                                <tr className="text-left text-gray-400">
                                    <th scope="col" className="py-1.5 pr-3 font-normal" />
                                    <th scope="col" className="py-1.5 pr-3 text-right font-normal">{t('screener.backtest.net')}</th>
                                    <th scope="col" className="py-1.5 pr-3 text-right font-normal">{t('screener.backtest.gross')}</th>
                                    <th scope="col" className="py-1.5 text-right font-normal">{result.supuestos.benchmark}</th>
                                </tr>
                            </thead>
                            <tbody>
                                {rows.map(([label, render]) => (
                                    <tr key={label} className="border-t border-gray-700/60">
                                        <th scope="row" className="py-1.5 pr-3 text-left font-normal text-gray-400">{label}</th>
                                        <td className="py-1.5 pr-3 text-right tabular-nums text-gray-100">{result.neto ? render(result.neto) : '—'}</td>
                                        <td className="py-1.5 pr-3 text-right tabular-nums text-gray-100">{result.bruto ? render(result.bruto) : '—'}</td>
                                        <td className="py-1.5 text-right tabular-nums text-gray-100">{result.benchmark ? render(result.benchmark) : '—'}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                    <p className="text-sm text-gray-400">
                        {t('screener.backtest.costsLine', {
                            bps: result.supuestos.coste_por_lado_bps,
                            turnover: pct(result.rotacion_anual),
                            undated: result.cobertura?.filas_excluidas_sin_fecha_publicacion ?? 0,
                        })}
                    </p>
                    <div>
                        <h2 className="text-base font-semibold text-gray-100">{t('screener.backtest.lastRebalances')}</h2>
                        <ul className="mt-2 space-y-1 text-sm text-gray-400">
                            {result.rebalanceos.slice(-4).map((row) => (
                                <li key={row.decision}>
                                    {formatUserDate(row.decision)} → {formatUserDate(row.ejecucion)}:{' '}
                                    {row.seleccionadas.map((s) => s.ticker).join(', ') || '—'} ·{' '}
                                    {t('screener.backtest.knownSince', { date: row.max_conocido_desde ? formatUserDate(row.max_conocido_desde) : '—' })}
                                </li>
                            ))}
                        </ul>
                    </div>
                </div>
            )}
            {result && (
                <ul className="list-disc space-y-1 pl-5 text-sm text-gray-400">
                    {result.avisos.map((aviso) => (
                        <li key={aviso}>{aviso}</li>
                    ))}
                </ul>
            )}
        </section>
    );
}
