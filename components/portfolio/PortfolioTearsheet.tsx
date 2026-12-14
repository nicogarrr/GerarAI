'use client';

import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Gauge, TrendingDown, Target } from 'lucide-react';
import type { PortfolioTearsheet } from '@/lib/actions/portfolio.actions';
import { useT, useFormat } from '@/lib/i18n/client';
import { MIN_SESSIONS_FOR_RISK_STATS, hasEnoughRiskHistoryForTearsheet, verifiedRiskCount } from '@/lib/portfolio/risk-history';
import TwrRebuildSection from '@/components/portfolio/TwrRebuildSection';
import { InfoTip } from '@/components/ui/info-tip';

type Props = {
    tearsheet: PortfolioTearsheet | null;
    // Fallo de carga del stream: estado distinto de «historial insuficiente».
    // Un error de red/servidor no dice nada sobre cuánto historial hay.
    loadError?: string | null;
    // Sin userId no hay a quién reconstruir: la sección de reconstrucción
    // TWR no se muestra (los tests del componente no lo pasan).
    userId?: string;
};

export default function PortfolioTearsheet({ tearsheet, loadError, userId }: Props) {
    const ti = useT();
    const f = useFormat();
    const formatMetric = (value: number | null, digits = 2): string =>
        f.formatNumber(value, { minimumFractionDigits: digits, maximumFractionDigits: digits });
    // Las métricas del tearsheet llegan como ratios (0.087 -> 8,70 %).
    // Mejor/peor día con signo explícito (A11, vivo 11-dic): el peor día se
    // pintaba «3,00 %» sin signo y se leía como un dato sin signo, no como lo
    // que es — con solo 2 retornos, ambos en positivo, el peor día fue una
    // GANANCIA del 3 % (1,0488 × 1,03 − 1 ≈ 8,02 % acumulado). Con
    // signDisplay 'always' un día malo en negativo sale «-x,xx %» y uno en
    // positivo «+x,xx %»: el signo se muestra, nunca se inventa.
    const formatRatioPercent = (value: number | null, digits = 2, signDisplay?: 'always'): string =>
        f.formatPercent(value, { fromRatio: true, digits, ...(signDisplay ? { signDisplay } : {}) });
    const metrics = tearsheet?.metrics ?? null;
    const performance = tearsheet?.performance ?? null;
    const performanceRow = performance && performance.twrr_cumulative !== null ? (
        <div className="mt-3" data-testid="tearsheet-performance">
            <div className="grid grid-cols-3 gap-2 sm:gap-4">
                {[
                    { label: ti('portfolio.tearsheetExtra.twrrLabel'), value: formatRatioPercent(performance.twrr_annualized ?? performance.twrr_cumulative, 2, 'always') },
                    { label: ti('portfolio.tearsheetExtra.mwrrLabel'), value: performance.mwrr_xirr === null ? ti('common.na') : formatRatioPercent(performance.mwrr_xirr, 2, 'always') },
                    { label: ti('portfolio.tearsheetExtra.timingLabel'), value: performance.timing_effect === null ? ti('common.na') : formatRatioPercent(performance.timing_effect, 2, 'always') },
                ].map((item) => (
                    <div key={item.label} className="text-center p-2 sm:p-3 bg-gray-900/50 rounded-lg">
                        <div className="text-base min-[420px]:text-lg sm:text-2xl font-bold tracking-tight break-words text-gray-100">{item.value}</div>
                        <div className="text-xs text-gray-400">{item.label}</div>
                    </div>
                ))}
            </div>
            <p className="mt-2 flex items-start gap-1 text-xs text-gray-500">
                <span>{performance.reason === 'tramo_corto_sin_anualizar' && performance.days !== null
                    ? ti('portfolio.tearsheetExtra.performanceShort', { days: performance.days })
                    : null}</span>
                <InfoTip label={ti('portfolio.tearsheetExtra.twrrLabel')}>
                    <span className="block max-w-xs text-sm">{ti('portfolio.tearsheetExtra.performanceMethod')}</span>
                </InfoTip>
            </p>
        </div>
    ) : null;

    if (loadError) {
        return (
            <Card>
                <CardHeader className="pb-2">
                    <CardTitle className="text-lg text-gray-100">{ti('portfolio.tearsheetExtra.title')}</CardTitle>
                </CardHeader>
                <CardContent>
                    <p className="text-sm text-gray-400" data-testid="tearsheet-load-error">
                        {ti('portfolio.tearsheetExtra.loadError')}
                    </p>
                </CardContent>
            </Card>
        );
    }

    if (!tearsheet || !metrics || metrics.n_observations < 2) {
        return (
            <Card>
                <CardHeader className="pb-2">
                    <CardTitle className="text-lg text-gray-100">{ti('portfolio.tearsheetExtra.title')}</CardTitle>
                </CardHeader>
                <CardContent>
                    <p className="text-sm text-gray-400">
                        {ti('portfolio.tearsheetExtra.noData')}
                    </p>
                    {performanceRow}
                    {userId && tearsheet?.status !== 'no_portfolio' ? <TwrRebuildSection userId={userId} /> : null}
                </CardContent>
            </Card>
        );
    }

    // Sharpe null = N/D: sin signo que colorear; jamás verde por defecto.
    const sharpeColor = metrics.sharpe === null ? 'text-gray-400' : metrics.sharpe >= 0 ? 'text-green-400' : 'text-red-400';
    // Con poco historial Sharpe y caída máxima no significan nada: se ocultan.
    // Puerta doble (auditoría 7, hallazgo 6): 30 retornos Y 30 sesiones de
    // instantáneas (trace.n_snapshots). La nota de la página habla de
    // sesiones; mirar solo los retornos dejaba pasar una «Caída máxima
    // 100,00 %» con 2 sesiones de historial.
    const verifiedSnapshotCount = verifiedRiskCount(tearsheet.trace?.n_snapshots);
    const enoughHistory = hasEnoughRiskHistoryForTearsheet(metrics.n_observations, verifiedSnapshotCount);
    const insufficient = ti('common.na');
    const items = [
        { label: 'Sharpe', value: enoughHistory ? formatMetric(metrics.sharpe) : insufficient, icon: Gauge, color: enoughHistory ? sharpeColor : 'text-gray-500', muted: !enoughHistory },
        { label: ti('portfolio.tearsheet.maxDrawdown'), value: enoughHistory ? formatRatioPercent(metrics.max_drawdown) : insufficient, icon: TrendingDown, color: enoughHistory ? 'text-orange-400' : 'text-gray-500', muted: !enoughHistory },
        { label: ti('portfolio.tearsheet.winRate'), value: enoughHistory ? formatRatioPercent(metrics.win_rate) : insufficient, icon: Target, color: enoughHistory ? 'text-blue-400' : 'text-gray-500', muted: !enoughHistory },
    ];

    // El tramo continuo de retornos puede terminar antes de la última
    // valoración (p. ej., por una sesión sin retorno). No prolongarlo con
    // la fecha de posiciones ni repetir la fecha cuando coinciden.
    const qualification = tearsheet.qualification;
    const end = qualification?.end_date;
    const period = !end ? '' : qualification?.continuous === false && qualification.start_date
        ? ti('portfolio.tearsheetExtra.gapPeriod', { start: f.formatDate(qualification.start_date), end: f.formatDate(end) })
        : ti('portfolio.tearsheetExtra.returnsAsOf', { date: f.formatDate(end) });
    const summary = (
        <p className={enoughHistory ? 'mt-3 break-words text-xs text-gray-500' : 'mb-3 break-words text-sm text-gray-300'}>
            {ti('portfolio.tearsheetExtra.summaryLine', {
                observations: metrics.n_observations === 1 ? ti('portfolio.tearsheetExtra.returnOne') : ti('portfolio.tearsheetExtra.returnMany', { n: metrics.n_observations }),
                cumReturn: formatRatioPercent(metrics.cumulative_return),
                best: formatRatioPercent(metrics.best_day, 2, 'always'),
                worst: formatRatioPercent(metrics.worst_day, 2, 'always'),
            })}
            {period}
            {tearsheet.exposure ? ti('portfolio.tearsheetExtra.exposurePositions', { positions: tearsheet.exposure.n_positions === 1 ? ti('portfolio.tearsheetExtra.positionOne') : ti('portfolio.tearsheetExtra.positionMany', { n: tearsheet.exposure.n_positions }) }) : ''}
            {tearsheet.exposure && tearsheet.exposure.snapshot_date !== end
                ? ti('portfolio.tearsheetExtra.exposureAsOf', { date: f.formatDate(tearsheet.exposure.snapshot_date) }) : ''}
        </p>
    );

    return (
        <Card>
            <CardHeader className="pb-2">
                <CardTitle className="text-lg text-gray-100">{ti('portfolio.tearsheetExtra.title')}</CardTitle>
            </CardHeader>
            <CardContent>
                {enoughHistory ? null : summary}
                {/* A 390px el valor real "-100,00 %" no cabe con text-2xl en
                    tres columnas (medido 17-nov-2026 en dev: "-13,46 %" y
                    "56,47 %" se tocaban). Escala gradual como PortfolioSummary
                    y hueco/padding reducidos solo bajo sm. */}
                <div className="grid grid-cols-3 gap-2 sm:gap-4">
                    {items.map((item) => (
                        <div key={item.label} className="text-center p-2 sm:p-3 bg-gray-900/50 rounded-lg">
                            <item.icon className={`h-6 w-6 mx-auto mb-2 ${item.color}`} />
                            <div className={item.muted ? 'text-xs sm:text-sm font-medium tracking-tight break-words text-gray-400' : 'text-base min-[420px]:text-lg sm:text-2xl font-bold tracking-tight break-words text-gray-100'}>{item.value}</div>
                            <div className="text-xs text-gray-400">{item.label}</div>
                        </div>
                    ))}
                </div>
                {enoughHistory ? null : (
                    <>
                        <p className="mt-3 text-xs text-gray-400" data-testid="tearsheet-insufficient-history">
                            {verifiedSnapshotCount === null
                                ? ti('portfolio.tearsheetExtra.snapshotCountUnavailable', { min: MIN_SESSIONS_FOR_RISK_STATS })
                                : ti('portfolio.tearsheetExtra.insufficientNote', { n: verifiedSnapshotCount, returns: metrics.n_observations, min: MIN_SESSIONS_FOR_RISK_STATS })}
                        </p>
                        {userId ? <TwrRebuildSection userId={userId} /> : null}
                    </>
                )}
                {performanceRow}
                {enoughHistory ? summary : null}
            </CardContent>
        </Card>
    );
}
