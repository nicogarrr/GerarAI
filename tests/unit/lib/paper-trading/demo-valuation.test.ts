/**
 * Guard de la valoracion de la cuenta demo (lib/market/demo-valuation.ts):
 * solo Finnhub, divisa verificada, N/D honesto, sin precio de fill como
 * mercado, sin opciones valoradas con el subyacente, sin mezclar divisas.
 */
// @vitest-environment node
import { describe, expect, it } from 'vitest';
import * as v from '@/lib/market/demo-valuation';
import type { DemoValuation, ValuationPosition, ValuationQuote, ValuedPosition } from '@/lib/market/demo-valuation';

const valuePositions = v.valuePositions as (
    positions: ValuationPosition[],
    quotes: Record<string, ValuationQuote | null | undefined>,
    options?: Parameters<typeof v.valuePositions>[2],
) => DemoValuation;

const asts: ValuationPosition = { instrumentKey: 'A:ASTS', name: 'AST SpaceMobile', kind: 'accion', currency: 'USD', quantity: 5, avgCost: 50 };
const live: ValuationQuote = { source: 'Finnhub', currency: 'USD', c: 60, t: Date.parse('2026-10-21T14:14:00Z') / 1000, kind: 'live' };
const yahoo: ValuationQuote = { source: 'Yahoo Finance', currency: 'EUR', c: 5, t: null, closeDate: '2026-10-20', kind: 'close' };

it('valora con Finnhub: valor, PyG no realizada y %', () => {
    const r = valuePositions([asts], { ASTS: live });
    expect(r.rows[0].status).toBe('valorada');;
    expect(r.rows[0].marketValue).toBe(300);;
    expect(r.rows[0].unrealizedPnl).toBe(50);;
    expect(r.rows[0].unrealizedPct).toBe(20);;
    expect(r.rows[0].currencyBasis).toBe('finnhub-listado');;
    expect(r.coverage).toEqual({ valued: 1, total: 1 });;
    expect(r.totals).toEqual([{ currency: 'USD', marketValue: 300, unrealizedPnl: 50, costBasis: 250, valuedPositions: 1 }]);;
});

it('sin cotizacion: N/D, nunca el precio de coste; fuera de totales', () => {
    for (const quotes of [{}, { ASTS: null }, { ASTS: { ...live, c: 0 } }, { ASTS: { ...live, c: Number.NaN } }]) {
        const r = valuePositions([asts], quotes);
        expect(r.rows[0].status).toBe('sin-cotizacion');;
        expect(r.rows[0].marketValue).toBe(null);;
        expect(r.rows[0].price).toBe(null);;
        expect(r.rows[0].unrealizedPnl).toBe(null);;
        expect(r.totals).toEqual([]);;
        expect(r.coverage).toEqual({ valued: 0, total: 1 });;
    }
});

it('Yahoo del BACKEND con divisa declarada SÍ valora (basis backend-yahoo)', () => {
    const san: ValuationPosition = { ...asts, instrumentKey: 'A:SAN.MC', name: 'Santander', currency: 'EUR', quantity: 10, avgCost: 4 };
    const r = valuePositions([san], { 'SAN.MC': yahoo });
    expect(r.rows[0].status).toBe('valorada');;
    expect(r.rows[0].marketValue).toBe(50);;
    expect(r.rows[0].unrealizedPnl).toBe(10);;
    expect(r.rows[0].currencyBasis).toBe('backend-yahoo');;
    expect(r.rows[0].quoteLabel).toBeTruthy();;
    expect(r.totals).toEqual([{ currency: 'EUR', marketValue: 50, unrealizedPnl: 10, costBasis: 40, valuedPositions: 1 }]);;
    expect(r.coverage).toEqual({ valued: 1, total: 1 });;
});

it('Yahoo del BACKEND SIN divisa declarada: N/D con aviso, nunca inferida', () => {
    const san: ValuationPosition = { ...asts, instrumentKey: 'A:SAN.MC', name: 'Santander', currency: 'EUR', quantity: 10, avgCost: 4 };
    for (const currency of [null, undefined, '  ']) {
        const r = valuePositions([san], { 'SAN.MC': { ...yahoo, currency } });
        expect(r.rows[0].status).toBe('divisa-no-coincide');;
        expect(r.rows[0].marketValue).toBe(null);;
        expect(r.rows[0].note).toBe('Divisa no declarada por la fuente de cotización: N/D (no se infiere del símbolo).');;
        expect(r.totals).toEqual([]);;
    }
});

