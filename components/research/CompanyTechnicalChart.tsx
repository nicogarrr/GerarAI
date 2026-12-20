'use client';

import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import type { AutoscaleInfo, IChartApi, IPriceLine, ISeriesApi, ISeriesMarkersPluginApi, SeriesMarker, Time, UTCTimestamp } from 'lightweight-charts';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';
import { isValidCurrencyCode, type Formatters } from '@/lib/format';
import { useFormat, useT } from '@/lib/i18n/client';
import { intlLocale } from '@/lib/i18n/locale';
import type { TranslateFn } from '@/lib/i18n/translate';
import type { TranslationKey } from '@/lib/i18n/t';
import { getCompanyChartHistory, type CompanyChartHistory, type CompanyChartBar } from '@/lib/actions/company-chart.actions';
import MobileCollapse from '@/components/ui/mobile-collapse';
import { AdvancedDetail, useExperienceMode } from '@/components/ui/experience-mode';
import { TRADINGVIEW_URL } from '@/lib/market/candles';
import { CHART_RANGES, MAX_CHART_RANGE, type CompanyChartRange } from '@/lib/market/chart-ranges';
import { normalizeChartPriceUnits } from '@/lib/market/chart-price-units';
import { adx, cleanBars, dailyPivots, fibonacci, hasOHLC, mergeDailyBars, preferCandlesticks, rangeBars, sma, structure } from '@/lib/market/technical';
import { fetchChartEvents } from '@/lib/research/chart-events-fetch';
import type { ChartEvents } from '@/lib/actions/price-events.actions';
import { useChartCanvasColors, useForcedColors, withAlpha, type ChartColorKey } from '@/lib/charts/chart-colors';
import { barDayChange, chartClickDay, barsSince, detectMovements, eventsInRange, markerSize, markersForBars, movementEvents, markersByDay, targetDistancePercent, volumeSpikeFlags, type PriceEventKind } from '@/lib/market/price-events';
import { isClosedCandle } from '@/lib/market/candle-close';
import { extendedQuoteLabel, type ExtendedQuote } from '@/lib/market/extended-quote';
import { headerPriceDiffers, headerPriceInChartUnit, reconcileChartWithHeader, type HeaderChartQuote } from '@/lib/market/header-chart-price';
import { priceSourceLabel } from '@/lib/market/price-provenance';
import { PriceDataTable } from './PriceDataTable';
import { PriceEventsPanel } from '@/components/research/PriceEventsPanel';
import TechnicalSignalsCard from '@/components/research/TechnicalSignalsCard';
import ChartLoadRecovery from './ChartLoadRecovery';
import { CHART_LOAD_LIMIT_MS, loadChartEngine } from './technical-chart-chunks';
import { storedEventText } from '@/lib/market/price-events-text';
import { fairValueLabelText } from '@/lib/portfolio/holding-signals';
import { convertWithPortfolioFx } from '@/lib/analyst-target-currency';
import { assessSafetyMargin, safetyMarginPercentDigits, valuationSummaryText } from '@/lib/research/valuation-summary';

function price(value: number, currency: string | null, { formatMoney, formatNumber }: Pick<Formatters, 'formatMoney' | 'formatNumber'>) {
    return isValidCurrencyCode(currency) ? formatMoney(value, currency) : formatNumber(value);
}

/** Etiqueta visible de cada rango (el valor interno sigue en español: «1A», «Máx»). */
const RANGE_KEYS: Record<CompanyChartRange, TranslationKey> = {
    '1D': 'research.chart.range1D', '5D': 'research.chart.range5D', '1M': 'research.chart.range1M', '6M': 'research.chart.range6M',
    YTD: 'research.chart.rangeYTD', '1A': 'research.chart.range1A', '5A': 'research.chart.range5A', [MAX_CHART_RANGE]: 'research.chart.rangeMax',
};

/** structure() devuelve la palabra española de referencia; aquí se traduce al mostrarla. */
const TREND_KEYS: Record<ReturnType<typeof structure>, TranslationKey> = {
    Alcista: 'research.chart.trendUp', Bajista: 'research.chart.trendDown', Mixta: 'research.chart.trendMixed', 'Sin datos': 'research.chart.noData',
};

function sideKey(close: number, average: number): 'above' | 'below' | 'at' {
    return close > average ? 'above' : close < average ? 'below' : 'at';
}

function readingLines(t: TranslateFn, trend: ReturnType<typeof structure>) {
    return trend === 'Alcista' ? t('research.chart.structureUp') : trend === 'Bajista' ? t('research.chart.structureDown') : t('research.chart.structureMixed');
}

type ChartProps = {
    snapshot: CompanyMarketSnapshot;
    defaultRange?: CompanyChartRange;
    defaultChartType?: 'line' | 'candles';
    /** Cotización de cabecera (misma que pinta el precio grande): el gráfico
     *  se reconcilia con ella en vez de enseñar otra cifra sin sesión. */
    headerQuote?: ExtendedQuote | null;
};

export default function CompanyTechnicalChart(props: ChartProps) {
    // No arrastrar objetivo, coste medio ni barras de la empresa anterior
    // mientras se cargan (o fallan) los datos de la siguiente.
    return <TickerChart key={props.snapshot.ticker} {...props} />;
}

