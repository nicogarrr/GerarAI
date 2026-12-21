'use client';

import { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'next/navigation';
import Link from 'next/link';
import { AlertTriangle, ChevronLeft, ChevronRight, Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { InfoTip } from '@/components/ui/info-tip';
import { AdvancedDetail, BeginnerNote, useExperienceMode } from '@/components/ui/experience-mode';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import { dcaPrice } from '@/lib/dca/format';
import { dcaEngineText } from '@/lib/dca/engine-text';
import { etiquetaSector, hasSectorIndustry } from '@/lib/labels';
import {
    getRadarDcaOpportunities,
    type RadarDcaOpportunity,
    type RadarDcaResult,
} from '@/lib/actions/propicks-radar-dca.actions';

// Misma escala de niveles que la fórmula nico-v1: 4X es la caída más profunda.
const LEVEL_STYLES: Record<number, string> = {
    4: 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300',
    3: 'border-teal-500/40 bg-teal-500/15 text-teal-300',
    2: 'border-gray-600/40 bg-gray-500/15 text-gray-400',
    1: 'border-gray-500/40 bg-gray-600/30 text-gray-300',
    [-1]: 'border-orange-500/40 bg-orange-500/15 text-orange-300',
    [-2]: 'border-red-500/40 bg-red-500/15 text-red-300',
};

/** Presupuesto de la lectura del radar DCA: la acción usa la lectura por
    defecto del backend (hasta 24 s en el peor caso: 15 s + reintento de 8 s).
    30 s lo cubre con margen, como GemsView/DeepValueView. */
const RADAR_DCA_LOAD_TIMEOUT_MS = 30_000;

/**
 * Acota la espera de una acción de servidor: si la acción se queda colgada
 * (cola de Next, transporte sin respuesta), la espera termina en error
 * declarado en vez de dejar la vista en «cargando» para siempre con los
 * botones deshabilitados. Devuelve null al agotar el presupuesto; la
 * promesa perdedora sigue su curso sin tocar el estado. Mismo patrón que
 * GemsView/DeepValueView.
 */
function withTimeout<T>(promise: Promise<T>, ms: number): Promise<T | null> {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const timeout = new Promise<null>((resolve) => {
        timer = setTimeout(() => resolve(null), ms);
    });
    return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
}

function formatPct(value: number, locale: string): string {
    return new Intl.NumberFormat(locale, { style: 'percent', maximumFractionDigits: 0 }).format(value);
}

function LevelBadge({ item }: { item: RadarDcaOpportunity }) {
    const t = useT();
    if (item.level == null) return null;
    const style = LEVEL_STYLES[item.level] ?? LEVEL_STYLES[1];
    // Sin línea "Fuente X · barrido · versión" por tarjeta (petición de Nico:
    // la fuente ya se conoce y no aporta en cada fila; los avisos de calidad
    // —precio sin verificación, stale, inválida— se mantienen en StatusLine).
    // Etiqueta única (petición de Nico): para 1-4 el label del motor ya es
    // "N X DCA" — el doble "2X · 2X DCA" repetía el mismo dato. En recortes
    // (-1/-2) el label es "RECORTE LIGERO/FUERTE" y el prefijo "-1X" era un
    // artefacto. Sin label del backend: fallback derivado del nivel.
    const label =
        (item.level_label ? dcaEngineText(item.level_label, t) : null) ?? (item.level > 0 ? `${item.level}X DCA` : t('propicks.radarDca.cutFallback'));
    return (
        <span className={`shrink-0 rounded-full border px-2 py-0.5 text-xs font-semibold ${style}`}>
            {label}
        </span>
    );
}

function StatusLine({ item, pricedSignal }: { item: RadarDcaOpportunity; pricedSignal: boolean }) {
    const t = useT();
    const { formatMarketDate } = useFormat();
    const period = item.confirmed_period && /^\d{4}-(0[1-9]|1[0-2])$/.test(item.confirmed_period)
        ? formatMarketDate(item.confirmed_period + '-01', { month: 'short', year: 'numeric' })
        : null;
    const since = formatMarketDate(item.change?.since_price_date, undefined, '');
    return (
        <div className="flex flex-wrap items-center gap-2 text-xs">
            {item.status === 'forming' && (
                <span className="rounded-full bg-sky-500/15 px-2 py-0.5 text-sky-300">{t('propicks.radarDca.forming')}</span>
            )}
            {item.status === 'confirmed' && (
                <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-emerald-300">{t('propicks.radarDca.confirmed')}</span>
            )}
            {item.confirmed_level != null && period && (
                <span className="text-gray-400">
                    {t('propicks.radarDca.lastConfirmed', { level: item.confirmed_level, period })}
                </span>
            )}
            {pricedSignal && item.price_verified === true && item.clear_price_signal === true && (
                <span className="rounded-full bg-emerald-500/25 px-2 py-0.5 font-semibold text-emerald-200">
                    {t('propicks.radarDca.clear4x')}
                </span>
            )}
            {item.price_verified === false && (
                <span className="rounded-full bg-gray-700/40 px-2 py-0.5 text-gray-300">
                    {t('propicks.radarDca.priceUnverified')}
                </span>
            )}
            {item.quality?.passed === true && (
                <span className="rounded-full bg-teal-500/25 px-2 py-0.5 font-semibold text-teal-200">
                    {t('propicks.radarDca.qualityClear')}
                </span>
            )}
            {item.change?.status === 'compared' && item.change.changed === true && (
                <span className="rounded-full bg-violet-500/15 px-2 py-0.5 text-violet-300">
                    {since
                        ? t('propicks.radarDca.changeSince', { from: item.change.from_level ?? '—', to: item.change.to_level ?? '—', date: since })
                        : t('propicks.radarDca.change', { from: item.change.from_level ?? '—', to: item.change.to_level ?? '—' })}
                </span>
            )}
        </div>
    );
}

function readFilters(params: Pick<URLSearchParams, 'get'> | null) {
    const page = params?.get('dcaPage') ?? '';
    const level = params?.get('dcaLevel') ?? '';
    const sector = params?.get('dcaSector')?.trim() ?? '';
    const q = params?.get('dcaQ')?.trim() ?? '';
    return {
        page: /^[1-9]\d*$/.test(page) && Number.isSafeInteger(Number(page)) ? Number(page) : 1,
        level: /^[1-4]$/.test(level) ? Number(level) : null,
        sector: sector.length <= 120 ? sector : '',
        q: q.length <= 80 ? q : '',
        outsideTracked: params?.get('dcaOutside') === '1',
        // Calidad/liquidez por defecto: sin filtro encabezaban el ranking
        // valores caídos 99-100% con precio ajustado dudoso. Sin parámetro
        // es solo el defecto: si excluyera a todas las que llegan a ese
        // filtro, la vista lo apaga sola y lo avisa (primera pantalla
        // nunca vacía habiendo vigentes). dcaQuality=1/0 es elección
        // manual del usuario y se respeta tal cual, vacío incluido.
        qualityClear: params?.get('dcaQuality') !== '0',
        qualityManual: params?.get('dcaQuality') === '1' || params?.get('dcaQuality') === '0',
    };
}

function OpportunityCard({ item }: { item: RadarDcaOpportunity }) {
    const t = useT();
    const mode = useExperienceMode();
    const locale = useLocale();
    const { formatMarketDate } = useFormat();
    // El radar evalúa cierres ajustados positivos, no efectivo ni precios en vivo.
    // La fecha del barrido y la de consulta no sustituyen al día de mercado.
    const price = typeof item.close === 'number' && Number.isFinite(item.close) && item.close > 0 ? dcaPrice(item.close, { currency: item.currency }, locale) : null;
    // Defensa en la vista: una caída >=95 % (o imposible) no se pinta como
    // oportunidad aunque una respuesta vieja la trajera, y una del 90-95 %
    // sin precio verificado tampoco luce como oportunidad: el backend las
    // excluye y aquí no se enseñan su profundidad, margen ni importe.
    const dubiousExtreme = item.price_verified !== true
        && [item.drawdown, item.sma_gap].some((value) => typeof value === 'number' && Number.isFinite(value) && value >= 0.90);
    const drawdown = !dubiousExtreme && typeof item.drawdown === 'number' && Number.isFinite(item.drawdown) && item.drawdown > 0 && item.drawdown < 0.95 ? item.drawdown : null;
    const smaGap = mode !== 'principiante' && !dubiousExtreme && typeof item.sma_gap === 'number' && Number.isFinite(item.sma_gap) && item.sma_gap > 0 && item.sma_gap < 0.95 ? item.sma_gap : null;
    const priceDay = formatMarketDate(item.price_date, undefined, '');
    const signalDay = formatMarketDate(item.signal_date, undefined, '');
    const pricedSignal = Boolean(price && priceDay && item.price_date === item.signal_date);
    const valuationDay = formatMarketDate(item.margin_as_of, undefined, '');
    const margin = mode !== 'principiante' && !dubiousExtreme && pricedSignal && valuationDay && item.margin_of_safety != null && Number.isFinite(item.margin_of_safety)
        ? formatPct(item.margin_of_safety, locale)
        : null;
    return (
        <li>
            <Card className="space-y-2 p-4">
                <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                        {/* La oportunidad se mira y se abre: sin enlace, el
                            usuario tenía que copiar el ticker al buscador.
                            Objetivo de 44 px con ticker+nombre. */}
                        <Link
                            href={`/research/${encodeURIComponent(item.ticker)}`}
                            data-dca-ticker={item.ticker}
                            onClick={(event) => {
                                // Solo la visita en esta pestaña debe mover el foco al volver.
                                if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
                                window.history.replaceState({ ...window.history.state, dcaAnchor: item.ticker }, '');
                            }}
                            className="inline-flex min-h-11 flex-wrap items-center gap-x-2 text-left"
                        >
                            <span className="font-semibold text-gray-100 underline-offset-4 hover:underline">{item.ticker}</span>
                            {item.name && <span className="text-sm text-gray-400">{item.name}</span>}
                        </Link>
                        {hasSectorIndustry(item.sector, null) && item.sector && (
                            <div className="text-xs text-gray-500">{etiquetaSector(item.sector, locale === 'en' ? 'en' : 'es')}</div>
                        )}
                    </div>
                    <LevelBadge item={item} />
                </div>
                <StatusLine item={item} pricedSignal={pricedSignal} />
                <div className="text-sm tabular-nums text-gray-300">
                    {price && pricedSignal
                        ? t('propicks.radarDca.closeAndSignal', { price, date: priceDay })
                        : [
                            price ? t('propicks.radarDca.close', { price }) : t('propicks.radarDca.noPrice'),
                            price && priceDay,
                            // Toda señal lleva fecha o declara que no la tiene:
                            // sin fecha no se presenta como vigente a secas.
                            signalDay ? t('propicks.radarDca.signal', { date: signalDay }) : t('propicks.radarDca.noSignalDate'),
                        ].filter(Boolean).join(' · ')}
                </div>
                {(drawdown != null || smaGap != null
                    || margin
                    || (mode !== 'principiante' && !dubiousExtreme && item.suggested_amount != null && Number.isFinite(item.suggested_amount) && item.suggested_amount > 0)) && (
                    <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm text-gray-400">
                        {drawdown != null && (
                            <span>{t('propicks.radarDca.drawdown', { value: formatPct(drawdown, locale) })}</span>
                        )}
                        {smaGap != null && (
                            <span>{t('propicks.radarDca.belowSma', { value: formatPct(smaGap, locale) })}</span>
                        )}
                        {/* Margen e importe solo con dato real: sin valoración
                            o fuera del plan no se pinta «0 %» ni «0,00 €». */}
                        {margin && (
                            <span>{item.margin_as_of === item.price_date
                                ? t('propicks.radarDca.margin', { value: margin })
                                : t('propicks.radarDca.marginFrom', { value: margin, date: valuationDay })}</span>
                        )}
                        {mode !== 'principiante' && !dubiousExtreme && item.suggested_amount != null && Number.isFinite(item.suggested_amount) && item.suggested_amount > 0 && (
                            <span className="font-medium text-teal-300">
                                {t('propicks.radarDca.suggested', {
                                    amount: dcaPrice(item.suggested_amount, { currency: item.suggested_currency }, locale) ?? '—',
                                })}
                            </span>
                        )}
                    </div>
                )}
            </Card>
        </li>
    );
}

export default function RadarDcaView() {
    const t = useT();
    const mode = useExperienceMode();
    const locale = useLocale();
    const { formatMarketDate } = useFormat();
    const search = useSearchParams();
    const [filters, setFilters] = useState(() => readFilters(search));
    const { page, level, sector, q, outsideTracked, qualityClear, qualityManual } = filters;
    // Excluidas por el defecto de calidad cuando hubo que apagarlo solo
    // para no arrancar vacío; null si no hubo repliegue que declarar.
    const [autoRelaxedQualityCount, setAutoRelaxedQualityCount] = useState<number | null>(null);
    // Texto del buscador en local: se aplica con una pequeña espera para no
    // lanzar una lectura por tecla; la URL guarda lo aplicado (dcaQ).
    const [searchText, setSearchText] = useState(q);
    const region = useRef<HTMLElement>(null);
    const focusNext = useRef<string | null>(null);
    const [knownSectors, setKnownSectors] = useState<string[]>([]);
    const [retryCycle, setRetryCycle] = useState(0);
    const queryKey = JSON.stringify([page, level, sector, q, outsideTracked, qualityClear, qualityManual, retryCycle]);
    const [settled, setSettled] = useState<{
        key: string;
    } & ({ kind: 'result'; data: RadarDcaResult } | { kind: 'error' } | { kind: 'timeout' }) | null>(null);
    const resolvedByAutoRelax = useRef<string | null>(null);
    const active = settled?.key === queryKey ? settled : null;
    const result = active?.kind === 'result' ? active.data : null;
    const sectorOptions = sector && !knownSectors.includes(sector) ? [...knownSectors, sector] : knownSectors;
    const counts = result?.counts_by_level ?? {};
    const trimCount = (counts[-1] ?? 0) + (counts[-2] ?? 0);
    // counts_by_level llega antes del filtro de nivel (alimenta el
    // selector): con un nivel elegido, la distribución «con estos
    // filtros» es solo ese nivel, o sumaba más que el total listado y
    // parecía que faltaban candidatos.
    const distribution = level !== null
        ? (counts[level] > 0 ? `${level}X ${counts[level]}` : '')
        : [
        ...[4, 3, 2, 1].filter((n) => counts[n] > 0).map((n) => `${n}X ${counts[n]}`),
        // Los recortes también cuentan: sin ellos la distribución no sumaba
        // el total listado y parecía que faltaban filas.
        ...(trimCount > 0 ? [t('propicks.radarDca.trimCount', { count: trimCount })] : []),
    ].join(' · ');
    // Partición de la cobertura: vigentes + fuera = evaluadas. Fuera se
    // suma por causas (inválidas + antiguas + precio dudoso + penny); sin
    // el precio dudoso la cuenta no cuadraba (1.000 evaluadas, 785
    // vigentes y solo 189 fuera declaradas: faltaban 26).
    const implausibleCount = result?.coverage.implausible ?? result?.excluded?.implausible ?? 0;
    const pennyCount = result?.coverage.penny ?? result?.excluded?.penny ?? 0;
    const outsideCount = result
        ? result.coverage.invalid + result.coverage.stale + implausibleCount + pennyCount
        : 0;
    const staleCoverage = (result?.coverage.stale ?? 0) > 0;
    const latestCoveragePrice = staleCoverage ? formatMarketDate(result?.coverage.latest_price_date, undefined, '') : '';
    const latestCoverageScan = staleCoverage && !latestCoveragePrice
        ? formatMarketDate(result?.coverage.latest_scan_date, undefined, '') : '';
    const qualityExcluded = qualityClear ? result?.excluded?.quality : null;
    // El vacío solo es «por calidad» si ese paso dejó la lista a cero.
    // filter_counts es la cadena real (buscador -> sector -> calidad ->
    // fuera de cartera -> nivel): si calidad dejó filas y vació el nivel
    // o «fuera de cartera», culpar a calidad mandaba a quitar el filtro
    // equivocado. Sin filter_counts (servidor antiguo) manda quality_base;
    // sin ninguno de los dos se conserva la lectura anterior.
    const qualityEmptied = qualityClear && (result?.excluded?.quality ?? 0) > 0 && (
        result?.filter_counts
            ? result.filter_counts.after_quality === 0
            : result?.excluded?.quality_base != null
                ? (result.excluded.quality ?? 0) >= result.excluded.quality_base
                : true
    );
    const loading = active === null;
    const error = active?.kind === 'error'
        ? t('propicks.radarDca.unavailable')
        : active?.kind === 'timeout'
            ? t('propicks.radarDca.timeout')
            : null;

    function updateFilters(change: Partial<typeof filters>) {
        // Tocar la casilla de calidad es elección manual (=1/=0 en la URL);
        // el resto de filtros no convierte el defecto en manual.
        const next = {
            ...filters, page: 1, ...change,
            qualityManual: change.qualityManual ?? ('qualityClear' in change ? true : filters.qualityManual),
        };
        // El aviso de repliegue describe la consulta que lo provocó: al
        // cambiar cualquier filtro (paginar no) deja de aplicar.
        if (Object.keys(change).some((key) => key !== 'page')) setAutoRelaxedQualityCount(null);
        const url = new URL(window.location.href);
        const params = {
            dcaPage: next.page === 1 ? null : String(next.page),
            dcaLevel: next.level === null ? null : String(next.level),
            dcaSector: next.sector || null,
            dcaQ: next.q || null,
            dcaOutside: next.outsideTracked ? '1' : null,
            dcaQuality: next.qualityManual ? (next.qualityClear ? '1' : '0') : null,
        };
        for (const [key, value] of Object.entries(params)) {
            if (value === null) url.searchParams.delete(key);
            else url.searchParams.set(key, value);
        }
        // El historial debe volver a la consulta, no a cada ajuste de filtro.
        window.history.replaceState(null, '', url.pathname + url.search + url.hash);
        focusNext.current = change.page === undefined ? null : '';
        setFilters(next);
    }

    useEffect(() => {
        const { dcaAnchor, ...state } = window.history.state ?? {};
        if (typeof dcaAnchor !== 'string') return;
        focusNext.current = dcaAnchor;
        window.history.replaceState(state, '');
    }, []);

    useEffect(() => {
        if (!active || focusNext.current === null) return;
        const ticker = focusNext.current;
        focusNext.current = null;
        const panel = region.current;
        if (!panel) return;
        const links = Array.from(panel.querySelectorAll<HTMLAnchorElement>('a[data-dca-ticker]'));
        // Si el barrido ha cambiado, la fila puede haber desaparecido.
        const target = links.find((link) => link.dataset.dcaTicker === ticker) ?? links[0] ?? panel;
        // Al frame siguiente: el botón Reintentar que tenía el foco aún
        // puede estar montado en este efecto y el guard de body consumía
        // focusNext sin restaurar nunca (carrera según carga). Si en el
        // frame el foco ya es de otro control, no se roba.
        const frame = requestAnimationFrame(() => {
            if (document.activeElement !== document.body) return;
            target.focus({ preventScroll: true });
            target.scrollIntoView?.({ block: 'nearest' });
        });
        return () => cancelAnimationFrame(frame);
    }, [active]);

    useEffect(() => {
        if (resolvedByAutoRelax.current === queryKey) {
            resolvedByAutoRelax.current = null;
            return;
        }
        let cancelled = false;
        setSettled(null);
        withTimeout(getRadarDcaOpportunities({ page, level, sector: sector || null, outsideTracked, qualityClear,
            ...(qualityClear && !qualityManual ? { autoRelaxQuality: true } : {}), ...(q ? { q } : {}) }), RADAR_DCA_LOAD_TIMEOUT_MS)
            .then((data) => {
                if (cancelled) return;
                if (data === null) {
                    setSettled({ key: queryKey, kind: 'timeout' });
                    return;
                }
                const autoRelaxedCount = data.auto_relaxed_quality_count;
                if (qualityClear && !qualityManual && typeof autoRelaxedCount === 'number' && autoRelaxedCount > 0) {
                    const relaxedKey = JSON.stringify([page, level, sector, q, outsideTracked, false, false, retryCycle]);
                    resolvedByAutoRelax.current = relaxedKey;
                    setKnownSectors(data.sectors);
                    setAutoRelaxedQualityCount(autoRelaxedCount);
                    setSettled({ key: relaxedKey, kind: 'result', data });
                    setFilters((prev) => (prev.qualityClear && !prev.qualityManual
                        ? { ...prev, qualityClear: false }
                        : prev));
                    return;
                }
                // Un servidor antiguo puede devolver la lista sin filtrar.
                // No mostrar esas filas como resultados de «Solo calidad clara».
                const filtered = qualityClear && data.excluded?.quality_fallback === true
                    ? { ...data, total: 0, items: [] }
                    : data;
                // Primera pantalla nunca vacía por el defecto: si «Solo
                // calidad clara» (sin elección manual) dejó a cero todo lo
                // que llegó a ese filtro y hay vigentes, se apaga solo y se
                // vuelve a leer sin él, manteniendo el resto de filtros.
                // No se falsea calidad: la casilla queda desmarcada, el
                // aviso dice cuántas cayeron por calidad/liquidez y cada
                // tarjeta solo lleva «Calidad clara» si la supera. Sin
                // escribir dcaQuality=0: recargar re-deriva el aviso, y
                // marcar la casilla (=1 manual) respeta el vacío.
                const qualityExcludedCount = data.excluded?.quality ?? 0;
                const qualityBase = data.excluded?.quality_base ?? data.coverage.ok;
                const qualityEmptiedAll = qualityExcludedCount > 0
                    && qualityExcludedCount >= qualityBase
                    && (data.filter_counts ? data.filter_counts.after_quality === 0 : true);
                if (qualityClear && !qualityManual && filtered.total === 0 && filtered.items.length === 0
                    && data.coverage.ok > 0 && qualityEmptiedAll) {
                    setKnownSectors(data.sectors);
                    setAutoRelaxedQualityCount(qualityExcludedCount);
                    setFilters((prev) => (prev.qualityClear && !prev.qualityManual
                        ? { ...prev, qualityClear: false }
                        : prev));
                    return;
                }
                setSettled({ key: queryKey, kind: 'result', data: filtered });
                // data.sectors es la lista global previa al filtro de
                // sector: se aprende siempre, también llegando con un
                // sector en la URL, o el selector no dejaba ampliarlo.
                setKnownSectors(data.sectors);
            })
            .catch(() => { if (!cancelled) setSettled({ key: queryKey, kind: 'error' }); });
        return () => { cancelled = true; };
    }, [page, level, sector, q, outsideTracked, qualityClear, qualityManual, retryCycle, queryKey]);

    useEffect(() => {
        const applied = searchText.trim().slice(0, 80);
        if (applied === q) return;
        const timer = setTimeout(() => updateFilters({ q: applied }), 400);
        return () => clearTimeout(timer);
        // updateFilters lee `filters` del render; q/searchText son el disparador.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [searchText, q]);

    return (
        <section ref={region} tabIndex={-1} aria-label={t('propicks.radarDca.ariaLabel')} className="min-w-0 space-y-4 overflow-hidden">
            <div className="flex flex-wrap items-center gap-2">
                <input
                    type="search"
                    value={searchText}
                    onChange={(e) => setSearchText(e.target.value)}
                    placeholder={t('propicks.radarDca.searchPlaceholder')}
                    aria-label={t('propicks.radarDca.searchLabel')}
                    className="min-h-12 min-w-0 flex-1 rounded-md border border-gray-700 bg-gray-800 px-3 text-base text-gray-200 placeholder:text-gray-500 sm:max-w-64 sm:text-sm"
                />
                <select
                    aria-label={t('propicks.radarDca.levelAria')}
                    className="min-h-12 rounded-md border border-gray-700 bg-gray-800 px-2 text-base text-gray-200 sm:text-sm"
                    value={level == null ? '' : String(level)}
                    onChange={(e) => updateFilters({ level: e.target.value === '' ? null : Number(e.target.value) })}
                >
                    <option value="">{t('propicks.radarDca.allLevels')}</option>
                    {[4, 3, 2, 1].map((n) => (
                        <option key={n} value={String(n)}>
                            {result?.counts_by_level?.[String(n)] != null
                                ? t('propicks.radarDca.levelWithCount', { level: n, count: result.counts_by_level[String(n)] })
                                : `${n}X`}
                        </option>
                    ))}
                </select>
                {/* El filtro de sector solo se ensena cuando puede filtrar:
                    en vivo solo tenia una opcion («Todos los sectores») y
                    fingia ser un filtro. Aparece tras la primera carga si el
                    radar devuelve mas de un sector o al recuperar un filtro activo. */}
                {(sectorOptions.length > 1 || sector !== '') && (
                <select
                    aria-label={t('propicks.radarDca.sectorAria')}
                    className="min-h-12 max-w-full rounded-md border border-gray-700 bg-gray-800 px-2 text-base text-gray-200 sm:text-sm"
                    value={sector}
                    onChange={(e) => updateFilters({ sector: e.target.value })}
                >
                    <option value="">{t('propicks.radarDca.allSectors')}</option>
                    {sectorOptions.map((s) => (
                        <option key={s} value={s}>{etiquetaSector(s, locale === 'en' ? 'en' : 'es')}</option>
                    ))}
                </select>
                )}
                <label className="flex min-h-12 items-center gap-2 text-sm text-gray-300">
                    <input
                        type="checkbox"
                        className="h-4 w-4 accent-teal-500"
                        checked={outsideTracked}
                        onChange={(e) => updateFilters({ outsideTracked: e.target.checked })}
                    />
                    {t('propicks.radarDca.outsideTracked')}
                </label>
                <label className="flex min-h-12 items-center gap-2 text-sm text-gray-300">
                    <input
                        type="checkbox"
                        className="h-4 w-4 accent-teal-500"
                        checked={qualityClear}
                        onChange={(e) => updateFilters({ qualityClear: e.target.checked })}
                    />
                    {t('propicks.radarDca.onlyQualityClear')}
                </label>
            </div>

            <BeginnerNote className="text-base leading-7 text-gray-300">
                {t('propicks.radarDca.beginnerSummary')}
            </BeginnerNote>
            <BeginnerNote className="text-base leading-7 text-gray-300">
                {t('propicks.radarDca.beginnerNextStep')}
            </BeginnerNote>

            {autoRelaxedQualityCount !== null && !qualityClear && result && result.items.length > 0 && (
                <p
                    className="rounded-xl border border-gray-800 bg-surface-1 px-4 py-3 text-sm text-gray-300"
                    data-testid="radar-dca-quality-fallback"
                >
                    {t('propicks.radarDca.qualityFallback', { count: autoRelaxedQualityCount })}
                </p>
            )}

            {result && result.coverage.ok > 0 && distribution && (
                <p className="text-sm text-gray-400">
                    {t('propicks.radarDca.distribution', { summary: distribution })}
                </p>
            )}

            {result && (
                <AdvancedDetail title={t('propicks.radarDca.scanDetail')} className="rounded-xl border border-gray-800 bg-surface-1 px-4 py-1">
                {result && (
                    <p className="text-xs text-gray-500">
                        {t('propicks.radarDca.coverage', {
                            ok: result.coverage.ok,
                            outside: outsideCount,
                            evaluated: result.coverage.evaluated,
                            universe: result.coverage.universe,
                            invalid: result.coverage.invalid,
                            stale: result.coverage.stale,
                            implausible: implausibleCount,
                            penny: pennyCount,
                        })}
                        {/* Hueco fechado: si hay antiguas, de cuándo es la
                            última señal evaluada, no solo cuántas caducaron. */}
                        {latestCoveragePrice
                            ? ` · ${t('propicks.radarDca.signal', { date: latestCoveragePrice })}`
                            : latestCoverageScan
                                // Sin fecha de cierre (snapshots antiguos): se
                                // fecha el último barrido, no se inventa el cierre.
                                ? ` · ${t('propicks.radarDca.lastScan', { date: latestCoverageScan })}`
                                : ''}
                    </p>
                )}

                {result?.excluded && ((qualityExcluded ?? 0) > 0 || implausibleCount > 0 || pennyCount > 0) && (
                    <p className="flex flex-wrap items-center gap-1 text-sm text-gray-400" data-testid="radar-dca-excluded">
                        <span>
                            {qualityExcluded == null
                                // Filtro de calidad apagado: no se aplicó, así que
                                // no hay un «0 por calidad» que contar. Precio
                                // dudoso y penny ya están en la cobertura: se
                                // nombran como parte de esa cuenta, no aparte.
                                ? t('propicks.radarDca.excludedImplausibleOnly', {
                                    implausible: implausibleCount,
                                    penny: pennyCount,
                                })
                                : t('propicks.radarDca.excluded', {
                                    quality: qualityExcluded,
                                    // Denominador del propio filtro (tras
                                    // buscador/sector), no las vigentes
                                    // globales: si no, la cuenta no cuadra.
                                    ok: result.excluded.quality_base ?? result.coverage.ok,
                                    implausible: implausibleCount,
                                    penny: pennyCount,
                                })}
                        </span>
                        <InfoTip label={t('propicks.radarDca.excludedLabel')}>
                            <p>{t('propicks.radarDca.excludedHelp')}</p>
                        </InfoTip>
                    </p>
                )}
                </AdvancedDetail>
            )}

            {loading && (
                <Card aria-busy="true" className="flex items-center justify-center gap-3 rounded-lg border border-gray-700 bg-gray-800/50 p-10 text-gray-400">
                    <Loader2 aria-hidden="true" className="h-5 w-5 animate-spin text-teal-400" />
                    <span>{t('propicks.radarDca.loading')}</span>
                </Card>
            )}

            {!loading && error && (
                <Card className="flex flex-col items-start gap-3 rounded-lg border border-gray-700/50 bg-gray-700/20 p-4 text-gray-300">
                    <span className="flex items-center gap-3 text-sm" role="alert">
                        <AlertTriangle aria-hidden="true" className="h-5 w-5 flex-none" />
                        {error}
                    </span>
                    <Button className="min-h-12" variant="outline" onClick={() => { focusNext.current = ''; setRetryCycle((c) => c + 1); }}>
                        {t('common.actions.retry')}
                    </Button>
                </Card>
            )}

            {!loading && !error && result && result.items.length === 0 && (
                // Vacío discriminante: no es lo mismo «tus filtros lo tapan»
                // que «no hay barrido» o «nadie está en zona». Cada caso dice
                // su causa y, si hay filtros, la acción de quitarlos.
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border border-gray-800 bg-surface-1 px-4 py-2" data-testid="radar-dca-empty">
                    <p className="min-w-0 flex-1 text-sm text-gray-400">
                        {result.total > 0
                            // Hay candidatos con estos filtros pero la
                            // página pedida no trae filas (URL guardada o
                            // barrido encogido): no es un vacío de filtros.
                            ? t('propicks.radarDca.emptyPageBeyond', { total: result.total })
                            : result.coverage.evaluated === 0
                            ? t('propicks.radarDca.emptyNoSweep')
                            : result.coverage.ok === 0
                                // Ninguna válida tras el barrido: no es culpa
                                // de los filtros (quitarlos no revela nada,
                                // las de precio no plausible no se listan).
                                // Conteos por causa, no un genérico.
                                ? t('propicks.radarDca.emptyNoValid', {
                                    invalid: result.coverage.invalid,
                                    stale: result.coverage.stale,
                                    implausible: result.excluded?.implausible ?? result.coverage.implausible ?? 0,
                                })
                                : qualityEmptied
                                    // El filtro de calidad dejó la lista a
                                    // cero: decir cuántos cayeron por
                                    // calidad/liquidez. Con otros filtros
                                    // activos no se promete que quitar solo
                                    // calidad revele el resto.
                                    ? (level === null && sector === '' && q === '' && !outsideTracked
                                        ? t('propicks.radarDca.emptyQuality', {
                                            quality: result.excluded?.quality ?? 0,
                                            implausible: result.excluded?.implausible ?? 0,
                                        })
                                        : t('propicks.radarDca.emptyQualityWithFilters', {
                                            quality: result.excluded?.quality ?? 0,
                                            implausible: result.excluded?.implausible ?? 0,
                                        }))
                                    : autoRelaxedQualityCount !== null && !qualityClear
                                        && (level !== null || sector !== '' || q !== '' || outsideTracked)
                                        // El defecto de calidad se apagó solo
                                        // por vaciar su base y aun así no hay
                                        // filas: el vacío sigue debiendo el
                                        // conteo de excluidas por calidad,
                                        // sin prometer que quitar solo
                                        // calidad baste (ya está apagada y
                                        // los otros filtros siguen activos).
                                        ? t('propicks.radarDca.emptyQualityWithFilters', {
                                            quality: autoRelaxedQualityCount,
                                            implausible: result.excluded?.implausible ?? 0,
                                        })
                                    : (level !== null || sector !== '' || q !== '' || outsideTracked || qualityClear)
                                        ? t('propicks.radarDca.emptyFiltered')
                                        : t('propicks.radarDca.emptyUniverse')}
                    </p>
                    {result.total > 0 ? (
                        <Button
                            className="min-h-12 shrink-0"
                            variant="outline"
                            onClick={() => { updateFilters({ page: 1 }); setRetryCycle((c) => c + 1); }}
                        >
                            {t('propicks.radarDca.firstPage')}
                        </Button>
                    ) : (level !== null || sector !== '' || q !== '' || outsideTracked || qualityClear) && result.coverage.evaluated > 0 && result.coverage.ok > 0 && (
                        <Button
                            className="min-h-12 shrink-0"
                            variant="outline"
                            onClick={() => { setSearchText(''); updateFilters({ level: null, sector: '', q: '', outsideTracked: false, qualityClear: false }); }}
                        >
                            {t('propicks.radarDca.clearFilters')}
                        </Button>
                    )}
                </div>
            )}

            {!loading && !error && result && result.items.length > 0 && (
                <ul className="space-y-3">
                    {result.items.map((item) => (
                        <OpportunityCard key={item.ticker} item={item} />
                    ))}
                </ul>
            )}

            {!loading && !error && result && (result.total > 0 || page > 1) && (
                <div className="flex flex-wrap items-center justify-between gap-2">
                    {/* result.page es la página servida (el backend acota
                        una página fuera de rango a la última con filas):
                        Anterior/Siguiente parten de ella, no de la pedida. */}
                    <Button
                        className="min-h-12"
                        disabled={result.page <= 1}
                        onClick={() => updateFilters({ page: result.page - 1 })}
                    >
                        <ChevronLeft aria-hidden="true" className="h-4 w-4" /> {t('propicks.radarDca.previous')}
                    </Button>
                    <span className="order-first w-full text-center text-xs text-gray-400 sm:order-none sm:w-auto">
                        {t('propicks.radarDca.pageInfo', { page: result.page, size: result.page_size, total: result.total })}
                    </span>
                    <Button
                        className="min-h-12"
                        disabled={!result.has_more}
                        onClick={() => updateFilters({ page: result.page + 1 })}
                    >
                        {t('propicks.radarDca.next')} <ChevronRight aria-hidden="true" className="h-4 w-4" />
                    </Button>
                </div>
            )}
        </section>
    );
}