it('Yahoo del BACKEND con divisa no EUR/USD: N/D sin conversión, nombrando la fuente', () => {
    const san: ValuationPosition = { ...asts, instrumentKey: 'A:SAN.MC', name: 'Santander', currency: 'EUR', quantity: 10, avgCost: 4 };
    const r = valuePositions([san], { 'SAN.MC': { ...yahoo, currency: 'GBP' } });
    expect(r.rows[0].status).toBe('divisa-no-coincide');;
    expect(r.rows[0].note).toBe('La fuente de cotización indica GBP: no hay conversión, N/D.');
});

it('una fuente DESCONOCIDA se rechaza aunque traiga precio y divisa', () => {
    const san: ValuationPosition = { ...asts, instrumentKey: 'A:SAN.MC', name: 'Santander', currency: 'EUR', quantity: 10, avgCost: 4 };
    const r = valuePositions([san], { 'SAN.MC': { ...yahoo, source: undefined } });
    expect(r.rows[0].status).toBe('fuente-no-aprobada');;
    expect(r.rows[0].marketValue).toBe(null);;
    expect(r.rows[0].quoteLabel).toBe(null);;
    expect(r.totals).toEqual([]);;
});

it('cobertura honesta: solo suma las valoradas', () => {
    const tsla: ValuationPosition = { ...asts, instrumentKey: 'A:TSLA', name: 'Tesla', quantity: 2, avgCost: 100 };
    const r = valuePositions([asts, tsla], { ASTS: live, TSLA: null });
    expect(r.coverage).toEqual({ valued: 1, total: 2 });;
    expect(r.totals[0].marketValue).toBe(300);;
});

it('opciones no se valoran con el subyacente', () => {
    const option: ValuationPosition = { instrumentKey: 'O:ASTS:2026-12-18:call:50:100', name: 'ASTS Call', kind: 'opcion', currency: 'USD', quantity: 1, avgCost: 2 };
    const r = valuePositions([option], { ASTS: live });
    expect(r.rows[0].status).toBe('opcion-no-valorada');;
    expect(r.rows[0].marketValue).toBe(null);;
    expect(r.coverage).toEqual({ valued: 0, total: 1 });;
});

it('opciones SÍ se valoran con la prima REAL del contrato (CBOE): multiplicador 100, PyG y etiqueta diferida', () => {
    const option: ValuationPosition = { instrumentKey: 'O:ASTS:2026-12-18:call:50:100', name: 'ASTS Call', kind: 'opcion', currency: 'USD', quantity: 2, avgCost: 1.5 };
    const optionPremiums = new Map([
        ['O:ASTS:2026-12-18:call:50:100', { quote: { lastTradePrice: 2.3, lastTradeTime: '2026-11-17T15:47:43' }, fetchFailed: false }],
    ]);
    const r = valuePositions([option], {}, { optionPremiums });
    const row = r.rows[0];
    expect(row.status).toBe('valorada');;
    expect(row.price).toBe(2.3);;
    // 2 contratos x 2,30 x 100 = 460; coste 2 x 1,50 x 100 = 300; PyG 160.
    expect(row.marketValue).toBe(460);;
    expect(row.unrealizedPnl).toBe(160);;
    expect(row.currencyBasis).toBe('cboe');;
    expect(row.quoteLabel ?? '').toMatch(/última operación .*15:47 \(hora de Nueva York\) · diferida/);;
    expect(r.coverage).toEqual({ valued: 1, total: 1 });;
    expect(r.totals).toEqual([{ currency: 'USD', marketValue: 460, unrealizedPnl: 160, costBasis: 300, valuedPositions: 1 }]);;
});

