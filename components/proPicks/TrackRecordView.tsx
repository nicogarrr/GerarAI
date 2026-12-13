'use client';

import { useCallback, useEffect, useState } from 'react';
import { History, Loader2, RefreshCw } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { InfoTip } from '@/components/ui/info-tip';
import { OverflowScrollRegion } from '@/components/ui/overflow-scroll-region';
import { useFormat, useT } from '@/lib/i18n/client';
import { isValidCurrencyCode, type Formatters } from '@/lib/format';
import { getTrackRecord, type TrackRecordPick, type TrackRecordResponse } from '@/lib/actions/propicks-track-record.actions';

const signedClass = (v: number) => (v > 0 ? 'text-green-400' : v < 0 ? 'text-red-400' : 'text-gray-300');

/** Presupuesto de la lectura del histórico: la acción usa la lectura rápida
    del backend (hasta 17 s en el peor caso: 8 s + reintento de 8 s). 30 s lo
    cubre con margen, como GemsView/DeepValueView. */
const TRACK_RECORD_LOAD_TIMEOUT_MS = 30_000;

/**
 * Acota la espera de una acción de servidor: si la acción se queda colgada
 * (cola de Next, transporte sin respuesta), la espera termina en error
 * declarado en vez de dejar la vista en «cargando» para siempre. Devuelve
 * null al agotar el presupuesto; la promesa perdedora sigue su curso sin
 * tocar el estado. Mismo patrón que GemsView/DeepValueView.
 */
function withTimeout<T>(promise: Promise<T>, ms: number): Promise<T | null> {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const timeout = new Promise<null>((resolve) => {
        timer = setTimeout(() => resolve(null), ms);
    });
    return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
}

function pct(v: number | null, formatPercent: Formatters['formatPercent']): string {
    if (v === null || v === undefined) return '—';
    return formatPercent(v, { digits: 1, signDisplay: 'always' });
}

/** Celda % con la cifra de SPY de la misma ventana debajo.
    Solo se empareja con SPY el retorno EN USD (convertido con FX fechado
    entrada/salida; un pick en USD ya va en USD). Sin retorno USD el local
    se muestra sin SPY y rotulado no comparable: una advertencia no hace
    comparable un numero en divisa local frente a SPY en dolares. */
function PctWithSpy({ value, valueUsd, spy, currency }: {
    value: number | null; valueUsd?: number | null; spy: number | null; currency: string | null;
}) {
    const t = useT();
    const { formatPercent } = useFormat();
    const comparable = valueUsd ?? ((currency ?? '').toUpperCase() === 'USD' ? value : null);
    const shown = comparable ?? value;
    return (
        <div className="text-right tabular-nums">
            <span className={shown === null ? 'text-gray-500' : signedClass(shown)}>{pct(shown, formatPercent)}</span>
            {comparable !== null ? (
                <span className="block text-sm text-gray-400">SPY {pct(spy, formatPercent)}</span>
            ) : value !== null && spy !== null ? (
                <span className="block text-sm text-gray-400">{t('propicks.trackRecord.spyNoFx')}</span>
            ) : (
                <span className="block text-sm text-gray-400">SPY {pct(spy, formatPercent)}</span>
            )}
        </div>
    );
}

/** La columna «A 90 dias» esta entera pendiente hasta feb 2027 (vivo A12):
    si ningun pick tiene pct_90d, la columna se omite y se dice una sola vez
    cuando habra datos, en vez de repetir «pendiente» en 717 filas. */
