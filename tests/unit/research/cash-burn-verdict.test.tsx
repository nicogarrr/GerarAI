import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import CashBurnVerdict from '@/components/research/CashBurnVerdict';
import ThesisMemo from '@/components/research/ThesisMemo';
import { canShowThesisFigures, canShowThesisText } from '@/components/research/ThesisSummary';
import type { ResearchThesis } from '@/lib/actions/research.actions';
import { analysisStatusLabel } from '@/lib/tracked-analysis-status';
import { cashBurnEvidenceFromThesis, cashBurnEvidenceFromValuation, isCashBurn } from '@/lib/research/cash-burn';
import { CASH_BURN_VERDICT, researchValuability, researchValuabilityLabel, researchValuabilityReason, researchValuabilityReasonLabel } from '@/lib/research/coverage-state';

const REASON = 'Quema de caja: en el último ejercicio la empresa consumió caja (margen FCF -15,46 % reportado). No publicamos rango de valoración.';
const HOLE = /faltan|insuficientes|datos pendientes|provisional|sin auditar|archivad|retenid/i;

const thesis = (over: Record<string, unknown> = {}): ResearchThesis => ({
    id: 1, version: 3, rating: 'quema_de_caja', status: 'quema_de_caja', created_at: '2026-12-07T10:00:00Z', stale: false,
    executive_summary: REASON, thesis_markdown: '**SIN VALORACIÓN — quema de caja**\n\nMotor: pre_revenue',
    missing_inputs: ['non_negative_fcf_margin'],
    valuation_basis: { insufficient_signature: { reason: REASON, engine: 'pre_revenue', method: 'pre_revenue' } },
    data_confidence_score: 20, source_coverage_score: 20, red_team_score: 20, valuation_risk_score: 20,
    ...over,
} as unknown as ResearchThesis);

