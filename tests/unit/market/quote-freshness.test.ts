// @vitest-environment node
import { describe, expect, it } from 'vitest';

import { classifyQuoteKind, expectedLatestCloseDate, isLatestSessionClose, mapBackendYahooQuote, sanitizeFinnhubQuote, selectDatedClose, sessionDateEt } from '@/lib/market/quote-freshness';
import { isUsQuoteLine, quoteSymbolFor } from '@/lib/market/quote-symbol';

const utc = (d: number, h: number, mi = 0, mo = 9) => Date.UTC(2026, mo, d, h, mi);
const sec = (ms: number) => ms / 1000;

describe('classifyQuoteKind (EDT: 13:30-20:00 UTC)', () => {
    const now = utc(28, 16, 0); // miércoles 12:00 ET, sesión abierta
    it('sesión abierta: solo lo de esta sesión es live', () => {
        expect(classifyQuoteKind(sec(utc(28, 15, 59)), now)).toBe('live');
        expect(classifyQuoteKind(sec(utc(28, 13, 30)), utc(28, 13, 30))).toBe('live');
        expect(classifyQuoteKind(sec(utc(28, 13, 30)), now)).toBe('stale');
        expect(classifyQuoteKind(sec(now - 1_200_000), now)).toBe('live');
        expect(classifyQuoteKind(sec(now - 1_201_000), now)).toBe('stale');
        expect(classifyQuoteKind(sec(utc(28, 13, 29)), now)).toBe('stale'); // un minuto antes de abrir
        expect(classifyQuoteKind(sec(utc(27, 19, 59)), now)).toBe('stale'); // caché de ayer servida hoy
    });
    it('tras el cierre: el dato de hoy es un cierre, el de ayer es stale', () => {
        const after = utc(28, 21, 0);
        expect(classifyQuoteKind(sec(utc(28, 19, 59)), after)).toBe('close');
        expect(classifyQuoteKind(sec(utc(28, 15, 0)), after)).toBe('stale');
        expect(classifyQuoteKind(sec(utc(27, 19, 59)), after)).toBe('stale');
    });
    it('premercado de martes: vale el cierre de ayer, no el de anteayer', () => {
        const pre = utc(27, 12, 0); // martes 08:00 ET
        expect(classifyQuoteKind(sec(utc(26, 19, 59)), pre)).toBe('close');
        expect(classifyQuoteKind(sec(utc(25, 19, 59)), pre)).toBe('stale');
    });
    it('un print extendido nunca es el cierre regular (pre/post/overnight)', () => {
        // Post-cierre de hoy (17:00 ET) tras el cierre: sesion extendida,
        // no «cierre» de hoy; el cierre oficial datado debe ocupar la celda.
        const after = utc(28, 22, 0); // miercoles 18:00 ET
        expect(classifyQuoteKind(sec(utc(28, 21, 0)), after)).toBe('stale');
        expect(classifyQuoteKind(sec(utc(28, 20, 4)), after)).toBe('close'); // gracia subasta
        expect(classifyQuoteKind(sec(utc(28, 20, 6)), after)).toBe('stale');
        // Premarcado de hoy (08:00 ET) antes de abrir: no es el cierre de
        // ayer ni un cierre de hoy; ayer regular sigue valiendo.
        const pre = utc(28, 12, 0); // miercoles 08:00 ET
        expect(classifyQuoteKind(sec(utc(28, 12, 0)), pre)).toBe('stale');
        expect(classifyQuoteKind(sec(utc(27, 19, 59)), pre)).toBe('close');
        // Overnight 23/5 (01:00 ET, 05:00 UTC): tampoco es cierre de hoy,
        // y el post de ayer (18:00 ET) no es el cierre regular de ayer.
        const overnight = utc(28, 5, 0);
        expect(classifyQuoteKind(sec(utc(28, 5, 0)), overnight)).toBe('stale');
        expect(classifyQuoteKind(sec(utc(27, 22, 0)), overnight)).toBe('stale');
        expect(classifyQuoteKind(sec(utc(27, 19, 59)), overnight)).toBe('close');
        // Y sanitize lo rechaza entero: Inicio/watchlist caen al cierre
        // oficial datado, la misma serie que cartera y alertas.
        expect(sanitizeFinnhubQuote({ c: 101, pc: 100, t: sec(utc(28, 5, 0)) }, overnight)).toBeNull();
    });
    it('viernes solo vale como cierre durante 24h, sin excepción de fin de semana', () => {
        const mondayPre = utc(26, 12, 0);
        const saturday = utc(24, 15, 0);
        const sunday = utc(25, 15, 0);
        const friday = sec(utc(23, 19, 59));
        const thursday = sec(utc(22, 19, 59));
        expect(classifyQuoteKind(friday, saturday)).toBe('close');
        expect(classifyQuoteKind(friday, utc(24, 19, 59))).toBe('close');
        expect(classifyQuoteKind(friday, utc(24, 20, 0))).toBe('stale');
        for (const now of [mondayPre, sunday]) {
            expect(classifyQuoteKind(friday, now)).toBe('stale');
            expect(classifyQuoteKind(thursday, now)).toBe('stale');
        }
    });
    it('timestamps rotos: cero, negativo, NaN o futuro (>15 min) son stale', () => {
        expect(classifyQuoteKind(0, now)).toBe('stale');
        expect(classifyQuoteKind(-5, now)).toBe('stale');
        expect(classifyQuoteKind(Number.NaN, now)).toBe('stale');
        expect(classifyQuoteKind(sec(now + 16 * 60_000), now)).toBe('stale');
        expect(classifyQuoteKind(sec(now + 10 * 60_000), now)).toBe('live'); // margen de reloj
    });
});

