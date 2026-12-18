/**
 * Selector de periodos del NAV de cartera: solo rangos reales de la serie.
 *
 * Re-test 7,5: con 4 fotos el selector ofrecía 1S/1M/3M/6M/YTD/1A/Todo y
 * casi todos pintaban exactamente los mismos puntos; pulsar 1M o Todo no
 * cambiaba nada. Ahora un periodo solo se ofrece si pinta al menos dos
 * puntos y su serie no es idéntica a la de otro periodo (entre idénticos
 * se queda el más largo: «Todo» describe lo pintado, «1M» prometería un
 * mes que la serie no tiene). Huecos y saltos por flujo ya se declaran
 * (portfolio-nav-valoracion.test.ts); aquí se fija que el rango ofrecido
 * conserva esa honestidad: el hueco corta la línea y el flujo se explica.
 * Ejecución: node --experimental-strip-types --test scripts/portfolio-nav-periodos-reales.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { availableNavPeriods, breakNavGaps, effectiveNavPeriod, NAV_PERIODS, navFlowJumps, navGaps, windowNav } from '../lib/portfolio-nav.ts';

const DAY = 86_400_000;
const iso = (ms: number) => new Date(ms).toISOString().slice(0, 10);

/** Ventanas como las corta Cartera: una serie por periodo ofrecido. */
function periodData(dates: string[], nav: (number | null)[]) {
    return Object.fromEntries(NAV_PERIODS.map((period) => [period, windowNav(dates, nav, period)]));
}

describe('availableNavPeriods: sin rangos idénticos ni sin datos', () => {
    it('4 fotos en 3 días: un solo rango real (Todo), 1M no se ofrece', () => {
        const dates = ['2026-12-14', '2026-12-15', '2026-12-16', '2026-12-17'];
        const data = periodData(dates, [100, 101, 102, 103]);
        // Antes: 1S/1M/3M/6M/YTD/1A/Todo habilitados pintando los 4 puntos.
        assert.deepEqual(availableNavPeriods(data), ['Todo']);
        assert.equal(effectiveNavPeriod(data, '1M'), 'Todo');
    });

    it('4 fotos en 10 días: 1S distinto y Todo; 1M/3M/6M/YTD/1A idénticos a Todo fuera', () => {
        const dates = ['2026-12-07', '2026-12-10', '2026-12-14', '2026-12-17'];
        const data = periodData(dates, [100, 101, 102, 103]);
        assert.equal(data['1M'].length, 4);
        assert.deepEqual(data['1M'], data.Todo);
        assert.deepEqual(availableNavPeriods(data), ['1S', 'Todo']);
        assert.equal(effectiveNavPeriod(data, '1M'), 'Todo');
        assert.equal(effectiveNavPeriod(data, '1S'), '1S');
    });

    it('40 días semanales: 1M real, el resto colapsa en Todo y 1S sin dos puntos no sale', () => {
        const start = Date.parse('2026-11-02T00:00:00Z');
        const dates = Array.from({ length: 7 }, (_, i) => iso(start + i * 7 * DAY));
        const data = periodData(dates, dates.map((_, i) => 100 + i));
        assert.deepEqual(availableNavPeriods(data), ['1M', 'Todo']);
    });

    it('serie larga diaria: los siete rangos son distintos y se ofrecen todos', () => {
        const start = Date.parse('2024-01-01T00:00:00Z');
        const dates = Array.from({ length: 800 }, (_, i) => iso(start + i * DAY));
        const data = periodData(dates, dates.map((_, i) => 100 + i));
        assert.deepEqual(availableNavPeriods(data), [...NAV_PERIODS]);
        for (const period of NAV_PERIODS) assert.equal(effectiveNavPeriod(data, period), period);
    });

    it('dos fotos a un año: solo Todo pinta dos puntos; sin serie, ningún rango', () => {
        const data = periodData(['2025-01-01', '2026-01-02'], [100, 120]);
        assert.deepEqual(availableNavPeriods(data), ['Todo']);
        assert.deepEqual(availableNavPeriods(periodData([], [])), []);
        assert.deepEqual(availableNavPeriods(periodData(['2026-01-02'], [120])), []);
        assert.deepEqual(availableNavPeriods(periodData(['2026-01-01', '2026-01-02'], [null, null])), []);
    });

    it('huecos de NAV no crean rangos: el punto sin foto no cuenta como dato', () => {
        // 1M solo tiene una foto con NAV; Todo tiene dos. Sin interpolar.
        const dates = ['2026-01-01', '2026-12-16', '2026-12-17'];
        const data = periodData(dates, [100, null, 120]);
        assert.deepEqual(data['1M'], [{ date: '2026-12-17', value: 120 }]);
        assert.deepEqual(availableNavPeriods(data), ['Todo']);
    });

    it('propiedad: ningún par ofrecido pinta la misma serie (200 casos, semilla fija)', () => {
        let seed = 20261218;
        const rand = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
        for (let k = 0; k < 200; k++) {
            const dates: string[] = [];
            let ms = Date.parse('2024-06-01T00:00:00Z') + Math.floor(rand() * 500) * DAY;
            const n = 1 + Math.floor(rand() * 120);
            for (let i = 0; i < n; i++) {
                dates.push(iso(ms));
                ms += (1 + Math.floor(rand() * 20)) * DAY;
            }
            const nav = dates.map(() => (rand() < 0.15 ? null : 50 + rand() * 100));
            const data = periodData(dates, nav);
            const offered = availableNavPeriods(data);
            const signatures = offered.map((period) => JSON.stringify(data[period]));
            assert.equal(new Set(signatures).size, signatures.length, `k=${k} ${offered.join(',')}`);
            for (const period of offered) assert.ok(data[period].length >= 2, `k=${k} ${period}`);
            // Todo se ofrece siempre que la serie completa pinte dos puntos:
            // es el rango real completo y nunca queda tapado por un duplicado.
            if (data.Todo.length >= 2) assert.ok(offered.includes('Todo'), `k=${k}`);
        }
    });
});