function TickerChart({ snapshot, defaultRange = '1M', defaultChartType = 'line', headerQuote = null }: ChartProps) {
    const t = useT();
    // Misma fuente de color que el canvas (chips de lineas de precio en HTML).
    const canvasColors = useChartCanvasColors();
    // Densidad real por nivel en la ficha (mismo dato, distinta
    // densidad): Simple ve el gráfico y la lectura en llano, con
    // SMA50/ADX/Fibonacci y las señales técnicas plegadas tras un toque
    // de 44 px; Intermedio ve las métricas y pliega Fibonacci/señales;
    // Experto lo ve todo abierto, sin resumen llano.
    const experienceMode = useExperienceMode();
    const isSimple = experienceMode === 'principiante';
    const fmt = useFormat();
    const { formatMarketDate, formatNumber } = fmt;
    const [retry, setRetry] = useState(0);
    const [cooldown, setCooldown] = useState<{ until: number; ready: boolean } | null>(() =>
        snapshot.historyRetryAt === undefined ? null : { until: snapshot.historyRetryAt, ready: false },
    );
    const [range, setRange] = useState<CompanyChartRange>(defaultRange);
    const [chartType, setChartType] = useState<'line' | 'candles'>(defaultChartType);
    const daily = useMemo(() => normalizeChartPriceUnits(cleanBars(snapshot.history), { ticker: snapshot.ticker, currency: snapshot.currency, candleCurrency: snapshot.historyCurrency }), [snapshot.history, snapshot.ticker, snapshot.currency, snapshot.historyCurrency]);
    const bars = daily.bars;
    const [remote, setRemote] = useState<{ range: CompanyChartRange; attempt: number; data: CompanyChartHistory | null } | null>(null);
    const response = remote?.range === range && (remote.attempt === retry || (cooldown && remote.data?.bars.length)) ? remote : null;
    const requestState = !response ? 'loading' : response.data ? 'ready' : 'error';
    const localRange = range === '1M' || range === '6M' || range === 'YTD' || range === '1A';
    const localRangeBars = useMemo(
        () => localRange ? rangeBars(bars, range as '1M' | '6M' | 'YTD' | '1A') : [],
        [bars, localRange, range],
    );
    // Si la serie local no alcanza ni dos velas, el lienzo salía vacío aunque
    // el proveedor remoto sí tuviera el rango. Se pide remoto también para
    // 1M/6M/YTD/1A cuando la serie guardada es insuficiente.
    const needsRemote = !localRange || localRangeBars.length < 2;
    useEffect(() => {
        if (!needsRemote || cooldown) return;
        let cancelled = false;
        getCompanyChartHistory(snapshot.ticker, range).then((data) => {
            if (cancelled) return;
            if (data.retryAt !== undefined) setCooldown({ until: data.retryAt, ready: false });
            setRemote({ range, attempt: retry, data });
        }).catch(() => { if (!cancelled) setRemote({ range, attempt: retry, data: null }); });
        return () => { cancelled = true; };
    }, [snapshot.ticker, range, needsRemote, retry, cooldown]);
    const retryAt = cooldown?.until;
    useEffect(() => {
        if (retryAt === undefined) return;
        let timer: ReturnType<typeof setTimeout>;
        const schedule = () => {
            timer = setTimeout(() => {
                if (Date.now() < retryAt) schedule();
                else setCooldown((current) => current?.until === retryAt ? { ...current, ready: true } : current);
            }, Math.min(2_147_483_647, Math.max(0, retryAt - Date.now())));
        };
        schedule();
        return () => clearTimeout(timer);
    }, [retryAt]);
    const remotePrices = useMemo(() => normalizeChartPriceUnits(response?.data?.bars ?? [], { ticker: snapshot.ticker, currency: snapshot.currency, candleCurrency: response?.data?.currency ?? null }), [response, snapshot.ticker, snapshot.currency]);
    const [sinceBuy, setSinceBuy] = useState(false);
    const [chartEvents, setChartEvents] = useState<{ key: string; data: ChartEvents } | null>(null);
    // El remoto de 1M/6M/YTD/1A llega con la ventana completa (366 días); se
    // recorta al rango pedido para no rotular 252 sesiones como «1M».
    const remoteRangeBars = useMemo(() => {
        if (!needsRemote) return [];
        if (range === '1D' || range === '5D' || range === '5A' || range === MAX_CHART_RANGE) return remotePrices.bars;
        return rangeBars(remotePrices.bars, range as '1M' | '6M' | 'YTD' | '1A');
    }, [needsRemote, range, remotePrices]);
    const rangeVisible = useMemo(() => needsRemote ? remoteRangeBars : localRangeBars, [localRangeBars, needsRemote, remoteRangeBars]);
    const visibleCurrency = needsRemote ? remotePrices.currency : daily.currency;
    // Serie declarada del tramo visible: velas del proveedor (ajustadas por
    // splits), no la serie canonica de cierres oficiales que evaluan las
    // alertas. Sin declararla, el ultimo cierre del grafico y el precio
    // evaluado de la alerta parecian el mismo dato con dos valores.
    const visibleSource = needsRemote ? response?.data?.source ?? null : snapshot.historySource ?? null;
    const hourly = range === '1D' || range === '5D';
    // Reconciliación cabecera ↔ gráfico (header-chart-price): en sesión
    // regular el último punto diario ES el precio de cabecera (misma
    // cifra, hora y sesión; la serie del snapshot puede ir ~15 min por
    // detrás y venir de otra fuente). En pre/post/nocturna la vela
    // regular no se pisa: ese precio se declara aparte con su sesión.
    // Intradía (1D/5D) no se reescribe: se declara igual si difiere.
    const headerQuoteInput = useMemo<HeaderChartQuote | null>(() => headerQuote ? {
        price: headerQuote.price, currency: headerQuote.currency, source: headerQuote.source,
        timestamp: headerQuote.timestamp, tradingDate: headerQuote.trading_date,
        priceSession: headerQuote.price_session, open: headerQuote.open,
        high: headerQuote.high, low: headerQuote.low, metricsSession: headerQuote.metrics_session,
    } : null, [headerQuote]);
    const reconciled = useMemo(
        () => hourly ? null : reconcileChartWithHeader(rangeVisible, headerQuoteInput, visibleCurrency),
        [hourly, rangeVisible, headerQuoteInput, visibleCurrency],
    );
    const reconciledVisible = reconciled?.bars ?? rangeVisible;
    const visible = useMemo(() => sinceBuy ? barsSince(reconciledVisible, chartEvents?.data.firstBuyDate) : reconciledVisible, [reconciledVisible, sinceBuy, chartEvents]);
    // Misma fuente para gráfico y lectura: si el gráfico ya pidió velas
    // diarias remotas (5A/Máx o serie local insuficiente), la lectura y
    // las señales se calculan sobre la serie fusionada local+remota, no
    // solo sobre la local del snapshot. Antes el gráfico remoto pintaba
    // bien y la lectura decía «sin datos» con la serie local corta o
    // solo con cierres. Intradía (1D/5D) no entra: son barras horarias.
    // useMemo: como dependencia de readingBars, el condicional desnudo
    // creaba un [] nuevo en cada render (exhaustive-deps); con memo la
    // identidad solo cambia si cambia la serie remota o la divisa.
    const readingRemote = useMemo(
        () => !hourly && remotePrices.bars.length > 0
            && (!daily.currency || daily.currency === remotePrices.currency)
            ? remotePrices.bars : [],
        [hourly, remotePrices, daily.currency],
    );
    const readingCurrency = readingRemote.length ? (daily.currency ?? remotePrices.currency) : daily.currency;
    const readingBars = useMemo(
        () => reconcileChartWithHeader(
            readingRemote.length ? mergeDailyBars(bars, readingRemote) : bars,
            headerQuoteInput, readingCurrency,
        ).bars,
        [bars, readingRemote, headerQuoteInput, readingCurrency],
    );
    const candlesAvailable = preferCandlesticks(visible, hourly);
    // «Precio y eventos»: eventos guardados del tramo visible (solo base de datos) sobre las mismas velas.
    const firstDay = visible[0]?.date.slice(0, 10);
    const lastDay = visible.at(-1)?.date.slice(0, 10);
    const eventsKey = firstDay && lastDay ? `${snapshot.ticker}|${firstDay}|${lastDay}` : null;
    useEffect(() => {
        if (!eventsKey || !firstDay || !lastDay) return;
        let cancelled = false;
        fetchChartEvents(snapshot.ticker, firstDay, lastDay).then((data) => {
            if (!cancelled) setChartEvents({ key: eventsKey, data });
        }).catch(() => undefined);
        return () => { cancelled = true; };
    }, [eventsKey, snapshot.ticker, firstDay, lastDay]);
    const eventData = chartEvents?.data ?? null;
    // Eventos y aviso de recorte describen UN tramo (desde/hasta de su
    // clave): al cambiar de rango, los del tramo anterior no valen para
    // el nuevo — el aviso de recorte de 1M se quedaba pegado en 6M y la
    // lista de 6M se presentaba completa con solo los eventos de 1M,
    // para siempre si la nueva lectura fallaba (catch sin limpiar). Solo
    // se pintan si la clave coincide con el tramo visible; objetivo,
    // valor justo, coste medio y primera compra no dependen del tramo y
    // se conservan sin parpadeo (TickerChart se remonta por ticker).
    const rangeEventData = chartEvents?.key === eventsKey ? chartEvents.data : null;
    // Líneas de precio en la unidad visible: las velas ya vienen normalizadas
    // a la unidad mayor (GBp→GBP ÷100), pero objetivo, valor justo y coste
    // medio llegan en la unidad de su fuente. Comparar códigos tal cual
    // perdía la línea en subunidad y el coste medio (sin divisa en el
    // contrato) se pintaba ×100. Conversión exacta de subunidad con el
    // helper compartido; otra divisa sin tipo de cambio no se pinta.
    const inVisibleUnit = (value: number | null | undefined, currency: string | null | undefined): number | null => {
        if (value == null || !Number.isFinite(value) || value <= 0) return null;
        if (!currency) return value;
        if (!visibleCurrency) return null;
        return convertWithPortfolioFx(value, currency, visibleCurrency, null, null);
    };
    const target = inVisibleUnit(eventData?.target, eventData?.targetCurrency);
    const rawAverageCost = eventData?.averageCost ?? null;
    const averageCost = inVisibleUnit(rawAverageCost, eventData?.averageCostCurrency);
    // Aviso de calidad del dato: solo cuando hay posición pero el coste medio no es comparable
    // (sin línea «Tu precio medio»). No es una etiqueta de fuente.
    // Con estimación derivada la línea se dibuja Y su aviso se enseña:
    // ocultarlo la presentaba como coste verificado.
    const holdingNotice = eventData?.holdingNotice
        ?? (averageCost == null && rawAverageCost != null ? t('research.chart.holdingNotice') : null);
    // Aviso de recorte del timeline (#6009): el tramo puede no mostrar todos
    // los eventos. Distinto del holdingNotice (calidad del coste medio).
    const eventsNotice = rangeEventData?.eventsNotice ?? null;
    // Distancia al objetivo (objetivo frente al último precio del tramo), junto a la etiqueta de la línea:
    // sustituye al antiguo panel «Distancia al objetivo» bajo el precio (lo pidió el dueño, 3-nov-2026).
    const lastClose = visible.at(-1)?.close ?? null;
    // Etiqueta de sesión/hora/fuente del precio del gráfico: la misma
    // que la cabecera cuando el último punto es su cotización regular;
    // si no, el cierre/última vela diaria con su fecha y su serie. Y si
    // la cabecera trae otro precio (pre/post/nocturna, o intradía por
    // detrás), se declara esa cifra con su sesión en vez de dejar dos
    // precios distintos sin explicación en la misma pantalla.
    const headerLabelRaw = headerQuote ? extendedQuoteLabel(headerQuote, fmt.locale) : null;
    const headerLabel = headerLabelRaw && headerLabelRaw !== fmt.na ? headerLabelRaw : null;
    const headerSource = priceSourceLabel(headerQuote?.source);
    const headerPrice = headerPriceInChartUnit(headerQuoteInput, visibleCurrency);
    const syncedWithHeader = reconciled?.mode === 'synced' && headerLabel !== null;
    const showHeaderPrint = !syncedWithHeader && headerLabel !== null
        && headerPriceDiffers(headerPrice, lastClose);
    const lastBar = visible.at(-1) ?? null;
    const lastBarClosed = lastBar
        ? isClosedCandle(lastBar.date, { symbol: snapshot.ticker, currency: snapshot.currency })
        : true;
    const seriesSourceText = visibleSource ? ` · ${t('research.chart.seriesSource', { source: visibleSource })}` : '';
    const chartPriceLabel = hourly
        ? `${t('research.chart.hourlyUtc')}${lastBar ? ` · ${formatMarketDate(lastBar.date)}` : ''}${seriesSourceText}`
        : syncedWithHeader
            ? `${headerLabel}${headerSource ? ` · ${headerSource}` : ''}${visibleSource && visibleSource !== headerSource ? seriesSourceText : ''}`
            : lastBar
                ? `${t(lastBarClosed ? 'research.headerQuote.chartClose' : 'research.headerQuote.chartLastCandle')} · ${formatMarketDate(lastBar.date)}${seriesSourceText}`
                : `${t('research.chart.daily')}${seriesSourceText}`;
    const spikes = useMemo(() => volumeSpikeFlags(visible), [visible]);
    const [hiddenKinds, setHiddenKinds] = useState<ReadonlySet<PriceEventKind>>(() => new Set());
    // Burbujas de eventos en el gráfico (auditoría 8, hallazgo 4): se pueden
    // ocultar del todo desde el panel; por defecto se muestran, ya debajo de
    // la línea (PriceCanvas) en vez de encima tapándola.
    const [showMarkers, setShowMarkers] = useState(true);
    const [focusDate, setFocusDate] = useState<string | null>(null);
    const [selectedDay, setSelectedDay] = useState<string | null>(null);
    const storedEvents = useMemo(() => eventsInRange((rangeEventData?.events ?? []).map((event) => storedEventText(event, fmt.locale)), firstDay, lastDay), [rangeEventData, firstDay, lastDay, fmt.locale]);
    // «¿Por qué se movió?»: los días de movimiento fuerte se listan con lo que pasó alrededor.
    const rangeEvents = useMemo(() => hourly ? storedEvents : eventsInRange([...storedEvents, ...movementEvents(detectMovements(visible), storedEvents, t, fmt.locale)], firstDay, lastDay), [storedEvents, visible, hourly, firstDay, lastDay, t, fmt.locale]);
    const markers = useMemo(() => hourly ? [] : markersByDay(rangeEvents, hiddenKinds), [rangeEvents, hiddenKinds, hourly]);
    // Valor justo canónico (tesis/motor) como línea propia: solo si su divisa
    // es la del tramo visible; sin tipo de cambio inventado no se pinta.
    const fairValue = useMemo(() => {
        const raw = eventData?.fairValue;
        if (!raw) return null;
        const converted = raw.currency && visibleCurrency
            ? convertWithPortfolioFx(raw.value, raw.currency, visibleCurrency, null, null)
            : raw.currency ? null : raw.value;
        return converted != null && Number.isFinite(converted) && converted > 0
            ? { ...raw, value: converted } : null;
    }, [eventData, visibleCurrency]);

    const priceLines = useMemo(() => {
        // El último cierre se lee de `visible` dentro del memo: como
        // dependencia suelta (visible.at(-1)?.close) el compilador de
        // React lo marcaba mutable y saltaba preserve-manual-memoization.
        const lastClose = visible.at(-1)?.close ?? null;
        const targetDistanceRaw = target != null ? targetDistancePercent(target, lastClose) : null;
        const targetDistance = targetDistanceRaw !== null && targetDistanceRaw >= -80 && targetDistanceRaw <= 400
            ? targetDistanceRaw : null;
        // El % de la línea de valor justo es el MISMO margen de seguridad
        // canónico de la cabecera/tarjeta, (V-P)/V con la misma guarda
        // (assessSafetyMargin: publicable, vigente, banda 0,2x-5x y suelo
        // de señal ratio >0,5x), no el potencial (V-P)/P del objetivo de
        // analistas. Antes el gráfico pintaba el potencial sin nombrar la
        // fórmula (-41,6 %) junto al margen de la ficha (-71,6 %) para el
        // mismo valor y precio: dos cifras con el mismo aspecto y distinta
        // definición (re-test AAPL 20-dic-2026). El precio es el último
        // cierre visible, reconciliado con la cabecera en sesión regular.
        const fairMargin = fairValue && lastClose != null
            ? assessSafetyMargin(lastClose, visibleCurrency, {
                value: fairValue.value, currency: visibleCurrency, label: fairValue.label,
                as_of: null, publishable: fairValue.publishable, stale: fairValue.stale,
            }).value
            : null;
        const fairDistance = fairMargin === null ? null : fairMargin * 100;
        return [
            ...(fairValue ? [fairValuePriceLine(fairValue.value, valuationSummaryText(fairValueLabelText(fairValue.label, fmt.locale), fmt.locale), fairDistance, t, fmt, safetyMarginPercentDigits(fairMargin))] : []),
            ...(target != null ? [targetPriceLine(target, targetDistance, t, fmt)] : []),
            ...(averageCost != null ? [{ label: t('research.chart.lineAverageCost'), price: averageCost, color: 'averageCost' as const, narrowLabel: '' }] : []),
        ];
    }, [fairValue, target, visible, visibleCurrency, averageCost, t, fmt]);

    const rangeChange = visible.length > 1 && visible[0].close ? ((visible.at(-1)!.close - visible[0].close) / visible[0].close) * 100 : null;
    const rangeLow = visible.length ? Math.min(...visible.map((bar) => bar.low ?? bar.close)) : null;
    const rangeHigh = visible.length ? Math.max(...visible.map((bar) => bar.high ?? bar.close)) : null;
    const levels = useMemo(() => dailyPivots(readingBars), [readingBars]);
    const fib = useMemo(() => fibonacci(visible), [visible]);
    const trend = structure(readingBars);
    const average = sma(readingBars, 50);
    const previousAverage = sma(readingBars.slice(0, -1), 50);
    const strength = adx(readingBars.slice(-100));
    const last = readingBars.at(-1);
    const shortTerm = !last || average == null ? t('research.chart.noData') : { above: t('research.chart.aboveSma50'), below: t('research.chart.belowSma50'), at: t('research.chart.atSma50') }[sideKey(last.close, average)];
    const slope = average == null || previousAverage == null ? null : average > previousAverage ? t('research.chart.sma50Rising') : average < previousAverage ? t('research.chart.sma50Falling') : t('research.chart.sma50Flat');
    // Pivotes diarios solo donde significan algo (rangos cortos) y nunca en
    // Simple: en 5A/Máx cruzaban todo el historial como ruido.
    const chartLevels = !isSimple && readingCurrency === visibleCurrency && ['1D', '5D', '1M', '6M'].includes(range) ? levels : [];
    const selectedDayPrice = selectedDay ? barDayChange(visible, selectedDay) : null;
    // El diálogo del día rotulaba «Cierre» también la vela de la sesión en
    // curso (premercado/regular de hoy, aún sin cerrar): el precio es el
    // último de una sesión abierta, no un cierre. Solo es cierre si la
    // sesión de ese día ya cerró en su plaza (isClosedCandle).
    const selectedDayClosed = selectedDay
        ? isClosedCandle(selectedDay, { symbol: snapshot.ticker, currency: snapshot.currency })
        : true;
    const dayPriceText = selectedDayPrice ? `${t(selectedDayClosed ? 'research.chart.dayClose' : 'research.chart.dayLastPrice', { close: price(selectedDayPrice.close, visibleCurrency, fmt) })}${selectedDayPrice.changePct != null ? ` · ${t('research.chart.dayChange', { change: fmt.formatPercent(selectedDayPrice.changePct, { fromRatio: false, digits: 1, signDisplay: 'always' }) })}` : ''}` : null;
    const technicalDetail = (
        <>

                            <dl className="grid grid-cols-2 gap-2 min-[480px]:grid-cols-3">
                                <Metric label={t('research.chart.structure')} value={t(TREND_KEYS[trend])} detail={t('research.chart.structureDetail')} />
                                <Metric label={t('research.chart.shortTerm')} value={shortTerm} detail={slope ?? t('research.chart.needs50Sessions')} />
                                <Metric label={t('research.chart.strength')} value={strength == null ? t('research.chart.noData') : `${formatNumber(strength, { maximumFractionDigits: 1 })} ADX`} detail={strength == null ? t('research.chart.needsOhlc') : strength >= 25 ? t('research.chart.strongTrend') : t('research.chart.weakTrend')} />
                            </dl>
                            <div className="space-y-2 border-t border-gray-800 pt-3 leading-5">
                                {trend !== 'Sin datos' ? <p>{readingLines(t, trend)}</p> : <p>{t('research.chart.structureNoData')}</p>}
                                {average != null && last ? <p>{{ above: t('research.chart.lastCloseAbove', { price: price(last.close, readingCurrency, fmt), average: price(average, readingCurrency, fmt) }), below: t('research.chart.lastCloseBelow', { price: price(last.close, readingCurrency, fmt), average: price(average, readingCurrency, fmt) }), at: t('research.chart.lastCloseAt', { price: price(last.close, readingCurrency, fmt), average: price(average, readingCurrency, fmt) }) }[sideKey(last.close, average)]}</p> : null}
                                {strength != null ? <p>{strength >= 25 ? t('research.chart.adxStrong', { value: formatNumber(strength, { maximumFractionDigits: 1 }) }) : t('research.chart.adxWeak', { value: formatNumber(strength, { maximumFractionDigits: 1 }) })}</p> : null}
                            </div>
                        {experienceMode === 'intermedio' ? (
                            <AdvancedDetail title={t('research.chart.fibTitle', { range: t(RANGE_KEYS[range]) })} className="rounded-lg border border-gray-800 px-3 py-1">
                                {fib.length ? <dl className="space-y-3">{fib.map((level) => <div key={level.ratio} className="flex justify-between border-b border-gray-800 pb-2"><dt>{t('research.chart.fibRatio', { value: formatNumber(level.ratio * 100) })}</dt><dd className="tabular-nums text-gray-200">{price(level.price, visibleCurrency, fmt)}</dd></div>)}</dl> : <p>{t('research.chart.fibNoData')}</p>}
                                <p className="mt-3 text-sm text-gray-500">{t('research.chart.fibNote')}</p>
                            </AdvancedDetail>
                        ) : (
                        <div>
                            <h3 className="mb-2 font-medium text-gray-200">{t('research.chart.fibTitle', { range: t(RANGE_KEYS[range]) })}</h3>
                            {fib.length ? <dl className="space-y-3">{fib.map((level) => <div key={level.ratio} className="flex justify-between border-b border-gray-800 pb-2"><dt>{t('research.chart.fibRatio', { value: formatNumber(level.ratio * 100) })}</dt><dd className="tabular-nums text-gray-200">{price(level.price, visibleCurrency, fmt)}</dd></div>)}</dl> : <p>{t('research.chart.fibNoData')}</p>}
                            <p className="mt-3 text-sm text-gray-500">{t('research.chart.fibNote')}</p>
                        </div>
                        )}
        </>
    );
    return (
        <section className="min-w-0 overflow-hidden rounded-xl border border-gray-800 bg-surface-1" data-testid="company-technical-chart" aria-label={t('research.chart.sectionAria')}>
            <div className="grid min-w-0 2xl:grid-cols-[minmax(0,1fr)_320px]">
                <div className="min-w-0 p-3 sm:p-5">
                    <div className="mb-2 flex flex-wrap items-baseline gap-x-3 gap-y-1">
                        <h2 className="text-sm font-semibold text-gray-200">{t('research.chart.price')}</h2>
                        {lastClose != null ? <span className="text-xl font-semibold tabular-nums text-gray-50">{price(lastClose, visibleCurrency, fmt)}</span> : null}
                        {rangeChange != null ? <span className={`rounded-full px-2 py-0.5 text-xs font-semibold tabular-nums ${rangeChange >= 0 ? 'bg-emerald-400/10 text-emerald-300' : 'bg-rose-400/10 text-rose-300'}`}>{fmt.formatPercent(rangeChange, { fromRatio: false, digits: 1, signDisplay: 'always' })} · {t(RANGE_KEYS[range])}</span> : null}
                        {rangeLow != null && rangeHigh != null ? <span className="text-xs tabular-nums text-gray-500">{price(rangeLow, visibleCurrency, fmt)} – {price(rangeHigh, visibleCurrency, fmt)}</span> : null}
                        <span className="ml-auto flex items-center gap-2 text-xs text-gray-500" data-testid="chart-price-session">{chartPriceLabel}</span>
                    </div>
                    {showHeaderPrint && headerPrice !== null ? <p className="mb-2 text-sm tabular-nums text-gray-400" data-testid="chart-header-print">{headerLabel} · <span className="font-medium text-gray-200">{price(headerPrice, visibleCurrency, fmt)}</span>{headerSource ? ` · ${headerSource}` : ''}</p> : null}
                    {priceLines.length ? <ul className="mb-2 flex flex-wrap gap-1.5" aria-label={t('research.chart.price')}>
                        {priceLines.map((line) => <li key={`${line.label}-${line.price}`} className="inline-flex items-center gap-1.5 rounded-full border border-gray-800 px-2 py-1 text-xs text-gray-300"><span aria-hidden="true" className="w-4 border-t-2 border-dashed" style={{ borderColor: canvasColors[line.color] }} />{line.label} <span className="font-medium tabular-nums text-gray-100">{price(line.price, visibleCurrency, fmt)}</span>{rangeHigh != null && line.price > rangeHigh ? <span aria-hidden="true">↑</span> : rangeLow != null && line.price < rangeLow ? <span aria-hidden="true">↓</span> : null}</li>)}
                    </ul> : null}
                    <div className="mb-3 flex flex-wrap items-center gap-2">
                        <div className="inline-flex rounded-lg border border-gray-800 p-1" role="group" aria-label={t('research.chart.chartType')}>
                            {(['line', 'candles'] as const).map((mode) => <button key={mode} type="button" aria-pressed={(chartType === 'candles' && candlesAvailable ? 'candles' : 'line') === mode} disabled={mode === 'candles' && !candlesAvailable} onClick={() => setChartType(mode)} className={`min-h-11 min-w-20 rounded-md px-3 text-sm transition disabled:cursor-not-allowed disabled:opacity-40 ${(chartType === 'candles' && candlesAvailable ? 'candles' : 'line') === mode ? 'bg-teal-400/10 font-semibold text-teal-300' : 'text-gray-400 hover:bg-gray-800 hover:text-gray-200'}`}>{t(mode === 'line' ? 'research.chart.lineMode' : 'research.chart.candlesMode')}</button>)}
                        </div>
                        {!candlesAvailable ? <span className="text-xs text-gray-500">{t('research.chart.candlesUnavailable')}</span> : null}
                    </div>
                    {cooldown && (needsRemote || (!cooldown.ready && visible.length > 0)) ? <div className={needsRemote && visible.length === 0 ? 'grid h-[340px] place-items-center text-sm text-gray-500 sm:h-[440px] xl:h-[520px]' : 'mb-3 text-sm text-gray-500'}>
                        <div className="text-center">
                            <p role="status">{t(cooldown.ready ? 'research.chart.rangeRetryReady' : 'research.chart.rangeTemporarilyLimited')}</p>
                            {needsRemote ? <button type="button" disabled={!cooldown.ready} className="mt-2 min-h-11 rounded-md border border-gray-700 px-4 text-gray-200 hover:bg-gray-800 disabled:opacity-50" onClick={() => { setCooldown(null); setRetry((count) => count + 1); }}>{t('common.actions.retry')}</button> : null}
                        </div>
                    </div> : null}
                    {needsRemote && cooldown && visible.length === 0 ? null : needsRemote && requestState === 'loading' ? <div className="grid h-[340px] place-items-center text-xs text-gray-500 sm:h-[440px] xl:h-[520px]" role="status">{t('research.chart.loadingRange', { range: t(RANGE_KEYS[range]) })}</div> : needsRemote && requestState === 'error' ? <div className="grid h-[340px] place-items-center text-sm text-gray-500 sm:h-[440px] xl:h-[520px]" role="alert">
                        <div className="text-center">
                            <p>{t('research.chart.rangeError')}</p>
                            <button type="button" className="mt-2 min-h-11 rounded-md border border-gray-700 px-4 text-gray-200 hover:bg-gray-800" onClick={() => setRetry((count) => count + 1)}>{t('common.actions.retry')}</button>
                        </div>
                    </div> : <PriceCanvas candleMode={chartType === 'candles' && candlesAvailable} bars={visible} levels={chartLevels} currency={visibleCurrency} listingSymbol={snapshot.ticker} listingCurrency={snapshot.currency} hourly={hourly} spikes={spikes} markers={showMarkers && !isSimple ? markers : []} simple={isSimple} priceLines={priceLines} focusDate={focusDate} onSelectDay={(date) => { if (hourly) return; setFocusDate(date); setSelectedDay(date); }} />}
                    {eventsNotice ? <p className="mb-3 text-xs text-gray-400" role="status" data-testid="chart-events-notice">{eventsNotice}</p> : null}
                    {holdingNotice ? <p className="mb-3 text-xs text-gray-400/90" role="status" data-testid="chart-holding-notice">{holdingNotice}</p> : null}
                    <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                        <div className="flex w-full flex-wrap gap-1 sm:w-auto" role="group" aria-label={t('research.chart.rangeAria')}>
                            {/* basis-[21%] + flex-1 en móvil: 8 rangos x min-w-11 no caben a 390 px
                                (380 > 358) y «Máx» quedaba huérfano en su línea; con base ~21% salen
                                4 por fila en dos filas parejas. Desde sm vuelven a su tamaño natural. */}
                            {CHART_RANGES.map((value) => <button type="button" key={value}  aria-pressed={range === value} className={`min-h-11 min-w-11 flex-1 basis-[21%] rounded-md px-1 text-sm transition sm:basis-auto sm:flex-initial sm:px-3 ${range === value ? 'bg-teal-400/10 font-semibold text-teal-300' : 'text-gray-500 hover:bg-gray-800 hover:text-gray-200'}`} onClick={() => { setRetry((count) => count + 1); setSinceBuy(false); setSelectedDay(null); setFocusDate(null); setRange(value); }}>{t(RANGE_KEYS[value])}</button>)}
                            {eventData?.firstBuyDate ? <button type="button" aria-pressed={sinceBuy} className={`min-h-11 rounded-md px-2 text-sm transition sm:px-3 ${sinceBuy ? 'bg-teal-400/10 font-semibold text-teal-300' : 'text-gray-500 hover:bg-gray-800 hover:text-gray-200'}`} onClick={() => { setSinceBuy((current) => !current); setSelectedDay(null); if (range !== MAX_CHART_RANGE) { setRetry((count) => count + 1); setRange(MAX_CHART_RANGE); } }}>{t('research.chart.sinceBuy')}</button> : null}
                        </div>
                        <a href={TRADINGVIEW_URL} target="_blank" rel="noreferrer" className="inline-flex min-h-11 min-w-11 items-center text-sm text-gray-500 underline">TradingView</a>
                    </div>
                    {visible.length > 0 && visibleCurrency && (!needsRemote || requestState === 'ready') ? (
                        <PriceDataTable key={`${snapshot.ticker}|${range}|${firstDay}|${visible.length}`} bars={visible} currency={visibleCurrency} hourly={hourly}>
                            {formatMarketDate(visible[0].date)} – {formatMarketDate(visible.at(-1)!.date)} · {hourly ? t('research.chart.hourlyBars', { count: visible.length }) : t('research.chart.sessions', { count: visible.length })}{range === MAX_CHART_RANGE ? ` · ${t('research.chart.providerMax')}` : ''}{hourly ? ` · ${t('research.chart.lastBarWindow')}` : ''}
                        </PriceDataTable>
                    ) : null}
                    <PriceEventsPanel
                        events={rangeEvents}
                        hiddenKinds={hiddenKinds}
                        onToggleKind={(kind) => setHiddenKinds((current) => { const next = new Set(current); if (next.has(kind)) next.delete(kind); else next.add(kind); return next; })}
                        showMarkers={showMarkers}
                        onToggleMarkers={() => setShowMarkers((current) => !current)}
                        onFocus={setFocusDate}
                        hourly={hourly}
                        t={t}
                        formatMarketDate={formatMarketDate}
                        selectedDay={selectedDay}
                        onSelectDay={setSelectedDay}
                        dayPriceText={dayPriceText}
                    />
                </div>
                <MobileCollapse inset title={t('research.chart.reading')}><aside className="min-w-0 border-t border-gray-800 p-4 2xl:border-l 2xl:border-t-0" data-testid="technical-reading">
                    <h2 className="hidden text-base font-semibold text-gray-100 md:block">{t('research.chart.reading')}</h2>
                    <div id={`technical-panel-${snapshot.ticker}`} className="mt-3 space-y-4 text-sm text-gray-400">
                        {last ? <p className="text-sm text-gray-500">{t('research.chart.observedUntil', { date: formatMarketDate(last.date) })} · {t('research.chart.unconfirmedClose')}</p> : null}
                        {isSimple ? (
                            <>
                                <p className="text-sm leading-6 text-gray-200">{trend !== 'Sin datos' ? readingLines(t, trend) : t('research.chart.structureNoData')}</p>
                                <AdvancedDetail title={t('settings.experience.technicalDetail')} className="rounded-lg border border-gray-800 px-3 py-1">
                                    <div className="space-y-4">{technicalDetail}</div>
                                </AdvancedDetail>
                            </>
                        ) : technicalDetail}
                    </div>
                </aside></MobileCollapse>
            </div>
            {experienceMode === 'avanzado' ? (
                <TechnicalSignalsCard bars={readingBars} />
            ) : (
                <AdvancedDetail title={t('research.chart.techTitle')} className="border-t border-gray-800 px-3 py-1 sm:px-5">
                    <TechnicalSignalsCard bars={readingBars} />
                </AdvancedDetail>
            )}
        </section>
    );
}

