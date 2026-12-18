/**
 * Huecos sesión móvil (Cartera): la tira de pestañas no pelea con el
 * scroll, el gráfico NAV se pinta acotado y tocar un enlace no dispara
 * una precarga que compita con la navegación.
 * Ejecución: node --experimental-strip-types --test scripts/huecos-cartera-movil-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { downsampleNav } from '../lib/portfolio-nav.ts';

describe('downsampleNav: serie acotada sin inventar puntos', () => {
    it('serie corta pasa intacta', () => {
        const points = [{ date: '2026-01-01', value: 1 }, { date: '2026-01-02', value: 2 }];
        assert.equal(downsampleNav(points), points);
    });

    it('años de fotos diarias quedan en <=240 con primero, último y extremos', () => {
        const points = Array.from({ length: 3000 }, (_, i) => ({
            date: `d${i}`,
            value: 100 + Math.sin(i / 50) * 10 + (i === 1234 ? -80 : 0) + (i === 2345 ? 90 : 0),
        }));
        const out = downsampleNav(points);
        assert.ok(out.length <= 240, String(out.length));
        assert.equal(out[0], points[0]);
        assert.equal(out.at(-1), points.at(-1));
        // Extremos globales conservados (mínimo en 1234, máximo en 2345).
        assert.ok(out.includes(points[1234]));
        assert.ok(out.includes(points[2345]));
        // Orden cronológico y solo fotos reales.
        const indexes = out.map((point) => points.indexOf(point));
        assert.deepEqual(indexes, [...indexes].sort((a, b) => a - b));
    });
});

describe('pestañas móviles: el scroll no recentra la activa', () => {
    const tabs = readFileSync('components/ui/tabs.tsx', 'utf8');

    it('sin listener de scroll que recentre ni gutter que tape texto', () => {
        assert.ok(!tabs.includes('addEventListener("scroll"'));
        assert.ok(!tabs.includes('ChevronRight'));
        assert.ok(!tabs.includes('snap-x'));
        assert.ok(!tabs.includes('snap-start'));
        // En móvil cada pestaña conserva su ancho de etiqueta (flex-none);
        // flex-1 con base 0 las comprimía hasta solapar el texto.
        assert.ok(tabs.includes('flex-none shrink-0'));
    });

    it('la activa se trae a la vista al montar/cambiar, no al desplazar', () => {
        assert.ok(tabs.includes('new MutationObserver(scrollActiveIntoView)'));
        assert.ok(tabs.includes('new ResizeObserver(scrollActiveIntoView)'));
    });
});

describe('IntentLink: tocar no precarga compitiendo con la navegación', () => {
    const intent = readFileSync('components/layout/IntentLink.tsx', 'utf8');

    it('sin onTouchStart que active la precarga', () => {
        assert.ok(!intent.includes('onTouchStart'));
        // Forma vigente: la precarga de escritorio usa pointerenter.
        assert.ok(intent.includes('onPointerEnter'));
        assert.ok(intent.includes('onFocus'));
    });
});

describe('gráfico NAV de Cartera usa la serie acotada', () => {
    it('PortfolioTabs acota antes de formatear y la tabla no repite claves', () => {
        const tabs = readFileSync('components/portfolio/PortfolioTabs.tsx', 'utf8');
        // Forma vigente: acota Y rompe huecos (la valoración actual no dibuja
        // tramo falso); los puntos aislados se keyan por índice sobre chartData.
        assert.ok(tabs.includes('breakNavGaps(preserveNavPoints(downsampleNav(points), points, explainedDates), points).map'));
        const chart = readFileSync('components/portfolio/PortfolioNavChart.tsx', 'utf8');
        assert.ok(chart.includes('key={index}'));
    });

    it('la carga del gráfico tiene plazo y reintento, no esqueleto eterno', () => {
        const tabs = readFileSync('components/portfolio/PortfolioTabs.tsx', 'utf8');
        assert.ok(tabs.includes('fallback={<TimedTabFallback timeoutMs={CHART_TIMEOUT_MS} skeleton={<NavChartLoading />} />}'));
        // Sin el hook duplicado que desplazaba un contenedor no desplazable.
        assert.ok(!tabs.includes('useActiveTabVisible'));
    });

    it('Inicio declara el denominador del recorte de posiciones', () => {
        const home = readFileSync('components/PersonalizedOverview.tsx', 'utf8');
        assert.ok(home.includes("t('home.portfolio.shownScope'"));
        assert.ok(home.includes('total: portfolioSummary.holdings.length'));
    });
});
