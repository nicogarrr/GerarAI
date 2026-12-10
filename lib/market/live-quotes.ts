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

export type LiveQuoteKind = 'indice' | 'futuro' | 'accion' | 'materia' | 'divisa';

/**
 * 'index' = puntos de indice (sin unidad monetaria); 'cruz' = cruce de
 * divisas (sin unidad monetaria); 'EUR'/'USD' = divisas ISO;
 * 'USC' = CENTAVOS de dolar (convencion de Yahoo para granos/cafe/azucar:
 * el maiz a "455,50" son centavos por bushel, no dolares; pintarlo como
 * $455,50 seria un error de 100x, medido 10-dic-2026).
 */
export type LiveQuoteUnit = 'index' | 'EUR' | 'USD' | 'cruz' | 'USC';

/** Sufijo visible del precio para unidades sin divisa ISO propia ('USC' -> ' ¢'). */
export function quoteUnitSuffix(unit: LiveQuoteUnit): string {
    return unit === 'USC' ? ' ¢' : '';
}

/** Sesion a la que pertenece el precio mostrado, segun horas del proveedor. */
export type LiveQuoteSession = 'regular' | 'pre' | 'post';

export interface LiveQuoteSpec {
    /** Simbolo tal cual lo espera la chart API de Yahoo. */
    symbol: string;
    /** Nombre visible en espanol. */
    name: string;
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
    /** Epoch segundos, segun Yahoo. */
    timestamp: number | null;
    /** Divisa que informa Yahoo (informativa; no fija la unidad). */
    currency: string | null;
    session: LiveQuoteSession;
    /** Mercado que informa Yahoo (p.ej. 'CME', 'BME'); null si no viene. */
    exchangeName: string | null;
    /** Tipo de instrumento que informa Yahoo (p.ej. 'FUTURE'); null si no viene. */
    instrumentType: string | null;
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
};

function currencyMatchesSpec(spec: LiveQuoteSpec, meta: YahooChartMeta): boolean {
    const expected = EXPECTED_CURRENCY_BY_UNIT[spec.unit];
    if (!expected) return true;
    if (typeof meta.currency !== 'string' || !meta.currency.trim()) return true;
    return meta.currency.trim().toUpperCase() === expected;
}

