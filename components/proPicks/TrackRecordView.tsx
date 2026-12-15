'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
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
    del backend (presupuesto frío de 30 s, sin reintento; ver client.ts).
    35 s lo cubre con margen de transporte. */
const TRACK_RECORD_LOAD_TIMEOUT_MS = 35_000;

/** Filas pintadas de entrada: con 855 selecciones, montar la tabla entera
    (aunque el <details> esté cerrado, las filas viven en el DOM) repetía
    cientos de N/D/«—» y castigaba móvil. Se pinta una página y el resto
    se pide con el botón; el conteo total sigue en el resumen. */
const TRACK_RECORD_PAGE_ROWS = 50;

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
    // Retorno de una posición larga (o de SPY) por debajo de -100 % es
    // imposible: es error de datos, no un extremo que publicar.
    if (v === null || v === undefined || !Number.isFinite(v) || v < -1) return '—';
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
    const finite = (v: number | null | undefined) =>
        (v !== null && v !== undefined && Number.isFinite(v) && v >= -1 ? v : null);
    const localValue = finite(value);
    const usdValue = finite(valueUsd);
    const spyValue = finite(spy);
    const comparable = usdValue ?? ((currency ?? '').toUpperCase() === 'USD' ? localValue : null);
    const shown = comparable ?? localValue;
    // Sin retorno ni SPY no hay dos huecos que rotular: un solo «—» por
    // celda, no «— / SPY —» repetido en cientos de filas.
    if (shown === null && spyValue === null) {
        return (
            <div className="text-right tabular-nums">
                <span className="text-gray-500">—</span>
            </div>
        );
    }
    return (
        <div className="text-right tabular-nums">
            <span className={shown === null ? 'text-gray-500' : signedClass(shown)}>{pct(shown, formatPercent)}</span>
            {comparable !== null ? (
                <span className="block text-sm text-gray-400">SPY {pct(spyValue, formatPercent)}</span>
            ) : localValue !== null && spyValue !== null ? (
                <span className="block text-sm text-gray-400">{t('propicks.trackRecord.spyNoFx')}</span>
            ) : (
                <span className="block text-sm text-gray-400">SPY {pct(spyValue, formatPercent)}</span>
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
    // Sin divisa válida el importe no tiene unidad verificable: N/D, nunca
    // el número pelado ni un símbolo vacío. El motivo se dice una vez
    // sobre la tabla, no «N/D (divisa no declarada)» en cada celda.
    const undeclared = !isValidCurrencyCode(pick.currency);
    const money = (value: number) => (!Number.isFinite(value) || value <= 0 || undeclared
        ? na
        : formatPrice(value, pick.currency as string));
    const salio = pick.status === 'salio';
    return (
        <tr className="border-b border-gray-800/80 text-sm text-gray-300 transition-colors hover:bg-surface-2/40">
            <th scope="row" className="py-2 pr-3 text-left font-medium text-gray-100">
                {pick.ticker.trim().toUpperCase()}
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
    // Conteos imposibles (medidos > total, negativos, shares fuera de
    // 0-1, medianas NaN) no se publican como prueba: resumen incoherente
    // declarado, sin cifras que no cuadran.
    const count = (v: number | undefined) => v === undefined || (Number.isInteger(v) && v >= 0);
    const shareOk = (v: number | null) => v === null || (Number.isFinite(v) && v >= 0 && v <= 1);
    // Mediana de retorno (bruta, SPY o neta de costes supuestos) por
    // debajo de -100 % es imposible en posiciones largas.
    const medianOk = (v: number | null | undefined) =>
        v === null || v === undefined || (Number.isFinite(v) && v >= -1);
    const excessMedianOk = (v: number | null | undefined) =>
        v === null || v === undefined || Number.isFinite(v);
    const summaryOk = (x: typeof s) =>
        count(x.picks_total) && count(x.picks_matured_90d) && count(x.picks_measured_90d) &&
        count(x.picks_missing_outcome_90d) && count(x.picks_missing_fx_90d) &&
        count(x.picks_stale_entry_90d) && count(x.distinct_tickers_measured_90d) &&
        count(x.cohorts_matured_90d) && count(x.cohorts_measured_90d) &&
        (x.min_cohorts_for_claim === undefined ||
            (Number.isInteger(x.min_cohorts_for_claim) && x.min_cohorts_for_claim > 0)) &&
        x.picks_measured_90d <= x.picks_matured_90d && x.picks_matured_90d <= x.picks_total &&
        // Cada maduro está en exactamente un cajón: medido, sin FX, precio
        // de entrada viejo o sin resultado. Si la suma no es el total de
        // maduros, los denominadores del panel no cuadran entre sí.
        x.picks_measured_90d + x.picks_missing_outcome_90d +
            (x.picks_missing_fx_90d ?? 0) + (x.picks_stale_entry_90d ?? 0) === x.picks_matured_90d &&
        (x.cohorts_measured_90d ?? 0) <= (x.cohorts_matured_90d ?? 0) &&
        (x.cohorts_measured_90d ?? 0) <= x.picks_measured_90d &&
        x.distinct_tickers_measured_90d <= x.picks_measured_90d &&
        // Sin medidos no hay mediana ni tasas que publicar; con medidos,
        // la mediana y las tasas existen (el motor las calcula juntas).
        (x.picks_measured_90d === 0
            ? x.median_pct_90d === null && x.share_beating_spy_90d === null && x.share_negative_90d === null
            : x.median_pct_90d !== null && x.share_beating_spy_90d !== null && x.share_negative_90d !== null) &&
        shareOk(x.share_beating_spy_90d) && shareOk(x.share_negative_90d) &&
        medianOk(x.median_pct_90d) && medianOk(x.median_spy_pct_90d) &&
        excessMedianOk(x.median_excess_vs_spy_90d) && medianOk(x.median_pct_90d_net_est) &&
        excessMedianOk(x.median_excess_vs_spy_90d_net_est);
    if (!summaryOk(s)) {
        return (
            <div className="mt-4 rounded-lg border border-gray-700/60 bg-surface-2/40 p-4 text-sm leading-6 text-gray-300">
                <p className="text-base font-semibold text-gray-100">{t('propicks.trackRecord.proofTitle')}</p>
                <p className="mt-1">{t('propicks.trackRecord.proofIncoherent')}</p>
            </div>
        );
    }
    const fxComparable = data.benchmark?.fx_applied === true;
    const top = data.summary_90d_top20;
    // Costes supuestos imposibles (bps negativos o >= 100 %) no se
    // publican: sin modelo de costes coherente no hay cifra neta.
    const bpsOk = (v: number | undefined) => v === undefined || (Number.isFinite(v) && v >= 0 && v < 10_000);
    const costModel = data.cost_model &&
        typeof data.cost_model.version === 'string' && data.cost_model.version.trim().length > 0 &&
        bpsOk(data.cost_model.round_trip_bps_usd) &&
        bpsOk(data.cost_model.round_trip_bps_non_usd_incl_fx) &&
        bpsOk(data.cost_model.round_trip_bps_benchmark)
        ? data.cost_model
        : null;
    // Cohortes: una por mes y con conteos que cuadran (pasaron dentro del
    // universo; viejos/no-USD dentro de los que pasaron). Una cohorte
    // imposible se omite, no arrastra cifras que no cuadran al panel.
    const cohortByMonth = new Map<string, NonNullable<TrackRecordResponse['cohorts']>[number]>();
    for (const c of Array.isArray(data.cohorts) ? data.cohorts : []) {
        const month = typeof c?.month === 'string' ? c.month.trim() : '';
        if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(month) || cohortByMonth.has(month)) continue;
        const counts = [c.universe_size, c.passed_count, c.entry_price_stale_gt_7d, c.non_usd_picks];
        if (!counts.every((v) => Number.isInteger(v) && v >= 0)) continue;
        if (c.passed_count > c.universe_size) continue;
        if (c.entry_price_stale_gt_7d > c.passed_count || c.non_usd_picks > c.passed_count) continue;
        if (typeof c.funnel_version !== 'string' || !c.funnel_version.trim()) continue;
        cohortByMonth.set(month, c);
    }
    const cohorts = [...cohortByMonth.values()].sort((a, b) => a.month.localeCompare(b.month));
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
                        <p className="mt-1 font-medium text-gray-300">{t('propicks.trackRecord.proofInsufficient', {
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
                    {top && summaryOk(top) && top.picks_measured_90d > 0 && (
                        <p className="mt-1">{t('propicks.trackRecord.proofMedianTop20', {
                            median: pctFmt(top.median_pct_90d), spy: pctFmt(top.median_spy_pct_90d),
                            excess: pctFmt(top.median_excess_vs_spy_90d), n: num(top.picks_measured_90d),
                        })}</p>
                    )}
                    {costModel && s.median_pct_90d_net_est !== null && (
                        <p className="mt-1">{t('propicks.trackRecord.proofNet', {
                            version: costModel.version.trim(), net: pctFmt(s.median_pct_90d_net_est),
                            excessNet: pctFmt(s.median_excess_vs_spy_90d_net_est),
                            bpsUsd: num(costModel.round_trip_bps_usd ?? 0),
                            bpsNonUsd: num(costModel.round_trip_bps_non_usd_incl_fx ?? 0),
                            bpsSpy: num(costModel.round_trip_bps_benchmark ?? 0),
                        })}</p>
                    )}
                </>
            )}
            {cohorts.length > 0 && (
                <ul className="mt-2 list-disc space-y-0.5 pl-5">
                    {cohorts.map((c) => (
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
    const { formatUserDateTime, formatMarketDate, formatNumber } = useFormat();
    const [data, setData] = useState<TrackRecordResponse | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [loading, setLoading] = useState(false);
    const [page, setPage] = useState(1);
    const [query, setQuery] = useState('');
    // Generación de carga: una respuesta vieja (cambio de idioma, doble
    // montaje) no pisa a la nueva ni apaga su «cargando».
    const loadGeneration = useRef(0);

    // useCallback: sin el, load era una funcion nueva en cada render y el
    // efecto de carga no podia declararla sin re-dispararse en bucle.
    const load = useCallback(async () => {
        const generation = ++loadGeneration.current;
        const current = () => loadGeneration.current === generation;
        setLoading(true);
        setError(null);
        setPage(1);
        // Tras un fallo, la tabla, el horizonte y el rótulo anteriores no son
        // el resultado de Actualizar. Tampoco deben reaparecer al reintentar.
        function fail(message: string) {
            if (!current()) return;
            setData(null);
            setError(message);
        }
        try {
            const result = await withTimeout(getTrackRecord(), TRACK_RECORD_LOAD_TIMEOUT_MS);
            if (!current()) return;
            if (result === null) fail(t('propicks.trackRecord.timeout'));
            else if ('error' in result) fail(t('propicks.trackRecord.loadError'));
            else {
                // Sin duplicados por selección (ticker+mes de entrada) ni
                // avisos repetidos: el conteo de filas es el de selecciones.
                const seen = new Set<string>();
                const picks = (Array.isArray(result.picks) ? result.picks : []).filter((pick) => {
                    // Identidad por empresa, no solo ticker: dos selecciones
                    // del mismo ticker en el mismo mes con company_id
                    // distinto son dos filas; colapsarlas por ticker
                    // dejaba 13 filas sin explicar (780 frente a 767).
                    const identity = pick.company_id != null ? `id:${pick.company_id}` : pick.ticker?.trim().toUpperCase();
                    const key = `${identity}-${pick.entry_month}`;
                    if (!pick.ticker?.trim() || seen.has(key)) return false;
                    seen.add(key);
                    return true;
                });
                const avisos = Array.isArray(result.avisos_pit)
                    ? [...new Map(result.avisos_pit
                        .map((aviso) => (typeof aviso === 'string' ? aviso.trim().replace(/\s+/g, ' ') : ''))
                        .filter(Boolean)
                        .map((aviso) => [aviso.toLowerCase(), aviso] as const)).values()]
                    : result.avisos_pit;
                setData({
                    ...result,
                    picks,
                    // Conteos imposibles no mandan en la vista: snapshots
                    // negativo/no entero se lee 0 y el horizonte cae al
                    // de 90 días del motor, nunca «A NaN días».
                    snapshots_count: Number.isInteger(result.snapshots_count) && result.snapshots_count >= 0
                        ? result.snapshots_count
                        : 0,
                    horizon_days: Number.isInteger(result.horizon_days) && result.horizon_days > 0
                        ? result.horizon_days
                        : 90,
                    history_label: typeof result.history_label === 'string' ? result.history_label.trim() : '',
                    avisos_pit: avisos,
                });
            }
        } catch {
            // Sin catch, un rechazo dejaba loading en true para siempre.
            fail(t('propicks.trackRecord.loadError'));
        } finally {
            if (current()) setLoading(false);
        }
    }, [t]);

    useEffect(() => {
        // Carga inicial tras montar: el setState de load no es síncrono en el efecto.
        queueMicrotask(() => void load());
    }, [load]);

    // Toda la columna «A 90 dias» pendiente: no hay ningun dato que mostrar
    // en ella (vivo A12: 717 filas con «— SPY — pendiente (28 feb 2027)»).
    const allHorizonPending = (data?.picks.length ?? 0) > 0 &&
        data!.picks.every((pick) => pick.pct_90d === null || pick.pct_90d === undefined || !Number.isFinite(pick.pct_90d));
    // La primera fecha en que la columna tendrá datos es la más temprana
    // válida, no la de la primera fila (la tabla va de reciente a antiguo).
    const generatedAt = typeof data?.generated_at === 'string' &&
        Number.isFinite(Date.parse(data.generated_at))
        ? formatUserDateTime(data.generated_at)
        : null;
    const hasUndeclaredCurrency = (data?.picks ?? []).some(
        (pick) => !isValidCurrencyCode(pick.currency));
    const horizonDate = data?.summary_90d?.first_horizon_date
        ?? data?.summary_90d?.next_horizon_date
        ?? (data?.picks ?? [])
        .map((pick) => pick.horizon_date)
        .filter((date): date is string => typeof date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(date))
        .sort()[0] ?? null;
    const normalizedQuery = query.trim().toLowerCase();
    const filteredPicks = (data?.picks ?? []).filter((pick) => !normalizedQuery
        || pick.ticker.toLowerCase().includes(normalizedQuery)
        || (pick.name ?? '').toLowerCase().includes(normalizedQuery)
        || pick.entry_month.includes(normalizedQuery)
        || pick.status.toLowerCase().includes(normalizedQuery));
    const pageCount = Math.max(1, Math.ceil(filteredPicks.length / TRACK_RECORD_PAGE_ROWS));
    const currentPage = Math.min(page, pageCount);
    const pagePicks = filteredPicks.slice(
        (currentPage - 1) * TRACK_RECORD_PAGE_ROWS, currentPage * TRACK_RECORD_PAGE_ROWS);
    const undeclaredCount = data?.counts?.currency_undeclared_rows
        ?? (data?.picks ?? []).filter((pick) => !isValidCurrencyCode(pick.currency)).length;
    const measured90 = data?.summary_90d?.picks_measured_90d;
    const total90 = data?.summary_90d?.picks_total ?? data?.picks.length ?? 0;

    return (
        <Card className="p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                    <h4 className="flex items-center gap-2 text-base font-bold text-gray-100">
                        <History aria-hidden="true" className="h-4 w-4 text-teal-400" />
                        {t('propicks.trackRecord.title')}
                        {data && data.snapshots_count > 0 && data.history_label && (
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

            {loading && !data && !error && (
                <p role="status" aria-busy="true" className="mt-4 text-sm text-gray-400">
                    {t('propicks.trackRecord.loading')}
                </p>
            )}

            {error && <p role="alert" className="mt-4 rounded-lg border border-red-700 bg-red-900/20 p-3 text-sm text-red-400">{error}</p>}

            {data && data.snapshots_count === 0 && data.picks.length === 0 && !error && (
                <div className="mt-4 rounded-lg border border-gray-700/60 bg-surface-2/40 p-6 text-center">
                    <p className="font-medium text-gray-300">{t('propicks.trackRecord.emptyTitle')}</p>
                    <p className="mt-2 text-sm text-gray-500">
                        {t('propicks.trackRecord.emptyBody')}
                    </p>
                </div>
            )}

            {data && !error && (data.snapshots_count > 0 || data.picks.length > 0) && <ProofPanel data={data} />}

            {data && !error && data.counts && (
                <p className="mt-2 text-sm text-gray-400" data-testid="track-record-counts">
                    {t('propicks.trackRecord.countsReconcile', {
                        registered: formatNumber(data.counts.registered_picks, { maximumFractionDigits: 0 }),
                        rows: formatNumber(data.counts.table_rows, { maximumFractionDigits: 0 }),
                        duplicates: formatNumber(data.counts.duplicates_collapsed, { maximumFractionDigits: 0 }),
                        withoutTicker: formatNumber(data.counts.without_ticker, { maximumFractionDigits: 0 }),
                    })}
                </p>
            )}
            {data && !error && measured90 !== undefined && total90 > 0 && (
                <p className="mt-2 rounded-lg border border-gray-700/60 bg-surface-1 px-3 py-2 text-sm leading-6 text-gray-200" data-testid="track-record-no-matured">
                    {measured90 > 0
                        ? t('propicks.trackRecord.maturedHistory', {
                            measured: formatNumber(measured90, { maximumFractionDigits: 0 }),
                            total: formatNumber(total90, { maximumFractionDigits: 0 }),
                            days: data.horizon_days,
                        })
                        : horizonDate
                            ? t('propicks.trackRecord.noMaturedHistoryNext', {
                                measured: formatNumber(measured90, { maximumFractionDigits: 0 }),
                                total: formatNumber(total90, { maximumFractionDigits: 0 }),
                                days: data.horizon_days,
                                date: formatMarketDate(horizonDate),
                            })
                            : t('propicks.trackRecord.noMaturedHistory', {
                                measured: formatNumber(measured90, { maximumFractionDigits: 0 }),
                                total: formatNumber(total90, { maximumFractionDigits: 0 }),
                                days: data.horizon_days,
                            })}
                </p>
            )}

            {data && !error && generatedAt && (
                <p className="mt-2 text-sm text-gray-400" data-testid="track-record-generated-at">
                    {t('propicks.trackRecord.generatedAt', { date: generatedAt })}
                </p>
            )}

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
                <label className="mt-3 block text-sm text-gray-300">
                    <span className="sr-only">{t('propicks.trackRecord.searchLabel')}</span>
                    <input
                        type="search"
                        value={query}
                        onChange={(e) => { setQuery(e.target.value); setPage(1); }}
                        placeholder={t('propicks.trackRecord.searchPlaceholder')}
                        aria-label={t('propicks.trackRecord.searchLabel')}
                        className="min-h-11 w-full rounded-md border border-gray-700 bg-gray-800 px-3 text-base text-gray-200 sm:text-sm"
                    />
                </label>
                {filteredPicks.length === 0 ? (
                    <p className="mt-3 text-sm text-gray-400" data-testid="track-record-no-results">
                        {t('propicks.trackRecord.noSearchResults', { query: query.trim(), total: formatNumber(data.picks.length, { maximumFractionDigits: 0 }) })}
                    </p>
                ) : (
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
                            {pagePicks.map((pick) => (
                                <PickRow key={`${pick.company_id ?? pick.ticker.trim().toUpperCase()}-${pick.entry_month}`} pick={pick} showHorizon={!allHorizonPending} />
                            ))}
                        </tbody>
                    </table>
                </OverflowScrollRegion>
                )}
                    {hasUndeclaredCurrency && (
                        <p className="mt-2 text-sm text-gray-400">
                            {t('propicks.trackRecord.currencyUndeclaredCount', {
                                count: formatNumber(undeclaredCount, { maximumFractionDigits: 0 }),
                            })}
                        </p>
                    )}
                    {filteredPicks.length > 0 && (
                        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                            <Button className="h-11" variant="outline" disabled={currentPage <= 1}
                                onClick={() => setPage(currentPage - 1)}>
                                {t('propicks.trackRecord.previous')}
                            </Button>
                            <span className="order-first w-full text-center text-sm text-gray-400 sm:order-none sm:w-auto" data-testid="track-record-page-info">
                                {t('propicks.trackRecord.pageInfo', {
                                    page: currentPage, pages: pageCount,
                                    from: (currentPage - 1) * TRACK_RECORD_PAGE_ROWS + 1,
                                    to: Math.min(currentPage * TRACK_RECORD_PAGE_ROWS, filteredPicks.length),
                                    filtered: formatNumber(filteredPicks.length, { maximumFractionDigits: 0 }),
                                    total: formatNumber(data.picks.length, { maximumFractionDigits: 0 }),
                                })}
                            </span>
                            <Button className="h-11" variant="outline" disabled={currentPage >= pageCount}
                                onClick={() => setPage(currentPage + 1)}>
                                {t('propicks.trackRecord.next')}
                            </Button>
                        </div>
                    )}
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

            {data && !error && (data.snapshots_count > 0 || data.picks.length > 0) && data.avisos_pit && data.avisos_pit.length > 0 && (
                <ul aria-label={t('propicks.trackRecord.measurementLimits')} className="mt-3 list-disc space-y-1 pl-5 text-sm leading-6 text-gray-400">
                    {data.avisos_pit.map((aviso) => (
                        <li key={aviso}>{aviso}</li>
                    ))}
                </ul>
            )}
        </Card>
    );
}