describe('sesión ET', () => {
    it('sessionDateEt usa el día de Nueva York, no el UTC', () => {
        expect(sessionDateEt(sec(Date.UTC(2026, 9, 28, 2, 0)))).toBe('2026-10-27'); // 22:00 ET del 27
        expect(sessionDateEt(sec(Date.UTC(2026, 9, 28, 15, 0)))).toBe('2026-10-28');
    });
});

describe('sanitizeFinnhubQuote / mapBackendYahooQuote', () => {
    const now = utc(28, 15, 5);
    it('acepta un quote fresco y conserva los campos; rechaza stale y vacíos', () => {
        const ok = sanitizeFinnhubQuote({ c: 10, d: 1, dp: 2, h: 11, l: 9, o: 9.5, pc: 9, t: sec(utc(28, 15, 0)) }, now);
        expect(ok).toMatchObject({ source: 'Finnhub', c: 10, pc: 9, kind: 'live' });
        expect(sanitizeFinnhubQuote({ c: 10, pc: 9, t: sec(utc(20, 15, 0)) }, now)).toBeNull(); // cache vieja 429
        expect(sanitizeFinnhubQuote({ c: 0, pc: 0, t: sec(now) }, now)).toBeNull();
        expect(sanitizeFinnhubQuote(null, now)).toBeNull();
        expect(sanitizeFinnhubQuote({ c: 10, pc: 9 }, now)).toBeNull(); // sin t no hay frescura demostrable
    });
    it('campos ausentes viajan como null, nunca como 0 inventado (Finnhub y Yahoo)', () => {
        // Solo cierre previo: sin precio actual ni cambio ni OHLC que pintar.
        const finnhub = sanitizeFinnhubQuote({ pc: 9, t: sec(utc(28, 15, 0)) }, now);
        expect(finnhub).toMatchObject({ c: null, d: null, dp: null, h: null, l: null, o: null, pc: 9 });
        const yahoo = mapBackendYahooQuote({ pc: 4, cd: '2026-10-27' }, now);
        expect(yahoo).toMatchObject({ c: null, d: null, dp: null, h: null, l: null, o: null, pc: 4 });
        // Un 0 real del proveedor se conserva como 0 (no se confunde con ausencia).
        expect(sanitizeFinnhubQuote({ c: 10, d: 0, dp: 0, pc: 10, t: sec(utc(28, 15, 0)) }, now))
            .toMatchObject({ d: 0, dp: 0 });
    });
    it('Yahoo del backend: sin hora, solo con la fecha exacta de la vela; fecha imposible => null', () => {
        const q = mapBackendYahooQuote({ c: 5, d: 'x' as unknown as number, dp: Number.NaN, pc: 4, cd: '2026-10-27' }, now);
        expect(q).toMatchObject({ source: 'Yahoo Finance', t: null, kind: 'close', closeDate: '2026-10-27', d: null, dp: null }); // sin cambio valido: null, no 0,00 %
        expect(mapBackendYahooQuote({ c: 5, d: 1, dp: 25, pc: 4 })).toMatchObject({ d: 1, dp: 25 });

        expect(mapBackendYahooQuote({ c: 5, cd: '2026-02-31' })!.closeDate).toBeNull(); // no acepta desbordes de calendario
        expect(mapBackendYahooQuote({ c: 5, cd: 'ayer' })!.closeDate).toBeNull();
        expect(mapBackendYahooQuote({ c: 0, pc: 0 })).toBeNull();
        expect(mapBackendYahooQuote(undefined)).toBeNull();
    });
    it('variación incoherente o imposible pasa a N/D y el precio se conserva', () => {
        const t = sec(utc(28, 15, 0));
        // dp -150 % imposible; d que no cuadra con c-pc (split/unidad).
        expect(sanitizeFinnhubQuote({ c: 10, d: -15, dp: -150, pc: 9, t }, now)).toMatchObject({ c: 10, d: null, dp: null });
        expect(sanitizeFinnhubQuote({ c: 10, d: 1, dp: 11.11, pc: 9, t }, now)).toMatchObject({ d: 1, dp: 11.11 });
        // +900 % aritméticamente coherente (de 10 a 100): se publica con su
        // fecha — el producto no impone techo positivo, una subida así puede
        // ser legítima. Lo que no cuadra (d o dp distintos de c−pc) sí es N/D.
        expect(mapBackendYahooQuote({ c: 100, d: 90, dp: 900, pc: 10, cd: '2026-10-27' }, now)).toMatchObject({ c: 100, d: 90, dp: 900, closeDate: '2026-10-27' });
        expect(mapBackendYahooQuote({ c: 100, d: 5, dp: 50, pc: 10, cd: '2026-10-27' }, now)).toMatchObject({ c: 100, d: null, dp: null });
        // Sin precio o sin cierre previo no hay variación que pintar.
        expect(sanitizeFinnhubQuote({ pc: 9, d: 1, dp: 11, t }, now)).toMatchObject({ c: null, d: null, dp: null });
        // Máximo < mínimo: extremos N/D.
        expect(sanitizeFinnhubQuote({ c: 10, h: 8, l: 12, pc: 9, t }, now)).toMatchObject({ h: null, l: null });
    });
    it('Yahoo caducado: cierre anterior a la sesión previa a la última exigible se rechaza', () => {
        // Miércoles 28 12:00 ET: última sesión exigible = martes 27; se
        // tolera una sesión de hueco (festivo de su plaza): lunes 26 vale,
        // viernes 23 ya es un cierre caducado, no «el último cierre».
        expect(mapBackendYahooQuote({ c: 5, pc: 4, cd: '2026-10-27' }, now)).not.toBeNull();
        expect(mapBackendYahooQuote({ c: 5, pc: 4, cd: '2026-10-26' }, now)).not.toBeNull();
        expect(mapBackendYahooQuote({ c: 5, pc: 4, cd: '2026-10-23' }, now)).toBeNull();
        // Sábado 31: exigible viernes 30, tolerado jueves 29, caducado miércoles 28.
        const saturday = utc(31, 15, 0);
        expect(mapBackendYahooQuote({ c: 5, pc: 4, cd: '2026-10-29' }, saturday)).not.toBeNull();
        expect(mapBackendYahooQuote({ c: 5, pc: 4, cd: '2026-10-28' }, saturday)).toBeNull();
        // Sin cd no hay fecha que juzgar: contrato «fecha desconocida» intacto.
        expect(mapBackendYahooQuote({ c: 5, pc: 4 }, now)?.closeDate).toBeNull();
    });
    it('un cierre fechado en el futuro no gana a uno bueno ni se atribuye', () => {
        const close = { price: 10, currency: 'USD', change: null, changePercent: null, previousClose: null, date: '2026-11-05', source: null, registeredAt: null };
        expect(selectDatedClose(close, { price: 9, priceAsOf: '2026-10-27', currency: 'USD' }, now)).toBeUndefined();
        expect(mapBackendYahooQuote({ c: 5, pc: 4, cd: '2026-11-05' }, now)!.closeDate).toBeNull();
    });
});