function PickRow({ pick, showHorizon }: { pick: TrackRecordPick; showHorizon: boolean }) {
    const t = useT();
    const { formatMarketDate, formatPrice, na } = useFormat();
    // Sin divisa válida el importe no tiene unidad verificable: N/D con motivo, nunca el número pelado ni un símbolo vacío.
    const undeclared = !isValidCurrencyCode(pick.currency);
    const money = (value: number) => (undeclared ? `${na} (${t('propicks.trackRecord.currencyUndeclared')})` : formatPrice(value, pick.currency as string));
    const salio = pick.status === 'salio';
    return (
        <tr className="border-b border-gray-800/80 text-sm text-gray-300 transition-colors hover:bg-surface-2/40">
            <th scope="row" className="py-2 pr-3 text-left font-medium text-gray-100">
                {pick.ticker}
                <span className="block max-w-[10rem] truncate text-xs font-normal text-gray-500">{pick.name}</span>
            </th>
            <td className="py-2 pr-3 text-left tabular-nums">
                {pick.entry_month}
                {pick.entry_price !== null && (
                    <span className="block text-sm text-gray-400">
                        {money(pick.entry_price)} · {formatMarketDate(pick.entry_price_date)}
                    </span>
                )}
            </td>
            <td className="py-2 pr-3 text-left tabular-nums">
                {salio ? (
                    <>
                        {pick.exit_month}
                        <span className="block text-sm text-gray-400">
                            {pick.exit_price !== null ? `${money(pick.exit_price)} · ${formatMarketDate(pick.exit_price_date)}` : t('propicks.trackRecord.noExitPrice')}
                        </span>
                    </>
                ) : pick.current_stale ? (
                    <span className="text-gray-500">
                        {t('propicks.trackRecord.noCurrent')}
                        <span className="block text-sm">{t('propicks.trackRecord.lastDate', { date: formatMarketDate(pick.current_price_date) })}</span>
                    </span>
                ) : (
                    <>
                        {t('propicks.trackRecord.active')}
                        {pick.current_price !== null && (
                            <span className="block text-sm text-gray-400">
                                {money(pick.current_price)} · {formatMarketDate(pick.current_price_date)}
                            </span>
                        )}
                    </>
                )}
            </td>
            <td className="py-2 pr-3">
                {salio ? (
                    <PctWithSpy value={pick.exit_pct} valueUsd={pick.exit_pct_usd} spy={pick.spy_pct_exit} currency={pick.currency} />
                ) : (
                    <PctWithSpy value={pick.pct_since_entry} valueUsd={pick.pct_since_entry_usd} spy={pick.spy_pct_since_entry} currency={pick.currency} />
                )}
            </td>
            {showHorizon && (
            <td className="py-2">
                <PctWithSpy value={pick.pct_90d} valueUsd={pick.pct_90d_usd} spy={pick.spy_pct_90d} currency={pick.currency} />
                {pick.horizon_date && pick.pct_90d === null && (
                    <span className="block text-right text-sm text-gray-400">{t('propicks.trackRecord.pending', { date: formatMarketDate(pick.horizon_date) })}</span>
                )}
            </td>
            )}
        </tr>
    );
}

/** Panel de rendición de cuentas: denominadores, alcance real, costes
    declarados y comparabilidad FX antes que la tabla. Si el backend es
    antiguo y no trae resumen, no se pinta nada (nada inventado); si trae
    resumen sin FX aplicado, no se publica ninguna afirmacion vs SPY. */
