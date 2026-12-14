import { readFileSync } from 'node:fs';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ResearchHashScroll } from '@/components/research/ResearchHashScroll';
import { ThesisDecisionCard } from '@/components/research/ThesisDecisionCard';
import { blockedValuationView } from '@/components/research/blockedValuationView';
import type { ResearchValuation } from '@/lib/actions/research.actions';
import { cashBurnEvidenceFromValuation } from '@/lib/research/cash-burn';
import { legacyResearchRedirect } from '@/lib/research/research-views';

vi.mock('next/navigation', async (importOriginal) => ({
    ...await importOriginal<typeof import('next/navigation')>(),
    usePathname: () => window.location.pathname,
    useSearchParams: () => new URLSearchParams(window.location.search),
}));

const REASON = 'Quema de caja: en el último ejercicio la empresa consumió caja (margen FCF -15,46 % reportado).';
const row = (over: Record<string, unknown> = {}) => ({
    status: 'quema_de_caja', version: 2, created_at: '2026-12-07T10:00:00Z', rating: 'attractive',
    executive_summary: REASON, expected_value: '88.50', base_value: '90.00', current_price: '40.00', margin_of_safety: '0.55',
    valuation_basis: { insufficient_signature: { reason: REASON, engine: 'standard_dcf', method: 'standard_dcf' } },
    ...over,
});
const valuation = (status: string): ResearchValuation => ({ ticker: 'ASTS', model_type: 'standard_dcf', status, current_price: null, bear_value: null, base_value: null, bull_value: null, expected_value: null, margin_of_safety: null, reverse_dcf: {}, sensitivity: {}, trace: { reason: REASON, engine: 'standard_dcf', periods: { fcf_margin: '2025-FY' }, fact_ids: { fcf_margin: 9 } } } as ResearchValuation);

describe('ThesisDecisionCard con quema_de_caja', () => {
    it('no pinta valor esperado, margen, precio ni rating aunque la fila los traiga; sí el veredicto', () => {
        const { container } = render(<ThesisDecisionCard currency="USD" model={{ publishable: false }} thesis={row()} />);
        expect(screen.getByTestId('thesis-decision-cash-burn')).toBeInTheDocument();
        expect(screen.getByText(/margen FCF -15,46 % reportado/)).toBeInTheDocument();
        expect(screen.queryByTestId('thesis-decision-card')).not.toBeInTheDocument();
        expect(screen.queryByText('Valor esperado')).not.toBeInTheDocument();
        expect(screen.queryByText('Margen')).not.toBeInTheDocument();
        expect(screen.queryByText(/Margen de seguridad/)).not.toBeInTheDocument();
        expect(container.textContent).not.toMatch(/88,5|90,0|40,0|55|atractiva|N\/D/);
    });
    it('compacto y en inglés mantiene el veredicto', () => {
        render(<ThesisDecisionCard compact currency="USD" locale="en" model={null} thesis={row()} ticker="ASTS" />);
        expect(screen.getByRole('heading', { name: 'No valuation: cash burn' })).toBeInTheDocument();
        expect(screen.queryByText('Expected value')).not.toBeInTheDocument();
    });
    it('regresión: una tesis publicada normal sigue con sus cifras', () => {
        render(<ThesisDecisionCard currency="USD" model={{ publishable: true }} thesis={row({ status: 'published', rating: 'attractive' })} />);
        expect(screen.getByTestId('thesis-decision-card')).toBeInTheDocument();
        expect(screen.getByText('Valor esperado')).toBeInTheDocument();
        expect(screen.queryByTestId('thesis-decision-cash-burn')).not.toBeInTheDocument();
    });
});