it('opciones: huecos honestos — fuente caída, contrato ausente, sin operación, divisa no USD, sobre el tope', () => {
    const option: ValuationPosition = { instrumentKey: 'O:ASTS:2026-12-18:call:50:100', name: 'ASTS Call', kind: 'opcion', currency: 'USD', quantity: 1, avgCost: 2 };
    const failed = valuePositions([option], {}, { optionPremiums: new Map([[option.instrumentKey, { quote: null, fetchFailed: true }]]) }).rows[0];
    expect(failed.status).toBe('sin-cotizacion');;
    expect(failed.note ?? '').toMatch(/falló la consulta/);;
    const missing = valuePositions([option], {}, { optionPremiums: new Map([[option.instrumentKey, { quote: null, fetchFailed: false }]]) }).rows[0];
    expect(missing.status).toBe('sin-cotizacion');;
    expect(missing.note ?? '').toMatch(/Contrato no encontrado/);;
    const noTrades = valuePositions([option], {}, {
        optionPremiums: new Map([[option.instrumentKey, { quote: { lastTradePrice: null, lastTradeTime: null }, fetchFailed: false }]]),
    }).rows[0];
    expect(noTrades.status).toBe('sin-cotizacion');;
    expect(noTrades.note ?? '').toMatch(/Sin operación registrada/);;
    // En EUR no se valora aunque haya prima: las primas de la fuente son USD, sin conversión.
    const eurOption = valuePositions([{ ...option, currency: 'EUR' as const }], {}, {
        optionPremiums: new Map([[option.instrumentKey, { quote: { lastTradePrice: 2.3, lastTradeTime: '2026-11-17T15:47:43' }, fetchFailed: false }]]),
    }).rows[0];
    expect(eurOption.status).toBe('divisa-no-coincide');;
    expect(eurOption.marketValue).toBe(null);;
    // Por encima del tope de subyacentes: no consultada con el límite en el motivo.
    const overCap = valuePositions([option], {}, {
        optionPremiums: new Map(),
        optionsNotQueried: new Set(['ASTS']),
        optionUnderlyingLimit: 10,
    }).rows[0];
    expect(overCap.status).toBe('no-consultada');;
    expect(overCap.note ?? '').toMatch(/límite de 10/);;
});

it('opciones: precio válido SIN hora => N/D con motivo propio (una prima sin hora no se puede etiquetar)', () => {
    const option: ValuationPosition = { instrumentKey: 'O:ASTS:2026-12-18:call:50:100', name: 'ASTS Call', kind: 'opcion', currency: 'USD', quantity: 1, avgCost: 2 };
    const row = valuePositions([option], {}, {
        optionPremiums: new Map([[option.instrumentKey, { quote: { lastTradePrice: 2.3, lastTradeTime: null }, fetchFailed: false }]]),
    }).rows[0] as ValuedPosition;
    // Hay PRECIO pero no su hora: la etiqueta "diferida" necesita la hora,
    // asi que la fila es N/D. El motivo NO puede ser "sin operacion
    // registrada" (la hay): es un hueco distinto de la fuente.
    expect(row.status).toBe('sin-cotizacion');;
    expect(row.marketValue).toBe(null);;
    expect(row.note ?? '').toMatch(/sin hora/i);;
    expect(row.note ?? '').not.toMatch(/Sin operación registrada/);;
});

it('opciones: aviso visible si la última operación tiene más de 1 día hábil', () => {
    const option: ValuationPosition = { instrumentKey: 'O:ASTS:2026-12-18:call:50:100', name: 'ASTS Call', kind: 'opcion', currency: 'USD', quantity: 2, avgCost: 1.5 };
    const value = (lastTradeTime: string, nowMs: number): ValuedPosition =>
        valuePositions([option], {}, {
            optionPremiums: new Map([[option.instrumentKey, { quote: { lastTradePrice: 2.3, lastTradeTime }, fetchFailed: false }]]),
            optionPremiumNowMs: nowMs,
        }).rows[0] as ValuedPosition;
    // 2026-11-16T20:00Z = lunes 16 nov, 15:00 en Nueva York (EST, UTC-5).
    const monday = Date.parse('2026-11-16T20:00:00Z');
    // Viernes 13 -> lunes 16: 1 día hábil transcurrido, SIN aviso.
    const fresh = value('2026-11-13T15:47:43', monday);
    expect(fresh.status).toBe('valorada');;
    expect(fresh.note).toBe(null);;
    // Jueves 12 -> lunes 16: 2 días hábiles (vie 13 + lun 16), CON aviso.
    const stale = value('2026-11-12T15:47:43', monday);
    expect(stale.status).toBe('valorada');;
    expect(stale.marketValue).toBe(460);;
    expect(stale.note ?? '').toMatch(/día hábil/);;
    // El caso del auditor: operación del martes 10 consultada el miércoles 18.
    const auditor = value('2026-11-10T10:05:00', Date.parse('2026-11-18T20:00:00Z'));
    expect(auditor.note ?? '').toMatch(/día hábil/);;
    // Mismo día: sin aviso. Sin reloj inyectado: no se juzga frescura.
    expect(value('2026-11-16T14:00:00', monday).note).toBe(null);;
    const noClock = valuePositions([option], {}, {
        optionPremiums: new Map([[option.instrumentKey, { quote: { lastTradePrice: 2.3, lastTradeTime: '2026-11-10T10:05:00' }, fetchFailed: false }]]),
    }).rows[0] as ValuedPosition;
    expect(noClock.note).toBe(null);;
});