function Metric({ label, value, detail }: { label: string; value: string; detail: string }) {
    return <div className="min-w-0 rounded-lg bg-gray-900/60 p-2"><dt className="text-sm text-gray-500">{label}</dt><dd className="mt-1 break-words text-sm font-semibold text-gray-200">{value}</dd><dd className="mt-1 text-sm leading-5 text-gray-500">{detail}</dd></div>;
}

type CanvasMarker = { date: string; text: string; colorKey: ChartColorKey; count: number };
type CanvasPriceLine = { label: string; price: number; color: ChartColorKey; axisLabelColor?: ChartColorKey; narrowLabel?: string };

/**
 * Línea discontinua «Objetivo analistas» con la distancia al objetivo al lado de la etiqueta
 * («Objetivo analistas · +52,2 %», 1 decimal como el potencial de Vistazo
 * para la misma cifra). La línea sigue en violeta; la etiqueta (título y precio en el
 * eje) va en verde si hay potencial y en rojo si el precio ya está por encima del objetivo.
 */
export function targetPriceLine(target: number, distance: number | null, t: TranslateFn, fmt: Pick<Formatters, 'formatNumber'>): CanvasPriceLine {
    if (distance == null) return { label: t('research.chart.lineTarget'), narrowLabel: '', price: target, color: 'target' };
    const sign = distance > 0 ? '+' : '';
    const value = t('research.chart.fibRatio', { value: `${sign}${fmt.formatNumber(distance, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}` });
    return {
        label: t('research.chart.lineTargetDistance', { distance: value }),
        narrowLabel: value,
        price: target,
        color: 'target',
        axisLabelColor: distance > 0 ? 'upside' : distance < 0 ? 'downside' : undefined,
    };
}

