import { describe, expect, it } from 'vitest';
import { finiteOrNull, parseStrategyAudit, parseStrategyAudits, parseStrategyPanel } from '@/lib/research/strategy-audit';

const check = (id: string, estado: string, extra: Record<string, unknown> = {}) => ({
    id,
    nombre: `Nombre ${id}`,
    estado,
    valor: null,
    umbral: null,
    motivo: `motivo ${id}`,
    ...extra,
});

function row(over: Record<string, unknown> = {}, lote: Record<string, unknown> = {}) {
    return {
        run_key: 'rk',
        estrategia: 'hmp04',
        veredicto: 'dudoso',
        estado: 'ok',
        dsr: 0.42,
        n_trials: 5,
        n_obs: 900,
        as_of: '2026-12-01T00:00:00',
        avisos: ['umbrales sin calibrar', 7],
        lote: {
            contador_total: 12,
            metricas: { n: 900, sharpe: 0.6, retorno_anual_aritmetico: 0.07, vol_anual: 0.1, dd_max: -0.2 },
            bate_benchmark: false,
            delta_sharpe_vs_benchmark: -0.1,
            coste_lado_bp: 10,
            coste_equilibrio_bp_lado: 4,
            pbo: { pbo: 0.55 },
            prereg: { estado: 'preregistrada', sha: 'ab', registrada_en: '2026-11-01T00:00:00+00:00', datos_hasta: '2026-10-30', datos_nuevos: true, reglas_modificadas: false },
            auditoria: {
                drawdown: { dd_max: -0.2, dur_max_sesiones: 300, dur_actual_sesiones: 10, recuperado: false },
                vs_mercado: { mercado: { nombre: 'SPY bh', sharpe: 0.8, dd_max: -0.34 }, delta_sharpe: -0.2, bate_mercado: false },
                retraso: { estado: 'ok', sharpe_base: 0.6, sharpe_retraso: 0.2 },
                regimenes: {
                    definicion: 'def',
                    tendencia: { alcista: { n: 500, estado: 'ok', sharpe: 1.1, retorno_anual_aritmetico: 0.1 }, bajista: { n: 40, estado: 'muestra_insuficiente', sharpe: -9 } },
                    volatilidad: {},
                    n_sin_etiqueta: 3,
                    min_sesiones: 126,
                },
            },
            comprobaciones: {
                n_comprobaciones: 3, n_pasa: 1, n_falla: 1, n_nd: 1,
                items: [check('a', 'pasa'), check('b', 'nd'), check('c', 'falla', { valor: 0.3, umbral: 0.95 }), check('d', 'falla')],
            },
            ...lote,
        },
        ...over,
    };
}

describe('finiteOrNull', () => {
    it.each([[1, 1], [0, 0], ['2.5', 2.5], [NaN, null], [Infinity, null], [true, null], [null, null], [undefined, null], ['', null], ['x', null], ['  ', null], [[], null], [[5], null], [{}, null], ['0x10', null]])(
        '%j -> %j', (input, expected) => expect(finiteOrNull(input)).toBe(expected));
});