it('opciones: prima 0 (o vacía saneada a null) es SIN operación, nunca una fila valorada a 0 con PyG -100 %', () => {
    const option: ValuationPosition = { instrumentKey: 'O:ASTS:2026-12-18:call:50:100', name: 'ASTS Call', kind: 'opcion', currency: 'USD', quantity: 1, avgCost: 2 };
    for (const lastTradePrice of [0, null]) {
        const row = valuePositions([option], {}, {
            optionPremiums: new Map([[option.instrumentKey, { quote: { lastTradePrice, lastTradeTime: '2026-11-17T15:47:43' }, fetchFailed: false }]]),
        }).rows[0] as ValuedPosition;
        expect(row.status, `precio ${lastTradePrice} no es una operación`).toBe('sin-cotizacion');;
        expect(row.marketValue).toBe(null);;
        expect(row.note ?? '').toMatch(/Sin operación registrada/);;
    }
});

it('opciones: hora imposible o futura nunca rompe la valoración ni sale como operación válida', () => {
    const option: ValuationPosition = { instrumentKey: 'O:ASTS:2026-12-18:call:50:100', name: 'ASTS Call', kind: 'opcion', currency: 'USD', quantity: 1, avgCost: 2 };
    // Hora que pasa el regex pero no existe (auditor 18-nov-2026: lanzaba
    // RangeError al formatear la etiqueta y podía romper la valoración entera).
    const broken = valuePositions([option], {}, {
        optionPremiums: new Map([[option.instrumentKey, { quote: { lastTradePrice: 1.2, lastTradeTime: '2026-99-99T99:99:99' }, fetchFailed: false }]]),
    }).rows[0] as ValuedPosition;
    expect(broken.status).toBe('sin-cotizacion');;
    expect(broken.marketValue).toBe(null);;
    // Fecha FUTURA respecto al reloj de la valoración: dato inválido, N/D con aviso.
    const future = valuePositions([option], {}, {
        optionPremiums: new Map([[option.instrumentKey, { quote: { lastTradePrice: 1.2, lastTradeTime: '2026-11-19T10:00:00' }, fetchFailed: false }]]),
        optionPremiumNowMs: Date.parse('2026-11-18T15:00:00Z'), // 10:00 en Nueva York
    }).rows[0] as ValuedPosition;
    expect(future.status).toBe('sin-cotizacion');;
    expect(future.marketValue).toBe(null);;
    expect(future.note ?? '').toMatch(/futura/);;
    // Misma hora pero SIN reloj inyectado: no se puede juzgar, no se inventa el fallo.
    const noClock = valuePositions([option], {}, {
        optionPremiums: new Map([[option.instrumentKey, { quote: { lastTradePrice: 1.2, lastTradeTime: '2026-11-19T10:00:00' }, fetchFailed: false }]]),
    }).rows[0] as ValuedPosition;
    expect(noClock.status).toBe('valorada');;
});

