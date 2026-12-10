// @vitest-environment node
import { describe, expect, it } from 'vitest';
import {
    businessDaysSinceTrade, nyCivilDate, nyCivilDateTime, valuePositions,
    type OptionPremiumLookup, type ValuationPosition,
} from '@/lib/market/demo-valuation';

const opcion = (over: Partial<ValuationPosition> = {}): ValuationPosition => ({
    instrumentKey: 'O:ASTS:2027-01-15:call:50:100', name: 'ASTS call 50', kind: 'opcion',
    currency: 'USD', quantity: 1, avgCost: 4, ...over,
});
const prima = (quote: { lastTradePrice: number | null; lastTradeTime: string | null } | null): OptionPremiumLookup => ({ quote, fetchFailed: false });

describe('lote 10: nyCivilDate y nyCivilDateTime', () => {
    it('fecha civil de Nueva York (en diciembre, UTC-5)', () => {
        // 2026-12-10T02:00:00Z todavia es 9 de diciembre en Nueva York.
        expect(nyCivilDate(Date.UTC(2026, 11, 10, 2, 0))).toBe('2026-12-09');
        expect(nyCivilDate(Date.UTC(2026, 11, 10, 12, 0))).toBe('2026-12-10');
    });
    it('instante no finito es null', () => {
        expect(nyCivilDate(Number.NaN)).toBeNull();
        expect(nyCivilDate(Number.POSITIVE_INFINITY)).toBeNull();
        expect(nyCivilDateTime(Number.NaN)).toBeNull();
    });
    it('fecha-hora civil con forma ISO zero-padded', () => {
        const dt = nyCivilDateTime(Date.UTC(2026, 11, 10, 17, 5, 9));
        expect(dt).toBe('2026-12-10T12:05:09'); // UTC-5 en diciembre
    });
});

describe('lote 10: businessDaysSinceTrade', () => {
    it('el mismo dia cuenta 0', () => {
        expect(businessDaysSinceTrade('2026-12-10', '2026-12-10')).toBe(0);
    });
    it('de viernes a lunes cuenta 1 (fin de semana no es habil)', () => {
        expect(businessDaysSinceTrade('2026-12-04', '2026-12-07')).toBe(1);
    });
    it('de viernes a domingo cuenta 0', () => {
        expect(businessDaysSinceTrade('2026-12-04', '2026-12-06')).toBe(0);
    });
    it('semana completa cuenta 5', () => {
        expect(businessDaysSinceTrade('2026-12-04', '2026-12-11')).toBe(5);
    });
    it('fechas no civiles o invertidas son null', () => {
        expect(businessDaysSinceTrade('10-12-2026', '2026-12-11')).toBeNull();
        expect(businessDaysSinceTrade('2026-12-11', '2026-12-04')).toBeNull();
    });
});

describe('lote 10: valoracion de opciones, ramas de la prima', () => {
    it('precio sin hora: N/D (la etiqueta diferida necesita la hora real)', () => {
        const v = valuePositions([opcion()], {}, { optionPremiums: new Map([['O:ASTS:2027-01-15:call:50:100', prima({ lastTradePrice: 5, lastTradeTime: null })]]) });
        expect(v.rows[0].status).toBe('sin-cotizacion');
        expect(v.rows[0].marketValue).toBeNull();
    });
    it('hora con forma ISO pero fecha inexistente: N/D', () => {
        const v = valuePositions([opcion()], {}, { optionPremiums: new Map([['O:ASTS:2027-01-15:call:50:100', prima({ lastTradePrice: 5, lastTradeTime: '2026-99-99T10:00:00' })]]) });
        expect(v.rows[0].status).toBe('sin-cotizacion');
    });
    it('operacion en el futuro (vs reloj inyectado): N/D', () => {
        const v = valuePositions([opcion()], {}, {
            optionPremiums: new Map([['O:ASTS:2027-01-15:call:50:100', prima({ lastTradePrice: 5, lastTradeTime: '2026-12-10T15:00:00' })]]),
            optionPremiumNowMs: Date.UTC(2026, 11, 10, 12, 0), // 07:00 en Nueva York
        });
        expect(v.rows[0].status).toBe('sin-cotizacion');
    });
    it('prima fresca (1 dia habil): valorada sin aviso', () => {
        const v = valuePositions([opcion()], {}, {
            optionPremiums: new Map([['O:ASTS:2027-01-15:call:50:100', prima({ lastTradePrice: 5, lastTradeTime: '2026-12-09T15:00:00' })]]),
            optionPremiumNowMs: Date.UTC(2026, 11, 10, 17, 0), // 12:00 en Nueva York
        });
        expect(v.rows[0]).toMatchObject({ status: 'valorada', price: 5, marketValue: 500, unrealizedPnl: 100, note: null, currencyBasis: 'cboe' });
    });
    it('prima envejecida (>1 dia habil): sigue valorada pero con aviso visible', () => {
        const v = valuePositions([opcion()], {}, {
            optionPremiums: new Map([['O:ASTS:2027-01-15:call:50:100', prima({ lastTradePrice: 5, lastTradeTime: '2026-12-04T10:00:00' })]]),
            optionPremiumNowMs: Date.UTC(2026, 11, 10, 17, 0),
        });
        expect(v.rows[0].status).toBe('valorada');
        expect(v.rows[0].note).not.toBeNull();
    });
});
