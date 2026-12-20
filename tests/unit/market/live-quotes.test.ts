// @vitest-environment node
import { describe, expect, it } from 'vitest';

import {
    formatQuoteAge, formatQuoteChange, formatQuoteChangePercent, isLiveGroupFresh, localizeInstrumentType,
    mergeLiveGroupsCache, parseYahooQuote, postReferenceCloseFromBars, quoteAgeSeconds, referenceCloseFromBars, referenceFromBars,
    seedLiveGroupsCache, yahooChartRequest,
    type LiveMarketsResult, type LiveQuote, type LiveQuoteSpec,
} from '@/lib/market/live-quotes';

const SPEC: LiveQuoteSpec = { symbol: '^GSPC', nameKey: 'gspc', kind: 'indice', unit: 'index', decimals: 2 };
const NY = 'America/New_York';
// 27-oct y 28-oct-2026 a las 21:00 UTC (17:00 ET): cierres de las barras diarias.
const D1 = Date.UTC(2026, 9, 27, 21, 0) / 1000;
const D2 = Date.UTC(2026, 9, 28, 21, 0) / 1000;
const bars = { timestamps: [D1, D2], closes: [7000, 7100] };

describe('referenceCloseFromBars', () => {
    it('cotización de un día CON barra: referencia = cierre de la barra anterior', () => {
        expect(referenceCloseFromBars(bars, D2 - 3600, NY)).toBe(7000);
    });
    it('una sola barra y cotización de ese día: sin referencia demostrable (null), no se inventa', () => {
        expect(referenceCloseFromBars({ timestamps: [D2], closes: [7100] }, D2 - 60, NY)).toBeNull();
    });
    it('cotización de un día SIN barra (premercado): referencia = último cierre existente', () => {
        const preMarket = Date.UTC(2026, 9, 29, 11, 0) / 1000; // 29-oct 07:00 ET
        expect(referenceCloseFromBars(bars, preMarket, NY)).toBe(7100);
    });
    it('descarta barras con cierre null/0/NaN y devuelve null sin datos válidos', () => {
        expect(referenceCloseFromBars({ timestamps: [D1, D2], closes: [null, 0] }, D2, NY)).toBeNull();
        expect(referenceCloseFromBars({ timestamps: [D1], closes: [Number.NaN] }, D1, NY)).toBeNull();
        expect(referenceCloseFromBars(null, D2, NY)).toBeNull();
    });
    it('sin hora de cotización, sin zona o con zona inválida: null', () => {
        expect(referenceCloseFromBars(bars, null, NY)).toBeNull();
        expect(referenceCloseFromBars(bars, D2, null)).toBeNull();
        expect(referenceCloseFromBars(bars, D2, 'No/Existe')).toBeNull();
    });
    it('precio de una sesión anterior a las barras: null, no mezcla 11-dic con cierre 15-dic', () => {
        const dec11 = Date.UTC(2026, 11, 11, 21, 0) / 1000;
        const dec14 = Date.UTC(2026, 11, 14, 21, 0) / 1000;
        const dec15 = Date.UTC(2026, 11, 15, 21, 0) / 1000;
        const sessionBars = { timestamps: [dec11, dec14, dec15], closes: [100, 101, 102] };
        // Cotización fechada el 11-dic con barras hasta el 15-dic.
        expect(referenceCloseFromBars(sessionBars, dec11 + 3600, NY)).toBeNull();
        // Premercado del 15-dic: base = cierre del 14-dic, con su fecha.
        const preDec15 = Date.UTC(2026, 11, 15, 13, 0) / 1000; // 08:00 ET
        expect(referenceFromBars(sessionBars, preDec15, NY)).toEqual({ close: 101, date: '2026-12-14' });
    });
    it('hueco mayor de una semana entre base y cotización: null', () => {
        const stale = Date.UTC(2026, 10, 20, 14, 0) / 1000;
        expect(referenceCloseFromBars(bars, stale, NY)).toBeNull();
    });
    it('sesión intermedia sin cierre (barra con close null): null, no mezcla sesiones', () => {
        // Medido 16-dic-2026 en ^IBEX: Yahoo servía la barra del 15-dic con
        // close null y el cambio del miércoles se calculaba contra el cierre
        // del lunes 14, leído como cambio de la sesión.
        const madrid = 'Europe/Madrid';
        const thu = Date.UTC(2026, 11, 10, 9, 0) / 1000;
        const fri = Date.UTC(2026, 11, 11, 9, 0) / 1000;
        const mon = Date.UTC(2026, 11, 14, 9, 0) / 1000;
        const tue = Date.UTC(2026, 11, 15, 9, 0) / 1000;
        const wed = Date.UTC(2026, 11, 16, 9, 0) / 1000;
        const ibexBars = { timestamps: [thu, fri, mon, tue, wed], closes: [19242.7, 19042.4, 19018.4, null, 18709.0] };
        const quoteInSession = Date.UTC(2026, 11, 16, 10, 17) / 1000; // 11:17 Madrid
        expect(referenceFromBars(ibexBars, quoteInSession, madrid)).toBeNull();
        // Y si el hueco es el día inmediatamente anterior, también: sin el
        // cierre del martes no hay cambio de sesión medible para el miércoles.
        const noWednesdayBar = { timestamps: [mon, tue], closes: [19018.4, null] };
        expect(referenceFromBars(noWednesdayBar, quoteInSession, madrid)).toBeNull();
    });
    it('festivo entre base y cotización (sin barra ese día): sigue siendo comparable', () => {
        // Miércoles en sesión con el martes festivo (Yahoo no sirve barra):
        // la base ES el lunes y el cambio es el de la sesión, con su fecha.
        const madrid = 'Europe/Madrid';
        const mon = Date.UTC(2026, 11, 14, 9, 0) / 1000;
        const wed = Date.UTC(2026, 11, 16, 9, 0) / 1000;
        const holidayBars = { timestamps: [mon, wed], closes: [19018.4, 18709.0] };
        const quoteInSession = Date.UTC(2026, 11, 16, 10, 17) / 1000;
        expect(referenceFromBars(holidayBars, quoteInSession, madrid)).toEqual({ close: 19018.4, date: '2026-12-14' });
    });
    it('fin de semana entre base y cotización: comparable (sin barras)', () => {
        // Lunes en premercado contra cierre del viernes: ninguna barra entre
        // medias, la comparación es la de la sesión.
        const fri = Date.UTC(2026, 11, 11, 14, 30) / 1000;
        const mon = Date.UTC(2026, 11, 14, 14, 30) / 1000;
        const weekBars = { timestamps: [fri, mon], closes: [100, 101] };
        const preMarket = Date.UTC(2026, 11, 14, 13, 0) / 1000; // 08:00 ET
        expect(referenceFromBars(weekBars, preMarket, NY)).toEqual({ close: 100, date: '2026-12-11' });
    });
    it('usa el día del mercado, no el UTC: 23:30 ET del 27 sigue siendo día 27', () => {
        const lateEt = Date.UTC(2026, 9, 28, 3, 30) / 1000; // 27-oct 23:30 ET
        expect(referenceCloseFromBars({ timestamps: [D1], closes: [7000] }, lateEt, NY)).toBeNull(); // mismo día, una barra
    });
});