export function parseYahooQuote(spec: LiveQuoteSpec, meta: YahooChartMeta | null | undefined, bars?: YahooBars | null): LiveQuote | null {
    if (!meta) return null;
    if (!currencyMatchesSpec(spec, meta)) return null;
    const candidates: { price: number; time: number | null; session: LiveQuoteSession; prio: number }[] = [];
    if (isFiniteNumber(meta.regularMarketPrice) && meta.regularMarketPrice > 0) {
        candidates.push({
            price: meta.regularMarketPrice,
            time: isFiniteNumber(meta.regularMarketTime) ? meta.regularMarketTime : null,
            session: 'regular',
            prio: 0,
        });
    }
    if (isFiniteNumber(meta.postMarketPrice) && meta.postMarketPrice > 0) {
        candidates.push({
            price: meta.postMarketPrice,
            time: isFiniteNumber(meta.postMarketTime) ? meta.postMarketTime : null,
            session: 'post',
            prio: 1,
        });
    }
    if (isFiniteNumber(meta.preMarketPrice) && meta.preMarketPrice > 0) {
        candidates.push({
            price: meta.preMarketPrice,
            time: isFiniteNumber(meta.preMarketTime) ? meta.preMarketTime : null,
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
    const prevClose = best.session === 'post'
        ? postReferenceCloseFromBars(bars, best.time, timezone)
        : referenceCloseFromBars(bars, best.time, timezone);
    const change = prevClose === null ? null : best.price - prevClose;
    const changePercent = prevClose === null ? null : (best.price - prevClose) / prevClose * 100;
    return {
        ...spec,
        price: best.price,
        change,
        changePercent,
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
 * - la cotizacion es de un dia CON barra (sesion en curso o cerrada): la
 *   referencia es el cierre de la barra anterior; si no hay barra anterior
 *   (una sola barra) no hay referencia demostrable => null (N/D);
 * - la cotizacion es de un dia SIN barra (premercado, finde, festivo): la
 *   referencia es el cierre de la ultima barra existente;
 * - barras vacias, cierres null, hora de cotizacion ausente o zona horaria
 *   desconocida => null (N/D), nunca un dato inventado.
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

export function referenceCloseFromBars(
    bars: YahooBars | null | undefined,
    quoteTimeSec: number | null,
    exchangeTimezone: string | null,
): number | null {
    if (quoteTimeSec === null || !exchangeTimezone) return null;
    const valid = validDailyBars(bars);
    if (valid.length === 0) return null;
    const quoteDay = marketDayKey(quoteTimeSec, exchangeTimezone);
    const lastDay = marketDayKey(valid[valid.length - 1].t, exchangeTimezone);
    if (quoteDay === null || lastDay === null) return null;
    if (quoteDay === lastDay) {
        return valid.length >= 2 ? valid[valid.length - 2].c : null;
    }
    return valid[valid.length - 1].c;
}

/**
 * Referencia para una cotizacion de POSTMERCADO: el cierre regular de HOY,
 * probado por una barra diaria de hoy con cierre valido. Sin barra de hoy
 * no hay referencia demostrable => null (N/D); NUNCA se cae al cierre de
 * ayer, que pintaria el movimiento de dos sesiones como si fuera el del
 * postmercado (reserva del auditor, 21-oct-2026).
 */
export function postReferenceCloseFromBars(
    bars: YahooBars | null | undefined,
    quoteTimeSec: number | null,
    exchangeTimezone: string | null,
): number | null {
    if (quoteTimeSec === null || !exchangeTimezone) return null;
    const valid = validDailyBars(bars);
    if (valid.length === 0) return null;
    const quoteDay = marketDayKey(quoteTimeSec, exchangeTimezone);
    const lastDay = marketDayKey(valid[valid.length - 1].t, exchangeTimezone);
    if (quoteDay === null || lastDay === null || quoteDay !== lastDay) return null;
    return valid[valid.length - 1].c;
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
    const h = Math.floor(ageSeconds / 3600);
    const m = Math.floor((ageSeconds % 3600) / 60);
    return m === 0 ? `${h} h ago` : `${h} h ${m} min ago`;
}

const numberFormat = (decimals: number, sign: boolean, locale: 'es' | 'en' = 'es') =>
    new Intl.NumberFormat(locale === 'en' ? 'en-US' : 'es-ES', {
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
 * y USDINR=X (26 min de antigüedad nocturna; a re-medir en sesion europea
 * antes de decidir). Entran ^NSEI, ^TWII, ^STI, ^JKSE, ^TA125.TA, ^JN0U.JO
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
    { symbol: '^GSPC', name: 'S&P 500', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^IXIC', name: 'Nasdaq Composite', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^DJI', name: 'Dow Jones', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^RUT', name: 'Russell 2000', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^IBEX', name: 'IBEX 35', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^STOXX50E', name: 'Euro Stoxx 50', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^GDAXI', name: 'DAX', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^FTSE', name: 'FTSE 100', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^FCHI', name: 'CAC 40', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^N225', name: 'Nikkei 225', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^VIX', name: 'VIX (volatilidad S&P 500)', kind: 'indice', unit: 'index', decimals: 2 },
    // Ampliacion 10-dic-2026 (verificada en vivo; Europa continental/UK):
    { symbol: '^STOXX', name: 'STOXX Europe 600', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: 'FTSEMIB.MI', name: 'FTSE MIB (Italia)', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^AEX', name: 'AEX (Ámsterdam)', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^SSMI', name: 'SMI (Suiza)', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^OMX', name: 'OMX Estocolmo 30', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^BFX', name: 'BEL 20 (Bruselas)', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^FTMC', name: 'FTSE 250 (Reino Unido)', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^ATX', name: 'ATX (Viena)', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^OMXC25', name: 'OMX Copenhague 25', kind: 'indice', unit: 'index', decimals: 3 },
    // Ampliacion 10-dic-2026 ~02:44 CET (probe 8): Helsinki y Dublín en EUR
    // con barras de referencia; retraso en sesion por re-medir a las 08:35
    // CET (clase esperada: europeos ~15 min). ^OBX, ^WIG20, ^BUX y ^BET
    // responden 404 (pins en el guard).
    { symbol: '^OMXH25', name: 'OMX Helsinki 25', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^ISEQ', name: 'ISEQ (Dublín)', kind: 'indice', unit: 'index', decimals: 2 },
    // Asia-Pacifico y America:
    { symbol: '^KS11', name: 'KOSPI (Corea del Sur)', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '000001.SS', name: 'Shanghai Composite', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^AXJO', name: 'ASX 200 (Australia)', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^MXX', name: 'IPC (México)', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^BVSP', name: 'Bovespa (Brasil)', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: 'DX-Y.NYB', name: 'Índice dólar (DXY)', kind: 'indice', unit: 'index', decimals: 3 },
    // Ampliacion 10-dic-2026 noche (probe 2 en vivo ~01:56 CET; verificada):
    { symbol: '^NSEI', name: 'Nifty 50 (India)', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^TWII', name: 'Taiwan Weighted', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^STI', name: 'STI (Singapur)', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^JKSE', name: 'Jakarta Composite', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^TA125.TA', name: 'TA-125 (Tel Aviv)', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^JN0U.JO', name: 'JSE Top 40 (Sudáfrica)', kind: 'indice', unit: 'index', decimals: 2 },
    // Probe 10-dic ~02:54 CET con Malasia abierta: ~15 min, en la clase Asia.
    { symbol: '^KLSE', name: 'KLCI (Malasia)', kind: 'indice', unit: 'index', decimals: 2 },
    // Probe 10-dic ~03:12 CET con Hong Kong abierta: ~15 min, clase Asia.
    // (^HSI sigue muerto y pineado; el feed de ^HSCE funciona.)
    { symbol: '^HSCE', name: 'Hang Seng China Enterprises', kind: 'indice', unit: 'index', decimals: 2 },
    // Probe 10-dic ~03:15 CET con Shenzhen y Seúl abiertas: ~15 y ~20 min,
    // clase Asia. 000300.SS (CSI 300) y ^TASI.SR llegan con una sola barra
    // diaria (cambio N/D permanente): pineados.
    { symbol: '399001.SZ', name: 'Shenzhen Component', kind: 'indice', unit: 'index', decimals: 2 },
    { symbol: '^KQ11', name: 'KOSDAQ', kind: 'indice', unit: 'index', decimals: 2 },
];

export const LIVE_FUTURES: LiveQuoteSpec[] = [
    { symbol: 'ES=F', name: 'Futuro S&P 500 (E-mini)', kind: 'futuro', unit: 'index', decimals: 2 },
    { symbol: 'NQ=F', name: 'Futuro Nasdaq 100 (E-mini)', kind: 'futuro', unit: 'index', decimals: 2 },
    { symbol: 'YM=F', name: 'Futuro Dow Jones (mini)', kind: 'futuro', unit: 'index', decimals: 2 },
    { symbol: 'RTY=F', name: 'Futuro Russell 2000 (E-mini)', kind: 'futuro', unit: 'index', decimals: 2 },
    // Deuda del Tesoro USA (CBOT): en puntos, no en dolares (10-dic-2026).
    { symbol: 'ZN=F', name: 'Futuro nota Tesoro USA 10 años', kind: 'futuro', unit: 'index', decimals: 2 },
    { symbol: 'ZB=F', name: 'Futuro bono Tesoro USA 30 años', kind: 'futuro', unit: 'index', decimals: 2 },
    { symbol: 'ZF=F', name: 'Futuro nota Tesoro USA 5 años', kind: 'futuro', unit: 'index', decimals: 2 },
    { symbol: 'ZT=F', name: 'Futuro nota Tesoro USA 2 años', kind: 'futuro', unit: 'index', decimals: 2 },
];

/**
 * Seleccion fija de valores liquidos del IBEX 35. NO es un ranking por
 * volumen: sin una fuente gratuita de "mas negociadas" no se puede
 * sostener esa etiqueta, y la UI lo dice.
 */
export const LIVE_STOCKS_ES: LiveQuoteSpec[] = [
    { symbol: 'BBVA.MC', name: 'BBVA', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'SAN.MC', name: 'Banco Santander', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'IBE.MC', name: 'Iberdrola', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'ITX.MC', name: 'Inditex', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'REP.MC', name: 'Repsol', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'IDR.MC', name: 'Indra', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'TEF.MC', name: 'Telefónica', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'CABK.MC', name: 'CaixaBank', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'AMS.MC', name: 'Amadeus', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'AENA.MC', name: 'Aena', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'ELE.MC', name: 'Endesa', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'FER.MC', name: 'Ferrovial', kind: 'accion', unit: 'EUR', decimals: 2 },
    // Ampliacion 10-dic-2026 (21 valores mas del IBEX 35, verificados en vivo;
    // sigue sin ser un ranking ni el indice completo: es una seleccion fija).
    { symbol: 'ANA.MC', name: 'Acciona', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'ANE.MC', name: 'Acciona Energía', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'ACX.MC', name: 'Acerinox', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'ACS.MC', name: 'ACS', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'MTS.MC', name: 'ArcelorMittal', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'SAB.MC', name: 'Banco Sabadell', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'BKT.MC', name: 'Bankinter', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'CLNX.MC', name: 'Cellnex', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'ENG.MC', name: 'Enagás', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'FDR.MC', name: 'Fluidra', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'GRF.MC', name: 'Grifols', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'IAG.MC', name: 'IAG', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'COL.MC', name: 'Inmobiliaria Colonial', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'LOG.MC', name: 'Logista', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'MAP.MC', name: 'Mapfre', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'MRL.MC', name: 'Merlin Properties', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'NTGY.MC', name: 'Naturgy', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'RED.MC', name: 'Redeia', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'ROVI.MC', name: 'Rovi', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'UNI.MC', name: 'Unicaja', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'VIS.MC', name: 'Viscofan', kind: 'accion', unit: 'EUR', decimals: 2 },
    // Segunda ampliacion 10-dic-2026: PUIG y SCYR completan el IBEX 35;
    // EBRO, AMP, CIE y DOM son mid-caps del mercado continuo. Todas
    // verificadas en vivo (~01:58 CET). LTOS.MC descartada (404, pin en guard).
    { symbol: 'PUIG.MC', name: 'Puig Brands', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'SCYR.MC', name: 'Sacyr', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'EBRO.MC', name: 'Ebro Foods', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'AMP.MC', name: 'Amper', kind: 'accion', unit: 'EUR', decimals: 3 },
    { symbol: 'CIE.MC', name: 'CIE Automotive', kind: 'accion', unit: 'EUR', decimals: 2 },
    { symbol: 'DOM.MC', name: 'Global Dominion', kind: 'accion', unit: 'EUR', decimals: 2 },
];

export const LIVE_COMMODITIES: LiveQuoteSpec[] = [
    { symbol: 'GC=F', name: 'Oro', kind: 'materia', unit: 'USD', decimals: 2 },
    { symbol: 'SI=F', name: 'Plata', kind: 'materia', unit: 'USD', decimals: 2 },
    { symbol: 'HG=F', name: 'Cobre', kind: 'materia', unit: 'USD', decimals: 3 },
    { symbol: 'CL=F', name: 'Petróleo WTI', kind: 'materia', unit: 'USD', decimals: 2 },
    { symbol: 'BZ=F', name: 'Petróleo Brent', kind: 'materia', unit: 'USD', decimals: 2 },
    { symbol: 'NG=F', name: 'Gas natural', kind: 'materia', unit: 'USD', decimals: 3 },
    // Ampliacion 10-dic-2026, en USD como las anteriores (verificada en vivo).
    { symbol: 'PL=F', name: 'Platino', kind: 'materia', unit: 'USD', decimals: 2 },
    { symbol: 'PA=F', name: 'Paladio', kind: 'materia', unit: 'USD', decimals: 2 },
    { symbol: 'CC=F', name: 'Cacao', kind: 'materia', unit: 'USD', decimals: 2 },
    { symbol: 'RB=F', name: 'Gasolina RBOB', kind: 'materia', unit: 'USD', decimals: 4 },
    { symbol: 'HO=F', name: 'Gasóleo de calefacción', kind: 'materia', unit: 'USD', decimals: 4 },
    // Excepcion de divisa: el TTF europeo cotiza en euros (EUR/MWh); la nota
    // del grupo lo declara (pin: live-quotes-guard.test.ts).
    { symbol: 'TTF=F', name: 'Gas natural TTF (Europa)', kind: 'materia', unit: 'EUR', decimals: 2 },
    // Granos/cafe/azucar: Yahoo los informa en CENTAVOS de dolar (USX).
    // Unidad 'USC' con sufijo ¢; nunca USD (10-dic-2026).
    { symbol: 'ZC=F', name: 'Maíz', kind: 'materia', unit: 'USC', decimals: 2 },
    { symbol: 'ZW=F', name: 'Trigo', kind: 'materia', unit: 'USC', decimals: 2 },
    { symbol: 'ZS=F', name: 'Soja', kind: 'materia', unit: 'USC', decimals: 2 },
    { symbol: 'KC=F', name: 'Café', kind: 'materia', unit: 'USC', decimals: 2 },
    { symbol: 'SB=F', name: 'Azúcar', kind: 'materia', unit: 'USC', decimals: 2 },
    // Probe 3 (misma noche): algodon, ganado y zumo de naranja tambien van en
    // centavos; madera y aluminio en USD. MGC=F se omite (duplica al oro GC=F
    // en microcontrato) y ETH=F (su simbolo colisiona con el de Ethereum en
    // una app que tendra cripto). NI=F y SR3=F: descartados en verificacion.
    { symbol: 'CT=F', name: 'Algodón', kind: 'materia', unit: 'USC', decimals: 2 },
    { symbol: 'LE=F', name: 'Ganado vacuno', kind: 'materia', unit: 'USC', decimals: 2 },
    { symbol: 'HE=F', name: 'Cerdo', kind: 'materia', unit: 'USC', decimals: 3 },
    { symbol: 'OJ=F', name: 'Zumo de naranja', kind: 'materia', unit: 'USC', decimals: 2 },
    { symbol: 'LBR=F', name: 'Madera (lumber)', kind: 'materia', unit: 'USD', decimals: 2 },
    { symbol: 'ALI=F', name: 'Aluminio', kind: 'materia', unit: 'USD', decimals: 2 },
    // Probe 10-dic ~02:57 CET: harina de soja (USD), aceite de soja y trigo
    // KC (USC, centavos) a ~10 min, en la clase materia. Descartados medidos:
    // ZO=F ~44 min, ZR=F ~29 min, GF=F ~7 h y DC=F ~5 h (rompen la nota del
    // grupo), RS=F sin datos.
    { symbol: 'ZM=F', name: 'Harina de soja', kind: 'materia', unit: 'USD', decimals: 2 },
    { symbol: 'ZL=F', name: 'Aceite de soja', kind: 'materia', unit: 'USC', decimals: 2 },
    { symbol: 'KE=F', name: 'Trigo KC (HRW)', kind: 'materia', unit: 'USC', decimals: 2 },
];

export const LIVE_FX: LiveQuoteSpec[] = [
    { symbol: 'EURUSD=X', name: 'EUR/USD', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURGBP=X', name: 'EUR/GBP', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'GBPUSD=X', name: 'GBP/USD', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDJPY=X', name: 'USD/JPY', kind: 'divisa', unit: 'cruz', decimals: 3 },
    { symbol: 'EURJPY=X', name: 'EUR/JPY', kind: 'divisa', unit: 'cruz', decimals: 3 },
    // Ampliacion 10-dic-2026 (verificada en vivo, sin retraso apreciable).
    { symbol: 'USDCHF=X', name: 'USD/CHF', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURCHF=X', name: 'EUR/CHF', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'AUDUSD=X', name: 'AUD/USD', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDCAD=X', name: 'USD/CAD', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'GBPJPY=X', name: 'GBP/JPY', kind: 'divisa', unit: 'cruz', decimals: 3 },
    { symbol: 'EURMXN=X', name: 'EUR/MXN', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDMXN=X', name: 'USD/MXN', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURBRL=X', name: 'EUR/BRL', kind: 'divisa', unit: 'cruz', decimals: 4 },
    // Ampliacion 10-dic-2026 noche (probe 2 en vivo ~01:56 CET; verificada,
    // sin retraso apreciable: 0-14 s).
    { symbol: 'EURSEK=X', name: 'EUR/SEK', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURNOK=X', name: 'EUR/NOK', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURPLN=X', name: 'EUR/PLN', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURHUF=X', name: 'EUR/HUF', kind: 'divisa', unit: 'cruz', decimals: 4 },
    // Probe 6 (~01:58 CET, verificados, sin retraso apreciable). USDBRL=X y
    // USDCLP=X descartados: retraso y/o referencia escasa (pins en guard).
    { symbol: 'EURAUD=X', name: 'EUR/AUD', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURNZD=X', name: 'EUR/NZD', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURCAD=X', name: 'EUR/CAD', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURSGD=X', name: 'EUR/SGD', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDHKD=X', name: 'USD/HKD', kind: 'divisa', unit: 'cruz', decimals: 4 },
    // Ampliacion 10-dic-2026 noche (probe en vivo ~02:54 CET; verificados,
    // sin retraso apreciable: 0 min en los 10, 5 barras diarias).
    { symbol: 'NZDUSD=X', name: 'NZD/USD', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDKRW=X', name: 'USD/KRW', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDSGD=X', name: 'USD/SGD', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDZAR=X', name: 'USD/ZAR', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDTRY=X', name: 'USD/TRY', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDPLN=X', name: 'USD/PLN', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDNOK=X', name: 'USD/NOK', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDSEK=X', name: 'USD/SEK', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'AUDJPY=X', name: 'AUD/JPY', kind: 'divisa', unit: 'cruz', decimals: 3 },
    { symbol: 'NZDJPY=X', name: 'NZD/JPY', kind: 'divisa', unit: 'cruz', decimals: 3 },
    // Probe 10-dic ~02:58 CET: todas sin retraso apreciable (0 min) y con
    // barras diarias. MXNJPY=X (~5 min) y EURRON=X (meta.currency vacio, el
    // guard de unidad la dejaria N/D) quedan fuera.
    { symbol: 'EURDKK=X', name: 'EUR/DKK', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDDKK=X', name: 'USD/DKK', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'GBPCHF=X', name: 'GBP/CHF', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'AUDNZD=X', name: 'AUD/NZD', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'GBPAUD=X', name: 'GBP/AUD', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURCZK=X', name: 'EUR/CZK', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDCZK=X', name: 'USD/CZK', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'CADJPY=X', name: 'CAD/JPY', kind: 'divisa', unit: 'cruz', decimals: 3 },
    { symbol: 'CHFJPY=X', name: 'CHF/JPY', kind: 'divisa', unit: 'cruz', decimals: 3 },
    { symbol: 'USDILS=X', name: 'USD/ILS', kind: 'divisa', unit: 'cruz', decimals: 4 },
    // Probe 10-dic ~03:03 CET: 8 a 0 min; USDPHP a ~1 min (dentro de una
    // barra de 5m, sin retraso apreciable). USDIDR=X ~8 min (medido a las
    // 03:03 CET) rompe la nota del grupo: fuera.
    { symbol: 'GBPNZD=X', name: 'GBP/NZD', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'GBPCAD=X', name: 'GBP/CAD', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'AUDCAD=X', name: 'AUD/CAD', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'AUDCHF=X', name: 'AUD/CHF', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'NZDCAD=X', name: 'NZD/CAD', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'NZDCHF=X', name: 'NZD/CHF', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'EURZAR=X', name: 'EUR/ZAR', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDTHB=X', name: 'USD/THB', kind: 'divisa', unit: 'cruz', decimals: 4 },
    { symbol: 'USDPHP=X', name: 'USD/PHP', kind: 'divisa', unit: 'cruz', decimals: 4 },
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
