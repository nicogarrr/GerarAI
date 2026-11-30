import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
const src = (path: string) => readFileSync(path, 'utf8');
describe('production mobile follow-up touch controls', () => {
    it('enlarges remaining standalone links and disclosures locally', () => {
        for (const path of ['components/research/NewsHeadline.tsx', 'components/historical-stress/HistoricalStressView.tsx', 'components/research/CompanyTechnicalChart.tsx', 'app/(root)/cuellos/page.tsx', 'app/(root)/ownership/page.tsx']) {
            expect(src(path)).toContain('min-h-11');
        }
        expect(src('components/insider/InsiderFeed.tsx')).toContain('inline-flex min-h-11 min-w-11 items-center gap-1');
        expect(src('components/markets/LiveMarketsPanel.tsx')).toContain('<Button className="min-w-11" variant="ghost"');
    });
    it('keeps sotp edit inputs at 44px touch targets (375px)', () => {
        // Medido en produccion a 375px (valoracion): los inputs del formulario
        // SOTP median 40px de alto. Fix scoped (el Input compartido no se toca).
        const sotp = src('components/research/SotpBreakdownSection.tsx');
        const total = (sotp.match(/<Input /g) || []).length;
        const tactile = (sotp.match(/<Input className="min-h-11" /g) || []).length;
        expect(total).toBeGreaterThan(0);
        expect(tactile).toBe(total);
    });
    it('keeps fuentes import/upload inputs at 44px touch targets (375px)', () => {
        // Medido en produccion a 375px (vista fuentes): los 4 inputs de los
        // paneles «Subir fuente primaria» e «Importar desde URL» median 40px
        // (w=267 h=40). Fix scoped (el Input compartido no se toca).
        const ficha = src('app/(root)/research/[ticker]/page.tsx');
        const addSource = ficha.split('data-testid="add-source"')[1] ?? '';
        const total = (addSource.match(/<Input /g) || []).length;
        const tactile = (addSource.match(/<Input className="min-h-11" /g) || []).length;
        expect(total).toBeGreaterThan(0);
        expect(tactile).toBe(total);
    });
    it('keeps share-capital source links and pager at 44px touch targets (375px)', () => {
        // Medido en produccion a 375px (deploy 3, vista finanzas): los enlaces
        // de fuente «SEC · fecha · Presentado» median 14px y los botones del
        // paginador «Anterior»/«Siguiente» 20px.
        const panel = src('components/research/ShareCapitalPanel.tsx');
        expect(panel).toContain('className="inline-flex min-h-11 items-center text-xs text-teal-300"');
        const pagers = panel.match(/<button className="inline-flex min-h-11 min-w-11 items-center justify-center text-teal-300 disabled:text-gray-600"/g) ?? [];
        expect(pagers).toHaveLength(2);
    });
    it('keeps driver-assumptions form inputs at 44px touch targets (375px)', () => {
        // Medido en produccion a 375px (deploy 3, vista valoracion): los 5
        // inputs del formulario «nueva version» de supuestos median 40px.
        // Fix scoped (el Input compartido no se toca).
        const section = src('components/research/sections/DriverAssumptionsSection.tsx');
        const total = (section.match(/<Input /g) || []).length;
        const tactile = (section.match(/<Input className="min-h-11" /g) || []).length;
        expect(total).toBeGreaterThan(0);
        expect(tactile).toBe(total);
    });
    it('keeps seguimiento panel links at 44px touch targets (375px)', () => {
        // Medido en produccion a 375px (vista seguimiento, AAPL): «Ver Form 4»
        // y «Ver PTR» 14px, «Ver todos los politicos» 14px, «13F original» 14px,
        // «Form 4 original» 20px, «SEC Form N-PORT» 14px y los nombres de fondos
        // e inversores 20px. Fix: inline-flex min-h-11 (nombres tambien min-w-11).
        const FIX = 'inline-flex min-h-11 items-center text-teal-300 underline';
        for (const path of ['components/research/InsidersSection.tsx', 'components/research/PoliticiansSection.tsx', 'components/research/FundHoldersPanel.tsx', 'components/research/InstitutionalHoldersPanel.tsx', 'app/(root)/research/[ticker]/page.tsx']) {
            expect(src(path)).toContain(FIX);
        }
        const NAME = 'inline-flex min-h-11 min-w-11 items-center truncate text-sm font-medium text-teal-300 hover:text-teal-200';
        expect(src('components/research/FundHoldersPanel.tsx')).toContain(NAME);
        expect(src('components/research/InstitutionalHoldersPanel.tsx')).toContain(NAME);
    });
    it('keeps input sizing scoped instead of changing shared input behavior', () => {
        expect(src('components/ui/input.tsx')).toContain('border-gray-600 h-10');
        expect(src('app/(root)/research/news/page.tsx')).toContain('<Input className="min-h-11"');
        expect(src('app/(root)/research/sources/page.tsx')).toContain('<Input className="min-h-11"');
        expect(src('app/(root)/portfolio/intelligence/page.tsx')).toContain('className="min-h-11 w-24"');
    });
});