describe('postReferenceCloseFromBars', () => {
    it('postmercado: referencia = cierre regular de HOY', () => {
        expect(postReferenceCloseFromBars(bars, D2 + 1800, NY)).toBe(7100);
    });
    it('sin barra de hoy NUNCA cae al cierre de ayer', () => {
        const nextDay = Date.UTC(2026, 9, 29, 14, 0) / 1000;
        expect(postReferenceCloseFromBars(bars, nextDay, NY)).toBeNull();
    });
    it('entradas incompletas: null', () => {
        expect(postReferenceCloseFromBars(bars, null, NY)).toBeNull();
        expect(postReferenceCloseFromBars(bars, D2, null)).toBeNull();
        expect(postReferenceCloseFromBars({ timestamps: [], closes: [] }, D2, NY)).toBeNull();
        expect(postReferenceCloseFromBars(bars, D2, 'Mal/Zona')).toBeNull();
    });
});

describe('parseYahooQuote', () => {
    it('sin meta o sin precio utilizable: null (la UI pinta N/D, nunca 0)', () => {
        expect(parseYahooQuote(SPEC, null)).toBeNull();
        expect(parseYahooQuote(SPEC, undefined)).toBeNull();
        expect(parseYahooQuote(SPEC, { regularMarketPrice: 0 })).toBeNull();
        expect(parseYahooQuote(SPEC, { regularMarketPrice: Number.NaN, preMarketPrice: -1 })).toBeNull();
    });
    it('calcula cambio y % contra el cierre anterior de las barras', () => {
        const q = parseYahooQuote(SPEC, {
            regularMarketPrice: 7140, regularMarketTime: D2 - 600, exchangeTimezoneName: NY, currency: 'USD',
            exchangeName: ' SNP ', instrumentType: 'INDEX',
        }, bars);
        expect(q).toMatchObject({ price: 7140, session: 'regular', exchangeName: 'SNP', instrumentType: 'INDEX', currency: 'USD', symbol: '^GSPC' });
        expect(q!.change).toBeCloseTo(140, 6);
        expect(q!.changePercent).toBeCloseTo(2, 6);
        expect(q!.changeReferenceDate).toBe('2026-10-27');
    });
    it('sin barras: cambio y % son null aunque el meta traiga previousClose engañoso', () => {
        const q = parseYahooQuote(SPEC, { regularMarketPrice: 7140, regularMarketTime: D2, exchangeTimezoneName: NY, ...{ chartPreviousClose: 1 } } as never);
        expect(q!.change).toBeNull();
        expect(q!.changePercent).toBeNull();
    });
    it('elige la sesión con la hora más reciente; a igualdad gana la regular', () => {
        const meta = { regularMarketPrice: 100, regularMarketTime: 1000, postMarketPrice: 101, postMarketTime: 2000, preMarketPrice: 99, preMarketTime: 500 };
        expect(parseYahooQuote(SPEC, meta)).toMatchObject({ price: 101, session: 'post' });
        expect(parseYahooQuote(SPEC, { ...meta, postMarketTime: 1000 })).toMatchObject({ price: 100, session: 'regular' });
        expect(parseYahooQuote(SPEC, { regularMarketPrice: 100, preMarketPrice: 99, preMarketTime: 1 })).toMatchObject({ session: 'pre' });
    });
    it.each([D2 + 7200, Number.MAX_SAFE_INTEGER])(
        'no descarta el precio regular fechado por una candidata postmercado con hora inválida (%s)',
        (badTime) => {
            const receivedAtMs = (D2 + 3600) * 1000;
            const quote = parseYahooQuote(SPEC, {
                regularMarketPrice: 7100, regularMarketTime: D2,
                postMarketPrice: 7150, postMarketTime: badTime,
                exchangeTimezoneName: NY,
            }, bars, receivedAtMs);
            expect(quote).toMatchObject({
                price: 7100, timestamp: D2, session: 'regular', changeReferenceDate: '2026-10-27',
            });
            expect(quote?.change).toBeCloseTo(100, 6);
        },
    );
    it('mantiene el postmercado cuando su hora es válida y simultánea a la recepción', () => {
        const post = D2 + 1800;
        expect(parseYahooQuote(SPEC, {
            regularMarketPrice: 7100, regularMarketTime: D2,
            postMarketPrice: 7150, postMarketTime: post,
            exchangeTimezoneName: NY,
        }, bars, post * 1000)).toMatchObject({ price: 7150, session: 'post', timestamp: post, change: 50 });
    });
    it('postmercado usa como referencia el cierre regular de hoy, no el de ayer', () => {
        const q = parseYahooQuote(SPEC, {
            regularMarketPrice: 7100, regularMarketTime: D2, postMarketPrice: 7150, postMarketTime: D2 + 1800, exchangeTimezoneName: NY,
        }, bars);
        expect(q!.session).toBe('post');
        expect(q!.change).toBeCloseTo(50, 6);
    });
    it('exchangeName cae a fullExchangeName; tipo/divisa no string se omiten', () => {
        const q = parseYahooQuote(SPEC, { regularMarketPrice: 5, fullExchangeName: 'CME Globex', instrumentType: '  ', currency: null });
        expect(q).toMatchObject({ exchangeName: 'CME Globex', instrumentType: null, currency: null, timestamp: null });
    });
});

