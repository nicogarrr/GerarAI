/**
 * F358: clasifica la frescura de una cotizacion por el timestamp `t` que
 * adjunta el proveedor, con semantica de sesion del mercado US
 * (America/New_York, lun-vie 9:30-16:00).
 *
 * Por que existe: fetchJSON usa force-cache + revalidate; con errores
 * sostenidos del proveedor (429 por cuota, F357) Next sirve el ultimo valor
 * bueno INDEFINIDAMENTE (stale-while-error) y el fetch resuelve 200 con la
 * cotizacion de ayer sin que el error llegue al catch. La unica senal de
 * frescura es el timestamp de la propia cotizacion.
 *
 * Semantica de mercado cerrado: una cotizacion vieja no es "actual", es el
 * ULTIMO CIERRE FECHADO - dato legitimo si se etiqueta como cierre.
 *
 * - 'live':   sesión regular en curso, con un máximo de 20 min de antigüedad.
 * - 'close':  `t` corresponde al último minuto o subasta de la última sesión
 *             completada (noche, finde, pre-market). Dato correcto, pero
 *             es un cierre, no "ahora".
 * - 'stale':  mas viejo que la ultima sesion (p.ej. cache de ayer servida
 *             durante la sesion de hoy), timestamp roto/futuro, o print
 *             de sesion extendida (pre/post/overnight): ese precio no es
 *             el cierre regular y no puede rotularse como tal en Inicio,
 *             watchlist o cartera; vive solo en la linea extendida y en
 *             la cabecera, con su sesion y su hora. Sin el limite superior
 *             de la ventana regular, un print overnight de las 01:00 ET
 *             salia como «cierre» de hoy y bloqueaba el cierre oficial
 *             datado de ayer (selectDatedClose no retrocede de sesion):
 *             Inicio enseñaba otra cifra y otra sesion que cabecera,
 *             grafico, cartera y alertas. Misma ventana que el backend
 *             (us_market_session.regular_session_date: apertura a cierre
 *             mas 5 min de gracia para la subasta de cierre).
 *
 * Festivos US: se tratan como dia de sesion; un cierre de ayer un festivo
 * clasifica 'close' (conservador y honesto: ES el ultimo cierre real).
 *
 * Modulo PURO: sin imports de servidor, para poder probarlo con node --test.
 */

// @ts-expect-error TS5097: los guards de Node importan este módulo con strip-types.
import { chartPriceUnit } from './chart-price-units.ts';
import type { DatedChange } from './dated-change';

export type QuoteKind = 'live' | 'close' | 'stale';

const ET_ZONE = 'America/New_York';

type EtParts = {
    year: number;
    month: number;
    day: number;
    hour: number;
    minute: number;
    weekday: number; // 0=domingo .. 6=sabado
};

const ET_FORMAT = new Intl.DateTimeFormat('en-US', {
    timeZone: ET_ZONE,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
    weekday: 'short',
});

const WEEKDAY_INDEX: Record<string, number> = {
    Sun: 0, Mon: 1, Tue: 2, Wed: 3, Thu: 4, Fri: 5, Sat: 6,
};

function etParts(ms: number): EtParts {
    const parts = ET_FORMAT.formatToParts(new Date(ms));
    const get = (type: string): string => parts.find((p) => p.type === type)?.value ?? '';
    return {
        year: Number(get('year')),
        month: Number(get('month')),
        day: Number(get('day')),
        hour: Number(get('hour')),
        minute: Number(get('minute')),
        weekday: WEEKDAY_INDEX[get('weekday')] ?? 0,
    };
}

/** Convierte una hora wall-clock de Nueva York a ms UTC (una iteracion basta:
 * el offset solo se desvia 1h en transiciones DST, lejos de 9:30/16:00). */
