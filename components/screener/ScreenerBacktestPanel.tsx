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
];

/** Decimal sin separadores de miles: 1.234 podría ser 1,234 o 1234. */
function parseBacktestDecimal(input: string, locale: string): number | null {
    const value = input.trim();
    if (!/^-?(?:\d+|\d*[.,]\d+)$/.test(value) || /^-?[1-9]\d*[.,]\d{3}$/.test(value)) return null;
    return parseLocalizedNumber(value, locale);
}

function Sparkline({ result }: { result: ScreenerBacktestResult }) {
    const points = result.curva;
    if (points.length < 2) return null;
    const values = points.flatMap((p) => [p.neto, p.benchmark ?? p.neto]);
    const min = Math.min(...values);
    const max = Math.max(...values);
    const span = max - min || 1;
    const path = (pick: (p: (typeof points)[number]) => number | null) =>
        points
            .map((p, i) => {
                const v = pick(p);
                if (v === null) return null;
                const x = (i / (points.length - 1)) * 100;
                const y = 36 - ((v - min) / span) * 32;
                return `${x.toFixed(2)},${y.toFixed(2)}`;
            })
            .filter(Boolean)
            .join(' ');
    return (
        <svg viewBox="0 0 100 40" className="h-28 w-full" role="img" aria-label={result.supuestos.benchmark}>
            <polyline points={path((p) => p.benchmark)} fill="none" stroke="#9ca3af" strokeWidth="0.7" />
            <polyline points={path((p) => p.neto)} fill="none" stroke="#2dd4bf" strokeWidth="0.9" />
        </svg>
    );
}

export default function ScreenerBacktestPanel() {
    const t = useT();
    const locale = useLocale();
    const { formatNumberForInput } = useFormat();
    const validationId = useId();
    const thresholdInput = useRef<HTMLInputElement>(null);
    const costInput = useRef<HTMLInputElement>(null);
    const [metricKey, setMetricKey] = useState('roic');
    const [threshold, setThreshold] = useState(() => formatNumberForInput(METRICS[0].threshold));
    const [topN, setTopN] = useState('10');
    const [rebalance, setRebalance] = useState<'monthly' | 'quarterly'>('quarterly');
    const [costBps, setCostBps] = useState('15');
    const [years, setYears] = useState('10');
    const [pending, setPending] = useState(false);
    const [error, setError] = useState(false);
    const [invalidInput, setInvalidInput] = useState<'threshold' | 'cost' | null>(null);
    const [result, setResult] = useState<ScreenerBacktestResult | null>(null);

    const metric = METRICS.find((m) => m.key === metricKey) ?? METRICS[0];
    const pct = (v: number | null | undefined) =>
        v === null || v === undefined
            ? '—'
            : new Intl.NumberFormat(locale === 'en' ? 'en-US' : 'es-ES', {
                  style: 'percent',
                  maximumFractionDigits: 1,
                  minimumFractionDigits: 1,
                  signDisplay: 'always',
              }).format(v);
    const num = (v: number | null | undefined) =>
        v === null || v === undefined ? '—' : v.toFixed(2);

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
        if (cost === null || cost < 0) {
            setInvalidInput('cost');
            costInput.current?.focus();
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
                    topN: Math.min(50, Math.max(1, Number(topN) || 10)),
                    rebalance,
                    commissionBps: cost / 3,
                    slippageBps: (cost * 2) / 3,
                    years: Math.min(15, Math.max(1, Number(years) || 10)),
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
        [t('screener.backtest.volatility'), (m) => pct(m.volatilidad_anual)],
        [t('screener.backtest.sharpe'), (m) => num(m.sharpe)],
        [t('screener.backtest.maxDrawdown'), (m) => pct(m.max_drawdown)],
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
                <label className={labelClass}>
                    {t('screener.backtest.topN')}
                    <input className={inputClass} inputMode="numeric" value={topN} onChange={(e) => setTopN(e.target.value)} />
                </label>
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
                <label className={labelClass}>
                    {t('screener.backtest.years')}
                    <input className={inputClass} inputMode="numeric" value={years} onChange={(e) => setYears(e.target.value)} />
                </label>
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
            {result && result.estado === 'ok' && result.neto && (
                <div className="space-y-4">
                    <p className="text-sm text-gray-300">
                        {t('screener.backtest.summary', {
                            from: result.inicio ?? '—',
                            to: result.fin ?? '—',
                            excess: pct(result.exceso_cagr),
                            wins: result.periodos_ganados,
                            periods: result.periodos_comparados,
                        })}
                    </p>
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
                                        <td className="py-1.5 pr-3 text-right tabular-nums text-gray-100">{render(result.neto!)}</td>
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
                                    {row.decision} → {row.ejecucion}:{' '}
                                    {row.seleccionadas.map((s) => s.ticker).join(', ') || '—'} ·{' '}
                                    {t('screener.backtest.knownSince', { date: row.max_conocido_desde ?? '—' })}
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
