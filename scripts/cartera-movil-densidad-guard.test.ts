/**
 * Densidad Cartera en móvil (<sm), pasada tipo móvil 6/10: gráfico y
 * distribución bien, pero demasiada densidad antes de llegar a ellos y
 * MWRR/XIRR no calculable + coste «en revisión» en primer plano.
 * Jerarquía: patrimonio (cabecera) → vistazo → alerta → día → gráfico +
 * distribución; lo secundario (explicación por nivel, frescura, detalle
 * de valoración, rayos X, alcance/coste) después, solo con order en
 * móvil. Escritorio conserva el orden y las líneas de siempre.
 * Ejecución: node --experimental-strip-types --test scripts/cartera-movil-densidad-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const tabs = readFileSync('components/portfolio/PortfolioTabs.tsx', 'utf8');
const glance = readFileSync('components/portfolio/PortfolioAtAGlance.tsx', 'utf8');
const holdings = readFileSync('components/portfolio/PortfolioHoldings.tsx', 'utf8');
const allocation = readFileSync('components/portfolio/PortfolioAllocation.tsx', 'utf8');

describe('resumen móvil: esenciales primero, secundario después (solo <sm)', () => {
    it('order móvil 1..9 y envoltorios contents solo en móvil', () => {
        assert.match(tabs, /<TabsContent value="resumen" className="mt-0 flex min-w-0 flex-col/);
        assert.match(tabs, /<div className="max-sm:contents">\s*<PortfolioAtAGlance[^>]*mobileHierarchy \/>/);
        assert.match(tabs, /<div className="max-sm:contents">\{dailyDecision\}<\/div>/);
        // Día (3) antes que gráfico/distribución (4); frescura (6),
        // detalle (7), rayos X (8) y alcance/coste (9) después.
        assert.match(tabs, /<PortfolioDailyDecision summary=\{summary\} className="max-sm:order-3" \/>/);
        assert.match(tabs, /grid grid-cols-1 items-start gap-4 max-sm:order-4 lg:grid-cols-2/);
        assert.match(tabs, /mode="warnings" className="max-sm:order-6"/);
        assert.match(tabs, /<div className="max-sm:order-7">\{dataNoticeDetails\}<\/div>/);
        assert.match(tabs, /<div className="max-sm:order-8">\{xrayPanel\}<\/div>/);
        assert.match(tabs, /<div className="mb-6 max-sm:order-9">/);
        // Vistazo (1), alerta (2) y explicación por nivel tras el gráfico (5).
        assert.match(glance, /mobileHierarchy \? 'max-sm:order-1'/);
        assert.match(glance, /mobileHierarchy \? 'max-sm:order-2'/);
        assert.match(glance, /mobileHierarchy \? 'max-sm:order-5'/);
    });

    it('ningún order sin max-sm: escritorio no se reordena', () => {
        for (const src of [tabs, glance]) {
            const sinMovil = src.replace(/max-sm:order-[1-9]/g, '');
            assert.doesNotMatch(sinMovil, /className=[^>]*\border-[1-9]\b/);
        }
    });
});

describe('MWRR/XIRR no calculable y coste en revisión fuera del primer plano móvil', () => {
    it('motivo largo tras la (i) en móvil, visible en escritorio', () => {
        assert.match(glance, /<span className="sm:hidden">\s*<InfoTip label=\{ti\('portfolio\.summary\.headlineReturnTitle'\)\}>\s*<p className="max-w-xs text-sm">\{unavailableText\}<\/p>/);
        assert.match(glance, /data-testid="portfolio-headline-return-unavailable"/);
        assert.match(glance, /text-gray-500 max-sm:hidden" data-testid="portfolio-headline-return-unavailable"/);
    });

    it('línea duplicada de coste sin dato fuera en móvil, intacta en escritorio', () => {
        assert.match(glance, /text-gray-500 max-sm:hidden" data-testid="portfolio-return-nodata-reason"/);
        // La ganancia sobre coste (cifra que cuadra) no se oculta en ningún ancho.
        assert.doesNotMatch(glance, /max-sm:hidden[^>]*data-testid="portfolio-gain-on-cost"/);
        assert.match(glance, /data-testid="portfolio-gain-on-cost"/);
    });
});

describe('posiciones móvil: esencial visible, secundario en Detalle', () => {
    it('cantidad, coste medio, fiscal y desde viven dentro del details de la tarjeta', () => {
        const card = holdings.slice(holdings.indexOf('const HoldingCard'), holdings.indexOf('/** Fila de una posición'));
        const detailsAt = card.indexOf('<details');
        assert.ok(detailsAt > 0);
        for (const key of ['colQuantity', 'colAverage', 'colFiscal', 'colSince']) {
            assert.ok(card.indexOf(key) > detailsAt, key);
        }
        // Precio, valor, peso y G/P siguen visibles sin tocar.
        for (const key of ['colCurrent', 'colValue', 'colWeight', 'colGain']) {
            assert.ok(card.indexOf(key) < detailsAt, key);
        }
        // El Detalle existe también en Simple (showSignals solo añade señales).
        assert.doesNotMatch(card, /\{showSignals \? \(\s*<details/);
        assert.match(card, /\{showSignals \? \(<>/);
    });

    it('caja sin filas guion de peso/G-P y distribución sin texto pequeño', () => {
        assert.doesNotMatch(holdings, /colWeight'\)\}<\/dt><dd className="text-gray-500">\{ABSENCE_TOKEN\}/);
        assert.doesNotMatch(allocation, /text-xs/);
    });
});
