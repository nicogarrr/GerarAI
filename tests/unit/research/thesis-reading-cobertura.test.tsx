import { render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { getResearchCompanySnapshot, getResearchThesisWorkspace } from '@/lib/actions/research.actions';
import { researchRequest } from '@/lib/research/client';
import ThesisReadingPage, { generateMetadata } from '@/app/(root)/research/[ticker]/tesis/page';

// Fixtures de opcionales de la variante publicada (auditoría de cobertura
// 30-nov-2026): tras borrar la variante provisional inalcanzable, el gate de
// branches exige cubrir los lados opcionales del documento publicado.
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => new Headers() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn(), push: vi.fn() }) }));
vi.mock('@/lib/actions/research.actions', () => ({ getResearchCompanySnapshot: vi.fn(), getResearchThesisWorkspace: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest: vi.fn() }));
vi.mock('@/lib/public-fonts-editorial', () => ({ publicEditorial: { variable: '' } }));
vi.mock('@/components/research/PrintButton', () => ({ default: () => null }));
vi.mock('@/components/research/ThesisGenerateButton', () => ({ default: ({ label }: { label?: string }) => <button type="button">{label ?? 'Generar tesis'}</button> }));

const page = (searchParams?: Record<string, string>) =>
    ThesisReadingPage({ params: Promise.resolve({ ticker: 'AAPL' }), searchParams: Promise.resolve(searchParams ?? {}) });

beforeEach(() => {
    vi.mocked(getResearchCompanySnapshot).mockResolvedValue({ company: { name: 'Apple', currency: 'USD' }, model_summary: { publishable: true, status: 'ok' } } as never);
});

