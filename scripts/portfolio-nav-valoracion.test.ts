/**
 * Gráfico de cartera hasta la fecha de valoración (auditoría 5ab72dc7):
 * la serie verificada terminaba el 02/12 valorando el 15/12, con 3 puntos
 * (30/11–02/12) bajo «1M» y la cifra final distinta de Inicio/Cartera.
 * Ejecución: node --experimental-strip-types --test scripts/portfolio-nav-valoracion.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';

// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { breakNavGaps, downsampleNav, extendNavToValuation, isNavCalendarDate, navFlowJumps, navGaps, navUnseparatedJumps, preserveNavPoints, windowNav } from '../lib/portfolio-nav.ts';
import { readFileSync } from 'node:fs';

const dates = ['2026-11-30', '2026-12-01', '2026-12-02'];
const nav = [100_000, 101_000, 99_500];
const valuation = { date: '2026-12-15', value: 104_250.5, complete: true };

describe('extendNavToValuation: serie hasta la valoración', () => {
    it('añade un único punto real en la fecha de valoración, sin sesiones inventadas', () => {
        const out = extendNavToValuation(dates, nav, valuation);
        assert.deepEqual(out.dates, [...dates, '2026-12-15']);
        assert.deepEqual(out.nav, [...nav, 104_250.5]);
        assert.equal(out.valuationPoint, true);
        assert.equal(out.gapDays, 13);
    });

    it('1M/3M/1A se anclan a la valoración y terminan en la cifra del resumen', () => {
        const { dates: d, nav: n } = extendNavToValuation(dates, nav, valuation);
        for (const period of ['1M', '3M', '1A', 'Todo']) {
            const out = windowNav(d, n, period);
            assert.equal(out.at(-1)?.date, '2026-12-15', period);
            assert.equal(out.at(-1)?.value, 104_250.5, period);
        }
        // 1S honesto: solo la valoración (la foto anterior está a 13 días).
        assert.deepEqual(windowNav(d, n, '1S'), [{ date: '2026-12-15', value: 104_250.5 }]);
    });

    it('una foto vieja fuera de 1M ya no entra por anclar a la última foto', () => {
        const old = extendNavToValuation(['2026-10-20', '2026-12-02'], [90_000, 99_500], valuation);
        assert.deepEqual(windowNav(old.dates, old.nav, '1M').map((p) => p.date), ['2026-12-02', '2026-12-15']);
    });

    it('valoración el mismo día que la última foto: sustituye ese punto, no duplica fecha', () => {
        const out = extendNavToValuation(dates, nav, { date: '2026-12-02', value: 100_100, complete: true });
        assert.deepEqual(out.dates, dates);
        assert.equal(out.nav.at(-1), 100_100);
        assert.equal(out.gapDays, 0);
    });

    it('valoración incompleta, inválida o anterior a la serie: no se dibuja', () => {
        for (const v of [
            { ...valuation, complete: false },
            { ...valuation, value: Number.NaN },
            { ...valuation, value: 0 },
            { ...valuation, date: null },
            { ...valuation, date: '2026-12-01' },
        ]) {
            const out = extendNavToValuation(dates, nav, v);
            assert.deepEqual(out.dates, dates);
            assert.equal(out.valuationPoint, false);
        }
        assert.equal(extendNavToValuation([], [], valuation).valuationPoint, false);
    });
});

describe('huecos declarados, no interpolados', () => {
    it('13 días sin foto es hueco; un fin de semana largo (4 días) no', () => {
        const points = windowNav(
            extendNavToValuation(dates, nav, valuation).dates,
            extendNavToValuation(dates, nav, valuation).nav,
            'Todo',
        );
        assert.deepEqual(navGaps(points), [{ from: '2026-12-02', to: '2026-12-15', days: 13 }]);
        assert.deepEqual(navGaps([
            { date: '2026-12-04', value: 1 }, // viernes
            { date: '2026-12-08', value: 2 }, // martes tras festivo
        ]), []);
    });

    it('breakNavGaps inserta un null que corta la línea, sin inventar valor', () => {
        const points = [
            { date: '2026-12-01', value: 101_000 },
            { date: '2026-12-02', value: 99_500 },
            { date: '2026-12-15', value: 104_250.5 },
        ];
        assert.deepEqual(breakNavGaps(points), [
            { date: '2026-12-01', value: 101_000 },
            { date: '2026-12-02', value: 99_500 },
            { date: '2026-12-03', value: null },
            { date: '2026-12-15', value: 104_250.5 },
        ]);
    });

    it('acotar para pintar no crea huecos falsos donde había fotos diarias', () => {
        const start = Date.parse('2025-01-01T00:00:00Z');
        const daily = Array.from({ length: 400 }, (_, i) => ({
            date: new Date(start + i * 86_400_000).toISOString().slice(0, 10),
            value: 100 + i,
        }));
        const kept = downsampleNav(daily, 60);
        assert.ok(kept.length < daily.length);
        assert.equal(breakNavGaps(kept, daily).some((p) => p.value === null), false);
    });
});

describe('saltos por flujo explicados, no rentabilidad', () => {
    const points = [
        { date: '2026-12-01', value: 100_000 },
        { date: '2026-12-02', value: 101_000 },
        { date: '2026-12-03', value: 131_500 },
        { date: '2026-12-04', value: 120_000 },
        { date: '2026-12-05', value: 120_400 },
    ];
    it('aportación y retirada materiales se declaran con fecha e importe', () => {
        assert.deepEqual(navFlowJumps(points, {
            '2026-12-02': 0,
            '2026-12-03': 30_000,
            '2026-12-04': -12_000,
            '2026-12-05': 50,
        }), [
            { date: '2026-12-03', previousDate: '2026-12-02', flow: 30_000, change: 30_500 },
            { date: '2026-12-04', previousDate: '2026-12-03', flow: -12_000, change: -11_500 },
        ]);
    });
    it('sin flujo registrado no se atribuye el salto; el primer punto visible tampoco', () => {
        assert.deepEqual(navFlowJumps(points, {}), []);
        assert.deepEqual(navFlowJumps(points, { '2026-12-01': 50_000 }), []);
        assert.deepEqual(navFlowJumps(points, new Map([['2026-12-03', Number.NaN]])), []);
    });
});

describe('fechas de calendario reales', () => {
    it('31 de febrero y datetimes no son fechas de foto', () => {
        assert.equal(isNavCalendarDate('2026-12-15'), true);
        assert.equal(isNavCalendarDate('2026-02-31'), false);
        assert.equal(isNavCalendarDate('2026-12-15T10:00:00Z'), false);
        assert.equal(isNavCalendarDate(null), false);
    });
    it('una valoración fechada un día inexistente no prolonga la serie', () => {
        const out = extendNavToValuation(dates, nav, { date: '2027-02-31', value: 1, complete: true });
        assert.deepEqual(out.dates, dates);
        assert.equal(out.valuationPoint, false);
    });
    it('windowNav omite el punto de fecha inexistente en vez de rodarlo a marzo', () => {
        assert.deepEqual(
            windowNav(['2026-02-27', '2026-02-31', '2026-03-02'], [1, 2, 3], 'Todo'),
            [{ date: '2026-02-27', value: 1 }, { date: '2026-03-02', value: 3 }],
        );
    });
});

describe('saltos sin separar: hueco o valoración sin flujo', () => {
    it('salto material tras un hueco se declara sin atribuirlo', () => {
        assert.deepEqual(navUnseparatedJumps([
            { date: '2026-12-02', value: 100_000 },
            { date: '2026-12-15', value: 112_000 },
        ], { '2026-12-02': 0, '2026-12-15': 0 }), [
            { from: '2026-12-02', to: '2026-12-15', days: 13, change: 12_000, flow: 0 },
        ]);
    });
    it('hasta la valoración actual (sin flujo) también, aunque sea al día siguiente', () => {
        // La valoración prolonga la serie sin net_external_flow: un +6 %
        // puede ser mercado o una aportación; la serie no lo separa.
        assert.deepEqual(navUnseparatedJumps([
            { date: '2026-12-02', value: 100_000 },
            { date: '2026-12-03', value: 106_000 },
        ], { '2026-12-02': 0 }), [
            { from: '2026-12-02', to: '2026-12-03', days: 1, change: 6_000, flow: null },
        ]);
        assert.equal(navUnseparatedJumps([
            { date: '2026-12-02', value: 100_000 },
            { date: '2026-12-03', value: 94_000 },
        ], new Map([['2026-12-03', Number.NaN]])).length, 1);
    });
    it('entre fotos con flujo registrado el residuo es retorno verificado: no se declara', () => {
        assert.deepEqual(navUnseparatedJumps([
            { date: '2026-12-02', value: 100_000 },
            { date: '2026-12-03', value: 106_000 },
        ], { '2026-12-03': 0 }), []);
    });
    it('si el flujo registrado explica el salto tras el hueco, no se duplica la nota', () => {
        assert.deepEqual(navUnseparatedJumps([
            { date: '2026-12-02', value: 100_000 },
            { date: '2026-12-15', value: 130_500 },
        ], { '2026-12-15': 30_000 }), []);
        // Residuo material además del flujo: sí se declara, con su flujo.
        assert.deepEqual(navUnseparatedJumps([
            { date: '2026-12-02', value: 100_000 },
            { date: '2026-12-15', value: 140_000 },
        ], { '2026-12-15': 30_000 }), [
            { from: '2026-12-02', to: '2026-12-15', days: 13, change: 40_000, flow: 30_000 },
        ]);
    });
    it('cambio pequeño tras el hueco no es un salto', () => {
        assert.deepEqual(navUnseparatedJumps([
            { date: '2026-12-02', value: 100_000 },
            { date: '2026-12-15', value: 103_000 },
        ], {}), []);
    });
    it('la nota se pinta en Cartera y el motivo de margen en la fila', () => {
        const tabs = readFileSync('components/portfolio/PortfolioTabs.tsx', 'utf8');
        assert.ok(tabs.includes('data-testid="nav-chart-unseparated-jump"'));
        assert.ok(tabs.includes('navUnseparatedJumps(points, flowByDate)'));
        const signals = readFileSync('components/portfolio/HoldingSignals.tsx', 'utf8');
        assert.ok(signals.includes('data-testid="fair-value-no-margin-reason"'));
        assert.ok(signals.includes('fairValueGapAbsenceReason(price, priceCurrency, fair)'));
    });
});

describe('preserveNavPoints: las notas citan fechas que el gráfico enseña', () => {
    it('reincorpora la foto explicada que el acotado dejó fuera, sin duplicar', () => {
        const start = Date.parse('2025-01-01T00:00:00Z');
        const daily = Array.from({ length: 400 }, (_, i) => ({
            date: new Date(start + i * 86_400_000).toISOString().slice(0, 10),
            value: 100 + i,
        }));
        const kept = downsampleNav(daily, 60);
        const explained = daily[123].date;
        const out = preserveNavPoints(kept, daily, [explained, daily[0].date, '2099-01-01']);
        assert.ok(out.some((point) => point.date === explained));
        assert.equal(out.filter((point) => point.date === daily[0].date).length, 1);
        assert.deepEqual(out.map((point) => point.date), [...out.map((point) => point.date)].sort());
        assert.deepEqual(preserveNavPoints(kept, daily, []), kept);
    });
    it('Cartera conserva los puntos explicados y una sola caja de notas', () => {
        const tabs = readFileSync('components/portfolio/PortfolioTabs.tsx', 'utf8');
        assert.ok(tabs.includes('preserveNavPoints(downsampleNav(points), points, explainedDates)'));
        assert.equal(tabs.split('data-testid="nav-chart-gap"').length - 1, 1);
        assert.ok(!tabs.includes('role="note" className="mt-2 rounded-lg'));
        const home = readFileSync('components/PersonalizedOverview.tsx', 'utf8');
        assert.ok(home.includes('fairValueGapAbsenceReason(holding.currentPrice, holding.nativeCurrency, fair)'));
        assert.ok(home.includes('formatPrice(fair.value, fair.currency)'));
    });
});
