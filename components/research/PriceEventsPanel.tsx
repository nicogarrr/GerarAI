import { useEffect, useState } from 'react';
import type { Formatters } from '@/lib/format';
import type { TranslateFn } from '@/lib/i18n/translate';
import { sourceDisplay } from '@/lib/research/source-display';
import { useChartColors } from '@/lib/charts/chart-colors';
import { EVENT_KIND_COLOR, EVENT_KIND_KEYS, EVENT_KIND_ORDER, summarizeDay, type PriceEvent, type PriceEventKind } from '@/lib/market/price-events';
import { safeHttpUrl } from '@/lib/safe-http-url';

/** Eventos por página (auditoría 8, hallazgo 4): 498 filas con su botón
 * «Detalle» hacían una página interminable; se muestran 20 y se cargan más. */
export const PRICE_EVENTS_PAGE = 20;

/**
 * Parte de abajo del gráfico de precio de la ficha: nota del volumen,
 * leyenda de eventos (activar/desactivar tipos) y la lista fechada, los más recientes primero.
 */
export function PriceEventsPanel({ events, hiddenKinds, onToggleKind, showMarkers, onToggleMarkers, onFocus, hourly, t, formatMarketDate, selectedDay = null, onSelectDay, dayPriceText = null }: {
    events: PriceEvent[];
    hiddenKinds: ReadonlySet<PriceEventKind>;
    onToggleKind: (kind: PriceEventKind) => void;
    /** Toggle de las burbujas en el gráfico (opcional: sin él no se muestra). */
    showMarkers?: boolean;
    onToggleMarkers?: () => void;
    onFocus: (date: string) => void;
    hourly: boolean;
    /** Traductor y formato de fecha del idioma elegido (los pasa el gráfico). */
    t: TranslateFn;
    formatMarketDate: Formatters['formatMarketDate'];
    /** Día abierto desde un punto del gráfico (o desde un chip/fecha de la lista). */
    selectedDay?: string | null;
    onSelectDay?: (date: string | null) => void;
    /** «Cierre X · ±Y % en el día» ya formateado por el gráfico; null si no hay vela. */
    dayPriceText?: string | null;
}) {
    const chartColors = useChartColors();
    const visibleDetail = (event: PriceEvent) => event.kind === 'results' || (event.kind === 'ex_dividend' && event.detail === t('research.chart.storedEvent.exDividendUncertain'));
    const [open, setOpen] = useState<string | null>(null);
    const [limit, setLimit] = useState(PRICE_EVENTS_PAGE);
    // Al cambiar de rango (nuevos eventos) se vuelve a la primera página.
    useEffect(() => { setLimit(PRICE_EVENTS_PAGE); }, [events]);
    const [dayExpanded, setDayExpanded] = useState(false);
    useEffect(() => { setDayExpanded(false); }, [selectedDay]);
    const shown = events.filter((event) => !hiddenKinds.has(event.kind));
    // Días con marcador, en orden cronológico: equivalente táctil/teclado de
    // tocar el punto en el lienzo (el canvas no es enfocable por punto).
    const markerDayCounts = new Map<string, number>();
    for (const event of shown) markerDayCounts.set(event.date, (markerDayCounts.get(event.date) ?? 0) + 1);
    const markerDays = [...markerDayCounts.entries()].sort(([a], [b]) => a.localeCompare(b))
        .map(([date, count]) => ({ date, count }));
    const daySummary = selectedDay ? summarizeDay(events, selectedDay, hiddenKinds, dayExpanded ? Number.MAX_SAFE_INTEGER : 5) : null;
    const page = shown.slice(0, limit);
    const present = new Set(events.map((event) => event.kind));
    return (
        <div className="mt-4 space-y-3 border-t border-gray-800 pt-3" data-testid="price-events">
            {hourly ? null : <p className="text-xs text-gray-500">{t('research.chart.volumeNote')}</p>}
            <div className="flex flex-wrap gap-1" role="group" aria-label={t('research.chart.kindsAria')}>
                {EVENT_KIND_ORDER.filter((kind) => present.has(kind)).map((kind) => <button key={kind} type="button" aria-pressed={!hiddenKinds.has(kind)} onClick={() => onToggleKind(kind)} className={`inline-flex min-h-11 items-center gap-1 rounded-full border px-2 text-xs sm:min-h-9 ${hiddenKinds.has(kind) ? 'border-gray-800 text-gray-500 line-through' : 'border-gray-700 text-gray-300'}`}>
                    <span aria-hidden="true" className="inline-block h-2 w-2 rounded-full" style={{ backgroundColor: chartColors[EVENT_KIND_COLOR[kind]] }} />{t(EVENT_KIND_KEYS[kind])}
                </button>)}
                {/* Burbujas numeradas en el gráfico: se ocultan desde aquí (antes
                    tapaban la línea y no había forma de quitarlas). */}
                {onToggleMarkers ? <button key="markers" type="button" aria-pressed={showMarkers ?? true} onClick={onToggleMarkers} className={`inline-flex min-h-11 items-center gap-1 rounded-full border px-2 text-xs sm:min-h-9 ${showMarkers === false ? 'border-gray-800 text-gray-500 line-through' : 'border-gray-700 text-gray-300'}`}>{t('research.chart.markersToggle')}</button> : null}
            </div>
            {hourly ? null : <p className="text-xs leading-5 text-gray-500" data-testid="chart-markers-legend">{t('research.chart.markersLegend')}</p>}
            {onSelectDay && markerDays.length ? (
                <div className="flex gap-1 overflow-x-auto pb-1 [scrollbar-width:none]" role="group" aria-label={t('research.chart.eventsTitle')} data-testid="chart-day-chips">
                    {markerDays.map(({ date, count }) => (
                        <button key={date} type="button" aria-pressed={selectedDay === date} aria-label={t(count === 1 ? 'research.chart.dayChipAriaOne' : 'research.chart.dayChipAria', { date: formatMarketDate(date), count })} onClick={() => { onFocus(date); onSelectDay(selectedDay === date ? null : date); }} className={`inline-flex min-h-11 shrink-0 items-center gap-1 rounded-full border px-2.5 text-xs tabular-nums ${selectedDay === date ? 'border-teal-400 bg-teal-400/10 font-semibold text-teal-200' : 'border-gray-700 text-gray-300'}`}>
                            {formatMarketDate(date)}<span aria-hidden="true" className="rounded-full bg-gray-800 px-1 text-xs text-gray-300">{count}</span>
                        </button>
                    ))}
                </div>
            ) : null}
            {selectedDay && daySummary ? (
                <section className="rounded-lg border border-teal-400/30 bg-teal-400/5 p-3" aria-label={t('research.chart.dayTitle', { date: formatMarketDate(selectedDay) })} data-testid="chart-day-panel">
                    <div className="flex items-start justify-between gap-2">
                        <div>
                            <h3 className="text-sm font-semibold text-gray-100">{t('research.chart.dayTitle', { date: formatMarketDate(selectedDay) })}</h3>
                            {dayPriceText ? <p className="mt-0.5 text-xs tabular-nums text-gray-400">{dayPriceText}</p> : null}
                        </div>
                        <button type="button" aria-label={t('research.chart.dayClosePanel')} onClick={() => onSelectDay?.(null)} className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-md text-gray-400 hover:bg-gray-800 hover:text-gray-100">✕</button>
                    </div>
                    {daySummary.total === 0 ? <p className="mt-2 text-xs text-gray-400">{t('research.chart.dayNoEvents')}</p> : (
                        <ol className="mt-2 space-y-1.5">
                            {daySummary.shown.map((event) => (
                                <li key={event.id} className="text-xs leading-5">
                                    <span className="mr-1 rounded px-1 font-semibold" style={{ color: chartColors[EVENT_KIND_COLOR[event.kind]] }}>{t(EVENT_KIND_KEYS[event.kind])}</span>
                                    <span className="text-gray-200">{event.title}</span>{' '}
                                    {event.source_url ? <a href={safeHttpUrl(event.source_url) ?? undefined} target="_blank" rel="noreferrer" className="inline-flex min-h-11 min-w-11 items-center text-gray-500 underline sm:min-h-0 sm:min-w-0">{sourceDisplay(event.source, t)}</a> : <span className="text-gray-500">{sourceDisplay(event.source, t)}</span>}
                                    {event.detail ? <span className="block whitespace-pre-line text-gray-400">{event.detail}</span> : null}
                                </li>
                            ))}
                        </ol>
                    )}
                    {daySummary.rest > 0 ? <button type="button" onClick={() => setDayExpanded(true)} className="mt-1 inline-flex min-h-11 items-center text-xs text-teal-300 underline">{t('research.chart.dayMore', { count: daySummary.rest })}</button> : null}
                    {dayExpanded && daySummary.total > 5 ? <button type="button" onClick={() => setDayExpanded(false)} className="mt-1 inline-flex min-h-11 items-center text-xs text-teal-300 underline">{t('research.chart.dayLess')}</button> : null}
                </section>
            ) : null}
            <h3 className="text-xs font-semibold text-gray-200">{t('research.chart.eventsTitle')}</h3>
            {/* Lista con scroll propio: el degradado pegado abajo avisa de que sigue (antes el último evento
                salía cortado a media línea y parecía un solape). Al final del scroll queda como margen. */}
            {shown.length === 0 ? <p className="text-xs text-gray-500">{t('research.chart.eventsEmpty')}</p> : (
                <>
                <ol className="max-h-80 space-y-1 overflow-y-auto overscroll-contain pr-1 after:pointer-events-none after:sticky after:bottom-0 after:block after:h-6 after:bg-linear-to-t after:from-surface-1 after:to-transparent after:content-['']" data-testid="price-events-list">
                    {page.map((event) => (
                        <li key={event.id} className="rounded-md border border-gray-800 px-2 py-1.5 text-xs">
                            <div className="flex flex-wrap items-baseline gap-2">
                                {/* Táctil móvil 44px: mismo patrón que el enlace de fuente de la propia fila
                                    (min-h-11 real, no pseudo — la fila envuelve y los vecinos son interactivos).
                                    Medido en prod 18-nov-2026 a 320px: botón de fecha de 16px de alto.
                                    sm:min-h-0 devuelve el ritmo denso de escritorio. */}
                                <button type="button" onClick={() => { onFocus(event.date); onSelectDay?.(event.date); }} className="inline-flex min-h-11 min-w-11 items-center tabular-nums text-gray-400 underline-offset-2 hover:underline sm:min-h-0 sm:min-w-0" title={t('research.chart.showOnChart')}>{formatMarketDate(event.date)}</button>
                                <span className="rounded px-1 text-xs font-semibold" style={{ color: chartColors[EVENT_KIND_COLOR[event.kind]] }}>{t(EVENT_KIND_KEYS[event.kind])}</span>
                                {/* basis-full en móvil: el titular baja a su propia línea a todo lo
                                    ancho. Con flex-1 a secas se quedaba con el hueco que dejaban
                                    fecha + tipo + fuente (~60 px a 390 px) y salía una palabra por
                                    línea, ilegible. Desde sm vuelve al comportamiento en línea. */}
                                <span className="min-w-0 flex-1 basis-full text-gray-200 sm:basis-auto">{event.title}</span>
                                {event.source_url ? <a href={safeHttpUrl(event.source_url) ?? undefined} target="_blank" rel="noreferrer" className="inline-flex min-h-11 min-w-11 items-center text-xs text-gray-500 underline sm:min-h-0 sm:min-w-0">{sourceDisplay(event.source, t)}</a> : <span className="text-xs text-gray-500">{sourceDisplay(event.source, t)}</span>}
                                {event.detail && !visibleDetail(event) ? <button type="button" aria-expanded={open === event.id} onClick={() => setOpen(open === event.id ? null : event.id)} className="inline-flex min-h-11 min-w-11 items-center text-xs text-gray-500 hover:text-gray-200 sm:min-h-0 sm:min-w-0">{open === event.id ? t('research.chart.less') : t('research.chart.detail')}</button> : null}
                            </div>
                            {event.detail && (visibleDetail(event) || open === event.id) ? <p className="mt-1 whitespace-pre-line text-gray-400">{event.detail}</p> : null}
                        </li>
                    ))}
                </ol>
                <p className="text-xs text-gray-500" role="status">{t(shown.length === 1 ? 'research.chart.eventsShowingOne' : 'research.chart.eventsShowing', { shown: page.length, total: shown.length })}</p>
                {shown.length > limit ? <button type="button" onClick={() => setLimit((current) => current + PRICE_EVENTS_PAGE)} className="inline-flex min-h-11 items-center text-xs text-gray-300 underline sm:min-h-9">{t('research.chart.eventsShowMore')}</button> : null}
                </>
            )}
        </div>
    );
}
