// Sin imports de alias (@/): el guard lo carga con node --experimental-strip-types.
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { naFor } from './format.ts';
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { translateMessage } from './i18n/translate.ts';

/** «11 dic» / «Dec 11»: el dd/mm numérico era ambiguo (11/12) y solo
 *  salía sin variación; con variación la fecha quedaba en el tooltip. */
function closeDateText(date: string | null | undefined, en: boolean): string {
    const m = date ? /^(\d{4})-(\d{2})-(\d{2})/.exec(date) : null;
    if (!m) return '';
    const parsed = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
    if (Number.isNaN(parsed.getTime())) return '';
    return new Intl.DateTimeFormat(en ? 'en-US' : 'es-ES', {
        day: 'numeric', month: 'short', timeZone: 'UTC',
    }).format(parsed).replace('.', '');
}

function validCurrency(currency: string | null | undefined): currency is string {
    if (!currency || !/^[A-Z]{3}$/.test(currency)) return false;
    try {
        new Intl.NumberFormat('es-ES', { style: 'currency', currency });
        return true;
    } catch {
        return false;
    }
}

/** Tira de tickers relacionados de una noticia (backend: news_related_tickers). */
export type RelatedTicker = {
    ticker: string;
    name?: string | null;
    currency?: string | null;
    primary?: boolean;
    /** 'etf': ETF tematico que tiene el ticker principal (holdings oficiales del emisor). */
    kind?: 'stock' | 'etf';
    weight_pct?: number | null;
    holdings_as_of?: string | null;
    source_url?: string | null;
    /** Pagina oficial de holdings del emisor (verificacion de la fuente). */
    holdings_page?: string | null;
    price: number | null;
    /** Fecha del cierre oficial usado (ISO). */
    date: string | null;
    /** Variacion del dia en %; null si no hay dos cierres consecutivos. */
    change_pct: number | null;
};

export type RelatedTickerView = {
    ticker: string;
    href: string;
    priceText: string;
    changeText: string;
    /** Fecha visible del cierre («11 dic» / «Dec 11») siempre que hay
     *  precio: un cierre del 11/12 sin fechar se leía como cotización de
     *  hoy (auditoría 2026-12-15). '' solo sin precio. */
    dateText: string;
    tone: 'up' | 'down' | 'flat' | 'none';
    title: string;
    isEtf: boolean;
};

/**
 * Texto de una celda de la tira. Honestidad: sin precio, N/D; sin dos
 * cierres consecutivos, variacion N/D (nunca 0 %). El precio es SIEMPRE un
 * cierre datado, nunca una cotizacion en vivo. Divisa no ISO (GBX, ZAC):
 * se muestra el numero con su divisa tal cual, sin convertir ni sustituir.
 */
export function relatedTickerView(item: RelatedTicker, locale: 'es' | 'en' = 'es'): RelatedTickerView {
    const en = locale === 'en';
    const intl = en ? 'en-US' : 'es-ES';
    const NA = naFor(locale);
    if (item.kind === 'etf') {
        const w = typeof item.weight_pct === 'number' && Number.isFinite(item.weight_pct)
            ? new Intl.NumberFormat(intl, { minimumFractionDigits: 1, maximumFractionDigits: 2 }).format(item.weight_pct)
            : null;
        const weightText = w ? translateMessage(locale, 'research.relatedTickers.weightOfEtf', { w }) : NA;
        // Cierre datado del propio ETF (UFO/NASA/JEDI via Yahoo), estilo la
        // tabla de la captura de referencia: solo si es un cierre real; la
        // variacion solo entre las dos ultimas sesiones distintas.
        const hasPrice = typeof item.price === 'number' && Number.isFinite(item.price);
        let closeText = '';
        if (hasPrice) {
            const value = item.price as number;
            closeText = validCurrency(item.currency)
                ? new Intl.NumberFormat(intl, { style: 'currency', currency: item.currency, useGrouping: 'always', minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value)
                : new Intl.NumberFormat(intl, { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value);
        }
        const hasChange = typeof item.change_pct === 'number' && Number.isFinite(item.change_pct);
        const changeText = hasChange
            ? new Intl.NumberFormat(intl, { style: 'percent', minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: 'exceptZero' }).format((item.change_pct as number) / 100)
            : '';
        const tone = !hasChange ? 'none' : item.change_pct! > 0 ? 'up' : item.change_pct! < 0 ? 'down' : 'flat';
        const dateText = hasPrice ? closeDateText(item.date, en) : '';
        const closeDay = hasPrice && item.date ? translateMessage(locale, 'research.relatedTickers.closeDay', { date: item.date }) : '';
        // Precio oculto por cierre antiguo: la fecha del ultimo cierre
        // conocido sigue visible en el title (veracidad: nada de precios
        // sin fecha, y ausencia de precio tambien se explica).
        const staleDay = !hasPrice && item.date ? translateMessage(locale, 'research.relatedTickers.staleDay', { date: item.date }) : '';
        // El chip enlaza a la pagina oficial de holdings del emisor (nunca a
        // una URL que no venga del backend con https): fuente verificable.
        const href = item.holdings_page && /^https:\/\//.test(item.holdings_page) ? item.holdings_page : '';
        return {
            ticker: item.ticker,
            href,
            priceText: hasPrice ? `${weightText} · ${closeText}` : weightText,
            changeText,
            dateText,
            tone,
            isEtf: true,
            title: translateMessage(locale, 'research.relatedTickers.etfTitle', { name: item.name ?? item.ticker })
            + (item.holdings_as_of ? translateMessage(locale, 'research.relatedTickers.etfTitleAsOf', { date: item.holdings_as_of }) : '')
            + closeDay + staleDay,
        };
    }
    const hasPrice = typeof item.price === 'number' && Number.isFinite(item.price);
    let priceText = NA;
    if (hasPrice) {
        const value = item.price as number;
        priceText = validCurrency(item.currency)
            ? new Intl.NumberFormat(intl, { style: 'currency', currency: item.currency, useGrouping: 'always', minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value)
            : `${new Intl.NumberFormat(intl, { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value)}${item.currency ? ` ${item.currency}` : ''}`;
    }
    const hasChange = typeof item.change_pct === 'number' && Number.isFinite(item.change_pct);
    const changeText = hasChange
        ? new Intl.NumberFormat(intl, { style: 'percent', minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: 'exceptZero' }).format((item.change_pct as number) / 100)
        : NA;
    const tone = !hasChange ? 'none' : item.change_pct! > 0 ? 'up' : item.change_pct! < 0 ? 'down' : 'flat';
    const dateText = hasPrice ? closeDateText(item.date, en) : '';
    const day = item.date
        ? translateMessage(locale, 'research.relatedTickers.stockDay', { date: item.date })
        : translateMessage(locale, 'research.relatedTickers.stockNoDay');
    return {
        ticker: item.ticker,
        href: `/research/${encodeURIComponent(item.ticker)}`,
        priceText,
        changeText,
        dateText,
        isEtf: false,
        tone,
        title: `${item.name ?? item.ticker} · ${day}`,
    };
}