function etWallToUtcMs(year: number, month: number, day: number, hour: number, minute: number): number {
    const guess = Date.UTC(year, month - 1, day, hour, minute);
    const actual = etParts(guess);
    const deltaMs =
        Date.UTC(year, month - 1, day, hour, minute) -
        Date.UTC(actual.year, actual.month - 1, actual.day, actual.hour, actual.minute);
    return guess + deltaMs;
}

/** Desplaza una fecha ET en dias y devuelve sus partes de fecha. */
function shiftEtDate(year: number, month: number, day: number, deltaDays: number): { year: number; month: number; day: number } {
    // Mediodia UTC cae siempre dentro del mismo dia ET (offset 4-5h).
    const shifted = etParts(Date.UTC(year, month - 1, day + deltaDays, 12, 0));
    return { year: shifted.year, month: shifted.month, day: shifted.day };
}

/** Ventana regular (9:30-16:00 ET) de la ultima sesion completada. */
function lastCompletedSessionWindowMs(now: EtParts): { openMs: number; closeMs: number } {
    // domingo -> viernes (-2), sabado -> viernes (-1), lunes -> viernes (-3),
    // mar-vie antes de la apertura -> ayer (-1).
    const delta = now.weekday === 0 ? -2 : now.weekday === 1 ? -3 : -1;
    const session = shiftEtDate(now.year, now.month, now.day, delta);
    return {
        openMs: etWallToUtcMs(session.year, session.month, session.day, 9, 30),
        closeMs: etWallToUtcMs(session.year, session.month, session.day, 16, 0),
    };
}

/** Gracia tras el cierre para el print de la subasta (backend: 5 min). */
const CLOSE_GRACE_MS = 5 * 60 * 1000;
// Mismo umbral de retraso intradía que extended_quote_service.py.
const MAX_LIVE_AGE_MS = 20 * 60_000;

function inRegularWindow(tMs: number, openMs: number, closeMs: number): boolean {
    return tMs >= openMs && tMs <= closeMs + CLOSE_GRACE_MS;
}

/** Fecha (YYYY-MM-DD, ET) del último cierre diario que ya debería existir.
 *
 * Un cierre de sesión no envejece por reloj de pared: el del viernes es el
 * dato vigente todo el fin de semana y el lunes hasta que cierra EE. UU.
 * (con margen para el sync de las 22:30 UTC: no se exige la sesión de hoy
 * antes de las 19:00 ET). Juzgarlo con un umbral de 24 h marcaba «Dato
 * antiguo» cada mañana y cada fin de semana con el dato más fresco posible
 * (medido 2026-12-14: último cierre 2026-12-11, lunes 05:52 ET).
 * Festivos US se tratan como sesión (igual que el sync del backend): ese
 * día el aviso puede salir aunque no hubiera mercado; se prefiere eso a
 * esconder un hueco real de una sesión. */
export function expectedLatestCloseDate(nowMs: number = Date.now()): string {
    const now = etParts(nowMs);
    let { year, month, day } = now;
    if (now.hour < 19) ({ year, month, day } = shiftEtDate(year, month, day, -1));
    while (true) {
        const weekday = new Date(Date.UTC(year, month - 1, day)).getUTCDay();
        if (weekday >= 1 && weekday <= 5) break;
        ({ year, month, day } = shiftEtDate(year, month, day, -1));
    }
    const pad = (n: number) => String(n).padStart(2, '0');
    return `${year}-${pad(month)}-${pad(day)}`;
}

/** Fecha de sesión válida entre el último cierre exigible y hoy en Nueva York. */
export function isLatestSessionClose(priceDate: string | null | undefined, nowMs: number = Date.now()): boolean {
    const day = validCalendarDate(priceDate);
    // La sesión de hoy puede estar en curso antes del próximo cierre exigible.
    // La fecha civil de Nueva York, no el día UTC, acota el extremo superior.
    return day !== null && day <= sessionDateEt(nowMs / 1000) && day >= expectedLatestCloseDate(nowMs);
}

