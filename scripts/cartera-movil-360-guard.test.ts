/**
 * Cartera movil 360-390 px (captura: bloque de rentabilidad con hueco
 * enorme y explicacion larga en media columna): valor primero,
 * explicacion tras la (i) o a ancho completo bajo el valor, y ninguna
 * tarjeta estirada a la altura de su vecina.
 * Ejecucion: node --experimental-strip-types --test scripts/cartera-movil-360-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const glance = readFileSync('components/portfolio/PortfolioAtAGlance.tsx', 'utf8');
const home = readFileSync('components/PersonalizedOverview.tsx', 'utf8');
const tearsheet = readFileSync('components/portfolio/PortfolioTearsheet.tsx', 'utf8');
const summary = readFileSync('components/portfolio/PortfolioSummary.tsx', 'utf8');

describe('cartera movil 360-390: sin huecos ni explicacion en media columna', () => {
    it('rentabilidad a ancho completo en movil y tarjetas sin estirar', () => {
        assert.match(glance, /grid-cols-2 items-start gap-2/);
        assert.match(glance, /col-span-2 min-w-0 \$\{hideNetWorth \? 'sm:col-span-1' : 'lg:col-span-1'\}/);
        // Con patrimonio: tambien a ancho completo hasta lg (sin media fila vacia).
        assert.match(glance, /<PortfolioNetWorth summary=\{summary\} className="col-span-2 min-w-0 lg:col-span-1" \/>/);
    });

    it('riesgo: motivo corto visible y conteo largo tras la (i)', () => {
        const risk = glance.slice(glance.indexOf('function RiskCell'), glance.indexOf('function HeadlineReturnCell'));
        assert.ok(risk.indexOf("ti('portfolio.glance.riskInsufficient')") < risk.indexOf('<InfoTip'));
        assert.ok(risk.indexOf('<InfoTip') < risk.indexOf('insufficientNote'));
        assert.ok(risk.indexOf('<InfoTip') < risk.indexOf('snapshotCountUnavailable'));
    });

    it('inicio: valores primero y periodo/ganancia a ancho completo debajo', () => {
        assert.doesNotMatch(home, /items-end gap-x-3 gap-y-2/);
        const value = home.indexOf('data-testid="home-headline-return"');
        const detail = home.indexOf('data-testid="home-headline-return-detail"');
        const period = home.indexOf('data-testid="home-headline-return-period"');
        const gain = home.indexOf('data-testid="home-gain-on-cost"');
        assert.ok(value > 0 && value < detail && detail < period && period < gain);
    });

    it('tearsheet: 2 celdas por fila en 360-390, tercera a ancho completo, sin texto pequeno', () => {
        assert.match(tearsheet, /'grid-cols-2 min-\[420px\]:grid-cols-3'/);
        assert.match(tearsheet, /col-span-2 min-\[420px\]:col-span-1/);
        assert.doesNotMatch(tearsheet, /text-xs/);
    });

    it('resumen: tarjetas sin estirar a la altura de la vecina', () => {
        assert.match(summary, /grid grid-cols-1 items-start min-\[420px\]:grid-cols-2/);
    });
});
