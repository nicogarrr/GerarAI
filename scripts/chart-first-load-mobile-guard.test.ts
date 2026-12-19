import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

/**
 * Guard: primera carga y lectura móvil del gráfico de la ficha.
 *
 * - Sin cascada de chunks: el motor y el componente se piden en paralelo;
 *   en serie sumaban dos viajes de red antes del primer píxel.
 * - La reserva de carga reproduce la geometría final (lienzo 340/440/520
 *   + cabecera + conmutador + lectura + rangos ≈ 640/704/784px); la caja
 *   genérica de 400px desplazaba todo lo de debajo >200px al llegar.
 * - La lectura OHLC es la respuesta al tocar el lienzo: visible también
 *   en móvil (no oculta bajo sm) y con altura reservada, para que
 *   envolver a dos líneas o aparecer el chip de eventos (objetivo
 *   táctil de 44px) no empuje el lienzo.
 */
describe('gráfico: primera carga en paralelo y lectura móvil completa', () => {
    const chunks = readFileSync('components/research/technical-chart-chunks.ts', 'utf8');
    const workspace = readFileSync('components/research/CompanyTechnicalWorkspace.tsx', 'utf8');
    const skeleton = readFileSync('components/research/CompanyHeaderQuoteSkeleton.tsx', 'utf8');
    const chart = readFileSync('components/research/CompanyTechnicalChart.tsx', 'utf8');

    it('motor y componente se piden en paralelo, no en cascada', () => {
        assert.match(chunks, /loadTechnicalChart = \(\) => \{[\s\S]*loadChartEngine\(\)[\s\S]*return import\('\.\/CompanyTechnicalChart'\);/);
    });

    it('las dos reservas de carga comparten la geometría final', () => {
        for (const source of [workspace, skeleton]) {
            assert.ok(source.includes('h-[40rem]') && source.includes('sm:h-[44rem]') && source.includes('xl:h-[49rem]'));
            assert.ok(!source.includes('h-[400px]'));
        }
    });

    it('la lectura OHLC se ve en móvil y reserva su altura', () => {
        assert.ok(!chart.includes('<span className="hidden sm:inline">O '), 'OHLC no oculto en móvil');
        assert.match(chart, /data-testid="chart-readout"/);
        assert.ok(chart.includes('min-h-11 flex-wrap'), 'altura de lectura reservada');
        assert.ok(chart.includes('inline-flex min-h-11 items-center gap-1 rounded-full'), 'chip de eventos con objetivo táctil de 44px');
    });
});