describe('parseStrategyAudit', () => {
    it('lee las cifras y no inventa ceros', () => {
        const a = parseStrategyAudit(row())!;
        expect(a.key).toBe('hmp04');
        expect(a.dsr).toBe(0.42);
        expect(a.variants).toBe(12);
        expect(a.metrics).toEqual({ sharpe: 0.6, annualReturn: 0.07, vol: 0.1, maxDrawdown: -0.2, n: 900, positiveMonths: null, worstMonth: null });
        expect(a.benchmarkBeaten).toBe(false);
        expect(a.pbo).toBe(0.55);
        expect(a.costBp).toBe(10);
        expect(a.breakEvenCostBp).toBe(4);
        expect(a.warnings).toEqual(['umbrales sin calibrar']);
        expect(a.market).toEqual({ name: 'SPY bh', sharpe: 0.8, maxDrawdown: -0.34, delta: -0.2, beaten: false });
        expect(a.drawdown).toEqual({ max: -0.2, maxDuration: 300, currentDuration: 10, recovered: false });
        expect(a.delay).toEqual({ state: 'ok', baseSharpe: 0.6, delaySharpe: 0.2, note: null });
        expect(a.prereg).toEqual({ registered: true, sha: 'ab', registeredAt: '2026-11-01T00:00:00+00:00', dataUntil: '2026-10-30', newData: true, rulesChanged: false });
    });

    it('el regimen sin muestra no muestra cifra aunque venga', () => {
        const r = parseStrategyAudit(row())!.regimes!;
        expect(r.trend.bajista).toEqual({ n: 40, sharpe: null, annualReturn: null, enough: false });
        expect(r.trend.alcista).toEqual({ n: 500, sharpe: 1.1, annualReturn: 0.1, enough: true });
        expect(r.unlabeled).toBe(3);
        expect(r.minSessions).toBe(126);
        expect(r.definition).toBe('def');
    });

    it('ordena los fallos primero, luego N/D, luego lo que pasa, con orden estable', () => {
        const a = parseStrategyAudit(row())!;
        expect(a.checks.map((c) => c.id)).toEqual(['c', 'd', 'b', 'a']);
        expect(a.checks[0]).toMatchObject({ state: 'falla', value: 0.3, threshold: 0.95, name: 'Nombre c', reason: 'motivo c' });
        expect(a.counts).toEqual({ total: 3, pass: 1, fail: 1, nd: 1 });
    });

    it('descarta comprobaciones mal formadas sin romper', () => {
        const a = parseStrategyAudit(row({}, {
            comprobaciones: { items: [null, 5, { id: 'x' }, { id: 'y', estado: 'raro' }, { estado: 'pasa' }, check('ok', 'pasa', { valor: ['a', 'b'] }), check('v', 'pasa', { valor: [1] }), check('s', 'pasa', { valor: 'texto' }), check('n', 'pasa', { valor: NaN }), check('f', 'pasa', { valor: false }), { id: 'sinnombre', estado: 'nd' }] },
        }))!;
        expect(a.checks.map((c) => c.id)).toEqual(['sinnombre', 'ok', 'v', 's', 'n', 'f']);
        expect(a.checks.find((c) => c.id === 'ok')!.value).toEqual(['a', 'b']);
        expect(a.checks.find((c) => c.id === 'v')!.value).toBeNull();
        expect(a.checks.find((c) => c.id === 's')!.value).toBe('texto');
        expect(a.checks.find((c) => c.id === 'n')!.value).toBeNull();
        expect(a.checks.find((c) => c.id === 'f')!.value).toBe(false);
        expect(a.checks.find((c) => c.id === 'sinnombre')!.name).toBe('sinnombre');
        // Sin contadores en el payload: null (ausente), nunca 0 inventado.
        expect(a.counts).toEqual({ total: null, pass: null, fail: null, nd: null });
    });

    it('un veredicto antiguo sin auditoria ni pre-registro queda en null, no en cero', () => {
        const a = parseStrategyAudit({ run_key: 'k', estrategia: 'viejo', lote: { metricas: null } })!;
        expect(a.verdict).toBe('no_calculable');
        expect(a.state).toBe('no_declarado');
        expect(a.dsr).toBeNull();
        expect(a.variants).toBeNull();
        expect(a.metrics).toEqual({ sharpe: null, annualReturn: null, vol: null, maxDrawdown: null, n: null, positiveMonths: null, worstMonth: null });
        expect(a.prereg).toBeNull();
        expect(a.drawdown).toBeNull();
        expect(a.market).toBeNull();
        expect(a.delay).toBeNull();
        expect(a.regimes).toBeNull();
        expect(a.counts).toBeNull();
        expect(a.checks).toEqual([]);
        expect(a.warnings).toEqual([]);
        expect(a.asOf).toBeNull();
    });

    it('verde guardado con fallos se degrada a dudoso y DSR 1 se acota', () => {
        const a = parseStrategyAudit(row({ veredicto: 'sin_senal_de_overfitting_detectada', dsr: 1 }))!;
        expect(a.verdict).toBe('dudoso');
        expect(a.dsr).toBe(0.9999);
    });

    it('el benchmark es referencia sin DSR, no una candidata mas', () => {
        const a = parseStrategyAudit(row(
            { estrategia: 'benchmark_spy_vol10', veredicto: 'sin_senal_de_overfitting_detectada', dsr: 1 },
            { es_benchmark: true },
        ))!;
        expect(a.verdict).toBe('referencia');
        expect(a.dsr).toBeNull();
    });

    it('prereg exploratoria no esta registrada y el contador cae a n_trials', () => {
        const a = parseStrategyAudit(row({}, { prereg: { estado: 'exploratoria' }, contador_total: undefined }))!;
        expect(a.prereg).toEqual({ registered: false, sha: null, registeredAt: null, dataUntil: null, newData: null, rulesChanged: null });
        expect(a.variants).toBe(5);
    });

    it('cifras no finitas o de tipo raro quedan en null', () => {
        const a = parseStrategyAudit(row({ dsr: 'x', n_obs: NaN }, { metricas: { sharpe: Infinity, dd_max: '-0.3' }, pbo: { pbo: 'no' }, bate_benchmark: 'si' }))!;
        expect(a.dsr).toBeNull();
        expect(a.obs).toBeNull();
        expect(a.metrics.sharpe).toBeNull();
        expect(a.metrics.maxDrawdown).toBe(-0.3);
        expect(a.pbo).toBeNull();
        expect(a.benchmarkBeaten).toBeNull();
    });

    it('lee rotación y estabilidad por tramos; en veredictos viejos quedan null', () => {
        const a = parseStrategyAudit(row({}, {
            rotacion_anual: 2.5,
            estabilidad_tramos: { segmentos: [0.5, -0.2, 0.8, 0.1], peor_sharpe: -0.2, fraccion_positiva: 0.75 },
        }))!;
        expect(a.annualTurnover).toBe(2.5);
        expect(a.segmentStability).toEqual({ positiveFraction: 0.75, worstSharpe: -0.2, segments: 4 });
        const old = parseStrategyAudit(row())!;
        expect(old.annualTurnover).toBeNull();
        expect(old.segmentStability).toBeNull();
    });

    it.each([[null], [undefined], [5], ['x'], [[]], [{}], [{ run_key: 'k' }], [{ estrategia: 'e' }], [{ estrategia: 1, run_key: 'k' }], [{ estrategia: ' ', run_key: 'k' }], [{ estrategia: 'e', run_key: '' }]])(
        'filas invalidas %j -> null', (input) => expect(parseStrategyAudit(input)).toBeNull());
});

