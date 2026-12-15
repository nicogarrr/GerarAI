/**
 * Cartera · valoración sin duplicados (r62):
 * - Previsión no es otra «valoración de la cartera»: valor total en
 *   Resumen, valor justo por posición en Posiciones, escenarios en
 *   Previsión. Sin banner de cobertura repetido sobre el panel.
 * - Fechas caja/posiciones una sola vez (tarjeta de valor total).
 * - Sin dato: guion discreto; el motivo vive en cobertura/excluidas/(i),
 *   no como «N/D» repetido por celda ni texto amarillo/rojo de ruido.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const read = (rel: string) => readFileSync(join(process.cwd(), rel), 'utf8');

describe('r62 cartera valoración', () => {
    it('Previsión: sin banner de cobertura duplicado ni título de valoración', () => {
        const tabs = read('components/portfolio/PortfolioTabs.tsx');
        expect(tabs).not.toContain('forecastLowCoverage');
        const es = JSON.parse(read('lib/i18n/messages/es/portfolio.json'));
        const en = JSON.parse(read('lib/i18n/messages/en/portfolio.json'));
        expect(es.tabs.forecastTitle).toBe('Previsión por escenarios');
        expect(en.tabs.forecastTitle).toBe('Scenario forecast');
        expect(es.tabs.forecastLowCoverage).toBeUndefined();
        expect(en.tabs.forecastLowCoverage).toBeUndefined();
        expect(es.forecast.scenarioMissing).toBeTruthy();
        expect(en.forecast.scenarioMissing).toBeTruthy();
    });

    it('fechas caja/posiciones solo en la tarjeta de valor total', () => {
        expect(read('components/portfolio/PortfolioSummary.tsx')).not.toContain('cashPositionsAsOf');
        expect(read('components/portfolio/PortfolioAtAGlance.tsx')).toContain('cashPositionsAsOf');
    });

    it('previsión y valor justo: guion discreto, motivo tras (i)/cobertura', () => {
        const forecast = read('components/portfolio/PortfolioForecast.tsx');
        expect(forecast).not.toContain("ti('common.na')");
        expect(forecast).toContain('scenarioMissing');
        const holdings = read('components/portfolio/PortfolioHoldings.tsx');
        expect(holdings).toContain('fairValueCoverageHelp');
        expect(holdings).toContain('InfoTip');
        const signals = read('components/portfolio/HoldingSignals.tsx');
        expect(signals).not.toContain("holdingSignals.noFairValue')}");
        for (const src of [forecast, holdings, signals]) {
            expect(src).not.toMatch(/amber|yellow/);
        }
    });
});