/**
 * Línea «Valor justo · <procedencia> · ±x %»: la cifra canónica (tesis
 * publicada o motor, con su etiqueta de origen tal cual la declara el
 * backend —«antigua»/«orientativo» incluidos—) sobre el mismo gráfico que
 * el objetivo de analistas, para que precio, tesis y consenso se lean
 * juntos sin confundirlos. El % es el margen de seguridad canónico
 * (V-P)/V de la ficha, no el potencial (V-P)/P del objetivo de analistas.
 */
export function fairValuePriceLine(value: number, sourceLabel: string, distance: number | null, t: TranslateFn, fmt: Pick<Formatters, 'formatNumber'>, digits = 1): CanvasPriceLine {
    if (distance == null) return { label: t('research.chart.lineFairValue', { source: sourceLabel }), narrowLabel: '', price: value, color: 'fairValue' };
    const sign = distance > 0 ? '+' : '';
    const pct = t('research.chart.fibRatio', { value: `${sign}${fmt.formatNumber(distance, { minimumFractionDigits: digits, maximumFractionDigits: digits })}` });
    return {
        label: t('research.chart.lineFairValueDistance', { source: sourceLabel, distance: pct }),
        narrowLabel: pct,
        price: value,
        color: 'fairValue',
        axisLabelColor: distance > 0 ? 'upside' : distance < 0 ? 'downside' : undefined,
    };
}