describe('parseStrategyAudits', () => {
    it('filtra las filas invalidas y conserva el orden', () => {
        const out = parseStrategyAudits({ count: 3, verdicts: [row({ estrategia: 'a' }), null, row({ estrategia: 'b' })] });
        expect(out.map((x) => x.key)).toEqual(['a', 'b']);
    });
    it.each([[null], [{}], [{ verdicts: 'no' }], [[]], ['x']])('payload %j -> []', (p) => expect(parseStrategyAudits(p)).toEqual([]));
});

describe('parseStrategyPanel', () => {
    it('datos listos con sesiones comunes y rango', () => {
        expect(parseStrategyPanel({ count: 0, verdicts: [], panel: {
            estado: 'listo', faltan: [], sesiones_comunes: 300, desde: '2020-01-02', hasta: '2021-03-05',
        } })).toEqual({ ready: true, missing: [], commonSessions: 300, from: '2020-01-02', to: '2021-03-05', lagging: [], etfUpdate: null });
    });
    it('faltan series concretas', () => {
        const out = parseStrategyPanel({ panel: { estado: 'datos_pendientes', faltan: ['GLD', 7, ''], sesiones_comunes: 0 } });
        expect(out).toEqual({ ready: false, missing: ['GLD'], commonSessions: 0, from: null, to: null, lagging: [], etfUpdate: null });
    });
    it.each([[null], [{}], [{ panel: null }], [{ panel: { estado: 'otro' } }]])(
        'payload %j -> null', (p) => expect(parseStrategyPanel(p)).toBeNull());
});

describe('parseStrategyPanel frescura', () => {
    it('conserva rezagadas y motivo de actualizacion; descarta valores raros', () => {
        const out = parseStrategyPanel({ panel: {
            estado: 'listo', faltan: [], sesiones_comunes: 10, desde: '2026-01-01', hasta: '2026-12-07',
            rezagadas: ['EFA', 7, ''], actualizacion_etf: 'sin_clave_tiingo',
        } });
        expect(out?.lagging).toEqual(['EFA']);
        expect(out?.etfUpdate).toBe('sin_clave_tiingo');
        const raro = parseStrategyPanel({ panel: { estado: 'listo', faltan: [], actualizacion_etf: 'otra' } });
        expect(raro?.etfUpdate).toBeNull();
    });
});
