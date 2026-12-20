'use client';

import { useEffect, useState } from 'react';

import { fetchListingAnalystTargetsBatch } from '@/lib/market/analyst-targets-fetch';
import { ANALYST_TARGETS_BATCH_CHUNK } from '@/lib/market/analyst-targets-budget';
import type { ListingAnalystTargets } from '@/lib/actions/analyst-targets.actions';
import { batchedSymbol } from '@/lib/cache/batch-symbols';
import { requestCache } from '@/lib/cache/requestCache';
import { convertWithPortfolioFx, sameTargetUnit, unconvertedTargetLabel, type TargetFxRate } from '@/lib/analyst-target-currency';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import { analystTargetsNote } from '@/lib/research/analyst-targets-copy';
import { analystTargetExtremeSide, analystUpsidePct } from '@/lib/watchlist/performance';

/**
 * Consenso de precios objetivo de analistas para las listas (watchlist y
 * cartera): la media del consenso y el recorrido contra el precio de la
 * fila. Fuente gratuita y no oficial: se pide en cliente tras el primer
 * pintado para no frenar la carga; el caracter no oficial y la fecha de
 * lectura se pintan visibles bajo la cifra (A18: antes solo en el title,
 * invisible en móvil y la ficha sí enseñaba la fecha), el proveedor no se
 * pinta, y sin dato se pinta N/D — nunca una cifra inventada.
 *
 * Divisa: la declarada por Yahoo para el listado consultado. Si difiere de
 * la de la fila (p. ej. ASML en EUR con objetivos del ADR en USD) y la página
 * pasa los tipos de cambio de la cartera, se convierte a la divisa de la fila
 * con la nota «(convertido de USD)» y entonces sí hay recorrido. Sin tipo de
 * cambio se muestra con SU divisa, etiquetada «(ADR, USD)», y sin recorrido:
 * nunca se mezclan divisas en una cifra o un % sin decirlo.
 * Si Yahoo no declara divisa, número pelado y sin recorrido.
 *
 * /watchlist y /portfolio montan la línea DOS veces por fila (tarjetas
 * móviles + tabla de escritorio, ambas en el DOM): eran 2 lecturas iguales
 * por símbolo tras el primer pintado. requestCache las deduplica y guarda
 * el consenso ANALYST_TARGETS_TTL_S (cambia a diario como mucho): 1 lectura
 * por símbolo y ventana aunque se pagine o se remonte la lista.
 */
const ANALYST_TARGETS_TTL_S = 300;
// El transporte aborta a los 8 s (móvil 14-dic: 15-16 s se leía como
// «cargando eterno»). El margen permite al lote terminar dentro de su
// presupuesto antes de que la UI declare N/D con reintento.
const ANALYST_TARGETS_UI_TIMEOUT_MS = 9_000;
type AnalystTargetLineProps = {
    symbol: string;
    /** Listado real ya resuelto por la página; omitir para resolverlo aquí. */
    quoteSymbol?: string | null;
    currency: string | null;
    referencePrice: number | null;
    /** Hora/fecha y fuente del precio base («12 dic 2026 · Yahoo Finance»):
        sin ella el «vs precio» no dice de cuando ni de donde sale la base. */
    referencePriceProvenance?: string | null;
    /** Tipos de la cartera (divisa base por unidad de divisa) para convertir el objetivo. */
    fxRates?: readonly TargetFxRate[] | null;
    baseCurrency?: string | null;
    /** Watchlist: celda vacía discreta (guion + motivo en title/sr-only)
        en vez de «N/D» en serie; cartera conserva el N/D explícito. */
    discreetEmpty?: boolean;
};

export default function AnalystTargetLine(props: AnalystTargetLineProps) {
    // Key the async state by both the instrument and the actual listing.
    // `null` explícito (sin listado verificado: no consultar) y omitido
    // (resolver en servidor, cartera) son estados distintos y la clave
    // los distingue con el centinela '-': antes ambos colapsaban a
    // «SYM:» y la fila sin listado viajaba como «resolver», reteniendo
    // el lote entero tras el basics agregado (hasta 4 s) y empujando
    // las filas con consenso hacia el aborto de 8 s (N/D en serie).
    const listing = props.quoteSymbol === undefined
        ? ''
        : props.quoteSymbol === null
            ? '-'
            : props.quoteSymbol.toUpperCase();
    const listingKey = `${props.symbol.toUpperCase()}:${listing}`;
    return <AnalystTargetReading key={listingKey} {...props} listingKey={listingKey} />;
}

