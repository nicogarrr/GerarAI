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
    ...over,
} as unknown as ResearchThesis);

const CITE_RECIPE = /ml-1 inline-flex min-h-11 min-w-11 items-center justify-center whitespace-nowrap text-teal-400 underline/;
const NARR_RECIPE = /relative whitespace-nowrap text-teal-400 underline before:absolute before:-inset-x-2 before:-inset-y-4/;

describe('ThesisMemo citas y ramas de procedencia', () => {
    it('las citas [n] de procedencia llevan la receta tactil de 46px y enlazan su URL', () => {
        render(<ThesisMemo currency="USD" model={{ publishable: true }} thesis={thesis({
            inputs_provenance: [{
                key: 'revenue', label: 'dato', value: 100, unit: 'USD', base_inferencia: null, method: null,
                fuentes: [{ fact_id: 1, url: 'https://sec.gov/x', fecha: '2026-01-01', titulo: '10-K', oficial: true }],
            }, {
                key: 'fcf_margin', label: 'derivado', value: 0.2, unit: '%', base_inferencia: null, method: null,
            }],
        })} />);
        const cite = screen.getByRole('link', { name: 'Fuente 1' });
        expect(cite).toHaveAttribute('href', 'https://sec.gov/x');
        expect(cite.className).toMatch(CITE_RECIPE);
    });

    it('la URL de la narrativa se pinta como «Fuente» con la misma receta', () => {
        render(<ThesisMemo model={{ publishable: true }} thesis={thesis({
            narrative_sections: [{ titulo: 'Negocio', parrafos: ['Véase https://example.com/informe y el resto sin enlace.'] }],
        })} />);
        const link = screen.getByRole('link', { name: 'Fuente' });
        expect(link).toHaveAttribute('href', 'https://example.com/informe');
        expect(link.className).toMatch(NARR_RECIPE);
    });

    it('catalizadores con franja horaria y estimación de BPA las muestran', () => {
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
});