export function classifyQuoteKind(tSeconds: number, nowMs: number = Date.now()): QuoteKind {
    if (!Number.isFinite(tSeconds) || tSeconds <= 0 || !Number.isFinite(nowMs)) return 'stale';
    const tMs = tSeconds * 1000;
    // Owner policy: no weekend exception to the strict 24-hour ceiling.
    if (nowMs - tMs > 24 * 60 * 60 * 1000) return 'stale';
    // Timestamp en el futuro (margen 15 min de skew) = dato roto, no fresco.
    if (tMs > nowMs + 15 * 60 * 1000) return 'stale';
    const now = etParts(nowMs);
    const isWeekday = now.weekday >= 1 && now.weekday <= 5;
    if (isWeekday) {
        const openMs = etWallToUtcMs(now.year, now.month, now.day, 9, 30);
        const closeMs = etWallToUtcMs(now.year, now.month, now.day, 16, 0);
        if (nowMs >= openMs && nowMs < closeMs) {
            // Sesion en curso: solo vale un print regular de ESTA sesion
            // (un premercado de hoy o un post de ayer no son «ahora»).
            return nowMs - tMs <= MAX_LIVE_AGE_MS && inRegularWindow(tMs, openMs, closeMs) ? 'live' : 'stale';
        }
        if (nowMs >= closeMs) {
            // Tras el cierre: solo el print regular de hoy es el cierre
            // fechado; el post-cierre es sesion extendida, no cierre.
            return inRegularWindow(tMs, closeMs - 60_000, closeMs) ? 'close' : 'stale';
        }
    }
    // Pre-market, overnight o fin de semana: referencia = ventana regular
    // de la ultima sesion completada. Un print extendido de hoy (o el
    // post de ayer) queda fuera y el cierre oficial datado ocupa la celda.
    const last = lastCompletedSessionWindowMs(now);
    return inRegularWindow(tMs, last.closeMs - 60_000, last.closeMs) ? 'close' : 'stale';
}

/** Fecha de sesion ET (YYYY-MM-DD) de una cotizacion, para etiquetar el cierre. */
export function sessionDateEt(tSeconds: number): string {
    const p = etParts(tSeconds * 1000);
    const pad = (n: number) => String(n).padStart(2, '0');
    return `${p.year}-${pad(p.month)}-${pad(p.day)}`;
}

/** Cotizacion saneada: shape Finnhub {c,d,dp,h,l,o,pc} + frescura validada. */
export type SanitizedQuote = {
    source?: 'Finnhub' | 'Yahoo Finance';
    /**
     * Todo campo numérico es null cuando el proveedor no lo trae (nunca un 0
     * inventado): sin cierre previo real no hay d/dp, sin máximo/mínimo/
     * apertura no hay h/l/o y sin precio actual c es null aunque pc exista.
     * Quien consuma debe tratar null como «sin dato» (N/D), no como cero.
     */
    c: number | null; d: number | null; dp: number | null;
    h: number | null; l: number | null; o: number | null; pc: number | null;
    /** Timestamp (epoch s) del proveedor; null en el fallback Yahoo (sin fecha). */
    t: number | null;
    /** Market-local date of the exact daily candle c, supplied by Yahoo backend. */
    closeDate?: string | null;
    /** 'live' = sesion en curso; 'close' = ultimo cierre fechado. 'stale' nunca se devuelve. */
    kind: 'live' | 'close';
    /**
     * Unidad declarada por el proveedor para c/d/h/l/o/pc (Yahoo: «GBp» en
     * Londres = peniques). Ausente si el proveedor no la declara (Finnhub).
     */
    currency?: string | null;
};

/**
 * F358: valida una cotizacion Finnhub por su propio timestamp antes de
 * aceptarla. Con errores sostenidos del proveedor (429 por cuota, F357) la
 * Data Cache de Next sirve el ultimo valor bueno INDEFINIDAMENTE
 * (stale-while-error): el fetch resuelve 200 con el dato viejo y el error
 * nunca llega al catch. La unica senal de frescura es `t`. null = miss honesto.
 */