describe('documento publicado: variantes opcionales', () => {
    it.each([
        // 0,2 × 80 + 0,6 × 110 + 0,2 × 140 = 110, el esperado publicado.
        { label: 'reconciliadas', probabilities: { bear: 0.2, base: 0.6, bull: 0.2 }, expectedCells: ['20%', '60%', '20%'] },
        { label: 'no numéricas', probabilities: { bear: 0.2, base: 0.5, bull: 'bastante' }, expectedCells: null },
        { label: 'de otro esperado', probabilities: { bear: 0.5, base: 0.4, bull: 0.1 }, expectedCells: null },
    ])('completo con probabilidades $label, procedencia y rating fuera del mapa', async ({ probabilities, expectedCells }) => {
        const full = {
            id: 7, version: 4, status: 'published', rating: 'convicción_rara', created_at: '2026-10-19T06:54:00Z',
            executive_summary: 'Resumen', hypothesis: 'Hipótesis',
            narrative_sections: [{ titulo: 'Negocio', parrafos: ['Uno'] }],
            catalysts: [{ label: 'Resultados', date: '2026-12-01' }, { label: null, date: null }],
            invalidation_criteria: ['Margen cae'],
            current_price: '100', bear_value: '80', base_value: '110', bull_value: '140', expected_value: '110',
            margin_of_safety: '0.09',
            scenario_probabilities: probabilities,
            valuation_basis: { price_as_of: '2026-10-18', value_currency: 'EUR' },
            data_confidence_score: 70, source_coverage_score: 60, red_team_score: 50,
            inputs_provenance: [
                { key: 'revenue', label: 'dato', origen: 'OFICIAL', value: 100, unit: 'USD', method: 'filing', fuentes: [{ url: 'no-es-una-url', oficial: true, fecha: '2026-02-01' }] },
                { key: 'margin', label: 'supuesto', origen: 'ESTIMADO', value: 0.2, unit: 'ratio' },
            ],
        };
        vi.mocked(getResearchThesisWorkspace).mockResolvedValue({ thesis: full } as never);
        vi.mocked(researchRequest).mockResolvedValue([full]);
        render(await page());
        expect(screen.getByRole('heading', { level: 1, name: 'AAPL · Apple' })).toBeInTheDocument();
        // rating fuera del mapa es: se muestra tal cual
        expect(screen.getByText(/convicción_rara/)).toBeInTheDocument();
        const scenarios = within(screen.getByRole('table'));
        const rows = scenarios.getAllByRole('row').slice(1);
        expect(rows).toHaveLength(3);
        if (expectedCells) {
            expect(scenarios.getByRole('columnheader', { name: 'Probabilidad' })).toBeInTheDocument();
            const cells = rows.map((row) => within(row).getAllByRole('cell').at(-1)?.textContent?.replace(/\s/g, ''));
            expect(cells).toEqual(expectedCells);
        } else {
            // La tabla conserva sus valores, pero nunca mezcla probabilidades
            // inválidas o de otro modelo con los escenarios publicados.
            expect(scenarios.queryByRole('columnheader', { name: 'Probabilidad' })).not.toBeInTheDocument();
            for (const row of rows) expect(within(row).getAllByRole('cell')).toHaveLength(1);
        }
        // procedencia visible (latest ES la publicada); el item sin método cae
        // en el texto de base no documentada
        expect(screen.getByText('Base no documentada')).toBeInTheDocument();
    });

    it('mínimo: sin resumen ni hipótesis, sin cifras, sin fecha, sin margen y con borrador más nuevo', async () => {
        const published = {
            id: 7, version: 4, status: 'published', rating: 'hold', created_at: null,
            executive_summary: null, hypothesis: null, narrative_sections: null,
            catalysts: null, invalidation_criteria: null,
            current_price: 'abc', bear_value: null, base_value: null, bull_value: null, expected_value: null,
            margin_of_safety: null, scenario_probabilities: null, valuation_basis: null,
            data_confidence_score: null, source_coverage_score: null, red_team_score: null,
            inputs_provenance: null,
        };
        vi.mocked(getResearchCompanySnapshot).mockResolvedValue({ company: { name: 'Apple', currency: 'NOESDIVISA' }, model_summary: { publishable: true, status: 'ok' } } as never);
        vi.mocked(getResearchThesisWorkspace).mockResolvedValue({ thesis: { id: 8, version: 5, status: 'draft' } } as never);
        vi.mocked(researchRequest).mockResolvedValue([published]);
        render(await page());
        // borrador más nuevo anunciado
        expect(screen.getByText(/v5/)).toBeInTheDocument();
        // sin cifras: texto honesto en lugar de tabla N/D
        expect(screen.getByText(/no figuran cifras|sin cifras|no produjo cifras/i)).toBeInTheDocument();
        // precio no numérico → N/D, nunca un número inventado
        expect(screen.getAllByText('N/D').length).toBeGreaterThan(0);
    });

    it('workspace publicado sin versiones listadas: salida honesta con enlace a revisar la versión', async () => {
        const latest = { id: 9, version: 6, status: 'published', rating: 'buy', created_at: '2026-11-01T00:00:00Z', executive_summary: 'x', hypothesis: 'x', narrative_sections: [], catalysts: [], invalidation_criteria: [] };
        vi.mocked(getResearchThesisWorkspace).mockResolvedValue({ thesis: latest } as never);
        vi.mocked(researchRequest).mockResolvedValue([]);
        render(await page());
        expect(screen.getByRole('link', { name: /v6/ })).toHaveAttribute('href', '/research/AAPL?view=thesis');
    });
});

describe('parseExpertRun y metadatos', () => {
    it('expertRun no numérico o cero se ignora', async () => {
        vi.mocked(getResearchThesisWorkspace).mockResolvedValue({ thesis: null } as never);
        vi.mocked(researchRequest).mockResolvedValue([]);
        render(await page({ expertRun: '0' }));
        render(await page({ expertRun: 'abc' }));
    });

    it('generateMetadata devuelve título y descripción', async () => {
        const meta = await generateMetadata();
        expect(meta.title).toBeTruthy();
        expect(meta.description).toBeTruthy();
    });
});
