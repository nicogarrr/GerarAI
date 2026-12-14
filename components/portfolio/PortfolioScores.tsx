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
    };
    /** Error de carga ya traducido: distinto de «sin historial verificado». */
    loadError?: string | null;
}

// Columnas según cuántos indicadores hay: con uno solo, una caja en una
// rejilla de cinco dejaba media pantalla vacía y se leía como un error.
const GRID_COLS: Record<number, string> = {
    1: 'sm:grid-cols-1 sm:max-w-xs',
    2: 'sm:grid-cols-2',
    3: 'sm:grid-cols-3',
    4: 'sm:grid-cols-4',
    5: 'sm:grid-cols-5',
};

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

    const missingLines = (
        <>
            {historicalMissing.length > 0 && historyShort ? (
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
                        <div className={`grid grid-cols-2 gap-4 ${GRID_COLS[present.length] ?? 'sm:grid-cols-5'}`}>
                            {present.map((item) => {
                                const display = portfolioScoreDisplay(item.value, item.isPercent);
                                if (display.kind === 'no-data') return null;
                                return (
                                    <div key={item.key} className="text-center p-3 bg-gray-900/50 rounded-lg">
                                        <item.icon className={`h-6 w-6 mx-auto mb-2 ${item.color}`} />
                                        <div className="text-2xl font-bold text-gray-100">
                                            {display.isPercent
                                                ? f.formatPercent(display.value, { fromRatio: false, digits: 2, signDisplay: 'always' })
                                                : <>{f.formatNumber(display.value, { maximumFractionDigits: 0 })}<span className="text-sm font-medium text-gray-400">/100</span></>}
                                        </div>
                                        {/* La escala, visible: la barra sitúa la banda
                                            entre 0 y 100 sin leer la explicación. */}
                                        {display.isPercent ? null : (
                                            <div className="mx-auto mt-2 h-1.5 max-w-28 overflow-hidden rounded-full bg-gray-800" aria-hidden="true">
                                                <div className={`h-full rounded-full ${item.bar}`} style={{ width: `${Math.max(0, Math.min(100, display.value))}%` }} />
                                            </div>
                                        )}
                                        <div className="mt-2 text-sm text-gray-400">{item.label}</div>
                                    </div>
                                );
                            })}
                        </div>
                        {missingLines}
                    </>
                )}
            </CardContent>
        </Card>
    );
}
