'use client';

import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Gauge, TrendingDown, Target } from 'lucide-react';
import type { PortfolioTearsheet } from '@/lib/actions/portfolio.actions';
import { useT, useFormat } from '@/lib/i18n/client';
import { MIN_SESSIONS_FOR_RISK_STATS, hasEnoughRiskHistoryForTearsheet, riskHistoryProgress, verifiedRiskCount } from '@/lib/portfolio/risk-history';
import TwrRebuildSection from '@/components/portfolio/TwrRebuildSection';
import { InfoTip } from '@/components/ui/info-tip';
import type { TranslateFn } from '@/lib/i18n/translate';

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
    // Solo celdas con dato, cada métrica por su cuenta: antes la fila
    // entera dependía del TWRR, así que un XIRR calculable se escondía si
    // el TWRR era nulo y, si faltaban los dos, no se decía nada (coste/FX
    // en revisión se leía como «no hay rentabilidad»). Sin dato no hay
    // caja N/D: hay una línea con el motivo que declara el backend.
    const performanceCells = performance ? [
        // La celda nunca mezcla magnitudes con una sola etiqueta: con
        // anualizada se dice anualizada; sin ella (tramo corto) se dice
        // retorno del tramo, nunca la anualizada disfrazada (#9460 cambió
        // el cálculo; esta es la etiqueta que lo declara).
        ...(performance.twrr_cumulative === null ? [] : [performance.twrr_annualized !== null
            ? { label: ti('portfolio.tearsheetExtra.twrrAnnualizedLabel'), value: formatRatioPercent(performance.twrr_annualized, 2, 'always') }
            : { label: ti('portfolio.tearsheetExtra.twrrTramoLabel'), value: formatRatioPercent(performance.twrr_cumulative, 2, 'always') }]),
        ...(performance.mwrr_xirr === null ? [] : [{ label: ti('portfolio.tearsheetExtra.mwrrLabel'), value: formatRatioPercent(performance.mwrr_xirr, 2, 'always') }]),
        ...(performance.timing_effect === null ? [] : [{ label: ti('portfolio.tearsheetExtra.timingLabel'), value: formatRatioPercent(performance.timing_effect, 2, 'always') }]),
    ] : [];
    const performanceReasonKeys: Record<string, Parameters<TranslateFn>[0]> = {
        sin_tramo_continuo: 'portfolio.tearsheetExtra.performanceReasons.noContinuousStretch',
        sin_foto_base: 'portfolio.tearsheetExtra.performanceReasons.noBaseSnapshot',
        tramo_sin_duracion: 'portfolio.tearsheetExtra.performanceReasons.noDuration',
        divisa_base_cambiante: 'portfolio.tearsheetExtra.performanceReasons.currencyChanged',
        flujos_ambiguos: 'portfolio.tearsheetExtra.performanceReasons.ambiguousFlows',
        nav_inicial_no_positivo: 'portfolio.tearsheetExtra.performanceReasons.nonPositiveStart',
        xirr_sin_raiz: 'portfolio.tearsheetExtra.performanceReasons.noRoot',
    };
    const missingLabels = performance ? [
        ...(performance.twrr_cumulative === null ? [ti('portfolio.tearsheetExtra.twrrLabel')] : []),
        ...(performance.mwrr_xirr === null ? [ti('portfolio.tearsheetExtra.mwrrLabel')] : []),
    ] : [];
    const missingReason = performance?.reason === 'tramo_corto_sin_anualizar' && performance.days !== null
        ? ti('portfolio.tearsheetExtra.performanceShort', { days: performance.days })
        : ti((performance?.reason && performanceReasonKeys[performance.reason]) || 'portfolio.tearsheetExtra.performanceReasons.unavailable');
    const performanceRow = (
        <div className="mt-3" data-testid="tearsheet-performance">
            {performanceCells.length ? (
                <div className={`grid gap-2 sm:gap-4 ${performanceCells.length === 1 ? 'grid-cols-1 sm:max-w-xs' : performanceCells.length === 2 ? 'grid-cols-2' : 'grid-cols-3'}`}>
                    {performanceCells.map((item) => (
                        <div key={item.label} className="text-center p-2 sm:p-3 bg-gray-900/50 rounded-lg">
                            <div className="text-base min-[420px]:text-lg sm:text-2xl font-bold tracking-tight break-words text-gray-100">{item.value}</div>
                            <div className="text-xs text-gray-400">{item.label}</div>
                        </div>
                    ))}
                </div>
            ) : null}
            {performance?.start_date && performance.end_date && performance.days !== null ? (
                <p className="mt-2 text-sm text-gray-400" data-testid="tearsheet-performance-period">
                    {ti('portfolio.tearsheetExtra.performancePeriod', { start: f.formatDate(performance.start_date), end: f.formatDate(performance.end_date), days: performance.days })}
                </p>
            ) : null}
            {missingLabels.length ? (
                <p className="mt-2 text-sm text-gray-300" data-testid="tearsheet-performance-missing">
                    {ti('portfolio.tearsheetExtra.performanceMissing', { labels: missingLabels.join(' · '), reason: missingReason })}
                </p>
            ) : null}
            {!performance ? (
                <p className="mt-2 text-sm text-gray-300" data-testid="tearsheet-performance-missing">
                    {ti('portfolio.tearsheetExtra.performanceMissing', {
                        labels: `${ti('portfolio.tearsheetExtra.twrrLabel')} · ${ti('portfolio.tearsheetExtra.mwrrLabel')}`,
                        reason: ti('portfolio.tearsheetExtra.performanceReasons.unavailable'),
                    })}
                </p>
            ) : null}
            <p className="mt-2 flex items-start gap-1 text-xs text-gray-500">
                <InfoTip label={ti('portfolio.tearsheetExtra.twrrLabel')}>
                    <span className="block max-w-xs text-sm">{ti('portfolio.tearsheetExtra.performanceMethod')}</span>
                </InfoTip>
            </p>
        </div>
    );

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
    const historyProgress = riskHistoryProgress(metrics.n_observations, verifiedSnapshotCount);
    const items = [
        { label: 'Sharpe', value: formatMetric(metrics.sharpe), icon: Gauge, color: sharpeColor },
        { label: ti('portfolio.tearsheet.maxDrawdown'), value: formatRatioPercent(metrics.max_drawdown), icon: TrendingDown, color: 'text-orange-400' },
        { label: ti('portfolio.tearsheet.winRate'), value: formatRatioPercent(metrics.win_rate), icon: Target, color: 'text-blue-400' },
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
            {/* Con la fila TWRR/MWRR presente, el acumulado ya va ahí:
                repetirlo en el resumen era el mismo número dos veces. */}
            {performanceCells.length ? ti('portfolio.tearsheetExtra.summaryLineShort', {
                observations: metrics.n_observations === 1 ? ti('portfolio.tearsheetExtra.returnOne') : ti('portfolio.tearsheetExtra.returnMany', { n: metrics.n_observations }),
                best: formatRatioPercent(metrics.best_day, 2, 'always'),
                worst: formatRatioPercent(metrics.worst_day, 2, 'always'),
            }) : ti('portfolio.tearsheetExtra.summaryLine', {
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
                {/* Con historial corto no hay tres cajas «N/D» ocupando la
                    pantalla: lo que hay es la línea de resumen, la causa una
                    vez y la acción de reconstruir. Las cajas vuelven cuando
                    las métricas significan algo. */}
                {enoughHistory ? (
                <div className="grid grid-cols-3 gap-2 sm:gap-4">
                    {items.map((item) => (
                        <div key={item.label} className="text-center p-2 sm:p-3 bg-gray-900/50 rounded-lg">
                            <item.icon className={`h-6 w-6 mx-auto mb-2 ${item.color}`} />
                            <div className="text-base min-[420px]:text-lg sm:text-2xl font-bold tracking-tight break-words text-gray-100">{item.value}</div>
                            <div className="text-sm text-gray-400">{item.label}</div>
                        </div>
                    ))}
                </div>
                ) : null}
                {enoughHistory ? null : (
                    <>
                        <p className="mt-3 text-sm text-gray-400" data-testid="tearsheet-insufficient-history">
                            {verifiedSnapshotCount === null
                                ? ti('portfolio.tearsheetExtra.snapshotCountUnavailable', { min: MIN_SESSIONS_FOR_RISK_STATS })
                                : ti('portfolio.tearsheetExtra.insufficientNote', { n: verifiedSnapshotCount, returns: metrics.n_observations, min: MIN_SESSIONS_FOR_RISK_STATS })}
                        </p>
                        {historyProgress !== null && (
                            <div className="mt-2" data-testid="tearsheet-history-progress">
                                <div
                                    className="h-1.5 overflow-hidden rounded-full bg-gray-800"
                                    role="progressbar"
                                    aria-valuenow={historyProgress}
                                    aria-valuemin={0}
                                    aria-valuemax={MIN_SESSIONS_FOR_RISK_STATS}
                                    aria-label={ti('portfolio.tearsheetExtra.historyProgress', { n: historyProgress, min: MIN_SESSIONS_FOR_RISK_STATS })}
                                >
                                    <div className="h-full rounded-full bg-teal-500" style={{ width: `${Math.min(100, (historyProgress / MIN_SESSIONS_FOR_RISK_STATS) * 100)}%` }} />
                                </div>
                                <p className="mt-1 text-sm text-gray-400">
                                    {ti('portfolio.tearsheetExtra.historyProgress', { n: historyProgress, min: MIN_SESSIONS_FOR_RISK_STATS })}
                                </p>
                            </div>
                        )}
                        {userId ? <TwrRebuildSection userId={userId} /> : null}
                    </>
                )}
                {performanceRow}
                {enoughHistory ? summary : null}
            </CardContent>
        </Card>
    );
}