describe('quoteSymbolFor: nunca el ticker desnudo de otro emisor', () => {
    it('listados US por bolsa o divisa devuelven el ticker', () => {
        expect(quoteSymbolFor({ exchange: 'NASDAQ NMS', currency: 'USD' }, 'ASTS')).toBe('ASTS');
        expect(quoteSymbolFor({ exchange: 'UNKNOWN', currency: 'USD' }, 'BN')).toBe('BN');
        expect(quoteSymbolFor({ exchange: '', currency: 'USD' }, 'X')).toBe('X');
        expect(quoteSymbolFor({ exchange: 'NYSE', currency: '' }, 'KO')).toBe('KO'); // sin divisa vale la bolsa US
    });
    it('plazas no-US usan el sufijo verificado', () => {
        expect(quoteSymbolFor({ exchange: 'BME', currency: 'EUR' }, 'SAN')).toBe('SAN.MC');
        expect(quoteSymbolFor({ exchange: 'XETRA', currency: 'EUR' }, 'SAP')).toBe('SAP.DE');
        expect(quoteSymbolFor({ exchange: 'NYSE EURONEXT - EURONEXT AMSTERDAM', currency: '' }, 'ASML')).toBe('ASML.AS');
    });
    it('Euronext sin mapa y no-US sin correspondencia: null (ni gemelo US ni sufijo inventado)', () => {
        expect(quoteSymbolFor({ exchange: 'EURONEXT PARIS', currency: '' }, 'MC')).toBeNull();
        expect(quoteSymbolFor({ exchange: 'BOLSA X', currency: 'EUR' }, 'ALM')).toBeNull();
        expect(quoteSymbolFor({ exchange: 'NASDAQ', currency: 'EUR' }, 'ALM')).toBeNull();
        expect(quoteSymbolFor(null, 'AAPL')).toBeNull();
        expect(quoteSymbolFor(undefined, 'AAPL')).toBeNull();
    });
    it('Londres: solo si el ticker ya es el símbolo .L', () => {
        expect(quoteSymbolFor({ exchange: 'LONDON STOCK EXCHANGE', currency: 'GBP' }, 'cgeo.l')).toBe('CGEO.L');
        expect(quoteSymbolFor({ exchange: 'LSE', currency: 'GBP' }, 'AZN')).toBeNull();
    });
    it('isUsQuoteLine distingue la línea US de .L y de sufijos', () => {
        expect(isUsQuoteLine({ exchange: 'NASDAQ', currency: 'USD' }, 'ASTS')).toBe(true);
        expect(isUsQuoteLine({ exchange: 'LSE', currency: 'GBP' }, 'CGEO.L')).toBe(false);
        expect(isUsQuoteLine({ exchange: 'BME', currency: 'EUR' }, 'SAN')).toBe(false);
        expect(isUsQuoteLine({ exchange: 'BOLSA X', currency: 'EUR' }, 'ALM')).toBe(false);
        expect(isUsQuoteLine(null, 'ALM')).toBe(false);
    });
});

