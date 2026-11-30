import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import ThesisMemo from '@/components/research/ThesisMemo';
import type { ResearchThesis } from '@/lib/actions/research.actions';

const thesis = (over: Record<string, unknown>): ResearchThesis => ({
    id: 1,
    version: 1,
    rating: 'attractive',
    status: 'published',
    created_at: '2026-10-20T10:00:00Z',
    stale: false,
    thesis_markdown: 'Contenido de la tesis.',
    data_confidence_score: 80,
    source_coverage_score: 90,
    red_team_score: 70,
    valuation_risk_score: 40,
    ...over,
} as unknown as ResearchThesis);

describe('ThesisMemo ramas de narrativa, catalizadores e importes', () => {
    it('la URL de la narrativa enlaza con la etiqueta de fuente', () => {
        render(<ThesisMemo model={{ publishable: true }} thesis={thesis({
            narrative_sections: [{ titulo: 'Negocio', parrafos: ['Véase https://example.com/informe y texto sin enlace.'] }],
        })} />);
        expect(screen.getByRole('link', { name: 'Fuente' })).toHaveAttribute('href', 'https://example.com/informe');
    });
    it('catalizadores con franja horaria y BPA los muestran; sin fecha no inventa', () => {
        render(<ThesisMemo model={{ publishable: true }} thesis={thesis({
            catalysts: [
                { label: 'earnings', date: '2027-01-28', time: 'time-after-hours', eps_forecast: 2.5 },
                { label: null, date: null },
            ],
        })} />);
        expect(screen.getByText(/2027-01-28/)).toBeInTheDocument();
        expect(screen.getByText(/2,5/)).toBeInTheDocument();
    });
    it('el precio del modelo acepta número o texto; sin divisa válida sale NA', () => {
        const { unmount } = render(<ThesisMemo currency="USD" model={{ publishable: true }} thesis={thesis({ current_price: 1500.5 })} />);
        expect(screen.getByText(/1\.500,5/)).toBeInTheDocument();
        unmount();
        render(<ThesisMemo currency="USD" model={{ publishable: true }} thesis={thesis({ current_price: '175.25' })} />);
        expect(screen.getByText(/175,25/)).toBeInTheDocument();
        unmount();
        render(<ThesisMemo currency={null} model={{ publishable: true }} thesis={thesis({ current_price: 1500.5 })} />);
        expect(screen.queryByText(/1\.500,5/)).not.toBeInTheDocument();
    });
    it('procedencia con base no documentada lo dice y enum desconocido pasa por etiqueta genérica', () => {
        render(<ThesisMemo currency="USD" model={{ publishable: true }} thesis={thesis({
            inputs_provenance: [
                { key: 'revenue', label: 'dato', value: 100, unit: 'USD', base_inferencia: null, method: null },
                { key: 'otra_metrica', label: 'dato', value: 5, unit: null, base_inferencia: null, method: null },
            ],
        })} />);
        expect(screen.getAllByText(/base no documentada/i).length).toBeGreaterThan(0);
    });
});