/**
 * Qué líneas de precio rotulan su etiqueta en el eje (auditoría 8, hallazgo 4):
 * lightweight-charts no desplaza las etiquetas del eje, así que dos niveles
 * cercanos (R1/R2/S1/S2, separados por 2-3 $ con la escala estirada hasta el
 * objetivo) se apilan y no se leen. Se rotula un subconjunto con separación
 * mínima `minGap`, empezando por los precios más cercanos a `reference`
 * (último cierre): lo más relevante para el lector se mantiene y las líneas
 * sin etiqueta se siguen dibujando. `>` estricto: dos precios idénticos
 * nunca rotulan a la vez. Con `minGap` 0 o sin referencia se rotula todo.
 */
export function pickAxisLabels(prices: readonly number[], reference: number | null, minGap: number): boolean[] {
    const order = prices.map((price, index) => ({ price, index }))
        .sort((a, b) => {
            const da = reference == null ? 0 : Math.abs(a.price - reference);
            const db = reference == null ? 0 : Math.abs(b.price - reference);
            return da - db || a.price - b.price;
        });
    const kept = new Set<number>();
    for (const item of order) {
        if ([...kept].every((k) => Math.abs(prices[k] - item.price) > minGap)) kept.add(item.index);
    }
    return prices.map((_, index) => kept.has(index));
}

