import { describe, expect, it } from 'vitest';

import { isObjetivosFireEnabled } from '@/lib/config/objetivos-fire';
import { calcularFire, filasRebalanceo } from '@/lib/plan/objetivos-fire';

describe('flag de objetivos FIRE', () => {
    it('encendido por defecto; se apaga con 0/false/off', () => {
        expect(isObjetivosFireEnabled({})).toBe(true);
        expect(isObjetivosFireEnabled({ OBJETIVOS_FIRE_ENABLED: '1' })).toBe(true);
        expect(isObjetivosFireEnabled({ OBJETIVOS_FIRE_ENABLED: ' true ' })).toBe(true);
        expect(isObjetivosFireEnabled({ OBJETIVOS_FIRE_ENABLED: '0' })).toBe(false);
        expect(isObjetivosFireEnabled({ OBJETIVOS_FIRE_ENABLED: 'false' })).toBe(false);
        expect(isObjetivosFireEnabled({ OBJETIVOS_FIRE_ENABLED: ' off ' })).toBe(false);
    });
});

describe('calcularFire', () => {
    const base = {
        patrimonio: 100_000,
        gastoAnual: 24_000,
        tasaRetiradaPct: 4,
        aportacionMensual: 500,
        rentabilidadAnualPct: 5,
        horizonteAnos: 20,
    };

    it('objetivo, progreso y falta con la regla del 4 %', () => {
        const resultado = calcularFire(base)!;
        expect(resultado.objetivo).toBe(600_000);
        expect(resultado.progresoPct).toBeCloseTo(16.67, 1);
        expect(resultado.falta).toBe(500_000);
        expect(resultado.alcanzado).toBe(false);
    });

    it('la aportación necesaria llega al objetivo en el horizonte', () => {
        const resultado = calcularFire(base)!;
        const comprobacion = calcularFire({
            ...base,
            aportacionMensual: resultado.aportacionNecesariaMensual,
        })!;
        const escenarioBase = comprobacion.escenarios[1];
        expect(escenarioBase.patrimonioProyectado).toBeCloseTo(600_000, -2);
        expect(escenarioBase.anosHastaObjetivo).toBeLessThanOrEqual(20);
    });

    it('escenarios ordenados y años coherentes', () => {
        const resultado = calcularFire(base)!;
        const [bajo, medio, alto] = resultado.escenarios;
        expect(bajo.rentabilidadAnualPct).toBe(3);
        expect(alto.rentabilidadAnualPct).toBe(7);
        expect(bajo.patrimonioProyectado).toBeLessThan(medio.patrimonioProyectado);
        expect(medio.patrimonioProyectado).toBeLessThan(alto.patrimonioProyectado);
        expect(resultado.anosHastaObjetivo).toBe(medio.anosHastaObjetivo);
    });

    it('objetivo ya alcanzado y supuestos inválidos sin inventar', () => {
        expect(calcularFire({ ...base, patrimonio: 700_000 })!.alcanzado).toBe(true);
        expect(calcularFire({ ...base, patrimonio: 700_000 })!.anosHastaObjetivo).toBe(0);
        expect(calcularFire({ ...base, gastoAnual: 0 })).toBeNull();
        expect(calcularFire({ ...base, tasaRetiradaPct: 0 })).toBeNull();
        expect(calcularFire({ ...base, tasaRetiradaPct: 11 })).toBeNull();
        expect(calcularFire({ ...base, aportacionMensual: -1 })).toBeNull();
        expect(calcularFire({ ...base, horizonteAnos: 0 })).toBeNull();
    });

    it('rentabilidad que hunde el escenario bajo y horizonte sub-mes no dan NaN/Infinity', () => {
        expect(calcularFire({ ...base, rentabilidadAnualPct: -99 })).toBeNull();
        expect(calcularFire({ ...base, horizonteAnos: 0.04 })).toBeNull();
        expect(calcularFire({ ...base, patrimonio: 1e308, rentabilidadAnualPct: 500 })).toBeNull();
        const ok = calcularFire({ ...base, rentabilidadAnualPct: -50 })!;
        expect(ok.escenarios.every((e) => Number.isFinite(e.patrimonioProyectado))).toBe(true);
    });

    it('sin aportación ni rentabilidad no llega: años null, no una cifra inventada', () => {
        const resultado = calcularFire({ ...base, aportacionMensual: 0, rentabilidadAnualPct: 0 })!;
        expect(resultado.anosHastaObjetivo).toBeNull();
        expect(resultado.aportacionNecesariaMensual).toBeCloseTo(500_000 / 240, 0);
    });
});

describe('filasRebalanceo', () => {
    it('ajuste al peso objetivo con signo y banda', () => {
        const filas = filasRebalanceo(
            [
                { label: 'NVDA', current_pct: 30, target_pct: 20, band_pct: 5 },
                { label: 'MSFT', current_pct: 18, target_pct: 20, band_pct: 5 },
                { label: 'Caja', current_pct: 5, target_pct: 15, band_pct: 5 },
            ],
            10_000,
        );
        expect(filas.map((fila) => fila.label)).toEqual(['NVDA', 'Caja', 'MSFT']);
        expect(filas[0].ajuste).toBe(-1_000);
        expect(filas[0].withinBand).toBe(false);
        expect(filas[1].ajuste).toBe(1_000);
        expect(filas[2].withinBand).toBe(true);
    });

    it('sin total positivo o con filas corruptas no devuelve ajustes', () => {
        expect(filasRebalanceo([{ label: 'NVDA', current_pct: 30, target_pct: 20, band_pct: 5 }], 0)).toEqual([]);
        expect(filasRebalanceo([{ label: '', current_pct: 'x', target_pct: 20, band_pct: 5 }], 10_000)).toEqual([]);
        expect(filasRebalanceo([], 10_000)).toEqual([]);
    });

    it('un peso desconocido (null) no se convierte en 0 % con compra del objetivo entero', () => {
        // Number(null) === 0: sin guardia, la fila salía como 0 % actual y
        // el ajuste sugería comprar el 20 % de la cartera.
        expect(filasRebalanceo([{ label: 'NVDA', current_pct: null, target_pct: 20, band_pct: 5 }], 10_000)).toEqual([]);
        expect(filasRebalanceo([{ label: 'NVDA', current_pct: 30, target_pct: null, band_pct: 5 }], 10_000)).toEqual([]);
        expect(filasRebalanceo([{ label: 'NVDA', current_pct: '', target_pct: 20, band_pct: 5 }], 10_000)).toEqual([]);
    });
});