/**
 * Forma mínima de una cotización de proveedor: Finnhub quote o vela diaria
 * del backend Yahoo (`cd` = fecha de la vela). Todo opcional: se valida por
 * campo. Los huecos numéricos se sirven como null (antes se colaba
 * `undefined` en campos tipados como number, y luego como 0 inventado).
 */
export interface ProviderQuotePayload {
    c?: number | null;
    d?: number | null;
    dp?: number | null;
    h?: number | null;
    l?: number | null;
    o?: number | null;
    pc?: number | null;
    t?: number | null;
    /** Variantes de timestamp que devuelve Finnhub en respuestas cacheadas. */
    ct?: unknown;
    cd?: unknown;
    /** Unidad de la cotización (backend Yahoo: p. ej. «GBp» = peniques). */
    currency?: unknown;
}

/** Número finito del proveedor o null: ausente/no finito nunca se vuelve 0. */
function finiteOrNull(value: unknown): number | null {
    return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

/** Un precio de estas cotizaciones debe ser finito y estrictamente positivo. */
function positiveOrNull(value: unknown): number | null {
    const n = finiteOrNull(value);
    return n !== null && n > 0 ? n : null;
}

/**
 * Variación coherente con precio y cierre previo de la MISMA cotización.
 * Un dp < -100 % es imposible en largo y un d/dp que no cuadra con c-pc
 * delata split sin ajustar o unidad mezclada (peniques/libras): la variación
 * pasa a N/D (null) y el precio, que sí es verificable, se conserva.
 * Tolerancias de redondeo del proveedor, no de magnitud.
 */
function saneChange(c: number | null, pc: number | null, d: number | null, dp: number | null): { d: number | null; dp: number | null } {
    if (c === null || c <= 0 || pc === null || pc <= 0) return { d: null, dp: null };
    const expectedD = c - pc;
    const expectedDp = (expectedD / pc) * 100;
    return {
        d: d !== null && Math.abs(d - expectedD) <= Math.max(0.02, Math.abs(expectedD) * 0.02, pc * 0.001) ? d : null,
        dp: dp !== null && dp >= -100 && Math.abs(dp - expectedDp) <= Math.max(0.05, Math.abs(expectedDp) * 0.02) ? dp : null,
    };
}

/** OHLC positivo y con máximo >= mínimo; un extremo incoherente es N/D. */
function saneOhlc(data: ProviderQuotePayload): { h: number | null; l: number | null; o: number | null } {
    const h = positiveOrNull(data.h); const l = positiveOrNull(data.l); const o = positiveOrNull(data.o);
    return h !== null && l !== null && h < l ? { h: null, l: null, o } : { h, l, o };
}

export function sanitizeFinnhubQuote(data: ProviderQuotePayload | null | undefined, nowMs: number = Date.now()): SanitizedQuote | null {
    if (!data) return null;
    const c = positiveOrNull(data.c); const pc = positiveOrNull(data.pc);
    if (c === null && pc === null) return null;
    const t = typeof data.t === 'number' && Number.isFinite(data.t) ? data.t : 0;
    const kind = classifyQuoteKind(t, nowMs);
    if (kind === 'stale') return null;
    return {
        source: 'Finnhub', c, pc, t, kind,
        ...saneChange(c, pc, finiteOrNull(data.d), finiteOrNull(data.dp)),
        ...saneOhlc(data),
    };
}

/** Validate a date without timezone shifts or accepting JS calendar overflow. */
function validCalendarDate(value: unknown): string | null {
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
    const parsed = new Date(`${value}T00:00:00Z`);
    return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value ? value : null;
}

/**
 * Dos cierres del mismo ticker: la sesión del mercado manda, no la hora
 * de ingesta. A igualdad gana el oficial con TODO su payload (también los
 * null por split o falta de cierre previo). Nunca comparar unidades distintas.
 * La cotización en vivo se conserva antes de entrar aquí.
 */
export function selectDatedClose(
    close: DatedChange | undefined,
    quote: { price: number | null; priceAsOf: string | null; currency: string | null } | null,
    nowMs: number = Date.now(),
): DatedChange | undefined {
    if (!close || !Number.isFinite(close.price) || close.price <= 0) return undefined;
    const day = validCalendarDate(close.date);
    if (!day && close.date != null) return undefined;
    // Fecha futura (más allá del +1 día de un mercado ya en mañana, p. ej.
    // Asia): no es un cierre, es un dato roto; nunca gana a un cierre bueno.
    if (day && day > new Date(nowMs + 86_400_000).toISOString().slice(0, 10)) return undefined;
    if (quote?.price == null) return close;
    const session = validCalendarDate(quote.priceAsOf);
    if (!day || (session && day < session)) return undefined;
    if (quote.currency) {
        const current = chartPriceUnit(quote.currency);
        const replacement = typeof close.currency === 'string' ? chartPriceUnit(close.currency) : null;
        if (!current || !replacement || current.currency !== replacement.currency || current.divisor !== replacement.divisor) return undefined;
    }
    return close;
}

/** Día laborable anterior a una fecha YYYY-MM-DD (sin husos: aritmética UTC). */
function previousWeekday(date: string): string {
    const d = new Date(`${date}T12:00:00Z`);
    do { d.setUTCDate(d.getUTCDate() - 1); } while (d.getUTCDay() === 0 || d.getUTCDay() === 6);
    return d.toISOString().slice(0, 10);
}

/**
 * Yahoo daily close: use only the exact candle's date cd, never retrieval time.
 *
 * Caducidad: un cierre fechado anterior a la sesión previa a la última
 * exigible ya no es «el último cierre», es un dato caducado (suspensión,
 * exclusión o proveedor atrasado: el backend pide range=5d y puede servir
 * la vela del viernes el miércoles). Se rechaza en origen —miss honesto—
 * en vez de viajar como cierre vigente a watchlist, ficha, sondeo de
 * Inicio o valoración demo, donde algunos consumidores ni siquiera
 * conservan la fecha. Se tolera UNA sesión de hueco (festivo de su plaza
 * o suspensión de un día: la última sesión exigible se calcula con el
 * calendario US y las plazas no-US tienen festivos propios). Sin cd no
 * hay fecha que juzgar: se conserva el contrato «fecha desconocida» que
 * los consumidores rotulan como tal, nunca como actual.
 */
export function mapBackendYahooQuote(data: ProviderQuotePayload | null | undefined, nowMs: number = Date.now()): SanitizedQuote | null {
    if (!data) return null;
    const c = positiveOrNull(data.c); const pc = positiveOrNull(data.pc);
    if (c === null && pc === null) return null;
    const cd = validCalendarDate(data.cd);
    if (cd && cd < previousWeekday(expectedLatestCloseDate(nowMs))) return null;
    return {
        c, pc,
        // Sin cierre previo real el backend manda null: no se convierte en 0,00 %.
        ...saneChange(c, pc, finiteOrNull(data.d), finiteOrNull(data.dp)),
        ...saneOhlc(data),
        source: 'Yahoo Finance', t: null, kind: 'close',
        // Una vela fechada en el futuro (+1 día de margen de huso) no se
        // atribuye: cierre sin fecha, nunca «cierre de mañana».
        closeDate: cd && cd <= new Date(nowMs + 86_400_000).toISOString().slice(0, 10) ? cd : null,
        // Solo si el backend la declara (contrato estable sin ella).
        ...(typeof data.currency === 'string' && data.currency.trim() ? { currency: data.currency.trim() } : {}),
    };
}