describe('el rango ofrecido conserva huecos y flujos explicados', () => {
    it('hueco sin fotos: se declara y la línea se corta con null, sin interpolar', () => {
        const points = windowNav(
            ['2026-11-20', '2026-11-21', '2026-12-10', '2026-12-11'],
            [100, 101, 130, 131],
            'Todo',
        );
        assert.deepEqual(navGaps(points), [{ from: '2026-11-21', to: '2026-12-10', days: 19 }]);
        const chart = breakNavGaps(points);
        assert.ok(chart.some((point) => point.value === null), 'sin null la línea puentea el hueco');
        assert.deepEqual(
            chart.filter((point) => point.value !== null).map((point) => point.value),
            [100, 101, 130, 131],
        );
    });

    it('salto por aportación: se explica con fecha e importe, no como rentabilidad', () => {
        const points = [
            { date: '2026-12-14', value: 10_000 },
            { date: '2026-12-15', value: 15_100 },
            { date: '2026-12-16', value: 15_200 },
        ];
        assert.deepEqual(navFlowJumps(points, { '2026-12-15': 5_000 }), [
            { date: '2026-12-15', previousDate: '2026-12-14', flow: 5_000, change: 5_100 },
        ]);
    });
});

describe('Cartera pinta solo los rangos ofrecidos', () => {
    const tabs = readFileSync('components/portfolio/PortfolioTabs.tsx', 'utf8');

    it('la botonera sale de availableNavPeriods y se oculta con un solo rango', () => {
        assert.ok(tabs.includes('availableNavPeriods(periodData)'));
        assert.ok(tabs.includes('availablePeriods.length < 2'));
        assert.ok(tabs.includes('availablePeriods.map((period)'));
        assert.ok(!tabs.includes('disabled={periodData[period].length < 2}'),
            'un rango sin datos se ofrece desactivado en vez de no ofrecerse');
    });

    it('el gráfico pinta el periodo efectivo, no el elegido si ya no se ofrece', () => {
        assert.ok(tabs.includes('effectiveNavPeriod(periodData, chartPeriod)'));
    });
});
