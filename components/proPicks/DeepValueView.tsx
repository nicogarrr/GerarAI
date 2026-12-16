'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { AlertTriangle, Loader2, RefreshCw } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { InfoTip } from '@/components/ui/info-tip';
import { Card } from '@/components/ui/card';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import { isValidDateOnly } from '@/lib/format';
import { getDeepValue, type DeepValueItem, type DeepValueResult, type PropicksLoadCause } from '@/lib/actions/propicks-deep-value.actions';

/** Presupuesto de la lectura del cribado: la acción usa la lectura rápida
    del backend (~17 s en el peor caso: 8 s + reintento de 8 s). */
const DEEP_VALUE_LOAD_TIMEOUT_MS = 30_000;

/**
 * Acota la espera de una acción de servidor: si la acción se queda colgada
 * (cola de Next, transporte sin respuesta), la espera termina en error
 * declarado en vez de dejar la vista sin filas ni mensaje. Devuelve null
 * al agotar el presupuesto; la promesa perdedora sigue su curso sin tocar
 * el estado. Mismo patrón que DcaBacktestPanel/ProPicksTabs para el backtest.
 */
function withTimeout<T>(promise: Promise<T>, ms: number): Promise<T | null> {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const timeout = new Promise<null>((resolve) => {
        timer = setTimeout(() => resolve(null), ms);
    });
    return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
}

/** Tope de P/B; la etiqueta («P/B ≤ 1,0» / «P/B ≤ 1.0») sigue el idioma elegido. */
const PB_OPTIONS = [0.5, 1.0, 1.5, 2.0];
/** Umbral mínimo de dividendo (0 = cualquiera); la etiqueta se compone en el idioma elegido. */
const YIELD_OPTIONS = [0, 0.03, 0.05, 0.08];



function YieldCell({ item }: { item: DeepValueItem }) {
    const t = useT();
    const { formatPercent } = useFormat();
    if (item.dividend_yield === null) {
        return <span className="text-sm text-gray-500">{t('propicks.deepValue.na')}</span>;
    }
    return (
        <div className="flex flex-col gap-1">
            <span className="text-sm font-semibold text-gray-100">
                {formatPercent(item.dividend_yield)}
            </span>
            {item.desacuerdo_fuentes && item.finnhub_yield_indicated !== null && (
                <span className="inline-flex w-fit items-center gap-1 rounded border border-gray-600/60 bg-gray-700/20 px-1.5 py-0.5 text-xs text-gray-400">
                    <AlertTriangle aria-hidden="true" className="h-3 w-3" />
                    {t('propicks.deepValue.sourcesDisagree', { value: formatPercent(item.finnhub_yield_indicated) })}
                </span>
            )}
            {item.yield_extremo_revisar && (
                <span className="inline-flex w-fit items-center gap-1 rounded border border-gray-600/60 bg-gray-700/20 px-1.5 py-0.5 text-xs text-gray-400">
                    <AlertTriangle aria-hidden="true" className="h-3 w-3" />
                    {t('propicks.deepValue.yieldExtreme')}
                </span>
            )}
        </div>
    );
}