function AnalystTargetReading({
    symbol, currency, referencePrice, referencePriceProvenance, fxRates, baseCurrency, discreetEmpty, listingKey,
}: AnalystTargetLineProps & { listingKey: string }) {
    const t = useT();
    const locale = useLocale();
    // Objetivo, % y «N/D»/«N/A» con el idioma activo (antes, en inglés:
    // «633,13 US$ +26,6 %» en la watchlist y la cartera).
    const { formatNumber, formatPercent, formatPrice, na: NA } = useFormat();
    const [settled, setSettled] = useState(false);
    const [data, setData] = useState<ListingAnalystTargets | null>(null);
    const [timedOut, setTimedOut] = useState(false);
    // Fallo de red/servidor distinto del timeout: también es terminal y
    // también merece reintento (antes pintaba N/D sin decir por qué ni
    // ofrecer salida salvo recargar la página).
    const [failed, setFailed] = useState(false);
    // Cada reintento vuelve a pedir el consenso: sin él, la línea se quedaba
    // en N/D hasta recargar la página entera.
    const [attempt, setAttempt] = useState(0);

    useEffect(() => {
        let cancelled = false;
        // `finished` (no `settled` del estado): una respuesta tardía no debe
        // resucitar la línea después de que el timeout ya la cerrara en N/D.
        let finished = false;
        const timer = setTimeout(() => {
            if (finished || cancelled) return;
            finished = true;
            setTimedOut(true);
            setSettled(true);
        }, ANALYST_TARGETS_UI_TIMEOUT_MS);
        requestCache.get(
            `analyst-targets:${listingKey}`,
            () => batchedSymbol(
                'analyst-targets',
                listingKey,
                (keys) =>
                    fetchListingAnalystTargetsBatch(
                        keys.map((key) => {
                            const sep = key.indexOf(':');
                            const listing = key.slice(sep + 1);
                            return {
                                symbol: key.slice(0, sep),
                                // '' = resolver en servidor; '-' = sin listado
                                // verificado (null explícito, no consultar).
                                quoteSymbol: listing === '' ? undefined : listing === '-' ? null : listing,
                            };
                        }),
                    ),
                ANALYST_TARGETS_BATCH_CHUNK,
            ),
            ANALYST_TARGETS_TTL_S,
            {
                // Solo se cachea el dato definitivo (consenso, vacío o
                // motivo estable tipo «no es una acción»). Un transitorio
                // («no disponible» por presupuesto/red, o null) cacheado
                // 5 min fijaba el N/D en Posiciones aunque la ficha ya
                // enseñara el consenso y el reintento lo recuperara.
                validate: (value) => value !== null && (
                    (value.status === 'available' && value.mean !== null)
                    || value.status === 'empty'
                    || (value.noteCode != null && value.noteCode !== 'fetch_failed')
                ),
            },
        )
            .then((value) => {
                if (cancelled || finished) return;
                finished = true;
                clearTimeout(timer);
                setData(value);
                setSettled(true);
            })
            .catch((error: unknown) => {
                if (cancelled || finished) return;
                if (error instanceof Error && error.message === 'analyst_targets_timeout') setTimedOut(true);
                else setFailed(true);
                finished = true;
                clearTimeout(timer);
                setSettled(true);
            });
        return () => {
            cancelled = true;
            clearTimeout(timer);
        };
    }, [listingKey, attempt]);

    // Reintento manual: invalida la entrada (también una promesa pendiente
    // colgada) y vuelve a pedir el consenso desde cero.
    const retry = () => {
        requestCache.invalidate(`analyst-targets:${listingKey}`);
        setData(null);
        setTimedOut(false);
        setFailed(false);
        setSettled(false);
        setAttempt((n) => n + 1);
    };

    if (!settled) {
        // En la watchlist (discreetEmpty) la espera se pinta como el resto de
        // celdas en streaming: guion discreto con aria-busy, no un «…» por
        // fila que se lee como dato a medias en movil.
        return discreetEmpty ? (
            // Sin texto «cargando» por fila: hueco reservado con pulso, el
            // estado solo para lector de pantalla; la fila ya es usable.
            <span className="inline-block min-h-5" role="status" aria-busy="true" aria-label={t('ui.analystTargets.loading', { symbol })}>
                <span aria-hidden="true" className="block h-4 w-16 animate-pulse rounded bg-gray-800 xl:ml-auto" />
            </span>
        ) : (
            <span className="text-gray-500" role="status" aria-label={t('ui.analystTargets.loading', { symbol })}>
                …
            </span>
        );
    }
    // Transitorio llegado como DATO (el lote resuelve «no disponible»
    // por presupuesto, o null por fallo del motor): mismo trato que el
    // timeout/error —motivo visible y Reintentar—, no un N/D mudo con
    // el motivo solo en el title (invisible en móvil) que se leía como
    // «sin analistas» mientras la ficha enseñaba el consenso.
    const transient = settled && !timedOut && !failed
        && (data === null || data.status === 'unavailable' || data.noteCode === 'fetch_failed');
    if (timedOut || failed || transient) {
        const reason = failed
            ? t('ui.analystTargets.loadError')
            : timedOut
              ? t('ui.analystTargets.timeout')
              : (data ? analystTargetsNote({ symbol, note: data.note, note_code: data.noteCode, instrument_type: data.instrumentType }, t) : null)
                ?? t('ui.analystTargets.notes.fetchFailed');
        return (
            <span role="status" className="block min-w-0 text-gray-400" title={discreetEmpty ? reason : undefined}>
                {discreetEmpty ? (
                    <span className="text-gray-500"><span aria-hidden="true">—</span><span className="sr-only">{NA}: {reason}</span></span>
                ) : (
                    <>
                        <span className="whitespace-nowrap">{NA}</span>
                        <span className="block wrap-anywhere text-sm leading-relaxed">{reason}</span>
                    </>
                )}
                <button
                    type="button"
                    onClick={retry}
                    className="mt-0.5 inline-flex min-h-11 min-w-11 max-w-full items-center rounded text-start text-sm font-medium text-teal-400 underline underline-offset-2 hover:text-teal-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-300"
                >
                    {t('ui.analystTargets.retry')}
                </button>
            </span>
        );
    }
    if (!data || data.status !== 'available' || data.mean === null) {
        const reason = (data ? analystTargetsNote({ symbol, note: data.note, note_code: data.noteCode, instrument_type: data.instrumentType }, t) : null) ?? t('ui.analystTargets.noData');
        return discreetEmpty ? (
            <span className="text-gray-500" title={reason}>
                <span aria-hidden="true">—</span>
                <span className="sr-only">{NA}: {reason}</span>
            </span>
        ) : (
            // Cartera: motivo breve visible bajo el N/D (sin cobertura, no
            // es una acción, sin listado verificado…). Solo en el title era
            // invisible en móvil y todos los N/D se leían igual; sin
            // reintento, porque en estos estados reintentar no ayuda.
            <span className="block min-w-0 text-gray-400" title={reason}>
                <span className="whitespace-nowrap text-gray-500">{NA}</span>
                <span className="block wrap-anywhere text-sm leading-relaxed" data-testid="analyst-target-absence-reason">{reason}</span>
            </span>
        );
    }
    // Se conserva «GBp» (peniques): en mayúsculas se leía como libras (×100).
    const rowCurrency = currency ? currency.trim() || null : null;
    const sameCurrency = data.currency !== null && rowCurrency !== null && sameTargetUnit(data.currency, rowCurrency);
    const currencyMismatch = data.currency !== null && rowCurrency !== null && !sameCurrency;
    const converted =
        currencyMismatch && data.currency && rowCurrency
            ? convertWithPortfolioFx(data.mean, data.currency, rowCurrency, fxRates, baseCurrency)
            : null;
    const shownMean = sameCurrency ? data.mean : converted;
    const upside = analystUpsidePct(shownMean, referencePrice);
    // Media fuera de 0,2x-5x frente al precio comparable: casi siempre
    // unidad mezclada; titular capado (>5×/<0,2×) como el valor justo,
    // nunca la cifra precisa en negrita. El bruto queda en el title.
    const extremeSide = analystTargetExtremeSide(shownMean, referencePrice);
    const fetchedNote = data.fetchedAt
        ? t('ui.analystTargets.fetched', {
              date: new Intl.DateTimeFormat(locale === 'en' ? 'en-US' : 'es-ES', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }).format(new Date(data.fetchedAt * 1000)),
          })
        : '';
    const mismatchNote = !currencyMismatch
        ? ''
        : converted !== null
          // currencyMismatch garantiza ambas divisas no nulas en esta rama.
          ? t('ui.analystTargets.convertedNote', { from: data.currency ?? '', to: rowCurrency ?? '' })
          : t('ui.analystTargets.unconvertedNote', { from: data.currency ?? '', to: rowCurrency ?? '' });
    const firmsNote = data.firms > 0
        ? t(data.firms === 1 ? 'ui.analystTargets.firmsOne' : 'ui.analystTargets.firmsOther', { n: data.firms })
        : t('ui.analystTargets.firmsNone');
    // El proveedor (data.source) no se pinta: es una etiqueta de fuente y la
    // fuente sigue viajando en la API. El title conserva el caracter no
    // oficial del consenso, el detalle por firma, la hora y la conversion.
    const rawMean = converted !== null && rowCurrency
        ? formatPrice(converted, rowCurrency)
        : data.currency
          ? formatPrice(data.mean, data.currency)
          : formatNumber(data.mean);
    const title = `${extremeSide ? `${rawMean} · ` : ''}${t('ui.analystTargets.notOfficial')} · ${firmsNote}${fetchedNote}${mismatchNote}`;
    return (
        <span className="inline-flex min-w-0 max-w-full flex-wrap items-baseline gap-x-1 gap-y-0.5 xl:justify-end" title={title}>
            {extremeSide ? (
                <span data-testid="analyst-target-capped" className="font-mono text-base font-normal whitespace-nowrap text-gray-400">
                    {extremeSide === 'above' ? `>${formatNumber(5, { maximumFractionDigits: 0 })}×` : `<${formatNumber(0.2, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}×`}
                    <span className="sr-only">{rawMean}</span>
                </span>
            ) : (
                <span className="font-mono text-base font-semibold whitespace-nowrap text-gray-100">
                    {rawMean}
                </span>
            )}
            {currencyMismatch && data.currency ? (
                <span className="min-w-0 max-w-full wrap-anywhere text-sm text-gray-400">
                    {converted !== null ? t('ui.analystTargets.convertedFrom', { currency: data.currency }) : unconvertedTargetLabel(data.currency)}
                </span>
            ) : null}
            {upside !== null ? (
                <span className={`font-mono text-base font-semibold whitespace-nowrap ${upside >= 0 ? 'text-green-400' : 'text-red-400'}`} data-testid="analyst-target-upside">
                    {formatPercent(upside, { fromRatio: false, digits: 1, signDisplay: 'always' })}
                    {/* A24: la base del % es el precio de la fila (cierre), no la
                        cotizacion extendida de la cabecera de la ficha: sin rotular,
                        el mismo objetivo daba +132,9 % aqui y +131,8 % en la ficha
                        (post-cierre) y parecia dos cifras distintas. */}
                    {referencePrice !== null && rowCurrency ? (
                        <span className="text-gray-500"> vs {formatPrice(referencePrice, rowCurrency)}{referencePriceProvenance ? ` · ${referencePriceProvenance}` : ''}</span>
                    ) : null}
                </span>
            ) : null}
            <span className="block w-full text-sm text-gray-400 xl:text-end" data-testid="analyst-target-fetched">
                {t('ui.analystTargets.notOfficial')}{fetchedNote}
            </span>
        </span>
    );
}
