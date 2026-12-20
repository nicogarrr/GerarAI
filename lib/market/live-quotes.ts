/**
 * Panel /mercados: catalogo y parseo de cotizaciones "casi en tiempo" via
 * Yahoo Finance chart API (gratuita, sin key; la misma fuente que ya usa el
 * backend en data-engine/app/api/routes/market.py).
 *
 * Reglas de honestidad del modulo:
 * - Nunca se inventa un cambio: sin cierre previo del proveedor, change y
 *   changePercent son null y la UI pinta "N/D".
 * - La unidad la fija el CATALOGO (unit), no la divisa que devuelva Yahoo:
 *   un indice son puntos, no dolares (F152). `currency` solo se conserva
 *   como dato informativo.
 * - Los decimales los fija el CATALOGO por instrumento (decimals): un cruz
 *   EUR/USD con 2 decimales pinta "1,12" y cambios "+0,00", precision
 *   insuficiente para FX (21-oct-2026).
 * - Cada cotizacion lleva el timestamp del proveedor; la UI muestra esa hora
 *   (Madrid) y la ANTIGÜEDAD calculada por fila. Nada se etiqueta como
 *   "tiempo real" ni se afirma un retraso generico sin medirlo.
 * - Pre/post mercado: si el proveedor informa preMarketPrice/postMarketPrice
 *   mas reciente que regularMarketTime, se muestra ESE precio con etiqueta
 *   de sesion ("premercado"/"postmercado"); nunca se presenta como precio
 *   de sesion regular.
 * - Identidad del instrumento: simbolo del proveedor + mercado
 *   (exchangeName) + tipo (instrumentType) vienen del meta del proveedor en
 *   la MISMA respuesta ya solicitada; si faltan, se omiten (no se derivan
 *   de la etiqueta visible).
 *
 * Modulo PURO: sin imports de servidor, para probarlo con node --test.
 */

// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { IBEX_35_PRICE_SESSION_CALENDAR, isIbexPriceSession, previousIbexPriceSession } from './ibex-session-calendar.ts';
import type { LiveQuoteInstrumentKey } from './live-quote-instrument-keys.generated.ts';


export type LiveQuoteKind = 'indice' | 'futuro' | 'accion' | 'materia' | 'divisa';

/**
 * 'index' = puntos de indice (sin unidad monetaria); 'cruz' = cruce de
 * divisas (sin unidad monetaria); 'EUR'/'USD' = divisas ISO;
 * 'USC' = CENTAVOS de dolar (convencion de Yahoo para granos/cafe/azucar:
 * el maiz a "455,50" son centavos por bushel, no dolares; pintarlo como
 * $455,50 seria un error de 100x, medido 10-dic-2026).
 * 'GBp' = peniques de libra (convencion de Yahoo para la LSE: un Shell a
 * "3.820,5" son peniques; como GBP seria un error de 100x, medido
 * 10-dic-2026).
 */
export type LiveQuoteUnit = 'index' | 'EUR' | 'USD' | 'cruz' | 'USC' | 'GBp' | 'SEK' | 'DKK';

/** Sufijo visible del precio para unidades sin divisa ISO propia ('USC' -> ' ¢', 'GBp' -> ' p'). */
export function quoteUnitSuffix(unit: LiveQuoteUnit): string {
    if (unit === 'USC') return ' ¢';
    return unit === 'GBp' ? ' p' : '';
}

/** Sesion a la que pertenece el precio mostrado, segun horas del proveedor. */
export type LiveQuoteSession = 'regular' | 'pre' | 'post';

export interface LiveQuoteSpec {
    /** Simbolo tal cual lo espera la chart API de Yahoo. */
    symbol: string;
        /** Clave del nombre visible: markets.live.instruments.<nameKey> (es/en). */
    nameKey: LiveQuoteInstrumentKey;
    kind: LiveQuoteKind;
    unit: LiveQuoteUnit;
    /** Decimales del precio y del cambio para ESTE instrumento. */
    decimals: number;
}

export interface LiveQuote extends LiveQuoteSpec {
    price: number;
    /** null = sin cierre previo del proveedor: cambio no medible. */
    change: number | null;
    changePercent: number | null;
    /** Fecha (día de sesión del mercado, YYYY-MM-DD) del cierre contra el
     *  que se calculan change/changePercent; null si no hay cambio medible.
     *  La base del % se declara junto a la cifra: un premercado del 15-dic
     *  contra el cierre del 11-dic no puede leerse como «hoy». */
    changeReferenceDate?: string | null;
    /** Solo una sesión regular contra un cierre acreditado por el calendario
     *  de su plaza. Un hueco limpio entre barras no basta para afirmarlo. */
    previousSessionVerified?: boolean;
    /** Epoch segundos, segun Yahoo. */
    timestamp: number | null;
    /** Divisa que informa Yahoo (informativa; no fija la unidad). */
    currency: string | null;
    session: LiveQuoteSession;
    /** Mercado que informa Yahoo (p.ej. 'CME', 'BME'); null si no viene. */
    exchangeName: string | null;
    /** Tipo de instrumento que informa Yahoo (p.ej. 'FUTURE'); null si no viene. */
    instrumentType: string | null;
    /**
     * Fuente de ESTA cifra. Ausente/'yahoo' = cotización de Yahoo.
     * 'ecb-reference' = referencia diaria del BCE (solo EUR/USD): la
     * misma cifra/fecha que el indicador de Mercados y la serie que
     * usa la conversión de Cartera, nunca el intradía de Yahoo.
     */
    source?: 'yahoo' | 'ecb-reference';
    /** Fecha (YYYY-MM-DD) de la referencia BCE; null en cotizaciones Yahoo. */
    referenceDate?: string | null;
}

/** Único cruce con fuente única BCE en todo el panel (ver ecbReferenceQuote). */
export const ECB_EURUSD_SYMBOL = 'EURUSD=X';

/**
 * EUR/USD como referencia diaria del BCE, no como intradía de Yahoo:
 * Mercados (indicador Frankfurter · tipos BCE), la pestaña Divisas y
 * la conversión de Cartera (serie BCE en fx_rates) leen la misma
 * referencia; si la referencia no está disponible no hay cifra (null
 * -> N/D en su fila), nunca se sustituye por Yahoo ni por un ejemplo.
 * Sin cambio medible: la referencia diaria no trae cierre previo en
 * esta lectura y change/changePercent quedan null (N/D).
 */
