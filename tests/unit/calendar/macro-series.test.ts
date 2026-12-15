import { describe, expect, it } from 'vitest';
import { dedupeByIdentity, dedupeMacroSeries, type MacroSeriesLike } from '@/lib/calendar/macro-series';

const serie = (over: Partial<MacroSeriesLike> = {}): MacroSeriesLike => ({
    id: 'paro_espana',
    nombre: 'Tasa de paro · España',
    unidad: '% de la población activa',
    territorio: 'España',
    valor: 10.3,
    periodo: '2026-10',
    estado: 'ok',
    actualizado: '2026-12-01',
    ...over,
});

describe('dedupeMacroSeries', () => {
    it('colapsa el duplicado exacto a una fila', () => {
        const rows = dedupeMacroSeries([serie(), serie(), serie({ id: 'paro_area_euro', nombre: 'Tasa de paro · Área euro', territorio: 'Área euro', valor: 6.3 })]);
        expect(rows).toHaveLength(2);
        expect(rows.map((row) => row.valor)).toEqual([10.3, 6.3]);
    });

    it('con cifras incompatibles bajo la misma etiqueta se queda el periodo más reciente', () => {
        const rows = dedupeMacroSeries([
            serie({ valor: 11.1, periodo: '2026-09' }),
            serie({ valor: 10.3, periodo: '2026-10' }),
        ]);
        expect(rows).toHaveLength(1);
        expect(rows[0]?.valor).toBe(10.3);
        expect(rows[0]?.periodo).toBe('2026-10');
    });

    it('una copia sin cifra no desplaza a la que aporta cifra, ni con periodo mayor', () => {
        const rows = dedupeMacroSeries([
            serie({ valor: null, periodo: '2026-11', estado: 'sin_datos' }),
            serie(),
        ]);
        expect(rows).toHaveLength(1);
        expect(rows[0]?.valor).toBe(10.3);
    });

    it('a igual periodo, ok gana a desfasado y el orden de primera aparición se conserva', () => {
        const rows = dedupeMacroSeries([
            serie({ estado: 'desfasado', valor: 10.9 }),
            serie({ id: 'pib_espana', nombre: 'PIB · España', unidad: '% interanual', valor: 2.8 }),
            serie({ estado: 'ok', valor: 10.3 }),
        ]);
        expect(rows.map((row) => row.id)).toEqual(['paro_espana', 'pib_espana']);
        expect(rows[0]?.valor).toBe(10.3);
    });

    it('no fusiona series distintas que comparten territorio: paro e IPC OCDE', () => {
        const rows = dedupeMacroSeries([
            serie({ id: 'oecd_paro_esp', nombre: 'Tasa de paro (desestacionalizada) · España' }),
            serie({ id: 'oecd_ipc_esp', nombre: 'Inflación IPC (interanual) · España', unidad: '% interanual', valor: 2.9 }),
            serie({ id: 'oecd_paro_deu', nombre: 'Tasa de paro (desestacionalizada) · Alemania', territorio: 'Alemania', valor: 3.7 }),
        ]);
        expect(rows).toHaveLength(3);
    });

    it('sin nombre manda el id y las tildes/mayúsculas no crean otra serie', () => {
        const rows = dedupeMacroSeries([
            serie({ nombre: '', territorio: null, unidad: '%' }),
            serie({ nombre: '', territorio: null, unidad: '%', valor: 99 }),
            serie({ id: 'otra', nombre: 'TASA DE PARO · ESPANA', territorio: 'espana' }),
            serie({ id: 'otra2' }),
        ]);
        expect(rows).toHaveLength(2);
        expect(rows[0]?.valor).toBe(10.3);
    });
});

describe('dedupeMacroSeries: identidades y periodos borde', () => {
    it('una copia con valor NaN no desplaza a la cifra buena', () => {
        const rows = dedupeMacroSeries([serie(), serie({ valor: Number.NaN, periodo: '2026-11' })]);
        expect(rows).toHaveLength(1);
        expect(rows[0]?.valor).toBe(10.3);
    });

    it('el periodo trimestral no gana al mensual posterior por orden alfabético', () => {
        const rows = dedupeMacroSeries([
            serie({ valor: 1, periodo: '2026-Q3' }),
            serie({ valor: 2, periodo: '2026-10' }),
        ]);
        expect(rows[0]?.valor).toBe(2);
    });

    it('sin nombre ni id, cada fila conserva la suya', () => {
        const rows = dedupeMacroSeries([
            serie({ id: '', nombre: '', valor: 1 }),
            serie({ id: '', nombre: '', valor: 2 }),
        ]);
        expect(rows).toHaveLength(2);
    });

    it('sin identidad no colapsa: dos filas sin CUSIP son dos subastas', () => {
        const rows = dedupeByIdentity(
            [{ cusip: '' }, { cusip: '' }, { cusip: '91282C' }, { cusip: '91282C' }],
            (item) => item.cusip,
        );
        expect(rows).toHaveLength(3);
    });
});

describe('dedupeByIdentity', () => {
    it('subastas: misma fecha y CUSIP exactas salen una vez', () => {
        const auction = { fecha_subasta: '2026-12-04', cusip: '91282C', tipo: 'Note' };
        const rows = dedupeByIdentity(
            [auction, { ...auction }, { ...auction, cusip: '91282D' }],
            (item) => `${item.fecha_subasta}:${item.cusip}`,
        );
        expect(rows).toHaveLength(2);
    });
});