describe('expectedLatestCloseDate / isLatestSessionClose (cierre de sesión del screener)', () => {
    // EST (UTC-5): lunes 2026-12-14 10:52 UTC = 05:52 ET, antes de abrir.
    const mondayPre = Date.UTC(2026, 11, 14, 10, 52);
    it('el cierre del viernes es el vigente el fin de semana y el lunes premercado', () => {
        expect(expectedLatestCloseDate(Date.UTC(2026, 11, 12, 17, 0))).toBe('2026-12-11'); // sábado
        expect(expectedLatestCloseDate(Date.UTC(2026, 11, 13, 17, 0))).toBe('2026-12-11'); // domingo
        expect(expectedLatestCloseDate(mondayPre)).toBe('2026-12-11');
        expect(isLatestSessionClose('2026-12-11', mondayPre)).toBe(true);
    });
    it('si falta la sesión del viernes, el cierre del jueves sí es antiguo', () => {
        expect(isLatestSessionClose('2026-12-10', mondayPre)).toBe(false);
        expect(isLatestSessionClose(null, mondayPre)).toBe(false);
    });
    it('acepta el día de sesión vigente pero no el día futuro en ET ni una fecha imposible', () => {
        const lateSundayEt = Date.UTC(2026, 11, 14, 2, 0); // lunes UTC, domingo ET
        expect(isLatestSessionClose('2026-12-11', lateSundayEt)).toBe(true);
        expect(isLatestSessionClose('2026-12-14', lateSundayEt)).toBe(false);
        expect(isLatestSessionClose('2026-12-14', mondayPre)).toBe(true);
        expect(isLatestSessionClose('2027-02-30', mondayPre)).toBe(false);
        expect(isLatestSessionClose('2026-12-14junk', mondayPre)).toBe(false);
    });
    it('margen tras el cierre para el sync: la sesión de hoy se exige desde las 19:00 ET', () => {
        expect(expectedLatestCloseDate(Date.UTC(2026, 11, 14, 23, 0))).toBe('2026-12-11'); // 18:00 ET
        expect(expectedLatestCloseDate(Date.UTC(2026, 11, 15, 0, 30))).toBe('2026-12-14'); // 19:30 ET
        expect(expectedLatestCloseDate(Date.UTC(2026, 11, 15, 14, 0))).toBe('2026-12-14'); // martes 09:00 ET
    });
});
