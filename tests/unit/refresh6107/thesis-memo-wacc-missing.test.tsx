import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/lib/actions/research.actions', async (orig) => ({
    ...(await orig<typeof import('@/lib/actions/research.actions')>()),
    refreshCompanyWacc: vi.fn(),
}));
import ThesisMemo from '@/components/research/ThesisMemo';
import type { ResearchThesis } from '@/lib/actions/research.actions';

const thesis = (missing: string[]): ResearchThesis => ({
    id: 1, version: 1, rating: 'attractive', status: 'published', created_at: '2026-10-20T10:00:00Z', stale: false,
    thesis_markdown: 'Contenido.', data_confidence_score: 80, source_coverage_score: 90, red_team_score: 70,
    valuation_risk_score: 40, missing_inputs: missing,
} as unknown as ResearchThesis);

const hint = /Calcula beta, tipo libre de riesgo/;
const refreshButton = () => screen.queryByRole('button', { name: 'Calcular WACC con fuentes' });

beforeEach(() => { vi.clearAllMocks(); });

describe('ThesisMemo: acción de WACC en entradas pendientes', () => {
    it('con «wacc» pendiente y ticker enseña el botón y su pista', () => {
        render(<ThesisMemo model={{ publishable: false }} thesis={thesis(['wacc', 'revenue'])} ticker="AAPL" />);
        expect(refreshButton()).toBeInTheDocument();
        expect(screen.getByText(hint)).toBeInTheDocument();
    });

    it('la coincidencia no distingue mayúsculas ni exige igualdad exacta («Traceable_WACC»)', () => {
        render(<ThesisMemo model={{ publishable: false }} thesis={thesis(['Traceable_WACC'])} ticker="AAPL" />);
        expect(refreshButton()).toBeInTheDocument();
    });

    it('sin «wacc» entre las pendientes no hay botón aunque haya otras entradas', () => {
        render(<ThesisMemo model={{ publishable: false }} thesis={thesis(['revenue', 'cost_of_debt'])} ticker="AAPL" />);
        expect(screen.getByText('coste de la deuda')).toBeInTheDocument();
        expect(refreshButton()).toBeNull();
        expect(screen.queryByText(hint)).toBeNull();
    });

    it('sin ticker no hay botón aunque falte el WACC (no hay a qué empresa aplicarlo)', () => {
        render(<ThesisMemo model={{ publishable: false }} thesis={thesis(['wacc'])} />);
        expect(refreshButton()).toBeNull();
        expect(screen.queryByText(hint)).toBeNull();
    });

    it('sin entradas pendientes no se pinta la sección ni el botón', () => {
        render(<ThesisMemo model={{ publishable: true }} thesis={thesis([])} ticker="AAPL" />);
        expect(refreshButton()).toBeNull();
    });
});