describe('quema_de_caja: veredicto, no hueco de datos', () => {
    it('isCashBurn solo acepta el estado exacto', () => {
        expect(isCashBurn('quema_de_caja')).toBe(true);
        expect(isCashBurn('insufficient_data')).toBe(false);
        expect(isCashBurn(null)).toBe(false);
    });

    it('bloque: dato reportado, fórmula y fuente visibles; sin lenguaje de datos que faltan ni rango', () => {
        const evidence = cashBurnEvidenceFromValuation({ trace: { reason: REASON, engine: 'standard_dcf', method: 'standard_dcf', periods: { fcf_margin: '2025-FY' }, fact_ids: { fcf_margin: 123 } } });
        const { container } = render(<CashBurnVerdict evidence={evidence} ticker="ASTS" />);
        expect(screen.getByRole('heading', { name: 'Sin valoración: quema de caja' })).toBeInTheDocument();
        expect(screen.getByText(/margen FCF -15,46 % reportado/)).toBeInTheDocument();
        expect(screen.getByText(/Margen FCF = flujo de caja libre ÷ ingresos/)).toBeInTheDocument();
        expect(screen.getByText(/2025-FY/)).toBeInTheDocument();
        expect(container.textContent).not.toContain('#123');
        expect(screen.getByRole('link', { name: 'Revisar datos y fuentes' })).toHaveAttribute('href', '/research/ASTS?view=financials');
        expect(container.textContent).not.toMatch(HOLE);
        expect(container.textContent).not.toMatch(/NaN|undefined|null/);
    });

    it('sin periodos ni hechos dice «no registrados» y no inventa fuente; sin ticker no hay enlaces rotos', () => {
        const { container } = render(<CashBurnVerdict evidence={cashBurnEvidenceFromValuation({ trace: {} })} ticker="" />);
        expect(screen.getByText(/Periodos:/)).toHaveTextContent('no registrados');
        expect(screen.queryByRole('link')).not.toBeInTheDocument();
        expect(container.textContent).not.toContain('Dato reportado');
    });

    it('en inglés: marco en inglés y el texto del motor se marca como español', () => {
        render(<CashBurnVerdict evidence={cashBurnEvidenceFromValuation({ trace: { reason: REASON } })} locale="en" ticker="ASTS" />);
        expect(screen.getByRole('heading', { name: 'No valuation: cash burn' })).toBeInTheDocument();
        expect(screen.getByText('Reported figure (engine text, in Spanish)')).toBeInTheDocument();
        expect(screen.getByText(/margen FCF -15,46 %/)).toBeInTheDocument();
        expect(screen.getByText(/FCF margin = free cash flow ÷ revenue/)).toBeInTheDocument();
    });

    it('evidencia de la tesis: firma persistida y, sin firma, el resumen del motor', () => {
        expect(cashBurnEvidenceFromThesis(thesis())).toMatchObject({ reason: REASON, engine: 'pre_revenue', method: 'pre_revenue' });
        expect(cashBurnEvidenceFromThesis({ executive_summary: 'Texto del motor', valuation_basis: null }).reason).toBe('Texto del motor');
    });

    it('memo: badge «quema de caja» una sola vez, veredicto visible aunque el modelo no sea publicable, sin hueco de datos ni cifras', () => {
        const { container } = render(<ThesisMemo model={{ publishable: false }} thesis={thesis({ hypothesis: 'Hipótesis de arranque', narrative_sections: [{ titulo: 'Negocio', parrafos: ['Texto narrativo de valoración.'] }] })} ticker="ASTS" />);
        expect(screen.getAllByText('quema de caja')).toHaveLength(1);
        expect(screen.getByText(/margen FCF -15,46 % reportado/)).toBeInTheDocument();
        expect(screen.getByRole('heading', { name: 'Sin valoración: quema de caja' })).toBeInTheDocument();
        expect(container.textContent).not.toMatch(HOLE);
        expect(screen.queryByText('Escenarios y valoración')).not.toBeInTheDocument();
        expect(screen.queryByText('Hipótesis de arranque')).not.toBeInTheDocument();
        expect(screen.queryByText(/Texto narrativo/)).not.toBeInTheDocument();
        expect(screen.queryByText('Valor esperado')).not.toBeInTheDocument();
        expect(screen.queryByText(/Margen de seguridad/i)).not.toBeInTheDocument();
    });

    it('memo en inglés: badge y título en inglés', () => {
        render(<ThesisMemo locale="en" model={{ publishable: false }} thesis={thesis()} ticker="ASTS" />);
        expect(screen.getAllByText('cash burn').length).toBeGreaterThan(0);
        expect(screen.getByRole('heading', { name: 'No valuation: cash burn' })).toBeInTheDocument();
    });

    it('insufficient_data conserva su aviso de hueco (regresión)', () => {
        render(<ThesisMemo model={{ publishable: false }} thesis={thesis({ status: 'insufficient_data', rating: 'insufficient_data' })} />);
        expect(screen.queryByRole('heading', { name: 'Sin valoración: quema de caja' })).not.toBeInTheDocument();
        expect(screen.getByText('Tesis provisional')).toBeInTheDocument();
        expect(screen.getByText('Datos pendientes')).toBeInTheDocument();
    });

    it('quema de caja tiene su veredicto; el borrador con datos insuficientes solo permite leer el texto', () => {
        expect(canShowThesisText({ status: 'quema_de_caja', version: 1 }, { publishable: false })).toBe(true);
        expect(canShowThesisText({ status: 'quema_de_caja', version: 1 }, null)).toBe(true);
        const draft = { status: 'insufficient_data', version: 1 };
        expect(canShowThesisText(draft, { publishable: true })).toBe(true);
        expect(canShowThesisFigures(draft, { publishable: true })).toBe(false);
    });

    it('cobertura: veredicto propio, no «No valorable / falta evidencia»', () => {
        const snapshot = { latest_thesis: { status: 'quema_de_caja' }, model_summary: { status: 'ok', publishable: false }, valuation_summary: { status: 'quema_de_caja' } };
        expect(researchValuability(snapshot)).toBe(CASH_BURN_VERDICT);
        expect(researchValuabilityLabel(CASH_BURN_VERDICT)).toBe('Sin valoración: quema de caja');
        expect(researchValuabilityReason(snapshot)).toBe('cash_burn');
        expect(researchValuabilityReasonLabel('cash_burn')).toBe('Sin valoración: quema de caja');
        // solo la valoración en quema de caja (tesis aún sin generar) también es veredicto
        expect(researchValuabilityReason({ latest_thesis: null, model_summary: null, valuation_summary: { status: 'quema_de_caja' } })).toBe('cash_burn');
        expect(researchValuability({ latest_thesis: { status: 'insufficient_data' }, model_summary: null, valuation_summary: { status: 'insufficient_data' } })).toBe('No valorable / falta evidencia');
    });

    it('watchlist: el análisis con tesis en quema de caja no dice «faltan datos»', () => {
        const analysis = { status: 'succeeded', thesis_status: 'quema_de_caja', missing_inputs: ['non_negative_fcf_margin'] } as never;
        expect(analysisStatusLabel(analysis)).toBe('Sin valoración: quema de caja');
        expect(analysisStatusLabel(analysis, 'en')).toBe('No valuation: cash burn');
    });
});
