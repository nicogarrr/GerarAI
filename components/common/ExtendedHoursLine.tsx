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
const EXTENDED_QUOTE_TTL_S = 60;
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
        requestCache.get(`extended-quote:${symbol.toUpperCase()}`, () => batchedSymbol('extended-quote', symbol.toUpperCase(), (symbols) => fetchExtendedQuotes(symbols)), EXTENDED_QUOTE_TTL_S)
            .then((data) => {
                if (!cancelled) setQuote(data);
            })
            .catch(() => undefined);
        return () => {
            cancelled = true;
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