function PriceCanvas({ bars, levels, currency, listingSymbol = null, listingCurrency = null, candleMode = false, hourly = false, spikes = [], markers = [], priceLines = [], focusDate = null, onSelectDay, simple = false }: {
    bars: CompanyChartBar[];
    candleMode?: boolean;
    hourly?: boolean;
    levels: { label: string; price: number; kind: string }[];
    currency: string | null;
    /** Listado para saber si la sesión del día enfocado ya cerró. */
    listingSymbol?: string | null;
    listingCurrency?: string | null;
    spikes?: boolean[];
    markers?: CanvasMarker[];
    priceLines?: CanvasPriceLine[];
    focusDate?: string | null;
    onSelectDay?: (date: string) => void;
    simple?: boolean;
}) {
    const t = useT();
    const fmt = useFormat();
    const container = useRef<HTMLDivElement>(null);
    const engine = useRef<{
        chart: IChartApi;
        line: ISeriesApi<'Area', Time>;
        candles: ISeriesApi<'Candlestick', Time>;
        volume: ISeriesApi<'Histogram', Time>;
        markers: ISeriesMarkersPluginApi<Time>;
        candleMarkers: ISeriesMarkersPluginApi<Time>;
        levels: IPriceLine[];
        dashed: IPriceLine[];
        dashedStyle: number;
        labeledPrices: number[];
    } | null>(null);
    const latest = useRef({ bars, levels, currency, fmt });
    // Fuente unica de color (UI-14 fase 2): tokens resueltos a sRGB con comas
    // para el borde de canvas; el HTML (chips/leyenda) usa el mismo valor.
    const canvasColors = useChartCanvasColors();
    const forcedColors = useForcedColors();
    // El efecto de creacion corre una vez ([]): arranca con la paleta inicial
    // (fallback = valor base del token) y el efecto de paleta lo corrige en
    // cuanto el motor esta listo, sin recrear el grafico.
    const colorsAtMount = useRef(canvasColors);
    const selectDayRef = useRef(onSelectDay);
    useEffect(() => { selectDayRef.current = onSelectDay; });
    // Sincroniza el ref tras cada render (react-hooks/refs prohibe escribirlo
    // durante el render). Declarado antes del resto de efectos: se ejecuta primero.
    useEffect(() => {
        latest.current = { bars, levels, currency, fmt };
    });
    const [narrow, setNarrow] = useState(false);
    // Ancho en cubos de 80 px: el tamaño del marcador depende del espaciado
    // entre barras (ver markerSize) y debe reajustarse al redimensionar sin
    // re-renderizar por cada píxel del arrastre.
    const [widthBucket, setWidthBucket] = useState(0);
    const syncRef = useRef<() => void>(() => {});
    useEffect(() => {
        const element = container.current;
        if (!element) return;
        const observer = new ResizeObserver(([entry]) => {
            setNarrow(entry.contentRect.width < 480);
            setWidthBucket(Math.round(entry.contentRect.width / 80));
            // El cambio de ancho (autoSize) tambien realinea el punto
            // seleccionado: un solo observer para no depender del orden de
            // suscripcion entre efectos. rAF: autoSize y el re-render por
            // setNarrow terminan antes de recolocar el punto.
            requestAnimationFrame(() => syncRef.current());
        });
        observer.observe(element);
        return () => observer.disconnect();
    }, []);
    const [ready, setReady] = useState(false);
    const [hoverBar, setHoverBar] = useState<CompanyChartBar | null>(null);
    const fitKey = useRef('');
    const [error, setError] = useState(false);
    useEffect(() => {
        let disposed = false;
        let chart: IChartApi | null = null;
        // Pasado el límite se ofrece recargar, pero un motor que llega
        // después SÍ se pinta y limpia el error (mismo criterio que
        // CompanyTechnicalWorkspace): descartarlo dejaba el gráfico en
        // «fallo» permanente en conexiones lentas aunque el chunk ya
        // estuviera en el navegador.
        const timer = setTimeout(() => { if (!disposed) setError(true); }, CHART_LOAD_LIMIT_MS);
        (async () => {
            try {
                const initialColors = colorsAtMount.current;
                const { createChart, createSeriesMarkers, AreaSeries, CandlestickSeries, HistogramSeries, LineStyle, ColorType } = await loadChartEngine();
                if (disposed || !container.current) return;
                chart = createChart(container.current, {
                    autoSize: true,
                    // attributionLogo: el logo de la librería (35×19 px) y su popup
                    // («User Guide», «Manual (PDF)», 14 px) quedan bajo 44×44 en móvil
                    // (auditoría 375px, 29-nov-2026). La atribución la da el enlace
                    // «TradingView» propio bajo el gráfico (44×44), no el logo de la
                    // librería; la opción existe en lightweight-charts para esto.
                    layout: { background: { type: ColorType.Solid, color: 'transparent' }, textColor: initialColors.axis, fontSize: 12, attributionLogo: false, panes: { separatorColor: initialColors.paneSeparator } },
                    grid: { vertLines: { color: withAlpha(initialColors.grid, 0.35) }, horzLines: { color: withAlpha(initialColors.grid, 0.55) } },
                    // Magnet (mode 1): se ciñe al cierre real, no interpola.
                    crosshair: { mode: 1, vertLine: { color: withAlpha(initialColors.axis, 0.55), labelBackgroundColor: initialColors.crosshairLabel }, horzLine: { color: withAlpha(initialColors.axis, 0.55), labelBackgroundColor: initialColors.crosshairLabel } },
                    rightPriceScale: { borderVisible: false, entireTextOnly: true, scaleMargins: { top: 0.08, bottom: 0.1 } },
                    // minBarSpacing por defecto (0,5 px) ponía techo a lo que fitContent
                    // puede encajar: ~664 barras en 332 px. En 5A/Máx (1.256-11.569
                    // sesiones) el gráfico mostraba en silencio solo los últimos ~2 años
                    // mientras el pie anunciaba el rango completo. Con 0,001 fitContent
                    // encaja todo el historial, como hace TradingView.
                    // rightOffset 2 (antes 6): fitContent dejaba 6 barras vacías a la
                    // derecha, ~una cuarta parte del ancho en 1M (~22 sesiones); el
                    // rango visible se ciñe además al tramo con datos tras
                    // fitContent (auditoría 8, hallazgo 4).
                    // Alinea la primera y la última fecha dentro del lienzo. Se conserva
                    // el zoom y el desplazamiento por las barras, sin arrastrar al vacío.
                    timeScale: { borderVisible: false, rightOffset: 2, minBarSpacing: 0.001, fixLeftEdge: true, fixRightEdge: true },
                    // Sin priceFormatter global: en lightweight-charts pisa el priceFormat de TODAS las series y
                    // el volumen salía con la moneda («99,10 US$»).
                    localization: { locale: intlLocale(latest.current.fmt.locale) },
                    // Móvil: sin esto el arrastre vertical sobre el lienzo (380 px)
                    // panea el gráfico y atrapa el scroll de la página; el
                    // horizontal sigue paneando y el pinch haciendo zoom.
                    handleScroll: { vertTouchDrag: false, mouseWheel: false },
                    handleScale: { mouseWheel: false, pinch: true, axisPressedMouseMove: true },
                });
                const formatter = (value: number) => price(value, latest.current.currency, latest.current.fmt);
                // Eje compacto: la moneda va una vez en la cabecera; repetirla
                // en cada tick ensanchaba el eje y aplastaba el plot en móvil.
                const axisTick = (value: number) => latest.current.fmt.formatNumber(value, { maximumFractionDigits: Math.abs(value) < 1 ? 4 : Math.abs(value) < 10 ? 2 : Math.abs(value) < 1000 ? 1 : 0 });
                const priceFormat = {
                    type: 'custom' as const, minMove: 0.01, formatter,
                    tickmarksFormatter: (values: number[]) => {
                        const current = engine.current;
                        if (!current) return values.map(axisTick);
                        // La serie inactiva no tiene barras. Medimos la activa en píxeles
                        // para respetar el zoom sin quitar precios, líneas ni volumen.
                        const y = (v: number) => current.line.priceToCoordinate(v) ?? current.candles.priceToCoordinate(v);
                        const labels = current.labeledPrices.map(y).filter(v => v != null).filter(Number.isFinite);
                        // Un rótulo ocupa ~18 px. Si dos coinciden la librería
                        // los apila; deja espacio extra solo junto a ese grupo.
                        const reserved = labels.map((center, i) => ({
                            center,
                            gap: labels.some((other, j) => i !== j && Math.abs(other - center) < 18) ? 28 : 16,
                        }));
                        return values.map(value => {
                            const at = y(value);
                            const covered = at != null && reserved.some(({ center, gap }) => Math.abs(at - center) < gap);
                            return covered ? '' : axisTick(value);
                        });
                    },
                };
                const line = chart.addSeries(AreaSeries, { lineColor: initialColors.price, topColor: withAlpha(initialColors.price, 0.22), bottomColor: withAlpha(initialColors.price, 0), lineWidth: 2, priceLineVisible: true, priceLineColor: withAlpha(initialColors.price, 0.55), lastValueVisible: true, priceFormat });
                // Velas japonesas cuando TODAS las barras diarias traen OHLC (preferCandlesticks):
                // la línea de cierres pasa a velas sin perder marcadores ni líneas de precio.
                const candles = chart.addSeries(CandlestickSeries, { upColor: initialColors.candleUp, downColor: initialColors.candleDown, wickUpColor: initialColors.candleUp, wickDownColor: initialColors.candleDown, borderVisible: false, priceLineVisible: true, lastValueVisible: true, priceFormat });
                // Dos paneles con el mismo eje de tiempo: precio (con la línea del objetivo y su %) y volumen.
                const volume = chart.addSeries(HistogramSeries, { priceFormat: { type: 'volume' }, lastValueVisible: false, priceLineVisible: false }, 1);
                const panes = chart.panes();
                panes[0]?.setStretchFactor(4);
                panes[1]?.setStretchFactor(1);
                const markerApi = createSeriesMarkers(line, []);
                const candleMarkerApi = createSeriesMarkers(candles, []);
                engine.current = { chart, line, candles, volume, markers: markerApi, candleMarkers: candleMarkerApi, levels: [], dashed: [], dashedStyle: LineStyle.Dashed, labeledPrices: [] };
                // Tocar un punto (o su día) abre el panel «Qué pasó ese día»:
                // lightweight-charts no da clic por marcador, da el tiempo del
                // clic; el día se resuelve contra las velas visibles.
                chart.subscribeClick((param) => {
                    const day = chartClickDay(param.time);
                    if (day) selectDayRef.current?.(day);
                });
                chart.subscribeCrosshairMove((param) => {
                    const day = chartClickDay(param.time);
                    const bar = day ? latest.current.bars.find((item) => item.date.slice(0, 10) === day) : undefined;
                    setHoverBar(bar ?? null);
                });
                if (!disposed) { setError(false); setReady(true); }
            } catch { if (!disposed) setError(true); }
            finally { clearTimeout(timer); }
        })();
        return () => { disposed = true; clearTimeout(timer); chart?.remove(); engine.current = null; };
    }, []);
    useEffect(() => {
        const current = engine.current;
        if (!ready || !current) return;
        const c = canvasColors;
        current.chart.applyOptions({
            layout: { textColor: c.axis, panes: { separatorColor: c.paneSeparator } },
            grid: { vertLines: { color: withAlpha(c.grid, 0.35) }, horzLines: { color: withAlpha(c.grid, 0.55) } },
            crosshair: { vertLine: { color: withAlpha(c.axis, 0.55), labelBackgroundColor: c.crosshairLabel }, horzLine: { color: withAlpha(c.axis, 0.55), labelBackgroundColor: c.crosshairLabel } },
        });
        current.line.applyOptions({ lineColor: c.price, topColor: withAlpha(c.price, 0.22), bottomColor: withAlpha(c.price, 0), priceLineColor: withAlpha(c.price, 0.55) });
        // Forced-colors: la direccion no puede depender del hue (ambas son
        // CanvasText) — alcista HUECA (borde+mecha, sin relleno), bajista llena.
        current.candles.applyOptions(forcedColors
            ? { upColor: 'transparent', downColor: c.candleDown, borderVisible: true, borderUpColor: c.candleUp, borderDownColor: c.candleDown, wickUpColor: c.candleUp, wickDownColor: c.candleDown }
            : { upColor: c.candleUp, downColor: c.candleDown, borderVisible: false, wickUpColor: c.candleUp, wickDownColor: c.candleDown });
    }, [ready, canvasColors, forcedColors]);
    useEffect(() => {
        try {
            const current = engine.current;
            if (!ready || !current) return;
            current.chart.timeScale().applyOptions({ timeVisible: hourly });
            // UTCTimestamp | string (no Time): el saneado de abajo
            // distingue número de fecha y Time también incluye BusinessDay.
            const timeOf = (bar: CompanyChartBar): UTCTimestamp | string => bar.timestamp ? bar.timestamp as UTCTimestamp : bar.date;
            // lightweight-charts exige tiempos únicos y crecientes y valores
            // finitos: una sola barra duplicada/desordenada o con cierre
            // inválido hacía lanzar setData y, sin captura, el error tumbaba
            // la pestaña entera. Se sanea aquí (última barra por tiempo,
            // orden ascendente) y las velas solo se piden si TODAS traen
            // OHLC coherente; si no, línea de cierres.
            const byTime = new Map<string | number, { bar: CompanyChartBar; index: number }>();
            bars.forEach((bar, index) => {
                if (!Number.isFinite(bar.close) || bar.close <= 0) return;
                const time = timeOf(bar);
                if (typeof time === 'number' ? !Number.isFinite(time) || time <= 0 : !/^\d{4}-\d{2}-\d{2}$/.test(time)) return;
                byTime.set(time, { bar, index });
            });
            const entries = [...byTime.entries()]
                .sort(([a], [b]) => (typeof a === 'number' && typeof b === 'number' ? a - b : String(a).localeCompare(String(b))))
                .map(([, entry]) => entry);
            const chartBars = entries.map((entry) => entry.bar);
            const spikesAligned = entries.map((entry) => spikes[entry.index]);
            const effectiveCandleMode = candleMode && chartBars.length > 1 && chartBars.every(hasOHLC);
            const priceSeries = effectiveCandleMode ? current.candles : current.line;
            const extra = [...levels.map((level) => level.price), ...priceLines.map((line) => line.price)];
            priceSeries.applyOptions({ autoscaleInfoProvider: (original: () => AutoscaleInfo | null) => {
                const info = original();
                if (!info || !info.priceRange || !extra.length) return info;
                // Solo entran en la escala las líneas cercanas al tramo visible
                // (hasta ±25 % de su amplitud): un valor justo u objetivo muy
                // lejano aplastaba la serie de precios contra un borde y el
                // gráfico dejaba de leerse (NVDA, auditoría 6,2/10). La línea
                // lejana sigue existiendo fuera de escala; su cifra exacta va
                // en la tarjeta de decisión y la tabla de niveles.
                const { minValue, maxValue } = info.priceRange;
                const span = Math.max(maxValue - minValue, Math.abs(maxValue) * 0.01, 1e-9);
                const near = extra.filter((value) => Number.isFinite(value) && value >= minValue - span * 0.25 && value <= maxValue + span * 0.25);
                if (!near.length) return info;
                return { ...info, priceRange: { minValue: Math.min(minValue, ...near), maxValue: Math.max(maxValue, ...near) } };
            } });
            current.line.setData(effectiveCandleMode ? [] : chartBars.map((bar) => ({ time: timeOf(bar), value: bar.close })));
            current.candles.setData(effectiveCandleMode ? chartBars.map((bar) => ({ time: timeOf(bar), open: bar.open!, high: bar.high!, low: bar.low!, close: bar.close })) : []);
            current.volume.setData(simple ? [] : chartBars.flatMap((bar, index) => typeof bar.volume === 'number' && Number.isFinite(bar.volume) && bar.volume >= 0
                ? [{ time: timeOf(bar), value: bar.volume, color: spikesAligned[index] ? withAlpha(canvasColors.volumeSpike, forcedColors ? 1 : 0.85) : bar.close >= (chartBars[index - 1]?.close ?? bar.close) ? withAlpha(canvasColors.candleUp, 0.35) : withAlpha(canvasColors.candleDown, 0.35) }]
                : []));
            const panesNow = current.chart.panes();
            panesNow[0]?.setStretchFactor(simple ? 1 : 4);
            panesNow[1]?.setStretchFactor(simple ? 0.01 : 1);
            // En movil las etiquetas de precio de R/S taparian las del eje; los niveles exactos van en la tabla de pivotes.
            const wide = window.matchMedia('(min-width: 640px)').matches;
            const known = new Set(chartBars.map((bar) => bar.date));
            // Marcadores más pequeños en pantallas estrechas: a tamaño fijo se
            // solapaban hasta ser ilegibles (markerSize, tests en price-events).
            // En tramos muy largos (Máx, >1.500 barras) los marcadores se funden en
            // una banda que tapa el precio: se omiten en el canvas y el detalle
            // queda en la lista «Eventos del período» (markersForBars).
            // Burbujas debajo de la vela (auditoría 8, hallazgo 4): encima de la
            // barra ('aboveBar') los círculos numerados tapaban la línea de
            // precio; debajo quedan dentro del área sin cubrirla. El toggle del
            // panel las oculta del todo (markers=[]).
            const barSpacingPx = chartBars.length > 1 && container.current ? container.current.clientWidth / chartBars.length : undefined;
            const seriesMarkers: SeriesMarker<Time>[] = hourly ? [] : markersForBars(markers, chartBars.length).filter((marker) => known.has(marker.date)).map((marker) => ({ time: marker.date as Time, position: 'belowBar', shape: 'circle', color: canvasColors[marker.colorKey], text: marker.text, size: markerSize(marker.count, wide, barSpacingPx) }));
            current.markers.setMarkers(effectiveCandleMode ? [] : seriesMarkers);
            current.candleMarkers.setMarkers(effectiveCandleMode ? seriesMarkers : []);
            // Etiquetas del eje sin solaparse (auditoría 8, hallazgo 4): la escala
            // se estira hasta el objetivo y los pivotes R1/R2/S1/S2, a 2-3 $ entre
            // sí, caían a pocos píxeles en el eje y se apilaban en el borde
            // derecho. Solo se rotula un subconjunto con separación mínima (4 %
            // del rango visible, objetivo incluido); las líneas se dibujan todas.
            const labelPrices = [...levels.map((level) => level.price), ...priceLines.map((line) => line.price)];
            const axisLo = Math.min(...chartBars.map((bar) => bar.low ?? bar.close), ...labelPrices);
            const axisHi = Math.max(...chartBars.map((bar) => bar.high ?? bar.close), ...labelPrices);
            const axisGap = axisHi > axisLo ? (axisHi - axisLo) * 0.04 : 0;
            const labelVisible = pickAxisLabels(labelPrices, chartBars.at(-1)?.close ?? null, axisGap);
            current.labeledPrices = labelPrices.filter((_, i) => i < levels.length
                ? wide && labelVisible[i]
                : narrow || labelVisible[i]);
            if (chartBars.length) current.labeledPrices.push(chartBars[chartBars.length - 1].close);
            // Las líneas viven en la serie ACTIVA (línea o velas); al alternar de
            // modo hay que retirarlas de ambas (la que no las creó no-op).
            for (const level of current.levels) { current.line.removePriceLine(level); current.candles.removePriceLine(level); }
            current.levels = levels.map((level, index) => priceSeries.createPriceLine({ axisLabelTextColor: canvasColors.axisLabelInk, price: level.price, title: level.label, color: level.kind === 'support' ? canvasColors.support : level.kind === 'resistance' ? canvasColors.resistance : canvasColors.level, lineWidth: 1, lineStyle: 2, axisLabelVisible: wide && labelVisible[index] }));
            for (const dashed of current.dashed) { current.line.removePriceLine(dashed); current.candles.removePriceLine(dashed); }
            current.dashed = priceLines.map((line, index) => priceSeries.createPriceLine({ axisLabelTextColor: canvasColors.axisLabelInk, price: line.price, title: narrow && line.narrowLabel !== undefined ? line.narrowLabel : line.label, color: canvasColors[line.color], ...(line.axisLabelColor ? { axisLabelColor: canvasColors[line.axisLabelColor] } : {}), lineWidth: 1, lineStyle: current.dashedStyle, axisLabelVisible: narrow ? true : labelVisible[levels.length + index] }));
            const nextFitKey = `${chartBars[0]?.date ?? ''}|${chartBars.at(-1)?.date ?? ''}|${chartBars.length}`;
            if (fitKey.current === nextFitKey) return;
            fitKey.current = nextFitKey;
            current.chart.timeScale().fitContent();
            // El eje X se ciñe al tramo con datos: sin esto la escala podía quedar
            // más ancha que los datos y la línea en una banda central con dos
            // terceras partes vacías (auditoría 8, hallazgo 4). Media barra de
            // aire a cada lado para que el primer y el último punto no toquen el borde.
            if (chartBars.length > 1) current.chart.timeScale().setVisibleLogicalRange({ from: -0.5, to: chartBars.length - 0.5 });
        } catch {
            // Un fallo del motor al pintar degrada a la recuperación
            // local del gráfico, nunca tumba la pestaña de la ficha.
            // En microtask: setState síncrono dentro del efecto encadena
            // renders (react-hooks/set-state-in-effect).
            queueMicrotask(() => setError(true));
        }
    }, [ready, bars, levels, hourly, spikes, markers, priceLines, candleMode, narrow, widthBucket, simple, canvasColors, forcedColors]);
    // Reajuste del punto seleccionado (tambien al cambiar el ancho: autoSize
    // mueve el rango visible y el crosshair quedaba anclado a otro dia, con el
    // aria-live anunciando el enfocado). Si el dia enfocado sale del rango,
    // se desplaza la ventana conservando su amplitud.
    const syncFocusedCrosshair = () => {
        const current = engine.current;
        if (!ready || !current || !focusDate) return;
        const index = bars.findIndex((item) => item.date.slice(0, 10) === focusDate);
        if (index < 0) return;
        const bar = bars[index];
        const priceSeries = candleMode ? current.candles : current.line;
        // Primero el rango y luego el cursor: al reves, un rango que aun no
        // contiene el dia deja el crosshair anclado a la posicion del raton
        // y el aria-live anuncia un dia que no se ve (fallo tras resize).
        const scale = current.chart.timeScale();
        const range = scale.getVisibleLogicalRange();
        if (range && (index < range.from || index > range.to)) {
            const span = range.to - range.from;
            scale.setVisibleLogicalRange(index < range.from
                ? { from: index - 1, to: index - 1 + span }
                : { from: index + 1 - span, to: index + 1 });
        }
        current.chart.setCrosshairPosition(bar.close, (bar.timestamp ? bar.timestamp as UTCTimestamp : bar.date) as Time, priceSeries);
    };
    // narrow en deps: el efecto de datos re-corre con narrow; este efecto va
    // declarado despues y sincroniza cuando aquel ya termino.
    useEffect(syncFocusedCrosshair, [ready, focusDate, bars, hourly, candleMode, narrow]);
    useEffect(() => {
        syncRef.current = syncFocusedCrosshair;
    });
    // Teclado: elegir día solo se podía con clic/toque sobre el lienzo
    // (WCAG 2.1.1). Con foco en el gráfico, flechas mueven el día elegido
    // (Mayús = 10 sesiones), Inicio/Fin saltan a los extremos; el panel
    // «Qué pasó ese día» y el crosshair ya reaccionan a onSelectDay.
    const keyboardDay = !hourly && bars.length > 1 && Boolean(onSelectDay);
    const focusedIndex = focusDate ? bars.findIndex((bar) => bar.date.slice(0, 10) === focusDate) : -1;
    const focusedBar = focusedIndex >= 0 ? bars[focusedIndex] : undefined;
    const firstBar = bars[0];
    const lastBar = bars.at(-1);
    const canvasLabel = firstBar && lastBar
        ? t('research.chart.canvasAriaSummary', {
            from: fmt.formatMarketDate(firstBar.date),
            to: fmt.formatMarketDate(lastBar.date),
            first: price(firstBar.close, currency, fmt),
            last: price(lastBar.close, currency, fmt),
            change: firstBar.close ? fmt.formatPercent(((lastBar.close - firstBar.close) / firstBar.close) * 100, { fromRatio: false, digits: 1, signDisplay: 'always' }) : fmt.na,
        })
        : t('research.chart.canvasAriaEmpty');
    const onCanvasKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
        if (!keyboardDay) return;
        const step = event.shiftKey ? 10 : 1;
        const current = focusedIndex >= 0 ? focusedIndex : bars.length - 1;
        const next = event.key === 'ArrowRight' ? current + step
            : event.key === 'ArrowLeft' ? current - step
            : event.key === 'Home' ? 0
            : event.key === 'End' ? bars.length - 1
            : null;
        if (next == null) return;
        event.preventDefault();
        onSelectDay?.(bars[Math.min(bars.length - 1, Math.max(0, next))].date.slice(0, 10));
    };
    const readout = hoverBar ?? lastBar;
    const readoutIndex = readout ? bars.indexOf(readout) : -1;
    const readoutChange = readout && readoutIndex > 0 && bars[readoutIndex - 1].close ? ((readout.close - bars[readoutIndex - 1].close) / bars[readoutIndex - 1].close) * 100 : null;
    // Día bajo el cursor (hover) o enfocado (teclado/toque): si tiene
    // eventos, la lectura lo anuncia con un botón que abre el detalle.
    // El punto del lienzo es pequeño a propósito; la interacción vive en
    // el día entero (clic/toque en el gráfico) y en este botón.
    const readoutMarker = readout && !hourly ? markers.find((marker) => marker.date === readout.date.slice(0, 10)) : undefined;
    return <div className="relative">
        {/* min-h-11 reservado siempre: la lectura OHLC también se ve en
            móvil (es la respuesta al tocar el lienzo; oculta bajo sm solo
            quedaban cierre y variación) y envuelve a dos líneas, y el
            chip de eventos es un objetivo táctil de 44px. Sin reserva,
            aparecer el chip o cambiar a velas empujaba el lienzo. */}
        <p className="mb-1 flex min-h-11 flex-wrap items-center gap-x-2 gap-y-0.5 text-sm tabular-nums text-gray-400" data-testid="chart-readout">
            {readout ? <><span className="font-medium text-gray-200">{fmt.formatMarketDate(readout.date)}</span><span className="font-semibold text-gray-50">{price(readout.close, currency, fmt)}</span>{readoutChange != null ? <span className={readoutChange >= 0 ? 'text-emerald-300' : 'text-rose-300'}>{fmt.formatPercent(readoutChange, { fromRatio: false, digits: 1, signDisplay: 'always' })}</span> : null}{candleMode && readout.open != null ? <span>O {price(readout.open, currency, fmt)} · H {price(readout.high ?? readout.close, currency, fmt)} · L {price(readout.low ?? readout.close, currency, fmt)}</span> : null}{!simple && typeof readout.volume === 'number' ? <span className="hidden sm:inline">Vol {fmt.formatNumber(readout.volume, { notation: 'compact', maximumFractionDigits: 1 })}</span> : null}{readoutMarker && onSelectDay ? <button type="button" className="inline-flex min-h-11 items-center gap-1 rounded-full border border-gray-700 px-3 text-xs text-teal-300 hover:bg-gray-800" data-testid="chart-readout-events" onClick={() => onSelectDay(readoutMarker.date)}>{t(readoutMarker.count === 1 ? 'research.chart.dayChipAriaOne' : 'research.chart.dayChipAria', { date: fmt.formatMarketDate(readoutMarker.date), count: readoutMarker.count })}</button> : null}</> : null}
        </p>
        <div ref={container} className="h-[340px] w-full rounded-lg focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-400 sm:h-[440px] xl:h-[520px]" role="figure" tabIndex={keyboardDay ? 0 : undefined} onKeyDown={onCanvasKeyDown} aria-label={keyboardDay ? `${canvasLabel}. ${t('research.chart.canvasKeyboardHint')}` : canvasLabel} data-testid="technical-price-canvas" />
        {focusedBar ? <p className="sr-only" role="status">{fmt.formatMarketDate(focusedBar.date)} · {t(isClosedCandle(focusedBar.date, { symbol: listingSymbol, currency: listingCurrency }) ? 'research.chart.dayClose' : 'research.chart.dayLastPrice', { close: price(focusedBar.close, currency, fmt) })}</p> : null}
        {bars.length < 2 && (
            <p role="status" className="absolute inset-0 grid place-items-center bg-surface-1 text-sm text-gray-500">{t('research.chart.notEnoughData')}</p>
        )}
        {1 < bars.length && error && <div className="absolute inset-0 bg-surface-1"><ChartLoadRecovery /></div>}
        {1 < bars.length && !error && !ready && (
            <p role="status" className="absolute inset-0 grid animate-pulse place-items-center text-xs text-gray-500">{t('research.chart.loadingChart')}</p>
        )}
    </div>;
}
