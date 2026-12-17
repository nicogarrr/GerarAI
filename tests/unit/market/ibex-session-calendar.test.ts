// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { LIVE_INDICES, parseYahooQuote } from '@/lib/market/live-quotes';
import { pulsoHoy } from '@/lib/market/pulso-hoy';

const ibex = LIVE_INDICES.find(({ symbol }) => symbol === '^IBEX')!;
const london = LIVE_INDICES.find(({ symbol }) => symbol === '^FTSE')!;
const epoch = (day: string, hour = '10:00:00') => Date.parse(`${day}T${hour}Z`) / 1000;

function quote(quoteDay: string, bars: [string, number | null][], opts = {
    spec: ibex, zone: 'Europe/Madrid', currency: 'EUR',
}) {
    return parseYahooQuote(opts.spec, {
        regularMarketTime: epoch(quoteDay), regularMarketPrice: 102,
        exchangeTimezoneName: opts.zone, currency: opts.currency,
    }, {
        timestamps: bars.map(([day]) => epoch(day, '09:00:00')),
        closes: bars.map(([, close]) => close),
    });
}

function expectNoChange(result: ReturnType<typeof quote>, day: string) {
    expect(result).toMatchObject({ symbol: '^IBEX', unit: 'index', price: 102, currency: 'EUR',
        timestamp: epoch(day), change: null, changePercent: null, changeReferenceDate: null });
}

describe('sesión de referencia del IBEX 35 de precios (SIBE)', () => {
    it('después de Pascua conserva el cierre del jueves anterior', () => {
        const result = quote('2026-04-07', [['2026-04-02', 100], ['2026-04-07', 102]]);
        expect(result).toMatchObject({ price: 102, unit: 'index', timestamp: epoch('2026-04-07'),
            change: 2, changePercent: 2, changeReferenceDate: '2026-04-02' });
    });

    it.each([null, undefined])('no retrocede al lunes si falta el cierre de una sesión real (%s)', (tuesday) => {
        const middle: [string, number | null][] = tuesday === undefined ? [] : [['2026-12-15', tuesday]];
        const result = quote('2026-12-16', [['2026-12-14', 100], ...middle, ['2026-12-16', 102]]);
        expectNoChange(result, '2026-12-16');
        const valid = quote('2026-12-16', [['2026-12-15', 100], ['2026-12-16', 102]]);
        expect(valid).toMatchObject({ changePercent: 2, changeReferenceDate: '2026-12-15' });
        expect(pulsoHoy([result])).toMatchObject({ medidos: 0, medianaPct: null });
        expect(pulsoHoy([valid])).toMatchObject({ medidos: 1, medianaPct: 2 });
    });

    it.each([
        ['2026-12-23', '2026-12-24', '2026-12-28'],
        ['2026-12-30', '2026-12-31', '2027-01-04'],
        ['2027-12-23', '2027-12-24', '2027-12-27'],
    ])('cuenta la media sesión %s → %s → %s como referencia obligatoria', (earlier, halfDay, current) => {
        expect(quote(current, [[earlier, 99], [halfDay, 100], [current, 102]])).toMatchObject({
            changePercent: 2, changeReferenceDate: halfDay,
        });
        expectNoChange(quote(current, [[earlier, 100], [current, 102]]), current);
    });

    it('no extrapola antes del primer cierre acreditado ni al salir del rango', () => {
        expectNoChange(quote('2026-01-02', [['2025-12-31', 100], ['2026-01-02', 102]]), '2026-01-02');
        expect(quote('2026-01-05', [['2026-01-02', 100], ['2026-01-05', 102]])).toMatchObject({
            changePercent: 2, changeReferenceDate: '2026-01-02',
        });
        expect(quote('2027-12-31', [['2027-12-30', 100], ['2027-12-31', 102]])).toMatchObject({
            changePercent: 2, changeReferenceDate: '2027-12-30',
        });
        expectNoChange(quote('2028-01-03', [['2027-12-31', 100], ['2028-01-03', 102]]), '2028-01-03');
    });

    it('no acepta calendario de otro huso ni lo aplica a otro índice', () => {
        const input: [string, number][] = [['2026-12-14', 100], ['2026-12-16', 102]];
        expectNoChange(quote('2026-12-16', input, { spec: ibex, zone: 'Europe/London', currency: 'EUR' }), '2026-12-16');
        expect(quote('2026-12-16', input, { spec: london, zone: 'Europe/London', currency: 'GBP' })).toMatchObject({
            symbol: '^FTSE', price: 102, changePercent: 2, changeReferenceDate: '2026-12-14',
        });
    });
});
