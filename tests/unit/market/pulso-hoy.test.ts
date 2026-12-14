import { describe, expect, it } from 'vitest';

import { pulsoHoy } from '@/lib/market/pulso-hoy';
import type { LiveQuote } from '@/lib/market/live-quotes';

function quote(symbol: string, changePercent: number | null, timestamp: number | null = 1_700_000_000): LiveQuote {
    return {
        symbol,
        nameKey: 'ibex',
        kind: 'indice',
        unit: 'index',
        decimals: 2,
        price: 100,
        change: changePercent,
        changePercent,
        timestamp,
        currency: null,
        session: 'regular',
        exchangeName: null,
        instrumentType: null,
    } as LiveQuote;
}

describe('pulsoHoy', () => {
    it('sin índices medibles devuelve sin_datos, sin cifras inventadas', () => {
        const pulso = pulsoHoy([null, quote('^IBEX', null)]);
        expect(pulso.tono).toBe('sin_datos');
        expect(pulso.medidos).toBe(0);
        expect(pulso.amplitud).toBeNull();
        expect(pulso.medianaPct).toBeNull();
        expect(pulso.lideres).toEqual([]);
    });

    it('amplitud y mediana mandan sobre un extremo suelto', () => {
        const pulso = pulsoHoy([
            quote('A', 0.4), quote('B', 0.3), quote('C', 0.2), quote('D', 0.1), quote('E', -3),
        ]);
        expect(pulso.tono).toBe('positivo');
        expect(pulso.suben).toBe(4);
        expect(pulso.bajan).toBe(1);
        expect(pulso.amplitud).toBeCloseTo(0.8);
        expect(pulso.medianaPct).toBeCloseTo(0.2);
        expect(pulso.lideres.map((q) => q.symbol)).toEqual(['A', 'B', 'C']);
        expect(pulso.rezagados.map((q) => q.symbol)).toEqual(['E']);
    });

    it('sesión en negativo y sesión mixta se distinguen', () => {
        expect(pulsoHoy([quote('A', -0.5), quote('B', -0.4), quote('C', -0.2), quote('D', 0.1)]).tono)
            .toBe('negativo');
        expect(pulsoHoy([quote('A', 0.5), quote('B', -0.5)]).tono).toBe('mixto');
    });

    it('el VIX queda fuera de la amplitud y se devuelve aparte', () => {
        const pulso = pulsoHoy([quote('^VIX', 8), quote('A', 0.3), quote('B', 0.2)]);
        expect(pulso.medidos).toBe(2);
        expect(pulso.amplitud).toBe(1);
        expect(pulso.vix?.symbol).toBe('^VIX');
    });

    it('un cambio que se pinta 0,00 % cuenta plano, ni subida ni bajada', () => {
        const pulso = pulsoHoy([quote('A', 0.001), quote('B', -0.001), quote('C', 0.5)]);
        expect(pulso.planos).toBe(2);
        expect(pulso.suben).toBe(1);
        expect(pulso.bajan).toBe(0);
    });

    it('la hora declarada es la más reciente del proveedor entre los medidos', () => {
        const pulso = pulsoHoy([quote('A', 0.3, 100), quote('B', 0.2, 250), quote('C', null, 999)]);
        expect(pulso.actualizadoEn).toBe(250);
    });
});