export default function DeepValueView() {
    const t = useT();
    const locale = useLocale();
    const { formatMarketDate, formatNumber, formatPercent } = useFormat();
    const [data, setData] = useState<DeepValueResult | null>(null);
    // Error con causa: en vivo (2026-12-11) tras ~12 s solo salia
    // «No se pudo cargar el cribado deep value.» y «Actualizar» repetia el
    // mismo error sin decir si era limite, servidor o cribado vacio.
    const [error, setError] = useState<{ message: string; cause?: PropicksLoadCause } | null>(null);
    const [loading, setLoading] = useState(false);
    const [pbMax, setPbMax] = useState(1.0);
    const [yieldMin, setYieldMin] = useState(0);
    // Una respuesta tardía de un intento anterior (cambio de filtro,
    // reintento tras timeout) no puede pisar el estado del intento vigente.
    const requestId = useRef(0);

    const changeFilter = (current: number, next: number, set: (value: number) => void) => {
        if (current === next) return;
        ++requestId.current;
        setData(null);
        setError(null);
        setLoading(true);
        set(next);
    };

    const load = useCallback(async () => {
        const request = ++requestId.current;
        setLoading(true);
        setError(null);
        try {
            const result = await withTimeout(getDeepValue(pbMax, yieldMin), DEEP_VALUE_LOAD_TIMEOUT_MS);
            if (request !== requestId.current) return;
            if (result === null) {
                // En vivo (2026-12-11) el cribado no devolvió ninguna fila
                // con ningún filtro y sin mensaje: la acción no resolvía ni
                // fallaba y no había presupuesto propio.
                setError({ message: t('propicks.deepValue.timeout') });
            } else if ('error' in result) {
                setError({ message: t('propicks.deepValue.loadError'), cause: result.cause });
            } else {
                setData(result);
            }
        } catch {
            // Sin catch, un rechazo dejaba loading en true para siempre.
            if (request !== requestId.current) return;
            setError({ message: t('propicks.deepValue.loadError') });
        } finally {
            if (request === requestId.current) setLoading(false);
        }
    }, [pbMax, yieldMin, t]);

    useEffect(() => {
        queueMicrotask(() => void load());
    }, [load]);

    // RM-16: la fecha de la tabla es la MÁS reciente VÁLIDA, no la primera
    // fila. Una fecha declarada inválida («2026-13-99», texto) no manda en el
    // máximo ni se pinta: se descarta explícitamente.
    const asOf = [...(data?.resultados ?? []), ...(data?.pendientes_revision ?? [])]
        .map((row) => row.metric_as_of)
        .filter(isValidDateOnly)
        .sort()
        .at(-1) ?? null;

    return (
        <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <h3 className="flex items-center gap-1 text-lg font-bold text-gray-100">{t('propicks.deepValue.title')}<InfoTip label={t('propicks.deepValue.title')}><p>{data?.rotulo ?? t('propicks.deepValue.label')}</p></InfoTip></h3>
                <Button onClick={load} disabled={loading} variant="outline" className="h-11 gap-2">
                    {loading ? <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" /> : <RefreshCw aria-hidden="true" className="h-4 w-4" />}
                    {t('propicks.deepValue.refresh')}
                </Button>
            </div>

            <div className="flex flex-wrap gap-2">
                {PB_OPTIONS.map((value) => ({
                    value,
                    label: `P/B ≤ ${formatNumber(value, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}`,
                })).map((option) => (
                    <Button
                        key={option.value}
                        variant={pbMax === option.value ? 'default' : 'outline'}
                        className="h-11"
                        aria-pressed={pbMax === option.value}
                        onClick={() => changeFilter(pbMax, option.value, setPbMax)}
                    >
                        {option.label}
                    </Button>
                ))}
                {YIELD_OPTIONS.map((value) => ({
                    value,
                    label: value === 0 ? t('propicks.deepValue.anyDividend') : t('propicks.deepValue.minDividend', { value: formatPercent(value, { digits: 0 }) }),
                })).map((option) => (
                    <Button
                        key={option.value}
                        variant={yieldMin === option.value ? 'default' : 'outline'}
                        className="h-11"
                        aria-pressed={yieldMin === option.value}
                        onClick={() => changeFilter(yieldMin, option.value, setYieldMin)}
                    >
                        {option.label}
                    </Button>
                ))}
            </div>

            {loading && !data && (
                <Card aria-busy="true" className="flex items-center gap-3 rounded-lg border border-gray-700 bg-gray-800/50 p-6 text-gray-300" data-testid="deep-value-loading">
                    <Loader2 aria-hidden="true" className="h-5 w-5 shrink-0 animate-spin text-teal-400" />
                    <span role="status">{t('propicks.deepValue.loading')}</span>
                </Card>
            )}

            {error && (
                <Card className="rounded-lg border border-red-700 bg-red-900/20 p-4 text-sm text-red-400">
                    <p role="alert">{error.message}</p>
                    {error.cause && (
                        <p className="mt-1 text-xs text-red-300/90">
                            {error.cause === 'rate_limit' ? t('propicks.deepValue.causeRateLimit') : t('propicks.deepValue.causeServer')}
                        </p>
                    )}
                    <Button onClick={load} disabled={loading} variant="outline" className="mt-3 h-11 gap-2">
                        {loading ? <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" /> : <RefreshCw aria-hidden="true" className="h-4 w-4" />}
                        {t('propicks.deepValue.refresh')}
                    </Button>
                </Card>
            )}

            {!loading && !error && data && data.resultados.length === 0 && !(data.pendientes_revision?.length) && (
                <Card className="p-4 text-sm text-gray-400">
                    <p>{t('propicks.deepValue.empty')}</p>
                    {/* El vacío es por filtro: se declara con qué filtro activo,
                        con las mismas etiquetas de los botones de arriba. */}
                    <p className="mt-2 text-xs text-gray-500">
                        {`P/B ≤ ${formatNumber(pbMax, { minimumFractionDigits: 1, maximumFractionDigits: 1 })} · ${yieldMin === 0 ? t('propicks.deepValue.anyDividend') : t('propicks.deepValue.minDividend', { value: formatPercent(yieldMin, { digits: 0 }) })}`}
                    </p>
                    <Button onClick={load} disabled={loading} variant="outline" className="mt-3 h-11 gap-2">
                        {loading ? <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" /> : <RefreshCw aria-hidden="true" className="h-4 w-4" />}
                        {t('propicks.deepValue.refresh')}
                    </Button>
                </Card>
            )}

            {asOf && (
                <p className="text-xs text-gray-500" data-testid="deep-value-asof">{t('propicks.deepValue.asOf', { date: formatMarketDate(asOf, { day: 'numeric', month: 'long', year: 'numeric' }) })}</p>
            )}

            {data && <DeepValueResultSections data={data} />}
        </div>
    );
}


function DeepValueCards({ items, pending = false }: { items: DeepValueItem[]; pending?: boolean }) {
    const t = useT();
    const { formatMarketDate, formatNumber } = useFormat();
    const formatPb = (value: number) => value > 0 && value < 0.01
        ? `<${formatNumber(0.01, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}x`
        : `${formatNumber(value, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}x`;
    return (
            <div className="grid gap-3 sm:grid-cols-2">
                {items.map((item) => (
                    <Card key={item.ticker} className="flex min-w-0 flex-col gap-2 rounded-lg border border-gray-700 bg-gray-800/50 p-4">
                        <div className="flex items-baseline justify-between gap-2">
                            <div className="min-w-0">
                                <span className="font-bold text-teal-300">{item.ticker}</span>{' '}
                                <span className="truncate text-sm text-gray-300">{item.name}</span>
                            </div>
                            {!pending && item.score !== null && <span className="flex-none text-sm font-semibold text-gray-100">{t('propicks.deepValue.points', { value: formatNumber(item.score) })}</span>}
                        </div>
                        {pending && <p className="text-sm font-medium text-gray-400">{t('propicks.deepValue.reviewPending')}</p>}
                        {item.review_reasons?.includes('pb_split_basis_unverified') && <p className="text-xs text-gray-400">{t('propicks.deepValue.reviewSplitBasis')}</p>}
                        {item.review_reasons?.some((r) => r === 'pb_status_unverified' || r === 'pb_split_factor_invalid' || r === 'pb_inputs_inconsistent' || r === 'pb_price_stale_or_invalid') && <p className="text-xs text-gray-400">{t('propicks.deepValue.reviewPbStatus')}</p>}
                        {item.review_reasons?.includes('dividend_non_recurring') && <p className="text-xs text-gray-400">{t('propicks.deepValue.reviewNonRecurring')}</p>}
                        {item.sector && <p className="text-xs text-gray-500">{item.sector} · {item.exchange}</p>}
                        <div className="grid grid-cols-2 gap-2">
                            <div>
                                <p className="text-xs text-gray-500">P/B{item.pb_fiscal_year ? ` ${t('propicks.deepValue.bookFy', { year: item.pb_fiscal_year })}` : ''}</p>
                                <p className="text-sm font-semibold text-gray-100">{formatPb(item.price_to_book)}</p>
                                {item.pb_price_date && <p className="text-xs text-gray-500">{t('propicks.deepValue.priceAsOf', { date: formatMarketDate(item.pb_price_date) })}</p>}
                            </div>
                            <div>
                                <p className="text-xs text-gray-500">{t('propicks.deepValue.dividendTtm')}</p>
                                <YieldCell item={item} />
                            </div>
                        </div>
                    </Card>
                ))}
            </div>
    );
}

/** Pure result view, also used to verify the exact rendered cards offline. */
export function DeepValueResultSections({ data }: { data: DeepValueResult }) {
    const t = useT();
    // Older API payloads still contain flagged rows in resultados. Quarantine
    // them during a rolling deployment too; never display their old score.
    const needsReview = (item: DeepValueItem) => item.score === null || Boolean(
        item.desacuerdo_fuentes || item.yield_extremo_revisar || item.review_reasons?.length
    );
    const ranked = data.resultados.filter((item) => !needsReview(item));
    const pending = [...new Map([
        ...(data.pendientes_revision ?? []), ...data.resultados.filter(needsReview),
    ].map((item) => [item.ticker, item])).values()];
    return <div className="space-y-6">
        <section data-testid="deep-value-ranked" aria-label={t('propicks.deepValue.rankedTitle')}>
            {ranked.length > 0 && <h4 className="mb-3 font-semibold text-gray-100">{t('propicks.deepValue.rankedTitle')}</h4>}
            {ranked.length === 0 && pending.length > 0 && <p className="text-sm text-gray-400">{t('propicks.deepValue.noRanked')}</p>}
            <DeepValueCards items={ranked} />
        </section>
        {pending.length > 0 && <section data-testid="deep-value-review" aria-label={t('propicks.deepValue.reviewTitle')} className="space-y-3">
            <h4 className="flex items-center gap-1 font-semibold text-gray-400">{t('propicks.deepValue.reviewTitle')}<InfoTip label={t('propicks.deepValue.reviewTitle')}><p>{t('propicks.deepValue.reviewNote')}</p></InfoTip></h4>
            <DeepValueCards items={pending} pending />
        </section>}
    </div>;
}