it('divisa: sin verificar => N/D; no coincide => N/D; GBp u otras => N/D; nunca por sufijo ni ausencia', () => {
    for (const currency of [null, undefined, '', 'GBp', 'CHF']) {
        const r = valuePositions([asts], { ASTS: { ...live, currency } });
        expect(r.rows[0].status, String(currency)).toBe('divisa-no-coincide');;
        expect(r.rows[0].marketValue).toBe(null);;
    }
    const eurPos = valuePositions([{ ...asts, currency: 'EUR' }], { ASTS: live });
    expect(eurPos.rows[0].status).toBe('divisa-no-coincide');;
    expect(eurPos.rows[0].marketValue).toBe(null);;
});

it('misma accion en dos divisas: cada fila su valor, en cualquier orden', () => {
    const usd: ValuationPosition = { ...asts, quantity: 10, avgCost: 5 };
    const eur: ValuationPosition = { ...asts, currency: 'EUR', quantity: 7, avgCost: 4 };
    for (const order of [[usd, eur], [eur, usd]]) {
        const r = valuePositions(order, { ASTS: live });
        const byKey = new Map<string, ValuedPosition>(r.rows.map((row) => [v.valuationRowKey(row), row]));
        expect(byKey.get('USD|A:ASTS')?.status).toBe('valorada');;
        expect(byKey.get('USD|A:ASTS')?.marketValue).toBe(600);;
        expect(byKey.get('EUR|A:ASTS')?.status).toBe('divisa-no-coincide');;
        expect(byKey.get('EUR|A:ASTS')?.marketValue).toBe(null);;
        expect(r.totals.map((t) => [t.currency, t.marketValue])).toEqual([['USD', 600]]);;
        expect(v.valuationMatches(r, order)).toBe(true);;
        expect(v.valuationMatches(r, [order[0]])).toBe(false);;
    }
});

it('valoracion caducada: cambia cantidad, coste o posiciones => no coincide', () => {
    const r = valuePositions([asts], { ASTS: live });
    expect(v.valuationMatches(r, [asts])).toBe(true);;
    expect(v.valuationMatches(r, [{ ...asts, quantity: 6 }])).toBe(false);;
    expect(v.valuationMatches(r, [{ ...asts, avgCost: 51 }])).toBe(false);;
    expect(v.valuationMatches(r, [asts, { ...asts, instrumentKey: 'A:TSLA' }])).toBe(false);;
    expect(v.valuationMatches(r, [])).toBe(false);;
});

it('simbolos no consultados por el limite salen con motivo especifico', () => {
    const r = valuePositions([asts], {}, { notQueried: new Set(['ASTS']) });
    expect(r.rows[0].status).toBe('no-consultada');;
    expect(r.rows[0].note ?? '').toMatch(/límite de 25 símbolos/);;
});

it('totales por divisa separados', () => {
    const msft: ValuationPosition = { ...asts, instrumentKey: 'A:ASML', name: 'ASML', currency: 'EUR', quantity: 1, avgCost: 1 };
    const r = valuePositions([asts, msft], { ASTS: live, ASML: { ...live, currency: 'EUR', c: 3 } });
    expect(r.totals.map((t) => t.currency)).toEqual(['EUR', 'USD']);;
    expect(r.totals[0].marketValue).toBe(3);;
    expect(r.totals[1].marketValue).toBe(300);;
});

it('etiquetas: en vivo con hora, cierre con fecha, sin fecha no inventa', () => {
    expect(v.quoteLabel(live)).toMatch(/^16:14 \(hora de Madrid\) · en vivo$/);;
    expect(v.quoteLabel(yahoo)).toMatch(/^cierre del 20 oct$/);;
    expect(v.quoteLabel({ source: 'Yahoo Finance', c: 5, t: null, closeDate: null, kind: 'close' })).toBe('cierre de fecha desconocida');;
    expect(v.quoteLabel({ source: 'Finnhub', c: 5, t: Date.parse('2026-10-20T20:00:00Z') / 1000, kind: 'close' })).toMatch(/^último cierre, dato de 20 oct 22:00$/);
});

it('simbolo de la clave y parseo del listado de Finnhub', () => {
    expect(v.symbolFromKey('A:ASTS')).toBe('ASTS');;
    expect(v.symbolFromKey('O:ASTS:2026-12-18:call:50:100')).toBe(null);;
    const map: Map<string, string> = v.parseListingCurrencies([
        { symbol: 'asts', currency: 'USD' },
        { symbol: 'X', currency: '' },
        { currency: 'USD' },
        null,
    ]);
    expect([...map]).toEqual([['ASTS', 'USD']]);;
    expect(v.parseListingCurrencies({ error: 'x' }).size).toBe(0);;
});

