import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// PR-F del triaje a11y 3-dic-2026: los tres forms GET de filtro que quedaban
// sin nombre accesible (estrés histórico, inteligencia de cartera y
// calendario de dividendos). Patrón ya aplicado en sources / screeners /
// knowledge-graph / FinancialTerminalSection: aria-label con clave dedicada
// filterFormAria. Cada uno de estos forms es el único de su página, así que
// no hace falta interpolación; el nombre describe la acción visible del
// formulario.
const stress = readFileSync('app/(root)/portfolio/stress/page.tsx', 'utf8');
const intelligence = readFileSync('app/(root)/portfolio/intelligence/page.tsx', 'utf8');
const dividendos = readFileSync('app/(root)/calendar/dividendos/page.tsx', 'utf8');
const esP = JSON.parse(readFileSync('lib/i18n/messages/es/portfolio.json', 'utf8'));
const enP = JSON.parse(readFileSync('lib/i18n/messages/en/portfolio.json', 'utf8'));
const esC = JSON.parse(readFileSync('lib/i18n/messages/es/calendar.json', 'utf8'));
const enC = JSON.parse(readFileSync('lib/i18n/messages/en/calendar.json', 'utf8'));

const linesWith = (source: string, needle: string): string[] =>
    source.split('\n').filter((line) => line.includes(needle));

describe('forms GET de filtro: cada uno lleva su nombre accesible en la línea del form', () => {
    it('/portfolio/stress (analizar una empresa)', () => {
        const lines = linesWith(stress, 'method="get"');
        expect(lines).toHaveLength(1);
        expect(lines[0]).toContain("aria-label={ti('portfolio.stressPage.filterFormAria')}");
    });

    it('/portfolio/intelligence (cambiar los años)', () => {
        // Ahora conviven tres forms GET (años + elegir benchmark + benchmark
        // personalizado): todos llevan nombre accesible y son distintos.
        const lines = linesWith(intelligence, 'method="get"');
        expect(lines).toHaveLength(3);
        for (const line of lines) expect(line).toContain('aria-label={ti(');
        expect(lines.filter((line) => line.includes("aria-label={ti('portfolio.intelligence.filterFormAria')}"))).toHaveLength(1);
        const names = lines.map((line) => line.match(/aria-label=\{ti\('([^']+)'\)\}/)?.[1]);
        expect(new Set(names).size).toBe(3);
    });

    it('/calendar/dividendos (filtrar el calendario)', () => {
        const lines = linesWith(dividendos, 'method="get"');
        expect(lines).toHaveLength(1);
        expect(lines[0]).toContain("aria-label={ti('calendar.dividends.filterFormAria')}");
    });
});

describe('las claves filterFormAria existen en es y en con valores exactos', () => {
    it('portfolio', () => {
        expect(esP.stressPage.filterFormAria).toBe('Analizar el estrés histórico de una empresa');
        expect(esP.intelligence.filterFormAria).toBe('Cambiar los años del análisis');
        expect(enP.stressPage.filterFormAria).toBe("Analyze a company's historical stress");
        expect(enP.intelligence.filterFormAria).toBe('Change the analysis years');
    });

    it('calendar', () => {
        expect(esC.dividends.filterFormAria).toBe('Filtrar el calendario de dividendos');
        expect(enC.dividends.filterFormAria).toBe('Filter the dividend calendar');
    });
});
