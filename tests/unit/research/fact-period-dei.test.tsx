import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import { FactTable } from '@/components/research/FactsPanels';
import type { ResearchFact } from '@/lib/actions/research.actions';

/**
 * La ingesta SEC guarda las acciones en circulación de portada
 * (dei:EntityCommonStockSharesOutstanding) con period «<fin>:DEI» y
 * fiscal_year NULL. La ficha pintaba ese sufijo interno en crudo
 * («2025-11-14:DEI») en el panel de hechos. Regresión: etiqueta legible
 * en es/en, nunca el crudo, y la cifra conserva su unidad (acciones).
 */
const deiFact: ResearchFact = {
    id: 1,
    company_id: 1,
    metric: 'shares_outstanding',
    value: '2550000000',
    unit: 'shares',
    period: '2025-11-14:DEI',
    fiscal_year: null,
    fiscal_quarter: null,
    source_id: 1,
    source_type: 'SEC',
    is_reported: true,
    is_adjusted: false,
    confidence: 'high',
    created_at: '2026-01-01T00:00:00Z',
    source_url: 'https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany',
    source_title: '10-K cover page',
    source_published_at: '2025-11-01T00:00:00Z',
};

describe('FactTable: periodo de portada SEC (:DEI)', () => {
    it('es: «Portada al 14/11/2025», sin el sufijo interno', () => {
        const html = renderToStaticMarkup(<FactTable facts={[deiFact]} ticker="DEMO" locale="es" />);
        expect(html).toContain('Portada al 14/11/2025');
        expect(html).not.toContain(':DEI');
        expect(html).not.toContain('DEI');
    });
    it('en: «Cover page as of 2025-11-14», sin el sufijo interno', () => {
        const html = renderToStaticMarkup(<FactTable facts={[deiFact]} ticker="DEMO" locale="en" />);
        expect(html).toContain('Cover page as of 2025-11-14');
        expect(html).not.toContain('DEI');
    });
    it('la cifra conserva la unidad de acciones y enlaza a su fuente', () => {
        const html = renderToStaticMarkup(<FactTable facts={[deiFact]} ticker="DEMO" locale="es" />);
        expect(html).toContain('acciones');
        expect(html).toContain('href="https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany"');
        expect(html).toContain('rel="noopener noreferrer"');
    });
});