describe('ValuationView: vista de valoración bloqueada', () => {
    it('quema_de_caja pinta el veredicto, no «Valoración bloqueada» ni datos que faltan', () => {
        const input = valuation('quema_de_caja');
        const { container } = render(blockedValuationView({ valuation: input, ticker: 'ASTS', locale: 'es' })!);
        const verdict = within(screen.getByRole('region', { name: 'Veredicto: sin valoración por quema de caja' }));
        expect(verdict.getByRole('heading', { name: 'Sin valoración: quema de caja' })).toBeVisible();
        expect(verdict.getByText(REASON)).toBeVisible();
        // El identificador se conserva en la traza, no sustituye al motor,
        // la métrica ni el ejercicio que necesita consultar el lector.
        expect(cashBurnEvidenceFromValuation(input).factIds).toEqual([['fcf_margin', 9]]);
        expect(verdict.getByText('Fuente')).toBeVisible();
        expect(verdict.getByText(/Motor: DCF de flujo de caja libre.*Margen FCF: 2025-FY/)).toBeVisible();
        expect(container.textContent).not.toContain('#9');
        expect(screen.queryByLabelText('Valoración bloqueada')).not.toBeInTheDocument();
        expect(container.textContent).not.toMatch(/faltan|insuficientes|bloqueada/i);
    });
    it.each([
        ['Revisar datos y fuentes', 'financieros'],
        ['Ver modelo a largo plazo', 'modelo'],
    ])('«%s» llega a la sección %s de la misma empresa y traslada el foco', async (name, section) => {
        const { href } = window.location;
        const state = window.history.state;
        try {
            render(blockedValuationView({ valuation: valuation('quema_de_caja'), ticker: 'ASTS', locale: 'es' })!);
            const nav = screen.getByRole('navigation', { name: 'Revisar la quema de caja' });
            const link = within(nav).getByRole<HTMLAnchorElement>('link', { name });
            expect(link).toBeVisible();
            expect(link.origin).toBe(window.location.origin);
            link.focus();
            expect(link).toHaveFocus();
            // jsdom no navega. Entregamos el destino del clic al resolutor
            // real del middleware y al mismo componente de foco de la ficha.
            link.addEventListener('click', (event) => {
                event.preventDefault();
                const url = new URL(link.href);
                window.history.replaceState(null, '', legacyResearchRedirect(url.pathname, url.search) ?? url.href);
            }, { once: true });
            fireEvent.click(link);
            expect(window.location.pathname).toBe('/research/ASTS');
            expect(new URLSearchParams(window.location.search).get('view')).toBe('valoracion');
            render(<>
                <section id="financieros" tabIndex={-1} aria-label="Finanzas" />
                <section id="modelo" tabIndex={-1} aria-label="Modelo" />
                <ResearchHashScroll />
            </>);
            await waitFor(() => expect(document.getElementById(section)).toHaveFocus());
        } finally {
            window.history.replaceState(state, '', href);
        }
    });
    it('insufficient_data conserva el bloque de hueco; ok devuelve null', () => {
        render(blockedValuationView({ valuation: valuation('insufficient_data'), ticker: 'ASTS', locale: 'es' })!);
        expect(screen.getByLabelText('Valoración bloqueada')).toBeInTheDocument();
        expect(screen.queryByRole('heading', { name: 'Sin valoración: quema de caja' })).not.toBeInTheDocument();
        expect(blockedValuationView({ valuation: valuation('ok'), ticker: 'ASTS', locale: 'es' })).toBeNull();
    });
    it.each(['draft', 'published', 'ok', 'stale', 'pending', ''])('estado «%s» no es hueco ni veredicto: devuelve null y la ficha sigue con su vista normal', (status) => {
        expect(blockedValuationView({ valuation: valuation(status), ticker: 'ASTS', locale: 'es' })).toBeNull();
        expect(blockedValuationView({ valuation: valuation(status), ticker: 'ASTS', locale: 'en' })).toBeNull();
    });
    it('la ficha delega en blockedValuationView antes de pintar escenarios', () => {
        const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
        const view = page.slice(page.indexOf('async function ValuationView'));
        const call = view.indexOf('blockedValuationView({ valuation, ticker, locale })');
        expect(call).toBeGreaterThan(0);
        expect(call).toBeLessThan(view.indexOf('const engine ='));
        expect(view.slice(call, call + 120)).toContain('if (blocked) return blocked;');
    });
});

describe('textos de quema_de_caja salen de i18n, no de español a mano', () => {
    it('thesisCodeLabel traduce el identificador', async () => {
        const { thesisCodeLabel } = await import('@/lib/research/thesis-code-label');
        expect(thesisCodeLabel('quema_de_caja')).toBe('quema de caja');
        expect(thesisCodeLabel('insufficient_data')).toBe('datos insuficientes');
    });
    it('la página de tesis etiqueta estado y rating con la clave, en es y en en', () => {
        const page = readFileSync('app/(root)/research/[ticker]/tesis/page.tsx', 'utf8');
        expect(page.match(/if \(isCashBurn\((status|rating)\)\) return t\('researchShared\.cashBurn\.badge'\);/g)).toHaveLength(2);
        expect(page).not.toMatch(/quema_de_caja: 'quema de caja'/);
    });
});
