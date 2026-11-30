/**
 * El proveedor de un hecho y la fuente de la evidencia de valoración se
 * pintaban con el id interno del backend en crudo («YAHOO_FUNDAMENTALS»,
 * «sec»), pese a existir sourceDisplay() con etiquetas es/en. Regresión:
 * ids conocidos traducidos, desconocidos humanizados, nunca el crudo.
 *
 * Política de presentación (retirada global de etiquetas de fuente,
 * 31-oct): el nombre del proveedor NO es texto visible; en FactSource
 * queda como tooltip diagnóstico (title) y en ValuationSummaryCard no
 * aparece en ninguna forma. El aviso de calidad (no oficial) se conserva.
 */

/** Texto visible de un HTML renderizado: sin etiquetas ni atributos. */
function visibleText(html: string): string {
    return html.replace(/<[^>]*>/g, ' ');
}
import { readFileSync } from 'node:fs';
import { renderToString } from 'react-dom/server';
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { FactSource } from '@/components/research/FactSource';
import { ValuationSummaryCard } from '@/components/research/ValuationSummaryGrid';
import type { ResearchFact } from '@/lib/actions/research.actions';
import type { ValuationSummary } from '@/lib/research/valuation-summary';

const item: ValuationSummary = {
    ticker: 'DEMO',
    fair_value: { value: 100, currency: 'USD', label: 'Motor de valoración', as_of: '2026-10-29', publishable: true, stale: false },
    reverse_dcf: { status: 'ok', required_revenue_growth: 0.08, as_of: '2026-10-29', source: 'Modelo persistido', market_price: 80, model_version_id: 1 },
    health: {
        status: 'not_evaluable', notice: 'Indicadores contables.', period_end: '2025-12-31',
        piotroski: {
            score: null, evaluated: 1, total: 9, methodology_url: 'https://example.com/p',
            signals: [{ id: 'roa', label: 'Rentabilidad positiva', formula: 'NI / A > 0', point: 1, missing_input: null, evidence: [{ fact_id: 4, metric: 'net_income', value: 10, unit: 'USD', period_end: '2025-12-31', source_type: 'yahoo_fundamentals', source_url: 'https://example.com/e' }] }],
        },
        altman: { score: null, status: 'not_evaluable', variant: 'Z_double_prime', reason: undefined, methodology_url: 'https://example.com/a' },
    },
};
const quote = { symbol: 'DEMO', price: 80, currency: 'USD' };

const fact = (sourceType: string): ResearchFact => ({
    id: 1, company_id: 1, metric: 'revenue', value: '1000000', unit: 'USD', period: 'FY2025',
    fiscal_year: 2025, fiscal_quarter: null, source_id: 1, source_type: sourceType,
    is_reported: true, is_adjusted: false, confidence: 'high', created_at: '2026-11-11T00:00:00Z',
    source_title: null, source_url: null, source_published_at: null,
});

describe('FactSource: proveedor legible', () => {
    it('el enlace de la fuente tiene caja táctil de 44px (375px)', () => {
        const linked = { ...fact('sec'), source_url: 'https://www.sec.gov/example', source_title: 'SEC XBRL facts - AAPL' };
        const html = renderToString(<FactSource fact={linked} locale="es" />);
        expect(html).toContain('inline-flex min-h-11 items-center');
        expect(html).toContain('rel="noopener noreferrer"');
    });
    it('es: id conocido traducido en el tooltip, no en el texto visible', () => {
        const html = renderToString(<FactSource fact={fact('YAHOO_FUNDAMENTALS')} locale="es" />);
        expect(html).toContain('title="Yahoo Finance (fuente no oficial)"');
        expect(visibleText(html)).not.toContain('Yahoo Finance');
        expect(html).not.toContain('YAHOO_FUNDAMENTALS');
    });
    it('en: id conocido traducido al inglés en el tooltip', () => {
        const html = renderToString(<FactSource fact={fact('yahoo_finance')} locale="en" />);
        expect(html).toContain('title="Yahoo Finance"');
        expect(visibleText(html)).not.toContain('Yahoo Finance');
    });
    it('id desconocido: humanizado en el tooltip, nunca el crudo con guiones bajos', () => {
        const html = renderToString(<FactSource fact={fact('proprietary_feed')} locale="es" />);
        expect(html).toContain('title="proprietary feed"');
        expect(html).not.toContain('proprietary_feed');
    });
});

describe('ValuationSummaryCard: evidencia sin nombre de proveedor visible', () => {
    it('ni etiqueta traducida ni id en crudo como texto; el aviso de calidad se conserva', () => {
        // #5747 reintrodujo la etiqueta vía sourceDisplay en las dos ramas
        // (con y sin enlace) de Evidence; la retirada global la prohíbe.
        render(<ValuationSummaryCard item={item} quote={quote} />);
        expect(screen.queryByText(/Yahoo Finance/)).toBeNull();
        expect(screen.queryByText(/yahoo_fundamentals/i)).toBeNull();
        expect(screen.getByText(/Incluye cifras no oficiales/)).toBeInTheDocument();
    });
});

describe('los componentes dejan de pintar el id crudo', () => {
    it('FactSource usa sourceDisplay', () => {
        const source = readFileSync('components/research/FactSource.tsx', 'utf8');
        expect(source).toContain('sourceDisplay(');
    });
    it('ValuationSummaryGrid no pinta la etiqueta de fuente en la evidencia', () => {
        const source = readFileSync('components/research/ValuationSummaryGrid.tsx', 'utf8');
        expect(source).not.toContain('sourceDisplay(');
        expect(source).not.toContain('{f.source_type}');
    });
});
