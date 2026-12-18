'use client';

import { useEffect, useState } from 'react';

import { fetchExtendedQuotes } from '@/lib/market/extended-quotes-fetch';
import { batchedSymbol } from '@/lib/cache/batch-symbols';
import { requestCache } from '@/lib/cache/requestCache';
import { sameTargetUnit } from '@/lib/analyst-target-currency';
import { extendedQuoteLabel, quoteChangeBasis, quoteSessionDate, type ExtendedQuote } from '@/lib/market/extended-quote';
import { useFormat, useLocale } from '@/lib/i18n/client';

/**
 * Línea pre/post-mercado y negociación nocturna 23/5 (decorativa). Antes el render de servidor esperaba
 * la cotización extendida de CADA símbolo con un tope de 700 ms
 * (EXTENDED_QUOTE_BUDGET_MS): toda carga en frío de /watchlist pagaba ese
 * tope aunque la línea es secundaria. Ahora se pide en cliente tras el
 * primer pintado; hasta que responde no se pinta nada — igual que cuando la
 * lectura falla — nunca un dato inventado.
 *
 * /watchlist y /portfolio montan la línea DOS veces por fila (tarjetas
 * móviles y tabla de escritorio van las dos en el DOM): pasaba a ser 2
 * llamadas idénticas por símbolo. requestCache deduplica las concurrentes y
 * guarda el dato EXTENDED_QUOTE_TTL_S: cada símbolo se pide 1 vez por
 * minuto aunque cambie la paginación.
 */
// Bajo el sondeo de 60 s (mismo ritmo que la cabecera de la ficha): con
// TTL = periodo, una fila podia servir la foto anterior un ciclo entero
// y cartera/watchlist enseñaban un extendido mas viejo que la cabecera.
const EXTENDED_QUOTE_TTL_S = 55;
const EXTENDED_QUOTE_POLL_MS = 60_000;
export default function ExtendedHoursLine({
    symbol,
    currency,
    as: Tag = 'div',
}: {
    symbol: string;
    currency: string | null;
    // Dentro de una ficha <dl> la linea es un <dd>: un <div> suelto en el grupo
    // dt/dd rompe la lista de definiciones para el lector de pantalla.
    as?: 'div' | 'dd';
}) {
    const [quote, setQuote] = useState<ExtendedQuote | null>(null);
    // Etiqueta, precio y % con el idioma activo (antes, en inglés: «Último
    // post-cierre · 4 nov, 01:59 CET: 206,15 US$»).
    const locale = useLocale();
    const { formatNumber, formatPercent, formatPrice } = useFormat();

    useEffect(() => {
        let cancelled = false;
        const load = () => {
            requestCache.get(`extended-quote:${symbol.toUpperCase()}`, () => batchedSymbol('extended-quote', symbol.toUpperCase(), (symbols) => fetchExtendedQuotes(symbols)), EXTENDED_QUOTE_TTL_S)
                .then((data) => {
                    if (!cancelled) setQuote(data);
                })
                .catch(() => undefined);
        };
        load();
        // La linea se quedaba con la foto del montaje mientras la cabecera
        // de la ficha sondea cada ~60 s: con la pagina abierta, cartera y
        // watchlist enseñaban un pre/post/overnight cada vez mas viejo
        // que el de la ficha (desfase de sesion, no de serie). Mismo
        // ritmo y solo con la pestaña visible; el lote sigue deduplicado
        // por requestCache/batchedSymbol entre filas.
        const interval = window.setInterval(() => {
            if (document.visibilityState === 'visible') load();
        }, EXTENDED_QUOTE_POLL_MS);
        return () => {
            cancelled = true;
            window.clearInterval(interval);
        };
    }, [symbol]);

    if (!quote || quote.price == null || (quote.price_session !== 'pre' && quote.price_session !== 'post' && quote.price_session !== 'overnight')) return null;
    // El ticker pelado puede resolver al gemelo US (ASML -> ADR en USD) mientras
    // la fila es el listado europeo en EUR: otra divisa = otro valor, no se pinta
    // un precio USD con simbolo de euro.
    if (quote.currency && currency && quote.currency.toUpperCase() !== currency.toUpperCase()) return null;
    if (quote.currency && currency && !sameTargetUnit(quote.currency, currency)) return null;
    const shownCurrency = currency ?? quote.currency ?? null;
    const priceText = shownCurrency ? formatPrice(quote.price, shownCurrency) : formatNumber(quote.price);
    // El % solo se pinta si su base es demostrable y reconcilia con el
    // cierre regular fechado (quoteChangeBasis): un premercado restado
    // contra otra sesión no se disfraza de variación de hoy. La fecha de
    // la base viaja junto al % (es-ES/en-GB según idioma).
    const basis = quoteChangeBasis(quote);
    const changeText =
        basis && typeof quote.change_percent === 'number' && Number.isFinite(quote.change_percent)
            ? ` (${formatPercent(quote.change_percent, { fromRatio: false, digits: 2, signDisplay: 'always' })} · ${quoteSessionDate(basis.day, locale)})`
            : '';
    return (
        <Tag className="text-sm font-normal text-gray-400">
            {extendedQuoteLabel(quote, locale)}: {priceText}
            {changeText}
        </Tag>
    );
}