export function ecbReferenceQuote(
    spec: LiveQuoteSpec,
    reference: { value: number; date: string } | null | undefined,
): LiveQuote | null {
    if (spec.symbol !== ECB_EURUSD_SYMBOL || !reference) return null;
    const { value, date } = reference;
    if (!Number.isFinite(value) || value <= 0 || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return null;
    const middayUtc = Date.parse(`${date}T12:00:00Z`);
    if (!Number.isFinite(middayUtc) || new Date(middayUtc).toISOString().slice(0, 10) !== date) return null;
    return {
        ...spec,
        price: value,
        change: null,
        changePercent: null,
        changeReferenceDate: null,
        // Mediodía UTC de la fecha de referencia: mismo día civil en
        // Madrid. La UI pinta solo la fecha y la fuente, sin hora ni
        // antigüedad: no es una cotización intradía.
        timestamp: Math.floor(middayUtc / 1000),
        currency: 'USD',
        session: 'regular',
        exchangeName: null,
        instrumentType: null,
        source: 'ecb-reference',
        referenceDate: date,
    };
}

/** Meta de la chart API de Yahoo: solo los campos que leemos. */
export interface YahooChartMeta {
    regularMarketPrice?: number | null;
    regularMarketTime?: number | null;
    preMarketPrice?: number | null;
    preMarketTime?: number | null;
    postMarketPrice?: number | null;
    postMarketTime?: number | null;
    currency?: string | null;
    exchangeName?: string | null;
    fullExchangeName?: string | null;
    instrumentType?: string | null;
    /** Zona horaria del mercado (p.ej. 'America/New_York'); necesaria para el cierre de referencia. */
    exchangeTimezoneName?: string | null;
}

/** Barras diarias del MISMO response de la chart API (range=5d&interval=1d). */
export interface YahooBars {
    timestamps?: (number | null)[] | null;
    closes?: (number | null)[] | null;
}

const isFiniteNumber = (value: unknown): value is number =>
    typeof value === 'number' && Number.isFinite(value);

/**
 * Convierte el meta de Yahoo en una LiveQuote, o null si no hay precio
 * utilizable (la UI pinta N/D para ese valor, nunca un 0 inventado).
 * Se elige el precio de la sesion mas reciente segun las horas del
 * proveedor; a igualdad de hora (o sin hora) gana la sesion regular.
 */
/**
 * Divisa que el proveedor debe declarar para cada unidad del catalogo.
 * Guard en runtime (10-dic-2026, orden de Nico): si Yahoo declara una divisa
 * o subunidad distinta de la esperada (p.ej. USX centavos donde el catalogo
 * espera USD), la fila se DESCARTA: pintarla seria un error de 100x. Las
 * unidades sin divisa fija ('index' en puntos, 'cruz' de divisas) no se
 * comprueban. Si el proveedor no declara divisa, no se descarta (no hay
 * evidencia de conflicto).
 */
const EXPECTED_CURRENCY_BY_UNIT: Partial<Record<LiveQuoteUnit, string>> = {
    USD: 'USD',
    EUR: 'EUR',
    USC: 'USX',
    GBp: 'GBp',
    SEK: 'SEK',
    DKK: 'DKK',
};

function currencyMatchesSpec(spec: LiveQuoteSpec, meta: YahooChartMeta): boolean {
    const expected = EXPECTED_CURRENCY_BY_UNIT[spec.unit];
    if (!expected) return true;
    if (typeof meta.currency !== 'string' || !meta.currency.trim()) return true;
    const declared = meta.currency.trim();
    // GBp (peniques) se compara tal cual: un toUpperCase confundiria GBp con
    // GBP, que difieren en un factor 100 (justo el error que este guard
    // existe para evitar).
    if (expected === 'GBp') return declared === 'GBp';
    return declared.toUpperCase() === expected;
}

export function parseYahooQuote(
    spec: LiveQuoteSpec,
    meta: YahooChartMeta | null | undefined,
    bars?: YahooBars | null,
    receivedAtMs = Infinity,
): LiveQuote | null {
    if (!meta) return null;
    if (!currencyMatchesSpec(spec, meta)) return null;
    // Validate before choosing a session: an invalid pre/post timestamp
    // must not mask a valid regular price. Absence still means undated.
    const dated = (time: unknown): number | null => {
        if (!isFiniteNumber(time) || time <= 0) return null;
        const ms = time * 1000;
        return ms <= receivedAtMs && Number.isFinite(new Date(ms).getTime()) ? time : null;
    };
    const candidates: { price: number; time: number | null; session: LiveQuoteSession; prio: number }[] = [];
    if (isFiniteNumber(meta.regularMarketPrice) && meta.regularMarketPrice > 0) {
        candidates.push({
            price: meta.regularMarketPrice,
            time: dated(meta.regularMarketTime),
            session: 'regular',
            prio: 0,
        });
    }
    if (isFiniteNumber(meta.postMarketPrice) && meta.postMarketPrice > 0) {
        candidates.push({
            price: meta.postMarketPrice,
            time: dated(meta.postMarketTime),
            session: 'post',
            prio: 1,
        });
    }
    if (isFiniteNumber(meta.preMarketPrice) && meta.preMarketPrice > 0) {
        candidates.push({
            price: meta.preMarketPrice,
            time: dated(meta.preMarketTime),
            session: 'pre',
            prio: 2,
        });
    }
    if (candidates.length === 0) return null;
    candidates.sort((a, b) => (b.time ?? -Infinity) - (a.time ?? -Infinity) || a.prio - b.prio);
    const best = candidates[0];
    // Cierre de referencia SOLO desde barras diarias reales del proveedor:
    // previousClose/chartPreviousClose del meta son poco fiables (21-oct-2026,
    // ^GSPC: chartPreviousClose 7690,73 vs cierre real del dia anterior
    // 7712,57). Sin referencia demostrable => cambio N/D, nunca inventado.
    const timezone = typeof meta.exchangeTimezoneName === 'string' && meta.exchangeTimezoneName.trim()
        ? meta.exchangeTimezoneName.trim()
        : null;
    const candidateReference = best.session === 'post'
        ? postReferenceFromBars(bars, best.time, timezone)
        : referenceFromBars(bars, best.time, timezone);
    let reference = candidateReference;
    let previousSessionVerified = false;
    if (spec.kind === 'indice' && spec.symbol === IBEX_35_PRICE_SESSION_CALENDAR.symbol) {
        // El calendario SIBE acredita la fecha esperada, no sustituye el precio de Yahoo.
        // Si la barra falta entera o llega sin cierre, no se puede retroceder otra sesión.
        const day = best.time !== null && timezone === IBEX_35_PRICE_SESSION_CALENDAR.timezone
            ? marketDayKey(best.time, timezone)
            : null;
        const expected = day === null ? null : best.session === 'post'
            ? (isIbexPriceSession(day) ? day : null)
            : previousIbexPriceSession(day);
        if (expected === null || reference?.date !== expected) reference = null;
        else previousSessionVerified = best.session === 'regular';
    }
    const prevClose = reference?.close ?? null;
    const change = prevClose === null ? null : best.price - prevClose;
    const changePercent = prevClose === null ? null : (best.price - prevClose) / prevClose * 100;
    return {
        ...spec,
        price: best.price,
        change,
        changePercent,
        changeReferenceDate: reference?.date ?? null,
        previousSessionVerified,
        timestamp: best.time,
        currency: typeof meta.currency === 'string' ? meta.currency : null,
        session: best.session,
        exchangeName: typeof meta.exchangeName === 'string' && meta.exchangeName.trim() ? meta.exchangeName.trim()
            : typeof meta.fullExchangeName === 'string' && meta.fullExchangeName.trim() ? meta.fullExchangeName.trim()
            : null,
        instrumentType: typeof meta.instrumentType === 'string' && meta.instrumentType.trim() ? meta.instrumentType.trim() : null,
    };
}

/** Dia civil ('YYYY-MM-DD') de un epoch en la zona horaria del mercado; null si la tz no es valida. */
function marketDayKey(epochSec: number, tz: string): string | null {
    try {
        return new Intl.DateTimeFormat('en-CA', {
            timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit',
        }).format(new Date(epochSec * 1000));
    } catch {
        return null;
    }
}

/**
 * Cierre de referencia para el cambio, por dia de sesion y en la zona del
 * mercado, usando SOLO barras diarias reales:
 * - la referencia es el cierre de la última sesión ANTERIOR al día de la
 *   cotización (regular en curso, premercado o fin de semana);
 * - barras posteriores a la cotización => null: el precio es de una
 *   sesión anterior y restarlo contra un cierre posterior mezcla sesiones;
 * - hueco mayor de REFERENCE_CLOSE_MAX_GAP_DAYS => null: el % abarcaría
 *   sesiones que no constan;
 * - sin barra anterior, hora ausente o zona desconocida => null (N/D).
 */
function validDailyBars(bars: YahooBars | null | undefined): { t: number; c: number }[] {
    if (!bars) return [];
    const ts = Array.isArray(bars.timestamps) ? bars.timestamps : [];
    const cl = Array.isArray(bars.closes) ? bars.closes : [];
    const valid: { t: number; c: number }[] = [];
    for (let i = 0; i < Math.min(ts.length, cl.length); i++) {
        const t = ts[i];
        const c = cl[i];
        if (isFiniteNumber(t) && isFiniteNumber(c) && c > 0) valid.push({ t, c });
    }
    return valid;
}

/** Cierre de referencia CON su fecha de sesión: la base del cambio. */
export interface ReferenceClose {
    close: number;
    /** Día civil de la barra en la zona del mercado (YYYY-MM-DD). */
    date: string;
}

/** Hueco máximo (días civiles) entre el cierre de referencia y la
 *  cotización: cubre fin de semana + festivo largo (p. ej. Navidad).
 *  Más allá, el % abarcaría sesiones que no constan en las barras y se
 *  declara no medible en vez de mezclar sesiones (11→15 dic y peores). */
export const REFERENCE_CLOSE_MAX_GAP_DAYS = 7;

function dayGapDays(fromDay: string, toDay: string): number {
    return Math.round((Date.parse(`${toDay}T12:00:00Z`) - Date.parse(`${fromDay}T12:00:00Z`)) / 86_400_000);
}

function datedBars(
    bars: YahooBars | null | undefined,
    exchangeTimezone: string,
): { day: string; c: number }[] | null {
    const dated: { day: string; c: number }[] = [];
    for (const bar of validDailyBars(bars)) {
        const day = marketDayKey(bar.t, exchangeTimezone);
        if (day === null) return null;
        dated.push({ day, c: bar.c });
    }
    dated.sort((a, b) => a.day.localeCompare(b.day));
    // Una barra por día de sesión: si el proveedor repite el día, manda la
    // última recibida de ese día, nunca dos cierres para la misma sesión.
    return dated.filter((bar, i) => i === dated.length - 1 || dated[i + 1].day !== bar.day);
}

/**
 * Días de sesión declarados por el proveedor (haya cierre o no),
 * deduplicados y ordenados. Una barra con cierre null SIGUE contando como
 * sesión celebrada: su día existe aunque el dato falte. null si algún
 * timestamp no se puede fechar en la zona (no se puede acotar la comparación).
 */
function barSessionDays(bars: YahooBars | null | undefined, tz: string): string[] | null {
    if (!bars) return [];
    const ts = Array.isArray(bars.timestamps) ? bars.timestamps : [];
    const days = new Set<string>();
    for (const t of ts) {
        if (!isFiniteNumber(t)) continue;
        const day = marketDayKey(t, tz);
        if (day === null) return null;
        days.add(day);
    }
    return [...days].sort();
}

export function referenceFromBars(
    bars: YahooBars | null | undefined,
    quoteTimeSec: number | null,
    exchangeTimezone: string | null,
): ReferenceClose | null {
    if (quoteTimeSec === null || !exchangeTimezone) return null;
    const quoteDay = marketDayKey(quoteTimeSec, exchangeTimezone);
    if (quoteDay === null) return null;
    const dated = datedBars(bars, exchangeTimezone);
    if (!dated || dated.length === 0) return null;
    // Barras POSTERIORES a la cotización prueban que el precio es de una
    // sesión anterior a las barras: restarlo contra el último cierre
    // mezclaría sesiones (precio del 11-dic contra cierre del 15-dic).
    if (dated[dated.length - 1].day > quoteDay) return null;
    const prior = dated.filter((bar) => bar.day < quoteDay);
    if (prior.length === 0) return null;
    const reference = prior[prior.length - 1];
    if (dayGapDays(reference.day, quoteDay) > REFERENCE_CLOSE_MAX_GAP_DAYS) return null;
    // Sesión intermedia SIN cierre disponible (barra con close null): el %
    // abarcaría una sesión que no consta y se leería como «cambio de sesión»
    // (medido 16-dic-2026 en ^IBEX y los índices europeos: Yahoo servía la
    // barra del 15-dic con close null y el cambio se calculaba contra el
    // cierre del 14-dic). Festivos y fines de semana no generan barra, así
    // que un hueco limpio sigue siendo comparable. No comparable => N/D.
    const sessionDays = barSessionDays(bars, exchangeTimezone);
    if (sessionDays !== null && sessionDays.some((day) => day > reference.day && day < quoteDay)) return null;
    return { close: reference.c, date: reference.day };
}

export function referenceCloseFromBars(
    bars: YahooBars | null | undefined,
    quoteTimeSec: number | null,
    exchangeTimezone: string | null,
): number | null {
    return referenceFromBars(bars, quoteTimeSec, exchangeTimezone)?.close ?? null;
}

/**
 * Referencia para una cotizacion de POSTMERCADO: el cierre regular de HOY,
 * probado por una barra diaria de hoy con cierre valido. Sin barra de hoy
 * no hay referencia demostrable => null (N/D); NUNCA se cae al cierre de
 * ayer, que pintaria el movimiento de dos sesiones como si fuera el del
 * postmercado (reserva del auditor, 21-oct-2026).
 */
export function postReferenceFromBars(
    bars: YahooBars | null | undefined,
    quoteTimeSec: number | null,
    exchangeTimezone: string | null,
): ReferenceClose | null {
    if (quoteTimeSec === null || !exchangeTimezone) return null;
    const quoteDay = marketDayKey(quoteTimeSec, exchangeTimezone);
    if (quoteDay === null) return null;
    const dated = datedBars(bars, exchangeTimezone);
    if (!dated) return null;
    const today = dated.find((bar) => bar.day === quoteDay);
    return today ? { close: today.c, date: today.day } : null;
}

export function postReferenceCloseFromBars(
    bars: YahooBars | null | undefined,
    quoteTimeSec: number | null,
    exchangeTimezone: string | null,
): number | null {
    return postReferenceFromBars(bars, quoteTimeSec, exchangeTimezone)?.close ?? null;
}

/** Antiguedad de una cotizacion en segundos; nunca negativa (desfase de reloj => 0). */
export function quoteAgeSeconds(fetchedAtMs: number, timestampSec: number | null): number | null {
    if (timestampSec === null) return null;
    return Math.max(0, Math.round(fetchedAtMs / 1000 - timestampSec));
}

/**
 * Antiguedad legible y explicita, sin aproximacion implicita:
 * - <60 s: exacta ("hace 40 s");
 * - <60 min: redondeada y MARCADA como aproximada ("hace ~3 min");
 * - >=60 min: horas y minutos exactos a suelo ("hace 1 h 59 min"),
 *   porque el suelo de horas solo subestimaba en la unidad oculta.
 * Valores NO finitos => "N/D": frescura desconocida, nunca disfrazada de 0 s.
 * Cero o futuros (desfase de reloj; clamp preexistente de quoteAgeSeconds)
 * => "hace 0 s" (comportamiento anterior, registrado, sin ampliar).
 */
export function formatQuoteAge(ageSeconds: number, locale: 'es' | 'en' = 'es'): string {
    if (locale === 'en') return formatQuoteAgeEn(ageSeconds);
    if (!Number.isFinite(ageSeconds)) return 'N/D';
    if (ageSeconds <= 0) return 'hace 0 s';
    if (ageSeconds < 60) return `hace ${Math.floor(ageSeconds)} s`;
    if (ageSeconds < 3600) {
        const m = Math.round(ageSeconds / 60);
        return m >= 60 ? 'hace 1 h' : `hace ~${m} min`;
    }
    // Desde 48 h la edad se lee en días («hace 4 días», «hace 180 días»):
    // «hace 4.320 h» ocultaba que un EUR/USD era de otra temporada.
    if (ageSeconds >= 48 * 3600) {
        const days = Math.floor(ageSeconds / 86_400);
        return days === 1 ? 'hace 1 día' : `hace ${days} días`;
    }
    const h = Math.floor(ageSeconds / 3600);
    const m = Math.floor((ageSeconds % 3600) / 60);
    return m === 0 ? `hace ${h} h` : `hace ${h} h ${m} min`;
}

/** Misma escala que formatQuoteAge, en inglés (Ajustes → Idioma). */
function formatQuoteAgeEn(ageSeconds: number): string {
    if (!Number.isFinite(ageSeconds)) return 'N/A';
    if (ageSeconds <= 0) return '0 s ago';
    if (ageSeconds < 60) return `${Math.floor(ageSeconds)} s ago`;
    if (ageSeconds < 3600) {
        const m = Math.round(ageSeconds / 60);
        return m >= 60 ? '1 h ago' : `~${m} min ago`;
    }
    if (ageSeconds >= 48 * 3600) {
        const days = Math.floor(ageSeconds / 86_400);
        return days === 1 ? '1 day ago' : `${days} days ago`;
    }
    const h = Math.floor(ageSeconds / 3600);
    const m = Math.floor((ageSeconds % 3600) / 60);
    return m === 0 ? `${h} h ago` : `${h} h ${m} min ago`;
}

const numberFormat = (decimals: number, sign: boolean, locale: 'es' | 'en' = 'es') =>
    new Intl.NumberFormat(locale === 'en' ? 'en-US' : 'es-ES', {
        // Miles siempre agrupados (es-ES: 6.500,00), igual que el precio:
        // sin esto Intl deja los de 4 cifras sin separador y la misma
        // columna mezclaba «6500» con «25.000».
        useGrouping: 'always',
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals,
        signDisplay: sign ? 'always' : 'auto',
    });

const ZERO_PATTERN = /^[+-]?0[,.]0+$/;

/**
 * Cambio con los decimales del instrumento. Si con esos decimales redondea
 * a cero pero NO es cero ("-0,00" engañoso), amplia a decimals+2 para que
 * el signo y la magnitud sean reales.
 */
export function formatQuoteChange(value: number, decimals: number, locale: 'es' | 'en' = 'es'): string {
    const formatted = numberFormat(decimals, true, locale).format(value);
    if (value !== 0 && ZERO_PATTERN.test(formatted)) {
        return numberFormat(Math.min(decimals + 2, 8), true, locale).format(value);
    }
    return formatted;
}

/**
 * Porcentaje de cambio con 2 decimales. Misma regla anti-cero que
 * formatQuoteChange: si redondea a "+0,00%" sin ser cero, amplia a 4
 * decimales para que signo y magnitud sean reales (un cruce moviendose
 * un pip no es "no moverse").
 */
export function formatQuoteChangePercent(value: number, locale: 'es' | 'en' = 'es'): string {
    const formatted = numberFormat(2, true, locale).format(value);
    if (value !== 0 && ZERO_PATTERN.test(formatted)) {
        return numberFormat(4, true, locale).format(value);
    }
    return formatted;
}

/** Tipo de instrumento localizado; null si Yahoo informa uno desconocido (no se inventa). */
export function localizeInstrumentType(instrumentType: string | null, locale: 'es' | 'en' = 'es'): string | null {
    if (locale === 'en') {
        switch (instrumentType) {
            case 'FUTURE': return 'future';
            case 'EQUITY': return 'stock';
            case 'INDEX': return 'index';
            case 'CURRENCY': return 'currency';
            case 'ETF': return 'ETF';
            default: return null;
        }
    }
    switch (instrumentType) {
        case 'FUTURE': return 'futuro';
        case 'EQUITY': return 'acción';
        case 'INDEX': return 'índice';
        case 'CURRENCY': return 'divisa';
        case 'ETF': return 'ETF';
        default: return null;
    }
}

export const YAHOO_CHART_URL = 'https://query1.finance.yahoo.com/v8/finance/chart';

export function yahooChartRequest(symbol: string): { url: string; init: RequestInit } {
    return {
        // range=5d (antes 2d): los futuros CME/NYM solo devuelven 1 barra diaria
        // con 2d en fin de semana, y sin barra anterior el cambio quedaba N/D todo
        // el finde (medido 15-nov-2026: ES=F/GC=F 1 barra con 2d, 4 con 5d). Con
        // 5 barras siempre hay cierre de referencia real en finde y festivos.
        url: `${YAHOO_CHART_URL}/${encodeURIComponent(symbol)}?range=5d&interval=1d`,
        init: {
            headers: {
                // Sin UA de navegador Yahoo responde 429/403 a peticiones de servidor.
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36',
                Accept: 'application/json',
            },
        },
    };
}

/* ------------------------------------------------------------------ *
 * Catalogo: solo simbolos verificados contra la chart API (21-oct-2026,
 * los ~40 devolvieron precio y timestamp; re-verificados 15-nov-2026:
 * 38/38 OK, ver scripts/verify-live-markets.mjs). Anadir uno nuevo exige la
 * misma verificacion y actualizar el guard live-quotes-guard.test.ts.
 *
 * Ampliacion 10-dic-2026 (38 -> 124 simbolos; mismo flujo de verificacion,
 * probe en vivo a las ~01:45 CET): 61/63 candidatos OK. Descartados:
 * - FESX=F y ^PSI20: la chart API responde error (sin precio utilizable).
 * - ^HSI: feed CONGELADO (ultimo tick 9-dic 08:09 UTC, ~16 h de edad con el
 *   mercado de Hong Kong abierto). Se reintenta en otra ventana.
 * - Granos/cafe/azucar (ZC/ZW/ZS/KC/SB): Yahoo los informa en CENTAVOS de
 *   dolar (currency USX), no en USD; entran con unidad 'USC' (sufijo ¢),
 *   nunca como $ (seria un error de 100x; pin: live-quotes-guard.test.ts).
 * Probe 2 (misma noche, ~01:56 CET): 15/16 OK. Descartados: ^V2TX (error
 * HTTP), ^MERV (feed muerto: ultimo tick de hace ~54 dias, sin barras),
 * ^CASE30/USDCNH=X/EURCNH=X (una sola barra: el cambio saldria N/D siempre)
 * y USDINR=X (26 min de antigüedad nocturna; re-medida 10-dic: 14 min
 * pre-apertura India y 0 min en sesion, patron EURBRL: sigue fuera). Entran ^NSEI, ^TWII, ^STI, ^JKSE, ^TA125.TA, ^JN0U.JO
 * (sesiones cerradas a esa hora: retraso de apertura heredado de su clase)
 * y EURSEK/EURNOK/EURPLN/EURHUF (0-14 s, sin retraso apreciable).
 * Retrasos medidos en esa ventana (sesion asiatica abierta, resto cerrado):
 * - ^KS11 y ^AXJO: ~20 min en sesion; ^N225: ~15 min; DX-Y.NYB: ~100 min
 *   fuera de la hora principal (el dolar indice apenas negocia de noche).
 * - ZN=F/ZB=F (deuda USA) y PL/PA/RB/HO: ~10 min, como el resto de CME/NYM.
 * - .MC nuevas e indices europeos nuevos: fuera de sesion; heredan la clase
 *   medida el 18-nov (misma fuente y familia de feed), a re-medir en sesion.
 *
 * Retraso del feed gratuito MEDIDO 18-nov-2026 (scripts/verify-live-markets.mjs;
 * lo afirman las notas de cada grupo, pin: live-markets-delay-notes-guard.test.ts):
 * - Futuros USA (ES/NQ/YM/RTY) y materias (GC/SI/HG/CL/BZ/NG): ~10 min,
 *   estable entre muestras (603-609 s a las 08:05-08:07 CET; ~10 min a las 15:36).
 * - Acciones .MC e indices europeos (^IBEX, ^STOXX50E, ^GDAXI, ^FTSE, ^FCHI):
 *   ~15-16 min en sesion (10:12 y 15:36 CET); a las 09:11-09:13, a 11-13 min
 *   de la apertura, aun mostraban el cierre anterior (edad ~15,5 h): es el
 *   mismo retraso de ~15 min, no un fallo aparte.
 * - Indices USA ^GSPC/^IXIC/^DJI: sin retraso apreciable (2-6 s a las 15:36 CET).
 *   ^VIX: ~15 min. ^RUT: no se actualizo en la medicion (17 h). ^N225: sesion
 *   cerrada en ambas ventanas de medicion (no medido en sesion).
 * - Divisas: sin retraso apreciable (1-36 s a las 08:05; 11 s a las 15:36).
 * Decimales por instrumento (21-oct-2026): cruces sin JPY a 4 (un pip),
 * cruces con JPY a 3; resto a 2 (DX-Y.NYB a 3, se mueve en milesimas).
 * ------------------------------------------------------------------ */

export const LIVE_INDICES: LiveQuoteSpec[] = [
    { symbol: '^GSPC', nameKey: 'gspc', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^IXIC', nameKey: 'ixic', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^DJI', nameKey: 'dji', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^RUT', nameKey: 'rut', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^IBEX', nameKey: 'ibex', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^STOXX50E', nameKey: 'stoxx50e', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^GDAXI', nameKey: 'gdaxi', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^FTSE', nameKey: 'ftse', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^FCHI', nameKey: 'fchi', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^N225', nameKey: 'n225', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^VIX', nameKey: 'vix', kind: 'indice', unit: 'index', decimals: 2 },
    // Ampliacion 10-dic-2026 (verificada en vivo; Europa continental/UK):
    { symbol: '^STOXX', nameKey: 'stoxx', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: 'FTSEMIB.MI', nameKey: 'ftsemibmi', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^AEX', nameKey: 'aex', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^SSMI', nameKey: 'ssmi', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^OMX', nameKey: 'omx', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^BFX', nameKey: 'bfx', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^FTMC', nameKey: 'ftmc', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^ATX', nameKey: 'atx', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^OMXC25', nameKey: 'omxc25', kind: 'indice', unit: 'index', decimals: 3 },
    // Ampliacion 10-dic-2026 ~02:44 CET (probe 8): Helsinki y Dublín en EUR
    // con barras de referencia; retraso en sesion por re-medir a las 08:35
    // CET (clase esperada: europeos ~15 min). ^OBX, ^WIG20, ^BUX y ^BET
    // responden 404 (pins en el guard).
    { symbol: '^OMXH25', nameKey: 'omxh25', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^ISEQ', nameKey: 'iseq', kind: 'indice', unit: 'index', decimals: 2 },
    // Asia-Pacifico y America:
    { symbol: '^KS11', nameKey: 'ks11', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '000001.SS', nameKey: '000001ss', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^AXJO', nameKey: 'axjo', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^MXX', nameKey: 'mxx', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^BVSP', nameKey: 'bvsp', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: 'DX-Y.NYB', nameKey: 'dxynyb', kind: 'indice', unit: 'index', decimals: 3 },
    // Ampliacion 10-dic-2026 noche (probe 2 en vivo ~01:56 CET; verificada):
    { symbol: '^NSEI', nameKey: 'nsei', kind: 'indice', unit: 'index', decimals: 2 },
    // Probe 10-dic ~04:47 CET con India abierta: feed en vivo (0 min),
    // misma plaza que ^NSEI. ^BSESN, en cambio, llega sin barras intradia
    // con el mercado abierto (precio = cierre anterior): pineado.
    { symbol: '^NSEBANK', nameKey: 'nsebank', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^TWII', nameKey: 'twii', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^STI', nameKey: 'sti', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^JKSE', nameKey: 'jkse', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^TA125.TA', nameKey: 'ta125ta', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^JN0U.JO', nameKey: 'jn0ujo', kind: 'indice', unit: 'index', decimals: 2 },
    // Probe 10-dic ~02:54 CET con Malasia abierta: ~15 min, en la clase Asia.
    { symbol: '^KLSE', nameKey: 'klse', kind: 'indice', unit: 'index', decimals: 2 },
    // Probe 10-dic ~03:12 CET con Hong Kong abierta: ~15 min, clase Asia.
    // (^HSI sigue muerto y pineado; el feed de ^HSCE funciona.)
    { symbol: '^HSCE', nameKey: 'hsce', kind: 'indice', unit: 'index', decimals: 2 },
    // Probe 10-dic ~03:15 CET con Shenzhen y Seúl abiertas: ~15 y ~20 min,
    // clase Asia. 000300.SS (CSI 300) y ^TASI.SR llegan con una sola barra
    // diaria (cambio N/D permanente): pineados.
    { symbol: '399001.SZ', nameKey: '399001sz', kind: 'indice', unit: 'index', decimals: 2 },
    // BIST 100 (Borsa Istanbul): formato propietario XU100.IS sin ^
    // (excepcion pineada en el guard). Medido 10-dic 08:42 CET con Estambul
    // abierto: barra de 5m a ~15 min, en la clase de indices; 5 barras
    // diarias.
    { symbol: 'XU100.IS', nameKey: 'xu100is', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^KQ11', nameKey: 'kq11', kind: 'indice', unit: 'index', decimals: 2 },
];

export const LIVE_FUTURES: LiveQuoteSpec[] = [
    { symbol: 'ES=F', nameKey: 'esf', kind: 'futuro', unit: 'index', decimals: 2 },
    { symbol: 'NQ=F', nameKey: 'nqf', kind: 'futuro', unit: 'index', decimals: 2 },
    { symbol: 'YM=F', nameKey: 'ymf', kind: 'futuro', unit: 'index', decimals: 2 },
    { symbol: 'RTY=F', nameKey: 'rtyf', kind: 'futuro', unit: 'index', decimals: 2 },
    // Deuda del Tesoro USA (CBOT): en puntos, no en dolares (10-dic-2026).
    { symbol: 'ZN=F', nameKey: 'znf', kind: 'futuro', unit: 'index', decimals: 2 },
    { symbol: 'ZB=F', nameKey: 'zbf', kind: 'futuro', unit: 'index', decimals: 2 },
    { symbol: 'ZF=F', nameKey: 'zff', kind: 'futuro', unit: 'index', decimals: 2 },
    { symbol: 'ZT=F', nameKey: 'ztf', kind: 'futuro', unit: 'index', decimals: 2 },
];

/**
 * Seleccion fija de valores liquidos del IBEX 35. NO es un ranking por
 * volumen: sin una fuente gratuita de "mas negociadas" no se puede
 * sostener esa etiqueta, y la UI lo dice.
 */
export const LIVE_STOCKS_ES: LiveQuoteSpec[] = [
    { symbol: 'BBVA.MC', nameKey: 'bbvamc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'SAN.MC', nameKey: 'sanmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'IBE.MC', nameKey: 'ibemc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'ITX.MC', nameKey: 'itxmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'REP.MC', nameKey: 'repmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'IDR.MC', nameKey: 'idrmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'TEF.MC', nameKey: 'tefmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'CABK.MC', nameKey: 'cabkmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'AMS.MC', nameKey: 'amsmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'AENA.MC', nameKey: 'aenamc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'ELE.MC', nameKey: 'elemc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'FER.MC', nameKey: 'fermc', kind: 'accion', unit: 'EUR', decimals: 2 },
    // Ampliacion 10-dic-2026 (21 valores mas del IBEX 35, verificados en vivo;
    // sigue sin ser un ranking ni el indice completo: es una seleccion fija).
    { symbol: 'ANA.MC', nameKey: 'anamc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'ANE.MC', nameKey: 'anemc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'ACX.MC', nameKey: 'acxmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'ACS.MC', nameKey: 'acsmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'MTS.MC', nameKey: 'mtsmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'SAB.MC', nameKey: 'sabmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'BKT.MC', nameKey: 'bktmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'CLNX.MC', nameKey: 'clnxmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'ENG.MC', nameKey: 'engmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'FDR.MC', nameKey: 'fdrmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'GRF.MC', nameKey: 'grfmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'IAG.MC', nameKey: 'iagmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'COL.MC', nameKey: 'colmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'LOG.MC', nameKey: 'logmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'MAP.MC', nameKey: 'mapmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'MRL.MC', nameKey: 'mrlmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'NTGY.MC', nameKey: 'ntgymc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'RED.MC', nameKey: 'redmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'ROVI.MC', nameKey: 'rovimc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'UNI.MC', nameKey: 'unimc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'VIS.MC', nameKey: 'vismc', kind: 'accion', unit: 'EUR', decimals: 2 },
    // Segunda ampliacion 10-dic-2026: PUIG y SCYR completan el IBEX 35;
    // EBRO, AMP, CIE y DOM son mid-caps del mercado continuo. Todas
    // verificadas en vivo (~01:58 CET). LTOS.MC descartada (404, pin en guard).
    { symbol: 'PUIG.MC', nameKey: 'puigmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'SCYR.MC', nameKey: 'scyrmc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'EBRO.MC', nameKey: 'ebromc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'AMP.MC', nameKey: 'ampmc', kind: 'accion', unit: 'EUR', decimals: 3 },
    { symbol: 'CIE.MC', nameKey: 'ciemc', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'DOM.MC', nameKey: 'dommc', kind: 'accion', unit: 'EUR', decimals: 2 },
    // Ampliacion 10-dic-2026: blue chips europeas (Euronext Paris, Xetra,
    // Euronext Amsterdam y LSE), misma clase de retraso (~15 min) que las
    // espanolas; la nota del grupo se amplia en esta misma PR. Verificadas
    // por chart API ~07:14 CET (barras de 5m y diarias OK); el retraso en
    // sesion se re-mide en la ventana de apertura europea.
    { symbol: 'MC.PA', nameKey: 'mcpa', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'OR.PA', nameKey: 'orpa', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'TTE.PA', nameKey: 'ttepa', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'SAN.PA', nameKey: 'sanpa', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'AIR.PA', nameKey: 'airpa', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'SAP.DE', nameKey: 'sapde', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'SIE.DE', nameKey: 'siede', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'ALV.DE', nameKey: 'alvde', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'ASML.AS', nameKey: 'asmlas', kind: 'accion', unit: 'EUR', decimals: 2 },
    // LSE: Yahoo las informa en peniques (GBp). Unidad 'GBp' con sufijo
    // ' p'; nunca GBP (seria un error de 100x, misma regla que USX).
    { symbol: 'SHEL.L', nameKey: 'shell', kind: 'accion', unit: 'GBp', decimals: 2 },
    { symbol: 'HSBA.L', nameKey: 'hsbal', kind: 'accion', unit: 'GBp', decimals: 2 },
    { symbol: 'GSK.L', nameKey: 'gskl', kind: 'accion', unit: 'GBp', decimals: 2 },
    { symbol: 'BP.L', nameKey: 'bpl', kind: 'accion', unit: 'GBp', decimals: 2 },
    { symbol: 'DGE.L', nameKey: 'dgel', kind: 'accion', unit: 'GBp', decimals: 2 },
    { symbol: 'RIO.L', nameKey: 'riol', kind: 'accion', unit: 'GBp', decimals: 2 },
    // Ampliacion 10-dic-2026: blue chips de Borsa Italiana (MIL), en EUR
    // como las continentales; misma clase de retraso (~15 min). Verificadas
    // por chart API ~07:18 CET (barras de 5m y diarias OK); retraso en
    // sesion re-medido en la ventana de apertura europea.
    { symbol: 'ENI.MI', nameKey: 'enimi', kind: 'accion', unit: 'EUR', decimals: 3 },
    { symbol: 'ISP.MI', nameKey: 'ispmi', kind: 'accion', unit: 'EUR', decimals: 3 },
    { symbol: 'UCG.MI', nameKey: 'ucgmi', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'ENEL.MI', nameKey: 'enelmi', kind: 'accion', unit: 'EUR', decimals: 3 },
    { symbol: 'RACE.MI', nameKey: 'racemi', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'STLAM.MI', nameKey: 'stlammi', kind: 'accion', unit: 'EUR', decimals: 3 },
    { symbol: 'G.MI', nameKey: 'gmi', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'TIT.MI', nameKey: 'titmi', kind: 'accion', unit: 'EUR', decimals: 3 },
    // Euronext Lisboa (.LS) fuera: 5 valores sin barras de 5m con la plaza
    // abierta (896 min a las 09:26 CET del 10-dic; barra diaria de hoy si).
    // Ampliacion 10-dic-2026: blue chips nordicas (Helsinki en EUR,
    // Estocolmo en SEK, Copenhague en DKK: divisas ISO, sin factor de
    // subunidad). Probe 09:05-09:06 CET con las plazas recien abiertas:
    // barra de 5m a 0-1 min y 5 diarias. Suizas (.SW) y EQNR.OL fuera: sin
    // barras intradia (935-998 min, 0 barras); ROG.SW 404.
    { symbol: 'NOKIA.HE', nameKey: 'nokiahe', kind: 'accion', unit: 'EUR', decimals: 3 },
    { symbol: 'ERIC-B.ST', nameKey: 'ericbst', kind: 'accion', unit: 'SEK', decimals: 2 },
    { symbol: 'VOLV-B.ST', nameKey: 'volvbst', kind: 'accion', unit: 'SEK', decimals: 2 },
    { symbol: 'HM-B.ST', nameKey: 'hmbst', kind: 'accion', unit: 'SEK', decimals: 2 },
    { symbol: 'SEB-A.ST', nameKey: 'sebast', kind: 'accion', unit: 'SEK', decimals: 2 },
    { symbol: 'ATCO-A.ST', nameKey: 'atcoast', kind: 'accion', unit: 'SEK', decimals: 2 },
    { symbol: 'INVE-B.ST', nameKey: 'invebst', kind: 'accion', unit: 'SEK', decimals: 2 },
    { symbol: 'SAND.ST', nameKey: 'sandst', kind: 'accion', unit: 'SEK', decimals: 2 },
    { symbol: 'NOVO-B.CO', nameKey: 'novobco', kind: 'accion', unit: 'DKK', decimals: 2 },
    { symbol: 'DANSKE.CO', nameKey: 'danskeco', kind: 'accion', unit: 'DKK', decimals: 2 },
    { symbol: 'MAERSK-B.CO', nameKey: 'maerskbco', kind: 'accion', unit: 'DKK', decimals: 2 },
    { symbol: 'CARL-B.CO', nameKey: 'carlbco', kind: 'accion', unit: 'DKK', decimals: 2 },
    { symbol: 'VWS.CO', nameKey: 'vwsco', kind: 'accion', unit: 'DKK', decimals: 2 },
    { symbol: 'DSV.CO', nameKey: 'dsvco', kind: 'accion', unit: 'DKK', decimals: 2 },
    { symbol: 'NESTE.HE', nameKey: 'nestehe', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'UPM.HE', nameKey: 'upmhe', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'SAMPO.HE', nameKey: 'sampohe', kind: 'accion', unit: 'EUR', decimals: 3 },
    { symbol: 'FORTUM.HE', nameKey: 'fortumhe', kind: 'accion', unit: 'EUR', decimals: 2 },
];

export const LIVE_COMMODITIES: LiveQuoteSpec[] = [
    { symbol: 'GC=F', nameKey: 'gcf', kind: 'materia', unit: 'USD', decimals: 2 },
    { symbol: 'SI=F', nameKey: 'sif', kind: 'materia', unit: 'USD', decimals: 2 },
    { symbol: 'HG=F', nameKey: 'hgf', kind: 'materia', unit: 'USD', decimals: 3 },
    { symbol: 'CL=F', nameKey: 'clf', kind: 'materia', unit: 'USD', decimals: 2 },
    { symbol: 'BZ=F', nameKey: 'bzf', kind: 'materia', unit: 'USD', decimals: 2 },
    { symbol: 'NG=F', nameKey: 'ngf', kind: 'materia', unit: 'USD', decimals: 3 },
    // Ampliacion 10-dic-2026, en USD como las anteriores (verificada en vivo).
    { symbol: 'PL=F', nameKey: 'plf', kind: 'materia', unit: 'USD', decimals: 2 },
    { symbol: 'PA=F', nameKey: 'paf', kind: 'materia', unit: 'USD', decimals: 2 },
    { symbol: 'CC=F', nameKey: 'ccf', kind: 'materia', unit: 'USD', decimals: 2 },
    { symbol: 'RB=F', nameKey: 'rbf', kind: 'materia', unit: 'USD', decimals: 4 },
    { symbol: 'HO=F', nameKey: 'hof', kind: 'materia', unit: 'USD', decimals: 4 },
    // Excepcion de divisa: el TTF europeo cotiza en euros (EUR/MWh); la nota
    // del grupo lo declara (pin: live-quotes-guard.test.ts).
    { symbol: 'TTF=F', nameKey: 'ttff', kind: 'materia', unit: 'EUR', decimals: 2 },
    // Granos/cafe/azucar: Yahoo los informa en CENTAVOS de dolar (USX).
    // Unidad 'USC' con sufijo ¢; nunca USD (10-dic-2026).
    { symbol: 'ZC=F', nameKey: 'zcf', kind: 'materia', unit: 'USC', decimals: 2 },
    { symbol: 'ZW=F', nameKey: 'zwf', kind: 'materia', unit: 'USC', decimals: 2 },
    { symbol: 'ZS=F', nameKey: 'zsf', kind: 'materia', unit: 'USC', decimals: 2 },
    { symbol: 'KC=F', nameKey: 'kcf', kind: 'materia', unit: 'USC', decimals: 2 },
    { symbol: 'SB=F', nameKey: 'sbf', kind: 'materia', unit: 'USC', decimals: 2 },
    // Probe 3 (misma noche): algodon, ganado y zumo de naranja tambien van en
    // centavos; madera y aluminio en USD. MGC=F se omite (duplica al oro GC=F
    // en microcontrato) y ETH=F (su simbolo colisiona con el de Ethereum en
    // una app que tendra cripto). NI=F y SR3=F: descartados en verificacion.
    { symbol: 'CT=F', nameKey: 'ctf', kind: 'materia', unit: 'USC', decimals: 2 },
    { symbol: 'LE=F', nameKey: 'lef', kind: 'materia', unit: 'USC', decimals: 2 },
    { symbol: 'HE=F', nameKey: 'hef', kind: 'materia', unit: 'USC', decimals: 3 },
    { symbol: 'OJ=F', nameKey: 'ojf', kind: 'materia', unit: 'USC', decimals: 2 },
    { symbol: 'LBR=F', nameKey: 'lbrf', kind: 'materia', unit: 'USD', decimals: 2 },
    { symbol: 'ALI=F', nameKey: 'alif', kind: 'materia', unit: 'USD', decimals: 2 },
    // Probe 10-dic ~02:57 CET: harina de soja (USD), aceite de soja y trigo
    // KC (USC, centavos) a ~10 min, en la clase materia. Descartados medidos:
    // ZO=F ~44 min, ZR=F ~29 min, GF=F ~7 h y DC=F ~5 h (rompen la nota del
    // grupo), RS=F sin datos.
    { symbol: 'ZM=F', nameKey: 'zmf', kind: 'materia', unit: 'USD', decimals: 2 },
    { symbol: 'ZL=F', nameKey: 'zlf', kind: 'materia', unit: 'USC', decimals: 2 },
    { symbol: 'KE=F', nameKey: 'kef', kind: 'materia', unit: 'USC', decimals: 2 },
];

export const LIVE_FX: LiveQuoteSpec[] = [
    { symbol: 'EURUSD=X', nameKey: 'eurusdx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURGBP=X', nameKey: 'eurgbpx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'GBPUSD=X', nameKey: 'gbpusdx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDJPY=X', nameKey: 'usdjpyx', kind: 'divisa', unit: 'cruz', decimals: 3 },
    { symbol: 'EURJPY=X', nameKey: 'eurjpyx', kind: 'divisa', unit: 'cruz', decimals: 3 },
    // Ampliacion 10-dic-2026 (verificada en vivo, sin retraso apreciable).
    { symbol: 'USDCHF=X', nameKey: 'usdchfx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURCHF=X', nameKey: 'eurchfx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'AUDUSD=X', nameKey: 'audusdx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDCAD=X', nameKey: 'usdcadx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'GBPJPY=X', nameKey: 'gbpjpyx', kind: 'divisa', unit: 'cruz', decimals: 3 },
    { symbol: 'EURMXN=X', nameKey: 'eurmxnx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDMXN=X', nameKey: 'usdmxnx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    // Ampliacion 10-dic-2026 noche (probe 2 en vivo ~01:56 CET; verificada,
    // sin retraso apreciable: 0-14 s).
    { symbol: 'EURSEK=X', nameKey: 'eursekx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURNOK=X', nameKey: 'eurnokx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURPLN=X', nameKey: 'eurplnx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURHUF=X', nameKey: 'eurhufx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    // Probe 6 (~01:58 CET, verificados, sin retraso apreciable). USDBRL=X y
    // USDCLP=X descartados: retraso y/o referencia escasa (pins en guard).
    { symbol: 'EURAUD=X', nameKey: 'euraudx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURNZD=X', nameKey: 'eurnzdx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURCAD=X', nameKey: 'eurcadx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURSGD=X', nameKey: 'eursgdx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDHKD=X', nameKey: 'usdhkdx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    // Ampliacion 10-dic-2026 noche (probe en vivo ~02:54 CET; verificados,
    // sin retraso apreciable: 0 min en los 10, 5 barras diarias).
    { symbol: 'NZDUSD=X', nameKey: 'nzdusdx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDKRW=X', nameKey: 'usdkrwx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDSGD=X', nameKey: 'usdsgdx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDZAR=X', nameKey: 'usdzarx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDTRY=X', nameKey: 'usdtryx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDPLN=X', nameKey: 'usdplnx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDNOK=X', nameKey: 'usdnokx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDSEK=X', nameKey: 'usdsekx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'AUDJPY=X', nameKey: 'audjpyx', kind: 'divisa', unit: 'cruz', decimals: 3 },
    { symbol: 'NZDJPY=X', nameKey: 'nzdjpyx', kind: 'divisa', unit: 'cruz', decimals: 3 },
    // Probe 10-dic ~02:58 CET: todas sin retraso apreciable (0 min) y con
    // barras diarias. MXNJPY=X (~5 min) y EURRON=X (meta.currency vacio, el
    // guard de unidad la dejaria N/D) quedan fuera.
    { symbol: 'EURDKK=X', nameKey: 'eurdkkx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDDKK=X', nameKey: 'usddkkx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'GBPCHF=X', nameKey: 'gbpchfx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'AUDNZD=X', nameKey: 'audnzdx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'GBPAUD=X', nameKey: 'gbpaudx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURCZK=X', nameKey: 'eurczkx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDCZK=X', nameKey: 'usdczkx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'CADJPY=X', nameKey: 'cadjpyx', kind: 'divisa', unit: 'cruz', decimals: 3 },
    { symbol: 'CHFJPY=X', nameKey: 'chfjpyx', kind: 'divisa', unit: 'cruz', decimals: 3 },
    { symbol: 'USDILS=X', nameKey: 'usdilsx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    // Probe 10-dic ~03:03 CET: 8 a 0 min; USDPHP a ~1 min (dentro de una
    // barra de 5m, sin retraso apreciable). USDIDR=X ~8 min (medido a las
    // 03:03 CET) rompe la nota del grupo: fuera.
    { symbol: 'GBPNZD=X', nameKey: 'gbpnzdx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'GBPCAD=X', nameKey: 'gbpcadx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'AUDCAD=X', nameKey: 'audcadx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'AUDCHF=X', nameKey: 'audchfx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'NZDCAD=X', nameKey: 'nzdcadx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'NZDCHF=X', nameKey: 'nzdchfx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURZAR=X', nameKey: 'eurzarx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDTHB=X', nameKey: 'usdthbx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDPHP=X', nameKey: 'usdphpx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    // Probe 10-dic ~03:17 CET: los 4 a ~1 min (dentro de una barra de 5m).
    // EURTHB=X y TRYJPY=X a ~4 min, como MXNJPY=X: fuera.
    { symbol: 'SGDJPY=X', nameKey: 'sgdjpyx', kind: 'divisa', unit: 'cruz', decimals: 3 },
    { symbol: 'NOKSEK=X', nameKey: 'noksekx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'GBPZAR=X', nameKey: 'gbpzarx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'ZARJPY=X', nameKey: 'zarjpyx', kind: 'divisa', unit: 'cruz', decimals: 3 },
    // Probe 10-dic ~07:12 CET: EURHKD/AUDHKD a 0 min, GBPHKD/HKDJPY a
    // ~1 min (dentro de una barra de 5m). KRWJPY=X y SGDHKD=X a ~5 min:
    // fuera (misma linea que MXNJPY=X).
    { symbol: 'EURHKD=X', nameKey: 'eurhkdx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'GBPHKD=X', nameKey: 'gbphkdx', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'HKDJPY=X', nameKey: 'hkdjpyx', kind: 'divisa', unit: 'cruz', decimals: 3 },
    { symbol: 'AUDHKD=X', nameKey: 'audhkdx', kind: 'divisa', unit: 'cruz', decimals: 4 },
];

export const LIVE_QUOTE_GROUPS: { key: LiveQuoteKind; specs: LiveQuoteSpec[] }[] = [
    { key: 'indice', specs: LIVE_INDICES },
    { key: 'futuro', specs: LIVE_FUTURES },
    { key: 'accion', specs: LIVE_STOCKS_ES },
    { key: 'materia', specs: LIVE_COMMODITIES },
    { key: 'divisa', specs: LIVE_FX },
];

export interface LiveMarketsResult {
    /** Epoch ms en que se pidieron los datos a Yahoo. */
    fetchedAt: number;
    /** Por grupo, una entrada por simbolo del catalogo (null = Yahoo fallo: N/D). */
    groups: { key: LiveQuoteKind; quotes: (LiveQuote | null)[] }[];
}

/** A successful snapshot needs at least one usable provider quote. */
export function hasLiveQuotes(result: LiveMarketsResult | null): result is LiveMarketsResult {
    return result !== null && result.groups.some((group) => group.quotes.some((quote) => quote !== null));
}

/**
 * Caché selectiva del panel: solo los grupos (pestañas) que el usuario ha
 * abierto. Cada entrada conserva SU fetchedAt, así la antigüedad que pinta
 * la UI es la del grupo visible y no la de una ronda completa anterior.
 * Un grupo nunca visitado no existe en la caché y tampoco se pide a Yahoo.
 */
export interface LiveGroupSnapshot {
    fetchedAt: number;
    quotes: (LiveQuote | null)[];
}
export type LiveGroupsCache = Partial<Record<LiveQuoteKind, LiveGroupSnapshot>>;

/** Siembra la caché con los grupos de una foto inicial (total o de un grupo). */
export function seedLiveGroupsCache(result: LiveMarketsResult | null): LiveGroupsCache {
    return mergeLiveGroupsCache({}, result);
}

/**
 * Fusiona una respuesta en la caché sin pisar lo bueno: una respuesta sin
 * ninguna cotización (caída total) devuelve la caché intacta; con datos,
 * solo se sustituyen los grupos que trae la respuesta y el resto conserva
 * su foto y su fetchedAt.
 */
export function mergeLiveGroupsCache(prev: LiveGroupsCache, result: LiveMarketsResult | null): LiveGroupsCache {
    if (!hasLiveQuotes(result)) return prev;
    const next: LiveGroupsCache = { ...prev };
    for (const group of result.groups) {
        const previous = prev[group.key];
        if (!group.quotes.some(Boolean) || (previous && result.fetchedAt < previous.fetchedAt)) continue;
        const quotes = group.quotes.map((quote, index) => {
            const prior = previous?.quotes[index];
            if (prior && quote && quote.symbol === prior.symbol && quote.currency === prior.currency
                && quote.session === prior.session && prior.timestamp != null && quote.timestamp != null
                && quote.timestamp < prior.timestamp) return prior;
            return quote;
        });
        next[group.key] = { fetchedAt: result.fetchedAt, quotes };
    }
    return next;
}

/**
 * Una entrada fresca no se vuelve a pedir al cambiar de pestaña ni al
 * volver a la ventana: se sirve de la caché selectiva. Sin entrada, con
 * hora inválida o pasada la ventana, toca pedirla bajo demanda.
 */
export function isLiveGroupFresh(entry: LiveGroupSnapshot | undefined, nowMs: number, windowMs: number): boolean {
    if (!entry || !Number.isFinite(entry.fetchedAt) || entry.fetchedAt <= 0) return false;
    const age = nowMs - entry.fetchedAt;
    return age >= 0 && age < windowMs;
}

/** Fila del panel: la identidad del instrumento siempre presente, cotice o no. */
export interface LiveQuoteRow {
    spec: LiveQuoteSpec;
    quote: LiveQuote | null;
}

/**
 * Empareja las cotizaciones de un grupo con las specs del catalogo de forma
 * ROBUSTA: por simbolo cuando la cotizacion existe (autosana cualquier
 * reordenacion del array) y por posicion cuando el proveedor fallo (null).
 * Devuelve las filas en el orden del catalogo, de modo que una fila N/D
 * nunca sea anonima: la UI siempre puede pintar nombre y simbolo.
 */
export function resolveGroupRows(groupKey: LiveQuoteKind, quotes: (LiveQuote | null)[] | null | undefined): LiveQuoteRow[] {
    const specs = LIVE_QUOTE_GROUPS.find((g) => g.key === groupKey)?.specs ?? [];
    return specs.map((spec, i) => {
        const positional = quotes?.[i] ?? null;
        if (positional && positional.symbol === spec.symbol) return { spec, quote: positional };
        const bySymbol = quotes?.find((q) => q !== null && q.symbol === spec.symbol) ?? null;
        return { spec, quote: bySymbol };
    });
}
