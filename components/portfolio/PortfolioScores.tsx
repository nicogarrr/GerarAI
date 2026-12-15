'use client';

import Link from 'next/link';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Shield, TrendingUp, CircleDollarSign, Coins, Percent } from 'lucide-react';
import { portfolioScoreDisplay } from '@/lib/portfolio-score-display';
import { MIN_SESSIONS_FOR_RISK_STATS } from '@/lib/portfolio/risk-history';
import { InfoTip } from '@/components/ui/info-tip';
import { useT, useFormat } from '@/lib/i18n/client';

interface PortfolioScoresProps {
    scores: {
        quality: number | null;
        growth: number | null;
        value: number | null;
        dividend: number | null;
        cagr3y: number | null;
        historyObservations?: number | null;
        historySnapshots?: number | null;
        provisionalFactors?: boolean;
    };
    /** Error de carga ya traducido: distinto de «sin historial verificado». */
    loadError?: string | null;
}

export default function PortfolioScores({ scores, loadError }: PortfolioScoresProps) {
    const ti = useT();
    const f = useFormat();
    const scoreItems = [
        { key: 'quality', label: ti('portfolio.scores.quality'), value: scores.quality, icon: Shield, color: 'text-purple-400', bar: 'bg-purple-400' },
        { key: 'growth', label: ti('portfolio.scores.growth'), value: scores.growth, icon: TrendingUp, color: 'text-blue-400', bar: 'bg-blue-400' },
        { key: 'value', label: ti('portfolio.scores.value'), value: scores.value, icon: CircleDollarSign, color: 'text-green-400', bar: 'bg-green-400' },
        { key: 'dividend', label: ti('portfolio.scores.dividend'), value: scores.dividend, icon: Coins, color: 'text-orange-300', bar: 'bg-orange-300' },
        { key: 'cumulative', label: ti('portfolio.scoresExtra.cumulativeReturn'), value: scores.cagr3y, icon: Percent, color: 'text-teal-400', bar: 'bg-teal-400', isPercent: true },
    ];
    // Solo se pintan los indicadores con dato: cinco cajas «— sin datos» en
    // serie no informan de nada que una línea no diga. Los que faltan se
    // nombran una vez debajo; sin ninguno, un solo estado compacto que
    // distingue error de carga de historial aún sin verificar.
    const present = scoreItems.filter((item) => item.value != null);
    const missing = scoreItems.filter((item) => item.value == null);
    // Las tres bandas históricas comparten causa cuando falta historial:
    // se dice una vez, con el avance real, en vez de nombrarlas como tres
    // ausencias distintas.
    const historicalMissing = missing.filter((item) => ['quality', 'growth', 'value'].includes(item.key));
    const otherMissing = missing.filter((item) => !historicalMissing.includes(item));
    const snapshots = scores.historySnapshots ?? null;
    const observations = scores.historyObservations ?? null;
    const historyKnown = snapshots !== null && observations !== null;
    const historyShort = historyKnown
        && (snapshots < MIN_SESSIONS_FOR_RISK_STATS || observations < MIN_SESSIONS_FOR_RISK_STATS);
    // Con un solo conteo (datos parciales) la etiqueta usa ese conteo, no 0.
    const knownCounts = [snapshots, observations].filter((n): n is number => n !== null);
    const provisionalSessions = knownCounts.length > 0 ? Math.min(...knownCounts) : 0;

    const provisionalLine = scores.provisionalFactors ? (
        <p className="mt-3 text-sm text-gray-400" data-testid="portfolio-scores-provisional">
            {ti('portfolio.scoresExtra.provisional', {
                sessions: provisionalSessions,
                min: MIN_SESSIONS_FOR_RISK_STATS,
            })}
        </p>
    ) : null;

    const missingLines = (
        <>
            {provisionalLine}
            {historicalMissing.length > 0 && historyShort && !scores.provisionalFactors ? (
                <p className="mt-3 text-sm text-gray-400" data-testid="portfolio-scores-history-progress">
                    {ti('portfolio.scoresExtra.insufficientHistory', {
                        labels: historicalMissing.map((item) => item.label).join(', '),
                        snapshots,
                        observations,
                        min: MIN_SESSIONS_FOR_RISK_STATS,
                    })}
                </p>
            ) : null}
            {(historicalMissing.length > 0 && !historyShort) || otherMissing.length > 0 ? (
                <p className="mt-3 text-sm text-gray-400">
                    {ti('portfolio.scoresExtra.missingFor', {
                        labels: [...(historyShort ? [] : historicalMissing), ...otherMissing]
                            .map((item) => item.label).join(', '),
                    })}
                </p>
            ) : null}
        </>
    );

    return (
        <Card>
            <CardHeader className="flex flex-row items-center justify-between pb-2">
                <CardTitle as="h2" className="flex items-center gap-1 text-lg text-gray-100">
                    {ti('portfolio.scoresExtra.title')}
                    <InfoTip label={ti('portfolio.scoresExtra.title')}>
                        <span className="block max-w-xs text-sm">{ti('portfolio.scoresExtra.explanation')}</span>
                    </InfoTip>
                </CardTitle>
                <Link href="/metodologia" className="inline-flex min-h-[44px] items-center text-sm text-purple-300 underline-offset-2 hover:text-purple-200 hover:underline">
                    {ti('portfolio.scoresExtra.methodologyLink')}
                </Link>
            </CardHeader>
            <CardContent>
                {present.length === 0 ? (
                    <>
                        <p className="text-sm text-gray-400" role="status" data-testid="portfolio-scores-empty">
                            {loadError ?? ti('portfolio.scoresExtra.allMissing')}
                        </p>
                        {loadError ? null : missingLines}
                    </>
                ) : (
                    <>
                        {/* Filas, no cajas: cinco cajas con icono y cifra
                            grande ocupaban media pantalla para cinco números
                            comparables. Cada fila: factor, barra 0-100 y
                            valor; la lectura discriminante (más fuerte y
                            más débil) va en una línea encima. */}
                        {(() => {
                            const scored = present.filter((item) => !item.isPercent);
                            if (scored.length < 2) return null;
                            const sorted = [...scored].sort((a, b) => (b.value ?? 0) - (a.value ?? 0));
                            const strong = sorted[0];
                            const weak = sorted[sorted.length - 1];
                            return (
                                <p className="mb-2 text-sm text-gray-300" data-testid="portfolio-scores-strongest-weakest">
                                    {ti('portfolio.scoresExtra.strongestWeakest', {
                                        strong: strong.label,
                                        strongValue: f.formatNumber(strong.value, { maximumFractionDigits: 0 }),
                                        weak: weak.label,
                                        weakValue: f.formatNumber(weak.value, { maximumFractionDigits: 0 }),
                                    })}
                                </p>
                            );
                        })()}
                        <ul className="divide-y divide-gray-800">
                            {present.map((item) => {
                                const display = portfolioScoreDisplay(item.value, item.isPercent);
                                if (display.kind === 'no-data') return null;
                                return (
                                    <li key={item.key} className="flex min-h-11 items-center gap-3 py-1.5">
                                        <item.icon aria-hidden="true" className={`h-4 w-4 shrink-0 ${item.color}`} />
                                        <span className="w-36 shrink-0 text-sm text-gray-300 sm:w-44">{item.label}</span>
                                        {display.isPercent ? (
                                            <span className="min-w-0 flex-1" aria-hidden="true" />
                                        ) : (
                                            <span className="h-1.5 min-w-0 flex-1 overflow-hidden rounded-full bg-gray-800" aria-hidden="true">
                                                <span className={`block h-full rounded-full ${item.bar}`} style={{ width: `${Math.max(0, Math.min(100, display.value))}%` }} />
                                            </span>
                                        )}
                                        <span className="shrink-0 text-base font-bold tabular-nums text-gray-100">
                                            {display.isPercent
                                                ? f.formatPercent(display.value, { fromRatio: false, digits: 2, signDisplay: 'always' })
                                                : <>{f.formatNumber(display.value, { maximumFractionDigits: 0 })}<span className="text-sm font-medium text-gray-400">/100</span></>}
                                        </span>
                                    </li>
                                );
                            })}
                        </ul>
                        {missingLines}
                    </>
                )}
            </CardContent>
        </Card>
    );
}
