/**
 * Coherencia Cartera/Inicio (auditoría 6041149c): el gráfico declara su
 * corte frente a la valoración, una sola cuenta al 100 % no se lee como
 * «ninguna supera el 85 %», el contador de Exposiciones cuadra con la
 * lista, What-If precarga de verdad (no un placeholder que se rechaza),
 * la fecha del Laboratorio es dd/mm/aaaa visible y el conteo de revisión
 * fiscal no suma flag + lista.
 * Ejecución: node --experimental-strip-types --test scripts/cartera-coherencia-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path: string) => readFileSync(new URL(`../${path}`, import.meta.url), 'utf8');

describe('cartera coherencia', () => {
    it('gráfico NAV declara rango y corte frente a la valoración', () => {
        const tabs = read('components/portfolio/PortfolioTabs.tsx');
        assert.match(tabs, /nav-chart-cutoff/);
        assert.match(tabs, /chartCutoffMismatch/);
        // El punto de valoración se fecha por sus componentes, no por
        // el instante de cálculo, y la fecha viaja ISO al gráfico (que
        // formatea): pasarla formateada dejaba tabla/resumen en N/D.
        assert.doesNotMatch(tabs, /valuedAt=\{summary\.valuedAt\}/);
        assert.match(tabs, /positionsNewest/);
        assert.doesNotMatch(tabs, /date: f\.formatMarketDate\(date/);
    });

    it('cuenta única al 100 % no usa el texto «ninguna supera»', () => {
        const page = read('app/(root)/portfolio/intelligence/page.tsx');
        assert.match(page, /xrayCuentaUnicaSola/);
        assert.match(page, /rmStressBelowMinus100/);
    });

    it('contador de alertas = total listado + altas', () => {
        const risk = read('components/risk/RiskDashboardView.tsx');
        assert.match(risk, /formatCount\(alerts\.length/);
        assert.match(risk, /formatCount\(highAlerts/);
    });

    it('What-If empieza sin cantidad (no propone vender todo) y con atajos %', () => {
        const sim = read('components/portfolio/WhatIfSimulator.tsx');
        // Contrato vigente (invertido a propósito): la cantidad empieza VACÍA —
        // precargar la posición entera se leía como propuesta de venderla
        // toda. La elige la persona o los atajos %.
        assert.match(sim, /const \[quantity, setQuantity\] = useState\(''\)/);
        assert.match(sim, /setQuantity\(whatIfDefaultQuantity\(\(selected\.quantity \* percent\) \/ 100\)\)/, 'atajos % presentes');
        assert.doesNotMatch(sim, /placeholder=\{selected \? String\(selected\.quantity\)/);
        assert.doesNotMatch(sim, /placeholder=\{selected\?\.currentPrice/);
    });

    it('Laboratorio: fecha visible dd/mm/aaaa, persistida ISO', () => {
        const lab = read('components/portfolio/LaboratorioP13.tsx');
        assert.match(lab, /placeholder="dd\/mm\/aaaa"/);
        assert.doesNotMatch(lab, /type="date"/);
        assert.match(lab, /revisionIso\(nuevaRevision\)/);
    });

    it('revisión fiscal no suma el flag a la lista', () => {
        const taxes = read('components/taxes/TaxesView.tsx');
        assert.doesNotMatch(taxes, /filingManualReview\.length \+ \(summaryRaw\.manual_review/);
    });

    it('claves nuevas en es y en', () => {
        for (const lang of ['es', 'en']) {
            const portfolio = read(`lib/i18n/messages/${lang}/portfolio.json`);
            for (const key of ['chartRange', 'chartCutoffMismatch', 'xrayCuentaUnicaSola', 'rmStressBelowMinus100']) {
                assert.ok(portfolio.includes(`"${key}"`), `${lang} ${key}`);
            }
            assert.ok(read(`lib/i18n/messages/${lang}/risk.json`).includes('"totalMany"'));
        }
    });
});
