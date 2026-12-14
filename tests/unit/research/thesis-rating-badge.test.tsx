import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { getResearchCompanySnapshot, getResearchThesisWorkspace } from '@/lib/actions/research.actions';
import { researchRequest } from '@/lib/research/client';
import ThesisReadingPage from '@/app/(root)/research/[ticker]/tesis/page';

vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => new Headers() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn(), push: vi.fn() }) }));
vi.mock('@/lib/actions/research.actions', () => ({ getResearchCompanySnapshot: vi.fn(), getResearchThesisWorkspace: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest: vi.fn() }));
vi.mock('@/lib/public-fonts-editorial', () => ({ publicEditorial: { variable: '' } }));
vi.mock('@/components/research/PrintButton', () => ({ default: () => null }));
vi.mock('@/components/research/ThesisGenerateButton', () => ({ default: ({ label }: { label?: string }) => <button type="button">{label ?? 'Generar tesis'}</button> }));

const thesis = {
    id: 7, version: 4, status: 'published', rating: 'expensive', created_at: '2026-10-19T06:54:00Z',
    executive_summary: 'Resumen de prueba', hypothesis: 'Hipótesis de prueba',
    narrative_sections: [{ titulo: 'Negocio', parrafos: ['Uno', 'Dos'] }, { titulo: 'Riesgos', parrafos: ['Tres'] }],
    catalysts: [{ label: 'Resultados' }], invalidation_criteria: ['Margen cae'],
    current_price: '100', bear_value: '80', base_value: '110', bull_value: '140', expected_value: '110',
    margin_of_safety: '0.09', scenario_probabilities: null, valuation_basis: null,
    data_confidence_score: 70, source_coverage_score: 60, red_team_score: 50,
    inputs_provenance: [{ key: 'revenue', label: 'dato', origen: 'OFICIAL', value: 100, unit: 'USD', method: 'filing', fuentes: [{ url: 'https://www.sec.gov/doc', oficial: true, fecha: '2026-02-01' }] }],
};

// Modelo publicable: el TEXTO del documento se muestra en todos los casos.
// Lo que cambia es la valorabilidad (valuation_summary / latest_thesis), que
// gobierna solo el badge de veredicto.
const snapshot = (valuationStatus: string) =>
    vi.mocked(getResearchCompanySnapshot).mockResolvedValue({
        company: { name: 'Apple', currency: 'USD' },
        latest_thesis: { status: 'published' },
        model_summary: { publishable: true, status: 'ok' },
        valuation_summary: { status: valuationStatus },
    } as never);

const page = () => ThesisReadingPage({ params: Promise.resolve({ ticker: 'AAPL' }) });

beforeEach(() => {
    snapshot('ok');
    vi.mocked(getResearchThesisWorkspace).mockResolvedValue({ thesis } as never);
    vi.mocked(researchRequest).mockResolvedValue([thesis]);
});

describe('vista de lectura de la tesis: badge de rating condicional', () => {
    it('un veredicto de valoración se pinta cuando la valoración es valorable', async () => {
        render(await page());
        expect(screen.getByText('Rating: cara')).toBeInTheDocument();
        expect(screen.getByText('v4')).toBeInTheDocument();
    });

    it('un veredicto de valoración se oculta cuando la valoración no es valorable, con el documento visible', async () => {
        // El texto sí puede mostrarse (modelo publicable), pero un badge
        // «cara» contradiría el «no valorable» del cuerpo. La versión queda.
        snapshot('blocked');
        render(await page());
        expect(screen.getByText('Resumen de prueba')).toBeInTheDocument();
        expect(screen.queryByText(/Rating:/)).not.toBeInTheDocument();
        expect(screen.getByText('v4')).toBeInTheDocument();
    });

    it('un rating que no es veredicto de valoración se mantiene aunque la valoración no sea valorable', async () => {
        const hold = { ...thesis, rating: 'hold' };
        snapshot('blocked');
        vi.mocked(getResearchThesisWorkspace).mockResolvedValue({ thesis: hold } as never);
        vi.mocked(researchRequest).mockResolvedValue([hold]);
        render(await page());
        expect(screen.getByText('Rating: mantener')).toBeInTheDocument();
    });
});