describe('ramas defensivas y huecos honestos', () => {
    it('resolveQuoteCurrency: fuente de listado sin divisa declarada lo dice (nunca la infiere)', () => {
        const r = v.resolveQuoteCurrency({ source: 'Finnhub', currency: null, c: 60, t: null, kind: 'live' });
        expect(r).toEqual({
            currency: null,
            basis: null,
            reason: 'Divisa de la cotización no verificada en el listado: N/D (no se infiere del símbolo).',
        });;
        const backend = v.resolveQuoteCurrency({ source: 'Yahoo Finance', currency: null, c: 5, t: null, kind: 'close' });
        expect(backend).toEqual({
            currency: null,
            basis: null,
            reason: 'Divisa no declarada por la fuente de cotización: N/D (no se infiere del símbolo).',
        });;
    });

    it('fechas civiles de Nueva York: instante no finito es null, nunca una fecha inventada', () => {
        expect(v.nyCivilDate(Number.NaN)).toBe(null);;
        expect(v.nyCivilDate(Number.POSITIVE_INFINITY)).toBe(null);;
        expect(v.nyCivilDateTime(Number.NaN)).toBe(null);;
        expect(v.nyCivilDateTime(Number.NEGATIVE_INFINITY)).toBe(null);;
    });

    it('businessDaysSinceTrade: formato no civil, fecha inexistente o invertida es null', () => {
        expect(v.businessDaysSinceTrade('16/01/2026', '2026-01-17')).toBe(null);;
        expect(v.businessDaysSinceTrade('2026-01-16', '17-01-2026')).toBe(null);;
        expect(v.businessDaysSinceTrade('2026-99-99', '2026-12-01')).toBe(null);;
        expect(v.businessDaysSinceTrade('2026-01-17', '2026-01-16')).toBe(null);;
    });

    it('optionQuoteLabel: fecha con forma pero inexistente cae al texto crudo, nunca rompe la valoración', () => {
        expect(v.optionQuoteLabel('2026-99-99T10:15')).toBe('última operación 2026-99-99, 10:15 (hora de Nueva York) · diferida');;
        expect(v.optionQuoteLabel('no-es-fecha')).toBe('última operación no-es-fecha,  (hora de Nueva York) · diferida');;
        expect(v.optionQuoteLabel('2026-11-17T15:47:43', 'en')).toBe('last trade Nov 17, 15:47 (New York time) · delayed');;
    });

    it('fechas inexistentes con mes/día en rango (2026-02-30) no cuelan: se rechazan o caen al texto crudo', () => {
        // Date.parse hace rollover de día imposible (2026-02-30 -> 2 mar): la forma yyyy-mm-dd no basta.
        expect(v.isValidNaiveDateTime('2026-02-30T10:15')).toBe(false);;
        expect(v.isValidNaiveDateTime('2026-04-31T10:15')).toBe(false);;
        expect(v.businessDaysSinceTrade('2026-02-30', '2026-12-01')).toBe(null);;
        expect(v.businessDaysSinceTrade('2026-04-30', '2026-04-31')).toBe(null);;
        expect(v.optionQuoteLabel('2026-02-30T10:15')).toBe('última operación 2026-02-30, 10:15 (hora de Nueva York) · diferida');;
        expect(v.optionQuoteLabel('2026-04-31T23:59')).toBe('última operación 2026-04-31, 23:59 (hora de Nueva York) · diferida');;
    });

    it('isValidNaiveDateTime: texto libre, minuto 75 y segundo 75 se rechazan', () => {
        expect(v.isValidNaiveDateTime('no-es-fecha')).toBe(false);;
        expect(v.isValidNaiveDateTime('2026-01-16T10:75')).toBe(false);;
        expect(v.isValidNaiveDateTime('2026-01-16T10:15:75')).toBe(false);;
        expect(v.isValidNaiveDateTime('2026-01-16T10:15:30')).toBe(true);;
    });

    it('opciones: instrumentKey irreconocible es N/D con motivo propio', () => {
        const option: ValuationPosition = { instrumentKey: 'X:LOCO', name: 'Rara', kind: 'opcion', currency: 'USD', quantity: 1, avgCost: 2 };
        const row = valuePositions([option], {}, {
            optionPremiums: new Map([['X:LOCO', { quote: { lastTradePrice: 2.3, lastTradeTime: '2026-11-17T15:47:43' }, fetchFailed: false }]]),
        }).rows[0];
        expect(row.status).toBe('sin-cotizacion');;
        expect(row.note).toBe('Instrumento sin símbolo reconocible.');;
    });

    it('opciones: hora sin segundos (16 chars) también se compara como fecha-hora futura', () => {
        const option: ValuationPosition = { instrumentKey: 'O:ASTS:2026-12-18:call:50:100', name: 'ASTS Call', kind: 'opcion', currency: 'USD', quantity: 1, avgCost: 2 };
        const row = valuePositions([option], {}, {
            optionPremiums: new Map([[option.instrumentKey, { quote: { lastTradePrice: 2.3, lastTradeTime: '2026-11-17T15:47' }, fetchFailed: false }]]),
            // 2026-11-16T20:00Z = lunes 16 nov, 15:00 en Nueva York: la operación es del día SIGUIENTE.
            optionPremiumNowMs: Date.parse('2026-11-16T20:00:00Z'),
        }).rows[0];
        expect(row.status).toBe('sin-cotizacion');;
        expect(row.note).toBe('La fuente publica una operación con fecha futura: dato inválido, N/D.');;
    });

    it('opciones: reloj no finito no rompe el aviso de prima envejecida (sin reloj no se juzga)', () => {
        const option: ValuationPosition = { instrumentKey: 'O:ASTS:2026-12-18:call:50:100', name: 'ASTS Call', kind: 'opcion', currency: 'USD', quantity: 2, avgCost: 1.5 };
        const row = valuePositions([option], {}, {
            optionPremiums: new Map([[option.instrumentKey, { quote: { lastTradePrice: 2.3, lastTradeTime: '2026-11-10T10:05:00' }, fetchFailed: false }]]),
            optionPremiumNowMs: Number.NaN,
        }).rows[0];
        expect(row.status).toBe('valorada');;
        expect(row.marketValue).toBe(460);;
        expect(row.note).toBe(null);;
    });

    it('opciones: coste medio 0 da PyG porcentual null (nunca división por cero)', () => {
        const option: ValuationPosition = { instrumentKey: 'O:ASTS:2026-12-18:call:50:100', name: 'ASTS Call', kind: 'opcion', currency: 'USD', quantity: 1, avgCost: 0 };
        const row = valuePositions([option], {}, {
            optionPremiums: new Map([[option.instrumentKey, { quote: { lastTradePrice: 2.3, lastTradeTime: '2026-11-17T15:47:43' }, fetchFailed: false }]]),
        }).rows[0];
        expect(row.status).toBe('valorada');;
        expect(row.unrealizedPnl).toBe(230);;
        expect(row.unrealizedPct).toBe(null);;
    });

    it('acciones: instrumentKey sin prefijo A: es N/D con motivo propio', () => {
        const row = valuePositions([{ instrumentKey: 'X:ABC', name: 'Rara', kind: 'accion', currency: 'USD', quantity: 1, avgCost: 10 }], { ABC: live }).rows[0];
        expect(row.status).toBe('sin-cotizacion');;
        expect(row.note).toBe('Instrumento sin símbolo reconocible.');;
    });

    it('acciones: divisa no verificable (listado caído) es N/D con su motivo, nunca inventada', () => {
        const row = valuePositions([asts], {}, { currencyUnverified: new Set(['ASTS']) }).rows[0];
        expect(row.status).toBe('divisa-no-coincide');;
        expect(row.marketValue).toBe(null);;
        expect(row.note).toBe('No se pudo verificar la divisa de la cotización.');;
    });

    it('acciones: coste medio 0 da PyG porcentual null (nunca división por cero)', () => {
        const row = valuePositions([{ ...asts, avgCost: 0 }], { ASTS: live }).rows[0];
        expect(row.status).toBe('valorada');;
        expect(row.unrealizedPnl).toBe(300);;
        expect(row.unrealizedPct).toBe(null);;
    });
});
