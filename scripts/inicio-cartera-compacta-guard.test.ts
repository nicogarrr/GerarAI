/**
 * Inicio compacto (captura 2026-12-14: «Tu cartera hoy» enorme y vacía):
 * la explicación del guion de G/P va tras la (i), las fechas en una línea,
 * sin párrafos ni vacíos py-8 ocupando pantalla por un N/D.
 * Ejecución: node --experimental-strip-types --test scripts/inicio-cartera-compacta-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const home = readFileSync('components/PersonalizedOverview.tsx', 'utf8');

describe('Tu cartera hoy compacta', () => {
    it('la explicación sin base de coste vive tras la (i), no en un párrafo', () => {
        assert.match(home, /<InfoTip label=\{t\('portfolio\.summary\.headlineReturnTitle'\)\}>/);
        assert.match(home, /home-headline-return/);
        assert.doesNotMatch(home, /<p className="text-sm text-gray-400">\s*\{portfolioSummary\.holdings\.every/);
        assert.doesNotMatch(home, /insight\.kind === 'movement' && insight\.partial && \(\s*<p/);
    });

    it('sin espaciados de tarjeta vacía (space-y-5 / py-8) en Inicio', () => {
        assert.doesNotMatch(home, /space-y-5/);
        assert.doesNotMatch(home, /text-center py-8/);
    });

    it('desglose del neto, foto de caja e instante de cálculo comparten párrafo con sus testids', () => {
        assert.match(home, /data-testid="portfolio-valued-at"/);
        assert.match(home, /data-testid="portfolio-cash-positions-as-of"/);
        assert.match(home, /data-testid="portfolio-net-worth-breakdown"/);
        // Un solo <p> de metadatos: desglose, as-of y valuedAt van como
        // spans dentro, no como párrafos sueltos que agrandan la tarjeta.
        const meta = home.slice(home.indexOf('portfolio-net-worth-breakdown') - 400, home.indexOf('portfolio-valued-at') + 200);
        assert.equal((meta.match(/<p /g) ?? []).length, 1);
    });

    it('la acción de registrar el coste comparte fila con Revisar', () => {
        const foot = home.slice(home.indexOf("home.portfolio.noCostBasisAction") - 600, home.indexOf("home.portfolio.noCostBasisAction") + 600);
        assert.match(foot, /flex flex-wrap items-center/);
    });
});