describe('formato y antigüedad', () => {
    it('quoteAgeSeconds: null sin timestamp y nunca negativa', () => {
        expect(quoteAgeSeconds(1_000_000, null)).toBeNull();
        expect(quoteAgeSeconds(1_000_000, 940)).toBe(60);
        expect(quoteAgeSeconds(1_000_000, 2_000)).toBe(0);
    });
    it('formatQuoteAge distingue exacto, aproximado y horas', () => {
        expect(formatQuoteAge(Number.NaN)).toBe('N/D');
        expect(formatQuoteAge(Infinity)).toBe('N/D');
        expect(formatQuoteAge(0)).toBe('hace 0 s');
        expect(formatQuoteAge(-5)).toBe('hace 0 s');
        expect(formatQuoteAge(40.9)).toBe('hace 40 s');
        expect(formatQuoteAge(180)).toBe('hace ~3 min');
        expect(formatQuoteAge(3599)).toBe('hace 1 h');
        expect(formatQuoteAge(3600)).toBe('hace 1 h');
        expect(formatQuoteAge(7140)).toBe('hace 1 h 59 min');
        expect(formatQuoteAge(4 * 86_400)).toBe('hace 4 días');
        expect(formatQuoteAge(180 * 86_400)).toBe('hace 180 días');
        expect(formatQuoteAge(4 * 86_400, 'en')).toBe('4 days ago');
    });
    it('formatQuoteChange y % amplían decimales para no mostrar un falso "0,00"', () => {
        expect(formatQuoteChange(1.5, 2)).toBe('+1,50');
        expect(formatQuoteChange(-0.0004, 4)).toBe('-0,0004');
        expect(formatQuoteChange(-0.0001, 2)).toBe('-0,0001');
        expect(formatQuoteChange(0, 2)).toBe('+0,00');
        expect(formatQuoteChangePercent(-0.001)).toBe('-0,0010');
        expect(formatQuoteChangePercent(1.234)).toBe('+1,23');
    });
    it('localizeInstrumentType traduce los conocidos y devuelve null para el resto', () => {
        expect(localizeInstrumentType('FUTURE')).toBe('futuro');
        expect(localizeInstrumentType('EQUITY')).toBe('acción');
        expect(localizeInstrumentType('INDEX')).toBe('índice');
        expect(localizeInstrumentType('CURRENCY')).toBe('divisa');
        expect(localizeInstrumentType('ETF')).toBe('ETF');
        expect(localizeInstrumentType('CRYPTOCURRENCY')).toBeNull();
        expect(localizeInstrumentType(null)).toBeNull();
    });
    it('yahooChartRequest codifica el símbolo y manda UA de navegador', () => {
        const r = yahooChartRequest('^GSPC');
        // range=5d: con 2d los futuros CME/NYM solo tenían 1 barra diaria en
        // finde y el cambio quedaba N/D hasta el lunes (medido 15-nov-2026).
        expect(r.url).toBe('https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC?range=5d&interval=1d');
        expect((r.init.headers as Record<string, string>)['User-Agent']).toContain('Mozilla/5.0');
    });
});