function ProofPanel({ data }: { data: TrackRecordResponse }) {
    const t = useT();
    const { formatNumber, formatPercent } = useFormat();
    const s = data.summary_90d;
    if (!s) return null;
    const fxComparable = data.benchmark?.fx_applied === true;
    const top = data.summary_90d_top20;
    const num = (v: number) => formatNumber(v, { maximumFractionDigits: 0 });
    const pctFmt = (v: number | null) => (v === null ? '—' : formatPercent(v, { digits: 1, signDisplay: 'always' }));
    const share = (v: number | null) => (v === null ? '—' : formatPercent(v, { digits: 0 }));
    return (
        <div className="mt-4 rounded-lg border border-gray-700/60 bg-surface-2/40 p-4 text-sm leading-6 text-gray-300">
            <p className="flex items-center gap-1 text-base font-semibold text-gray-100">
                {t('propicks.trackRecord.proofTitle')}
                <InfoTip label={t('propicks.trackRecord.proofTitle')}>
                    <p>{t('propicks.trackRecord.proofScope')}</p>
                    {fxComparable ? <p>{t('propicks.trackRecord.proofFx')}</p> : null}
                </InfoTip>
            </p>
            {!fxComparable ? (
                <p className="mt-1">{t('propicks.trackRecord.proofNotComparable')}</p>
            ) : s.picks_measured_90d === 0 ? (
                <p className="mt-1">{t('propicks.trackRecord.proofNoMatured', { measured: num(s.picks_measured_90d), total: num(s.picks_total) })}</p>
            ) : (
                <>
                    {s.evidence_status === 'insufficient_sample' && (
                        <p className="mt-1 font-medium text-amber-200">{t('propicks.trackRecord.proofInsufficient', {
                            cohorts: num(s.cohorts_measured_90d ?? 0),
                            min: num(s.min_cohorts_for_claim ?? 12),
                        })}</p>
                    )}
                    <p className="mt-1">{t('propicks.trackRecord.proofMedian', {
                        n: num(s.picks_measured_90d), missing: num(s.picks_missing_outcome_90d),
                        missingFx: num(s.picks_missing_fx_90d ?? 0),
                        staleEntry: num(s.picks_stale_entry_90d ?? 0),
                        median: pctFmt(s.median_pct_90d), spy: pctFmt(s.median_spy_pct_90d),
                        excess: pctFmt(s.median_excess_vs_spy_90d),
                        beating: share(s.share_beating_spy_90d), negative: share(s.share_negative_90d),
                    })}</p>
                    {top && top.picks_measured_90d > 0 && (
                        <p className="mt-1">{t('propicks.trackRecord.proofMedianTop20', {
                            median: pctFmt(top.median_pct_90d), spy: pctFmt(top.median_spy_pct_90d),
                            excess: pctFmt(top.median_excess_vs_spy_90d), n: num(top.picks_measured_90d),
                        })}</p>
                    )}
                    {data.cost_model && (
                        <p className="mt-1">{t('propicks.trackRecord.proofNet', {
                            version: data.cost_model.version, net: pctFmt(s.median_pct_90d_net_est),
                            excessNet: pctFmt(s.median_excess_vs_spy_90d_net_est),
                            bpsUsd: num(data.cost_model.round_trip_bps_usd ?? 0),
                            bpsNonUsd: num(data.cost_model.round_trip_bps_non_usd_incl_fx ?? 0),
                            bpsSpy: num(data.cost_model.round_trip_bps_benchmark ?? 0),
                        })}</p>
                    )}
                </>
            )}
            {data.cohorts && data.cohorts.length > 0 && (
                <ul className="mt-2 list-disc space-y-0.5 pl-5">
                    {data.cohorts.map((c) => (
                        <li key={c.month}>{t('propicks.trackRecord.proofCohort', {
                            month: c.month, passed: num(c.passed_count), universe: num(c.universe_size),
                            version: c.funnel_version, stale: num(c.entry_price_stale_gt_7d), nonUsd: num(c.non_usd_picks),
                        })}</li>
                    ))}
                </ul>
            )}
        </div>
    );
}

