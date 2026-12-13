import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const src = (p: string) => readFileSync(p, 'utf8');

// A22 UX móvil + a11y: estas tablas anchas (540-720 px) deslizaban en móvil
// con affordance visual, pero sin región enfocable el contenido de la derecha
// era inalcanzable con teclado (WCAG 2.1.1) y sin nombre para el lector.
// Fiscalidad ya lo dejó anotado A21; se cierra la clase en las tablas crudas
// que no usan ui/Table (que sí trae regionLabel) ni OverflowScrollRegion.
// Etiquetas: claves i18n existentes (título/caption de cada tabla), ninguna nueva.
const CASES: Array<[string, string]> = [
    ['components/taxes/FilingSections.tsx', "aria-label={t('taxes.filing.dividendsTableToggle'"],
    ['components/taxes/FilingSections.tsx', "aria-label={t('taxes.filing.realizedTableToggle'"],
    ['components/taxes/TaxHarvestView.tsx', "aria-label={t('taxes.harvest.candidatesTitle')}"],
    ['components/proPicks/DcaBacktestPanel.tsx', "aria-label={t('propicks.dcaBacktest.caption')}"],
    ['components/research/MoatRankingTable.tsx', "aria-label={ti('research.moat.ranking.evaluatedTitle')}"],
    ['components/portfolio/WhatIfScenarioPanel.tsx', "aria-label={ti('portfolio.whatIf.results')}"],
];

describe('A22 tablas anchas: región con scroll alcanzable por teclado', () => {
    it.each(CASES)('%s anuncia su región (%s)', (file, label) => {
        const code = src(file);
        expect(code).toContain(label);
        expect(code).toContain('role="region" tabIndex={0}');
        expect(code).toContain('scroll-affordance-x');
    });

    it('TrackRecordView pasa el nombre de la tabla a la región compartida', () => {
        // El contrato del DOM (foco, nombre, tabla y pista de scroll) se prueba
        // abriendo el histórico en propicks/TrackRecordView.test.tsx, caso A22.
        expect(src('components/proPicks/TrackRecordView.tsx')).toMatch(
            /<OverflowScrollRegion\b[^>]*\blabel=\{t\('propicks\.trackRecord\.caption'\)\}/,
        );
    });

    it('las cabeceras de fiscalidad y What-If llevan scope=col', () => {
        for (const file of ['components/taxes/FilingSections.tsx', 'components/portfolio/WhatIfScenarioPanel.tsx']) {
            const code = src(file);
            const ths = code.match(/<th[\s>]/g) ?? [];
            const scoped = code.match(/<th scope="col"/g) ?? [];
            expect(scoped.length, file).toBe(ths.length);
        }
    });
});