describe('caché selectiva por pestaña', () => {
    const q = (symbol: string): LiveQuote => ({
        symbol, nameKey: 'gspc', kind: 'indice', unit: 'index', decimals: 2,
        price: 100, change: 1, changePercent: 0.5, timestamp: 1_800_000_000,
        currency: 'USD', session: 'regular', exchangeName: null, instrumentType: null,
    });
    const foto = (fetchedAt: number, key: 'indice' | 'accion', quotes: (LiveQuote | null)[]): LiveMarketsResult => ({
        fetchedAt, groups: [{ key, quotes }],
    });

    it('siembra solo los grupos de la foto inicial y nada si es caída total', () => {
        expect(Object.keys(seedLiveGroupsCache(foto(1000, 'indice', [q('^GSPC')])))).toEqual(['indice']);
        expect(seedLiveGroupsCache(null)).toEqual({});
        expect(seedLiveGroupsCache(foto(1000, 'indice', [null]))).toEqual({});
    });

    it('fusiona solo el grupo que trae la respuesta y conserva el resto con su hora', () => {
        const prev = seedLiveGroupsCache(foto(1000, 'indice', [q('^GSPC')]));
        const next = mergeLiveGroupsCache(prev, foto(2000, 'accion', [q('BBVA.MC')]));
        expect(next.indice?.fetchedAt).toBe(1000);
        expect(next.accion?.fetchedAt).toBe(2000);
        expect(next.futuro).toBeUndefined();
    });

    it('no retrocede la foto ni la operación de una fila al actualizar el grupo', () => {
        const first = q('^GSPC');
        const prev = seedLiveGroupsCache(foto(2000, 'indice', [first, q('^IXIC')]));
        const older = { ...first, price: 99, timestamp: first.timestamp! - 60 };
        expect(mergeLiveGroupsCache(prev, foto(1000, 'indice', [older]))).toEqual(prev);
        const fresh = { ...q('^IXIC'), price: 150 };
        const next = mergeLiveGroupsCache(prev, foto(3000, 'indice', [older, fresh]));
        expect(next.indice?.quotes).toEqual([first, fresh]);
    });

    it('una respuesta sin cotizaciones no pisa la foto buena', () => {
        const prev = seedLiveGroupsCache(foto(1000, 'indice', [q('^GSPC')]));
        expect(mergeLiveGroupsCache(prev, foto(2000, 'indice', [null]))).toBe(prev);
        expect(mergeLiveGroupsCache(prev, null)).toBe(prev);
    });

    it('frescura: dentro de la ventana no se pide; fuera, sin entrada u hora inválida sí', () => {
        const entry = { fetchedAt: 100_000, quotes: [q('^GSPC')] };
        expect(isLiveGroupFresh(entry, 100_000 + 59_999, 60_000)).toBe(true);
        expect(isLiveGroupFresh(entry, 100_000 + 60_000, 60_000)).toBe(false);
        expect(isLiveGroupFresh(undefined, 100_000, 60_000)).toBe(false);
        expect(isLiveGroupFresh({ fetchedAt: Number.NaN, quotes: [] }, 100_000, 60_000)).toBe(false);
        expect(isLiveGroupFresh({ fetchedAt: 200_000, quotes: [] }, 100_000, 60_000)).toBe(false);
    });
});
