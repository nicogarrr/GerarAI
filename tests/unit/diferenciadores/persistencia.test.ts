import { describe, expect, it } from 'vitest';

import {
    parseDiferenciadoresSpec,
    serializeDiferenciadoresSpec,
} from '@/lib/diferenciadores/persistencia';

describe('persistencia P13', () => {
    it('ida y vuelta canónica con objetivos y diario', () => {
        const estado = {
            objetivos: { MSFT: 0.6, ASTS: 0.4 },
            diario: [{
                id: 'manual-1', ticker: 'MSFT', fecha: '2026-12-14',
                accion: 'comprar' as const, confianza: 0.7, revisarEl: '2027-03-14',
            }],
        };
        const spec = serializeDiferenciadoresSpec(estado);
        expect(spec.startsWith('v1:')).toBe(true);
        expect(parseDiferenciadoresSpec(spec)).toEqual({
            objetivos: { ASTS: 0.4, MSFT: 0.6 },
            diario: estado.diario,
        });
    });

    it('rechaza specs ilegibles, no canónicas o fuera de rango', () => {
        expect(parseDiferenciadoresSpec(null)).toBeNull();
        expect(parseDiferenciadoresSpec('v2:{}')).toBeNull();
        expect(parseDiferenciadoresSpec('v1:no-json')).toBeNull();
        const fueraDeRango = `v1:${encodeURIComponent(JSON.stringify({ objetivos: { MSFT: 2 }, diario: [] }))}`;
        expect(parseDiferenciadoresSpec(fueraDeRango)).toBeNull();
        const tickerMalo = `v1:${encodeURIComponent(JSON.stringify({
            objetivos: {},
            diario: [{ id: 'x', ticker: 'msft', fecha: '2026-12-14', accion: 'comprar', confianza: 0.5 }],
        }))}`;
        expect(parseDiferenciadoresSpec(tickerMalo)).toBeNull();
    });

    it('estado vacío también viaja', () => {
        const spec = serializeDiferenciadoresSpec({ objetivos: {}, diario: [] });
        expect(parseDiferenciadoresSpec(spec)).toEqual({ objetivos: {}, diario: [] });
    });
});