export default function TrackRecordView() {
    const t = useT();
    const { formatMarketDate, formatNumber } = useFormat();
    const [data, setData] = useState<TrackRecordResponse | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [loading, setLoading] = useState(false);

    // useCallback: sin el, load era una funcion nueva en cada render y el
    // efecto de carga no podia declararla sin re-dispararse en bucle.
    const load = useCallback(async () => {
        setLoading(true);
        setError(null);
        // Tras un fallo, la tabla, el horizonte y el rótulo anteriores no son
        // el resultado de Actualizar. Tampoco deben reaparecer al reintentar.
        function fail(message: string) {
            setData(null);
            setError(message);
        }
        try {
            const result = await withTimeout(getTrackRecord(), TRACK_RECORD_LOAD_TIMEOUT_MS);
            if (result === null) fail(t('propicks.trackRecord.timeout'));
            else if ('error' in result) fail(t('propicks.trackRecord.loadError'));
            else setData(result);
        } catch {
            // Sin catch, un rechazo dejaba loading en true para siempre.
            fail(t('propicks.trackRecord.loadError'));
        } finally {
            setLoading(false);
        }
    }, [t]);

    useEffect(() => {
        // Carga inicial tras montar: el setState de load no es síncrono en el efecto.
        queueMicrotask(() => void load());
    }, [load]);

    // Toda la columna «A 90 dias» pendiente: no hay ningun dato que mostrar
    // en ella (vivo A12: 717 filas con «— SPY — pendiente (28 feb 2027)»).
    const allHorizonPending = (data?.picks.length ?? 0) > 0 && data!.picks.every((pick) => pick.pct_90d === null);
    const horizonDate = data?.picks.find((pick) => pick.horizon_date)?.horizon_date ?? null;

    return (
        <Card className="p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                    <h4 className="flex items-center gap-2 text-base font-bold text-gray-100">
                        <History aria-hidden="true" className="h-4 w-4 text-teal-400" />
                        {t('propicks.trackRecord.title')}
                        {data && data.snapshots_count > 0 && (
                            <span className="text-sm font-normal text-gray-400">· {data.history_label}</span>
                        )}
                        <InfoTip label={t('propicks.trackRecord.title')}>
                            <p>{t('propicks.trackRecord.intro')}</p>
                        </InfoTip>
                    </h4>
                </div>
                <Button onClick={load} disabled={loading} variant="outline" className="h-11 gap-2">
                    {loading ? <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" /> : <RefreshCw aria-hidden="true" className="h-4 w-4" />}
                    {t('propicks.trackRecord.refresh')}
                </Button>
            </div>

            {error && <p role="alert" className="mt-4 rounded-lg border border-red-700 bg-red-900/20 p-3 text-sm text-red-400">{error}</p>}

            {data && data.snapshots_count === 0 && !error && (
                <div className="mt-4 rounded-lg border border-gray-700/60 bg-surface-2/40 p-6 text-center">
                    <p className="font-medium text-gray-300">{t('propicks.trackRecord.emptyTitle')}</p>
                    <p className="mt-2 text-sm text-gray-500">
                        {t('propicks.trackRecord.emptyBody')}
                    </p>
                </div>
            )}

            {data && !error && data.snapshots_count > 0 && <ProofPanel data={data} />}

            {allHorizonPending && horizonDate && (
                <p className="mt-4 text-sm text-gray-400">
                    {t('propicks.trackRecord.horizonAllPending', { date: formatMarketDate(horizonDate) })}
                </p>
            )}

            {data && data.picks.length > 0 && (
                <details className="mt-4">
                    <summary className="min-h-11 cursor-pointer py-2 text-sm font-medium text-teal-300 hover:text-teal-200 sm:min-h-10">
                        {t('propicks.trackRecord.showTable', { count: formatNumber(data.picks.length, { maximumFractionDigits: 0 }) })}
                    </summary>
                {/* Región de scroll anunciada y enfocable: la tabla mide
                    640 px y en móvil deslizaba muda, sin pista ni acceso
                    por teclado a las columnas de la derecha. */}
                <OverflowScrollRegion className="mt-2" label={t('propicks.trackRecord.caption')}>
                    <table className="w-full min-w-[640px]">
                        <caption className="sr-only">
                            {t('propicks.trackRecord.caption')}
                        </caption>
                        <thead>
                            <tr className="border-b border-gray-700/60 text-xs uppercase tracking-wide text-gray-500">
                                <th className="py-2 pr-3 text-left" scope="col">{t('propicks.trackRecord.colTicker')}</th>
                                <th className="py-2 pr-3 text-left" scope="col">{t('propicks.trackRecord.colEntry')}</th>
                                <th className="py-2 pr-3 text-left" scope="col">{t('propicks.trackRecord.colExit')}</th>
                                <th className="py-2 pr-3 text-right" scope="col">{t('propicks.trackRecord.colSinceEntry')}</th>
                                {!allHorizonPending && (
                                <th className="py-2 text-right" scope="col">{t('propicks.trackRecord.colHorizon', { days: data.horizon_days })}</th>
                                )}
                            </tr>
                        </thead>
                        <tbody>
                            {data.picks.map((pick) => (
                                <PickRow key={`${pick.ticker}-${pick.entry_month}`} pick={pick} showHorizon={!allHorizonPending} />
                            ))}
                        </tbody>
                    </table>
                </OverflowScrollRegion>
                    {data.spy.available && data.spy.latest_date && (
                        <p className="mt-2 text-sm text-gray-400">
                            {t('propicks.trackRecord.spyThrough', { source: data.spy.source, date: formatMarketDate(data.spy.latest_date) })}
                        </p>
                    )}
                    {!data.spy.available && (
                        <p className="mt-2 text-sm text-gray-400">{t('propicks.trackRecord.spyMissing')}</p>
                    )}
                </details>
            )}

            {data && !error && data.snapshots_count > 0 && data.avisos_pit && data.avisos_pit.length > 0 && (
                <ul aria-label={t('propicks.trackRecord.measurementLimits')} className="mt-3 list-disc space-y-1 pl-5 text-sm leading-6 text-gray-400">
                    {data.avisos_pit.map((aviso) => (
                        <li key={aviso}>{aviso}</li>
                    ))}
                </ul>
            )}
        </Card>
    );
}
